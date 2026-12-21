"""Call fnOS Docker with the administrator's delegated OAuth session."""

import http.client
import ipaddress
import json
import os
import platform
import re
import socket
import ssl
import subprocess
import time
from pathlib import Path
from urllib.parse import urlsplit

import qbt_shutdown
from fnos_apps import APP_ROOT, check_app_state


ACTIONS = {"start", "stop", "pull"}
AUTH_REQUIRED = "请在设置中授权本机飞牛 Docker"
UNSUPPORTED = "飞牛授权接口暂不支持这条 Docker 重建动作"
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
CONTAINER_ID = re.compile(r"[a-f0-9]{12,64}")
IMAGE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:/@-]{0,511}")
CONFIRM_SECONDS = 60
CONTAINER_STATES = {
    "created": "已创建", "running": "运行中", "paused": "已暂停", "restarting": "正在重启",
    "removing": "正在移除", "exited": "已退出", "stopped": "已停止", "dead": "异常退出",
}


class AppStartDependencyError(ValueError):
    """应用中心在提交启动任务前要求处理依赖。"""


def local_address(url):
    if not isinstance(url, str) or len(url) > 140 or any(char.isspace() for char in url):
        raise ValueError("请输入本机飞牛的 HTTPS 管理地址")
    try:
        address = urlsplit(url)
        host = ipaddress.ip_address(address.hostname or "")
        if (address.scheme != "https" or address.username is not None or address.path not in ("", "/")
                or address.query or address.fragment or host.is_loopback or host.is_unspecified
                or host.is_multicast or host.is_link_local):
            raise ValueError()
        with socket.socket(socket.AF_INET6 if host.version == 6 else socket.AF_INET) as local:
            local.bind((str(host), 0))
        port = address.port or 443
    except (OSError, ValueError):
        raise ValueError("请输入这台 NAS 的本机 HTTPS 地址和端口，例如 https://192.168.1.10:5667") from None
    return str(host), port


def unwrap(reply, keys, target_type):
    for _ in range(6):
        if isinstance(reply, target_type) and not isinstance(reply, dict):
            return reply
        if not isinstance(reply, dict):
            break
        field = next((key for key in keys if key in reply), None)
        if field is None:
            if isinstance(reply, target_type):
                return reply
            break
        reply = reply[field]
    raise ValueError("无法识别飞牛 Docker 的返回结果")


def inspected_state(details):
    state = details.get("State", details.get("state", details))
    if isinstance(state, dict):
        for field, status in (("Dead", "dead"), ("Paused", "paused"), ("Restarting", "restarting")):
            if state.get(field, state.get(field.lower())) is True:
                return status
        running = state.get("Running", state.get("running"))
        status = state.get("Status") or state.get("status")
        state = status.strip().casefold() if isinstance(status, str) else ""
        if running is True and state in ("created", "exited", "stopped"):
            return "running"
        if running is False and state == "running":
            return ""
        if state not in CONTAINER_STATES and type(running) is bool:
            return "running" if running else "stopped"
    state = state.strip().casefold() if isinstance(state, str) else ""
    return state if state in CONTAINER_STATES else ""


