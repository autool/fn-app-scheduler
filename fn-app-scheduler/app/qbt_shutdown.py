"""通过本机 qBittorrent Web API 退出，避开部分飞牛包的 15 秒强制结束逻辑。"""

import http.client
import os
import re
import select
import time
from pathlib import Path


EXIT_TIMEOUT = 600


def process_port(package, pid):
    """核对进程归属、程序路径和数据目录，只使用该实例自己的 WebUI 端口。"""
    proc = Path("/proc") / str(pid)
    profile = (package / "var").resolve(strict=True)
    if proc.stat().st_uid != profile.stat().st_uid:
        raise ValueError("qBittorrent 进程账号不匹配，未提交停止请求")
    args = (proc / "cmdline").read_bytes().decode("utf-8", "replace").split("\0")
    binary = Path(args[0])
    if (not binary.is_absolute() or not binary.name.startswith("qbittorrent-nox")
            or not binary.resolve().is_relative_to((package / "target").resolve(strict=True))
            or f"--profile={profile}" not in args):
        raise ValueError("无法确认 qBittorrent 实例，未提交停止请求")
    ports = [arg.split("=", 1)[1] for arg in args if arg.startswith("--webui-port=")]
    if len(ports) != 1 or not re.fullmatch(r"[0-9]{1,5}", ports[0]) or not 1 <= int(ports[0]) <= 65535:
        raise ValueError("无法确认 qBittorrent WebUI 端口，未提交停止请求")
    return int(ports[0])


def web_request(port, shutdown=False):
    """仅访问回环地址，不跟随重定向，不传递飞牛凭据。"""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        method, endpoint = ("POST", "shutdown") if shutdown else ("GET", "version")
        conn.request(method, "/api/v2/app/" + endpoint,
                     headers={"Referer": f"http://127.0.0.1:{port}/"})
        with conn.getresponse() as response:
            if response.status in (401, 403):
                raise ValueError("qBittorrent 拒绝本机 Web API 请求，请检查 WebUI 访问权限，未强制停止")
            if response.status != 200:
                raise ValueError(f"qBittorrent Web API 返回 HTTP {response.status}，未强制停止")
            if not shutdown and not re.fullmatch(rb"v?\d+\.\d+[.a-zA-Z0-9+~-]*", response.read(128).strip()):
                raise ValueError("无法确认 qBittorrent Web API，未提交停止请求")
    finally:
        conn.close()


def shutdown(package):
    """等待原进程退出。超时或状态不明时不调用会强杀进程的停止脚本。"""
    try:
        pidfile = package / "var" / "app.pid"
        if pidfile.is_symlink() or not pidfile.is_file():
            raise ValueError("找不到 qBittorrent 进程文件，未强制停止")
        with pidfile.open("rb") as stream:
            raw = stream.read(32).strip()
        if not re.fullmatch(rb"[1-9][0-9]{0,7}", raw):
            raise ValueError("qBittorrent 进程编号无效，未强制停止")
        pid = int(raw)
        if not hasattr(os, "pidfd_open"):
            raise ValueError("系统不支持跟踪 qBittorrent 进程，未强制停止")
        fd = os.pidfd_open(pid)
        try:
            poller = select.poll()
            poller.register(fd, select.POLLIN)
            port = process_port(package, pid)
            web_request(port)
            if poller.poll(0) or process_port(package, pid) != port:
                raise ValueError("qBittorrent 实例已变化，未提交停止请求")
            started = time.monotonic()
            try:
                web_request(port, shutdown=True)
            except (http.client.RemoteDisconnected, ConnectionResetError, TimeoutError):
                # WebUI 可能在响应送达前关闭，仍以原进程实际退出为准。
                pass
            if not any(events & select.POLLIN for _, events in poller.poll(EXIT_TIMEOUT * 1000)):
                raise ValueError(f"等待 qBittorrent 退出超过 {EXIT_TIMEOUT} 秒，未强制结束，请检查应用日志")
            return f"qBittorrent 已正常退出，用时 {time.monotonic() - started:.1f} 秒"
        finally:
            os.close(fd)
    except (OSError, http.client.HTTPException) as error:
        raise ValueError(f"无法确认 qBittorrent 进程或本机 WebUI 状态（{type(error).__name__}），未强制停止") from None


def ensure_exited(package):
    """飞牛停止脚本会自行重新查找进程。若有新实例，禁止调用该脚本。"""
    try:
        uid = (package / "var").stat().st_uid
        for proc in Path("/proc").iterdir():
            if not proc.name.isdecimal():
                continue
            try:
                if proc.stat().st_uid == uid and (proc / "comm").read_bytes().startswith(b"qbittorrent-nox"):
                    raise ValueError("检测到新的 qBittorrent 进程，已取消同步停止状态")
            except (FileNotFoundError, ProcessLookupError):
                continue
    except OSError:
        raise ValueError("无法复核 qBittorrent 进程，已取消同步停止状态") from None


def stop(package, read_state, sync_stop):
    """原进程退出后再清除应用中心的启动标记，避免下次定时启动被跳过。"""
    message = shutdown(package)
    state = read_state()
    if state in ("start", "running"):
        ensure_exited(package)
        sync_stop()
        for _ in range(10):
            state = read_state()
            if state == "stopped":
                break
            time.sleep(1)
    if state != "stopped":
        raise ValueError(f"{message}，飞牛应用中心未确认停止状态")
    ensure_exited(package)
    return f"{message}，飞牛应用中心已确认停止"
