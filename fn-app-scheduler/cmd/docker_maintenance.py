"""通过本机 Docker 执行单容器镜像维护。"""

import json
import re
from pathlib import Path
from subprocess import CompletedProcess, TimeoutExpired
from time import monotonic


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9./_:@-]{0,511}")
IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")
PULL_DIGEST = re.compile(r"^Digest: (sha256:[a-f0-9]{64})[ \t\r]*$", re.MULTILINE)
UPDATE_ATTEMPTS = 3
UPDATE_TIMEOUT = 1120  # 在 Web 服务等待的 1200 秒内完成。


class ImageTagChanged(ValueError):
    """拉取后，本地镜像标签被其他操作改变。"""


def checked(run, args, timeout=20):
    result = run(args, timeout)
    if result.returncode:
        raise ValueError((result.stderr.strip() or result.stdout.strip() or f"Docker 退出码 {result.returncode}")[-1000:])
    return result.stdout


def compose_arguments(labels):
    prefix = "com.docker.compose."
    project = labels.get(prefix + "project", "")
    service = labels.get(prefix + "service", "")
    workdir = Path(labels.get(prefix + "project.working_dir") or ".")
    config_files = labels.get(prefix + "project.config_files", "").split(",")
    if not NAME.fullmatch(project) or not NAME.fullmatch(service) or not workdir.is_absolute():
        raise ValueError("重建需要可读取原配置的 Docker Compose 容器")
    if not workdir.is_dir() or any(not Path(file).is_absolute() or not Path(file).is_file() for file in config_files):
        raise ValueError("找不到 Compose 原配置，已停止重建")
    if labels.get(prefix + "oneoff", "").lower() == "true":
        raise ValueError("一次性 Compose 容器不支持重建")
    base = ["compose", "--project-name", project, "--project-directory", str(workdir)]
    for file in config_files:
        base.extend(("-f", file))
    return base, project, service


def compose_recreate(run, container, target, start, expected_image=None):
    """验证原 Compose 配置后，只重建当前单实例服务。"""
    config = container["Config"]
    base, project, service = compose_arguments(config.get("Labels") or {})
    existing = checked(run, [
        "container", "ls", "--all", "--no-trunc", "--format", "{{.ID}}",
        "--filter", f"label=com.docker.compose.project={project}",
        "--filter", f"label=com.docker.compose.service={service}",
    ]).split()
    if existing != [container["Id"]]:
        raise ValueError("重建只支持单实例 Compose 服务")
    resolved = json.loads(checked(run, [*base, "config", "--format", "json"]))
    definition = resolved.get("services", {}).get(service)
    if not definition or definition.get("image") != config.get("Image"):
        raise ValueError("Compose 原配置里的服务或镜像与当前容器不一致")
    expected_name = definition.get("container_name") or f"{project}-{service}-1"
    replicas = definition.get("scale", (definition.get("deploy") or {}).get("replicas", 1))
    if expected_name != target or replicas != 1:
        raise ValueError("Compose 原配置里的容器名或实例数量与当前容器不一致")
    if expected_image is not None and inspect_image_id(run, config["Image"]) != expected_image:
        raise ImageTagChanged("镜像标签在重建前发生变化")

    mode = "--detach" if start else "--no-start"
    return run([*base, "up", mode, "--no-deps", "--force-recreate", "--no-build",
                "--pull", "never", "--", service], 180)


def inspect_container(run, target):
    return json.loads(checked(run, ["container", "inspect", "--format", "{{json .}}", "--", target]))


def inspect_image_id(run, image):
    image_id = checked(run, ["image", "inspect", "--format", "{{.Id}}", "--", image]).strip()
    if not IMAGE_ID.fullmatch(image_id):
        raise ValueError("无法识别拉取到的镜像")
    return image_id


def image_reference(container):
    image = container.get("Config", {}).get("Image", "")
    if not IMAGE.fullmatch(image) or image.startswith("sha256:"):
        raise ValueError("此容器没有可从仓库拉取的镜像名称")
    return image


