"""通过本机 Docker 执行单容器镜像维护。"""

import json
import re
from pathlib import Path


NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9./_:@-]{0,511}")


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


def rebuild(run, container, target):
    status = container.get("State", {})
    if status.get("Running") or status.get("Restarting"):
        raise ValueError("请先停止容器，再重建")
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

    # 保留 Compose 配置和已挂载卷。启动是独立的子任务。
    return run([*base, "up", "--no-start", "--no-deps", "--force-recreate", "--no-build",
                "--pull", "never", "--", service], 180)


def maintain(run, action, target):
    if not isinstance(target, str) or not NAME.fullmatch(target):
        raise ValueError("无效的容器标识")
    container = json.loads(checked(run, ["container", "inspect", "--format", "{{json .}}", "--", target]))
    if action == "pull":
        image = container.get("Config", {}).get("Image", "")
        if not IMAGE.fullmatch(image) or image.startswith("sha256:"):
            raise ValueError("此容器没有可从仓库拉取的镜像名称")
        return run(["image", "pull", "--", image], 840)
    return rebuild(run, container, target)