class Docker:
    def __init__(self, config_dir):
        self.config_dir = Path(config_dir)

    def run(self, *parts, address=None, tls_insecure=False, timeout=40, json_output=True):
        arch = {"x86_64": "linux-x64", "aarch64": "linux-arm64"}.get(platform.machine().lower())
        cli = Path(__file__).with_name("vendor") / "fnos-cli" / (arch or "unsupported")
        if not cli.is_file():
            raise ValueError("找不到随包提供的飞牛 fnOS CLI，请重新安装完整安装包")
        self.config_dir.mkdir(mode=0o700, exist_ok=True)
        args = [str(cli), "--profile", "scheduler-docker", "--scheme", "https"]
        if address:
            host, port = local_address(address)
            args.extend(("--host", host, "--port", str(port)))
        if tls_insecure:
            args.append("--tls-insecure")
        try:
            process = subprocess.run(
                [*args, *parts], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=timeout, check=False,
                env={"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8", "FNOS_CLI_SESSION_STORAGE": "file",
                     "FNOS_CLI_CONFIG_DIR": str(self.config_dir)},
            )
        except OSError:
            raise ValueError("无法启动飞牛 fnOS CLI") from None
        except subprocess.TimeoutExpired:
            if parts[0] == "app":
                raise ValueError("飞牛应用中心响应超时，请查看应用状态") from None
            raise ValueError("飞牛 Docker 响应超时，请查看容器或镜像状态") from None
        response = None
        malformed_json = False
        if process.stdout.strip():
            try:
                response = json.loads(process.stdout)
            except ValueError:
                malformed_json = True
        if process.returncode or (isinstance(response, dict) and
                                  (response.get("result") == "fail" or response.get("ok") is False
                                   or response.get("success") is False or response.get("error"))):
            # 认证输出可能包含一次性授权信息，始终返回固定消息。
            if parts[0] == "login":
                raise ValueError("飞牛授权失败，请核对地址或重新获取一次性授权码")
            diagnostic = (process.stdout + process.stderr).casefold()
            if parts[0] == "app":
                if (parts[:2] == ("app", "start") and
                        "app-center start has dependency app changes that require app center ui" in diagnostic):
                    raise AppStartDependencyError("飞牛要求先处理应用依赖，请在应用中心检查依赖并启动")
                if "10500" in diagnostic:
                    raise ValueError("飞牛应用中心拒绝当前状态下的启停操作，请在应用中心检查应用状态")
                if any(word in diagnostic for word in ("scope", "401", "403", "unauthorized", "session", "authorization", "permission")):
                    raise ValueError("请在设置的「飞牛授权」中授权「应用中心」")
                raise ValueError(f"飞牛应用中心操作失败，CLI 退出码 {process.returncode}")
            if any(word in diagnostic for word in ("scope", "401", "403", "unauthorized", "session", "authorization", "permission")):
                raise ValueError("飞牛 Docker 授权已失效或权限不足，请在设置中重新授权")
            raise ValueError("飞牛 Docker 拒绝了这次操作，请检查容器状态和 Docker 服务")
        if json_output and (malformed_json or not process.stdout.strip()):
            raise ValueError("飞牛 fnOS CLI 未返回可识别的结果")
        return response

    def installed_apps(self, **options):
        """只保留飞牛已安装应用列表，用包名精确匹配目标和依赖。"""
        result = self.run("app", "list", **options)
        rows = result.get("list") if isinstance(result, dict) else result
        if not isinstance(rows, list):
            raise ValueError("无法读取飞牛应用状态")
        apps = {}
        for row in rows:
            name = row.get("appName") if isinstance(row, dict) else None
            if not isinstance(name, str) or not NAME.fullmatch(name) or name in apps:
                raise ValueError("飞牛应用列表的标识缺失或重复")
            apps[name] = row
        return apps

    @staticmethod
    def check_dependencies(target, apps):
        """只接受已运行的依赖和无需启停的运行时，不安装、更新或启动其他应用。"""
        checked = set()
        visiting = set()

        def visit(name):
            if name in checked:
                return
            if name in visiting:
                raise ValueError("应用存在循环依赖，请在应用中心检查")
            visiting.add(name)
            app = apps.get(name)
            if not app:
                raise ValueError(f"未找到应用或依赖 {name}，请在应用中心检查")
            if name != target:
                control = app.get("control")
                passive = (app.get("status") == "nostart" and isinstance(control, dict)
                           and control.get("isStartStop") is False)
                if not passive and app.get("status") != "running":
                    raise ValueError(f"依赖 {name} 未就绪，请先在应用中心检查其运行状态")
            dependencies = app.get("dependencyAppNames")
            if dependencies is None and name != target:
                dependencies = []
            if (not isinstance(dependencies, list) or (name == target and not dependencies)
                    or any(not isinstance(dep, str) or not NAME.fullmatch(dep) for dep in dependencies)):
                raise ValueError("无法确认应用依赖，请在应用中心检查")
            for dep in dependencies:
                visit(dep)
            visiting.remove(name)
            checked.add(name)

        visit(target)

    def _start_request(self, target, *, submit, address, tls_insecure):
        """只通过本机应用中心的授权代理检查或启动目标，沿用 CLI 刚刚验证的会话。"""
        host, port = local_address(address)
        try:
            profile = self.config_dir / "profiles" / "scheduler-docker.json"
            session = json.loads(profile.read_bytes())
        except (OSError, ValueError, RecursionError):
            raise ValueError("无法读取飞牛授权，请重新授权应用中心") from None
        if (not isinstance(session, dict) or session.get("scheme") != "https"
                or session.get("host") != host or session.get("port") != port
                or session.get("tls_insecure", False) is not tls_insecure
                or not isinstance(session.get("oauthScope"), str)
                or "trim.appcenter.all" not in session["oauthScope"].split()
                or not isinstance(session.get("accessToken"), str) or not session["accessToken"]):
            raise ValueError("飞牛授权与本机应用中心不匹配，请重新授权")
        headers = {"Content-Type": "application/json", "Accept": "application/json",
                   "Authorization": "Bearer " + session["accessToken"]}
        if session.get("x_access_code"):
            headers.update({"X-Access-Code": session["x_access_code"], "X-Access-Source": "app"})
        payload = {"appName": target, "language": "zh-CN"}
        endpoint = "start" if submit else "check"
        context = ssl.create_default_context()
        if tls_insecure:
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        connection = http.client.HTTPSConnection(host, port, timeout=30 if submit else 10, context=context)
        try:
            connection.request("POST", "/ogh/ac/h/app-center/v1/start/" + endpoint,
                               body=json.dumps(payload), headers=headers)
            with connection.getresponse() as response:
                status = response.status
                raw = response.read(1024 * 1024 + 1)
        except (OSError, http.client.HTTPException, ValueError):
            raise ValueError("无法确认飞牛应用中心的启动请求结果，请检查应用状态") from None
        finally:
            connection.close()
        if status in (401, 403):
            raise ValueError("请在设置的「飞牛授权」中授权「应用中心」")
        if status != 200 or len(raw) > 1024 * 1024:
            raise ValueError(f"飞牛应用中心启动接口返回异常（HTTP {status}）")
        try:
            reply = json.loads(raw)
        except (ValueError, RecursionError):
            raise ValueError("无法识别飞牛应用中心的启动响应") from None
        if not isinstance(reply, dict) or type(reply.get("code")) is not int:
            raise ValueError("飞牛应用中心未返回有效的启动结果")
        if reply["code"] != 0:
            raise ValueError(f"飞牛应用中心拒绝启动（错误码 {reply['code']}），请检查应用和依赖")
        return reply.get("data")

    @staticmethod
    def _check_start_requirements(report, target, apps):
        """要求应用中心确认系统兼容、所有声明的依赖已安装且版本匹配。"""
        if not isinstance(report, dict) or report.get("isSystemVersionMatch") is not True:
            raise ValueError("无法确认系统版本满足启动要求，请在应用中心检查")
        dependencies = report.get("dependencyApps")
        expected = set(apps[target]["dependencyAppNames"])
        if not isinstance(dependencies, list) or len(dependencies) != len(expected):
            raise ValueError("应用中心返回的依赖列表已变化，未提交启动操作")
        for dep in dependencies:
            name = dep.get("appName") if isinstance(dep, dict) else None
            if not isinstance(name, str) or name not in expected:
                raise ValueError("无法确认启动依赖的身份")
            expected.remove(name)
            info = dep.get("installedAppInfo")
            if (dep.get("isInstalled") is not True or dep.get("isMatch") is not True
                    or not isinstance(info, dict) or info.get("appName") != name
                    or info.get("version") != apps[name].get("version")
                    or info.get("status") != apps[name].get("status")):
                raise ValueError(f"依赖 {name} 未就绪或版本不匹配，请在应用中心检查")

    def execute_app(self, address, tls_insecure, action, target):
        """只提交目标动作。CLI 要求确认依赖时，复核依赖和停止状态后直接启动。"""
        if action not in ("start", "stop"):
            raise ValueError("飞牛应用只支持启动和停止")
        options = {"address": address, "tls_insecure": tls_insecure}
        def read_state():
            status = self.run("app", "status", target, **options)
            if not isinstance(status, dict) or status.get("appName") != target:
                raise ValueError("无法确认应用身份，未提交启停操作")
            return status.get("status")

        message = check_app_state(action, read_state())
        if message:
            return message
        if action == "stop" and target.casefold() == "qbittorrent":
            return qbt_shutdown.stop(APP_ROOT / target, read_state, lambda: self.run(
                "app", "stop", target, "--yes", **options, timeout=90, json_output=False))
        try:
            self.run("app", action, target, "--yes", **options, timeout=180, json_output=False)
        except AppStartDependencyError:
            if action != "start":
                raise
            apps = self.installed_apps(**options)
            self.check_dependencies(target, apps)
            report = self._start_request(target, submit=False, **options)
            self._check_start_requirements(report, target, apps)
            app = self.run("app", "status", target, **options)
            if not isinstance(app, dict) or app.get("appName") != target:
                raise ValueError("无法确认应用身份，已取消兼容启动")
            if app.get("status") == "running":
                return "应用已在运行，未重复启动"
            if (app.get("status") != "stopped" or not isinstance(app.get("control"), dict)
                    or app["control"].get("isStartStop") is not True
                    or app.get("dependencyAppNames") != apps[target]["dependencyAppNames"]
                    or app.get("version") != apps[target].get("version")):
                raise ValueError("应用状态或依赖已变化，已取消兼容启动")
            self._start_request(target, submit=True, **options)
            deadline = time.monotonic() + CONFIRM_SECONDS
            while (remaining := deadline - time.monotonic()) > 0:
                current = self.run("app", "status", target, **options, timeout=min(10, remaining))
                if isinstance(current, dict) and current.get("appName") == target and current.get("status") == "running":
                    return "依赖检查通过，已直接启动并确认运行中"
                time.sleep(2)
            raise ValueError("飞牛应用中心未确认应用已运行，请检查应用日志")
        return f"飞牛应用中心已完成{'启动' if action == 'start' else '停止'}请求"

    def begin(self, address, tls_insecure):
        result = self.run("login", "--authorize-only", "--agent-name", "fn-app-scheduler",
                          address=address, tls_insecure=tls_insecure)
        url = result.get("authorization_url", "") if isinstance(result, dict) else ""
        expected = urlsplit(address)
        try:
            parsed = urlsplit(url)
            trusted = (parsed.scheme == "https" and parsed.hostname == expected.hostname
                       and (parsed.port or 443) == (expected.port or 443) and parsed.username is None)
        except ValueError:
            trusted = False
        if not trusted or not result.get("authorization_pending"):
            raise ValueError("飞牛未返回有效的本机授权链接")
        return url

    def confirm(self, address, tls_insecure, code):
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,256}", code):
            raise ValueError("请输入飞牛授权页面显示的一次性授权码")
        result = self.run("login", "--code", code, address=address, tls_insecure=tls_insecure)
        if not isinstance(result, dict) or not (result.get("token_persisted") and result.get("refresh_token_persisted")):
            raise ValueError("飞牛未保存后台任务所需的授权，请重新授权")

    def targets(self, address, tls_insecure):
        result = self.run("docker", "container", "ls", "--all", address=address, tls_insecure=tls_insecure)
        rows = unwrap(result, ("items", "data", "rsp", "containers", "list", "result"), list)
        targets = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("name") or row.get("Name") or row.get("names") or row.get("Names") or ""
            name = name[0] if isinstance(name, list) and name else name
            container_id = row.get("id") or row.get("Id") or row.get("ID") or row.get("containerId") or ""
            if not isinstance(name, str) or not isinstance(container_id, str):
                continue
            name = name.removeprefix("/")
            if not NAME.fullmatch(name) or not CONTAINER_ID.fullmatch(container_id):
                continue
            state = row.get("state") or row.get("State") or row.get("status") or ""
            if isinstance(state, dict):
                state = state.get("Status") or state.get("status")
            image = row.get("image") or row.get("Image") or row.get("imageName") or ""
            targets.append({"id": name, "label": name, "state": str(state or "").casefold(),
                            "image": image if isinstance(image, str) else "", "container_id": container_id})
        if rows and not targets:
            raise ValueError("飞牛 Docker 列表缺少可识别的容器名称和标识")
        return sorted(targets, key=lambda row: row["id"].casefold())

    def container_states(self, ids, options):
        """列表可能把已退出的容器标成 error，按容器 ID 核对不明确的状态。"""
        items = []
        deadline = time.monotonic() + 15
        for row in self.targets(**options):
            if row["id"] not in ids:
                continue
            state = row["state"]
            if state not in CONTAINER_STATES:
                state = "unknown"
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    try:
                        details = self.inspect_container(row["container_id"], options, timeout=min(5, remaining))
                        state = inspected_state(details) or "unknown"
                    except ValueError:
                        pass
            items.append({"id": row["id"], "label": row["label"], "state": state})
        return items

    def inspect_container(self, container_id, options, timeout=10):
        result = self.run("docker", "container", "inspect", container_id, timeout=timeout, **options)
        details = unwrap(result, ("data", "rsp", "container", "inspect"), (dict, list))
        if isinstance(details, list) and len(details) == 1:
            details = details[0]
        if not isinstance(details, dict):
            raise ValueError("无法读取目标容器详情")
        return details

    def confirm_state(self, container_id, options, expected, state):
        deadline = time.monotonic() + CONFIRM_SECONDS
        last_error = ""
        while (remaining := deadline - time.monotonic()) > 0:
            try:
                current = inspected_state(self.inspect_container(container_id, options, timeout=min(10, remaining)))
                if not current:
                    raise ValueError("飞牛没有返回可识别的容器状态")
                state = current
                last_error = ""
            except ValueError as error:
                last_error = str(error)
            else:
                if state in expected:
                    return
                if state == "dead":
                    raise ValueError("容器已异常退出，请查看容器日志")
            remaining = deadline - time.monotonic()
            if remaining > 0:
                time.sleep(min(2, remaining))
        summary = f"飞牛已接收操作，{CONFIRM_SECONDS} 秒内未确认目标状态"
        if state:
            summary += f"，最后读到的状态为{CONTAINER_STATES[state]}"
        if last_error:
            summary += f"。最新一次回读失败，{last_error}"
        raise ValueError(summary)

    def execute(self, address, tls_insecure, action, name):
        if action not in ACTIONS:
            raise ValueError(UNSUPPORTED)
        if not isinstance(name, str) or not NAME.fullmatch(name):
            raise ValueError("容器名称无效")
        options = {"address": address, "tls_insecure": tls_insecure}
        matches = [row for row in self.targets(address, tls_insecure) if row["id"] == name]
        if len(matches) != 1:
            raise ValueError(f"找不到原容器 {name}，请在子任务中重新选择目标")
        container = matches[0]
        container_id = container["container_id"]
        details = self.inspect_container(container_id, options)
        if action == "pull":
            config = details.get("Config") or details.get("config") or {}
            image = config.get("Image") or config.get("image") or container["image"]
            if not isinstance(image, str) or not IMAGE.fullmatch(image) or image.startswith("sha256:"):
                raise ValueError("无法确认容器配置的镜像引用")
            self.run("docker", "image", "pull", image, "--yes", timeout=900, json_output=False, **options)
            self.run("docker", "image", "inspect", image, **options)
            return f"已拉取并在飞牛确认镜像 {image}"
        expected = {"running"} if action == "start" else {"exited", "stopped", "created"}
        state = inspected_state(details)
        if state in expected:
            return f"{name} 已在运行，未重复启动" if action == "start" else f"{name} 已停止，未重复停止"
        if state not in (("exited", "stopped", "created") if action == "start" else ("running", "paused")):
            raise ValueError("容器状态未知或正在切换，未提交启停操作")
        self.run("docker", "container", action, container_id, "--yes", timeout=90, json_output=False, **options)
        self.confirm_state(container_id, options, expected, state)
        return f"{name} 已{'启动' if action == 'start' else '停止'}，已读回确认"