def pulled_image_id(run, image, output):
    """优先读取本次拉取的仓库摘要，避免标签已切回旧镜像时误判为无需更新。"""
    digest = PULL_DIGEST.search(output)
    if digest:
        repository = image.split("@", 1)[0]
        # 只移除最后一段中的标签，保留仓库地址中的端口。
        slash, _, name = repository.rpartition("/")
        repository = (slash + "/" if slash else "") + name.split(":", 1)[0]
        return inspect_image_id(run, repository + "@" + digest[1])
    return inspect_image_id(run, image)


def update_once(run, container, target):
    """拉取并校验一次更新，返回发生标签变化时可安全重试的容器。"""
    image = image_reference(container)
    used = container.get("Image", "")
    if not IMAGE_ID.fullmatch(used):
        raise ValueError("无法识别当前容器使用的镜像")
    pulled = run(["image", "pull", "--", image], 840)
    if pulled.returncode:
        return pulled, None
    latest = pulled_image_id(run, image, pulled.stdout)
    current = inspect_container(run, target)
    if (current.get("Id") != container.get("Id") or current.get("Image") != used
            or current.get("Config", {}).get("Image") != image):
        raise ValueError("拉取期间容器已发生变化，请重新执行")
    if used == latest:
        detail = "镜像已固定为摘要，无需重建" if "@" in image else "当前镜像标签未返回更新，无需重建"
        return CompletedProcess([], 0, f"{detail}\n镜像：{image}\n容器实际使用：{used}", ""), None
    status = current.get("State", {})
    if status.get("Paused") or status.get("Restarting") or status.get("Dead"):
        raise ValueError("容器处于暂停、重启或异常状态，暂时无法重建")
    try:
        result = compose_recreate(run, current, target, start=status.get("Running", False), expected_image=latest)
    except ImageTagChanged as error:
        return CompletedProcess([], 1, "", str(error)), current
    if result.returncode:
        return result, None
    try:
        recreated = inspect_container(run, target)
    except ValueError as error:
        recreated = {}
        result.stderr += f"\n{error}"
    actual = recreated.get("Image", "")
    result.stdout = (f"镜像：{image}\n重建前：{used}\n拉取后：{latest}\n"
                     f"容器实际使用：{actual or '无法确认'}\n{result.stdout}")
    if actual == latest:
        result.stdout = "镜像已更新，容器已重建\n" + result.stdout
        return result, None
    result.returncode = 1
    result.stderr += "\n重建后未确认容器使用拉取到的镜像"
    config = recreated.get("Config") or {}
    old_labels = current["Config"].get("Labels") or {}
    new_labels = config.get("Labels") or {}
    compose_keys = ("project", "service", "project.working_dir", "project.config_files")
    if actual and config.get("Image") == image and all(
        new_labels.get("com.docker.compose." + key) == old_labels.get("com.docker.compose." + key)
        for key in compose_keys
    ):
        return result, recreated
    return result, None


def update_image(run, container, target):
    """镜像标签短暂变化时自动重试，并核对容器实际使用的镜像。"""
    deadline = monotonic() + UPDATE_TIMEOUT

    def within_budget(args, limit):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise TimeoutExpired(args, UPDATE_TIMEOUT)
        return run(args, min(remaining, limit))

    for attempt in range(UPDATE_ATTEMPTS):
        result, retry_container = update_once(within_budget, container, target)
        if retry_container is None:
            if attempt and result.returncode == 0:
                result.stdout = f"镜像标签变化后已自动重试 {attempt} 次\n" + result.stdout
            return result
        container = retry_container
    result.stderr += "\n自动重试后仍未换成新镜像"
    return result


def maintain(run, action, target):
    if not isinstance(target, str) or not NAME.fullmatch(target):
        raise ValueError("无效的容器标识")
    container = inspect_container(run, target)
    if action == "pull":
        return run(["image", "pull", "--", image_reference(container)], 840)
    if action == "update":
        return update_image(run, container, target)
    status = container.get("State", {})
    if status.get("Running") or status.get("Restarting"):
        raise ValueError("请先停止容器，再重建")
    return compose_recreate(run, container, target, start=False)
