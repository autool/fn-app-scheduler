"""Discover and control fnOS applications with the current package account."""

import base64
import json
import os
import re
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from contextlib import ExitStack
from itertools import islice
from pathlib import Path

import qbt_shutdown


ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
PROTECTED_APPS = {"fn-app-scheduler", "python312"}
APP_ROOT = Path("/var/apps")
SYSTEM_APP_CENTER = Path("/usr/local/apps/@appcenter")
NAME_REFERENCE = re.compile(r"\$\{([A-Za-z0-9_.-]+)\.([A-Za-z0-9_-]+)\}")
BUILTIN_NAMES = {
    "fygo-browser": "Chrome 浏览器",
    "trim.media": "飞牛影视",
    "trim.music": "飞牛音乐",
    "trim.preview": "文件预览",
}
ICON_FILES = ("ICON.PNG", "ICON_256.PNG", "icon.png", "icon_64.png", "icon_256.png",
              "icon.webp", "icon.svg", "favicon.ico")
ICON_STEMS = ("icon64", "icon", "appicon", "logo", "icon96", "icon128", "icon256",
              "appicon64", "appicon256", "icon48", "icon32", "icon24", "icon16", "favicon")
DESKTOP_ICON_SIZES = (64, 96, 72, 128, 256, 48, 32, 24, 16, 512)
MAX_ICON_BYTES = 2 * 1024 * 1024
MAX_UI_CONFIG_BYTES = 256 * 1024
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".ico", ".svg"}


def unquote(value):
    value = value.strip()
    if len(value) > 1 and value[0] in "\"'" and value[-1] == value[0]:
        return value[1:-1].strip()
    return value


def translated_name(package, reference, locales):
    section, name_key = reference.groups()
    for locale in locales:
        for base in (package / "i18n", package / "target" / "i18n"):
            path = base / locale
            try:
                if base.is_symlink() or path.is_symlink() or not path.is_file():
                    continue
                with path.open(encoding="utf-8-sig", errors="replace") as reader:
                    lines = reader.read(65536).splitlines()
            except OSError:
                continue
            current = ""
            for line in lines:
                line = line.strip()
                if line.startswith("[") and line.endswith("]"):
                    current = line[1:-1].strip()
                if current != section:
                    continue
                key, separator, value = line.partition("=")
                if separator and key.strip() == name_key:
                    value = unquote(value)
                    if value and "${" not in value:
                        return value
    return ""


def display_name(package, label):
    if label and "${" not in label:
        return label
    reference = NAME_REFERENCE.fullmatch(label)
    if reference:
        chinese = translated_name(package, reference, ("zh-CN", "zh_CN", "zh"))
        if chinese:
            return chinese
    if package.name in BUILTIN_NAMES:
        return BUILTIN_NAMES[package.name]
    if reference:
        english = translated_name(package, reference, ("en-US", "en_US", "en"))
        if english:
            return english
    return package.name


def app_manifest(package):
    fields = {}
    manifest = package / "manifest"
    try:
        if not manifest.is_file():
            return None
        with manifest.open(encoding="utf-8-sig", errors="replace") as reader:
            lines = reader.read(65536).splitlines()
    except OSError:
        return None
    for line in lines:
        key, separator, value = line.partition("=")
        key = key.strip()
        if separator and key in ("appname", "display_name", "ctl_stop", "desktop_uidir", "desktop_applaunchname"):
            fields[key] = unquote(value)
    return fields


def local_path(base, name):
    if not isinstance(name, str) or any(char in name for char in "\\:\0"):
        return None
    parts = name.split("/")
    if not parts[-1] or parts[0] == "" or ".." in parts:
        return None
    return base.joinpath(*parts)


def resolved_directory(path):
    try:
        resolved = path.resolve(strict=True)
        return resolved if resolved.is_dir() else None
    except (OSError, RuntimeError):
        return None


def is_install_dir(path, app_id):
    system_center = resolved_directory(SYSTEM_APP_CENTER)
    return (system_center is not None and path == system_center / app_id) or bool(
        re.fullmatch(r"/vol[0-9]+/@appcenter/" + re.escape(app_id), path.as_posix())
    )


def package_roots(package):
    base = resolved_directory(package)
    if base is None or (base != package.parent.resolve() / package.name and not is_install_dir(base, package.name)):
        return []
    roots = [base]
    # 系统应用可装在系统盘，普通 FPK 也可装到存储卷的 @appcenter。
    for path in (package / "target", SYSTEM_APP_CENTER / package.name):
        payload = resolved_directory(path)
        if payload is not None and is_install_dir(payload, package.name) and payload not in roots:
            roots.append(payload)
    return roots


def package_metadata(package, roots):
    """Locate only this app's metadata directory, without scanning other apps or volumes."""
    if not roots:
        return []
    system_meta = resolved_directory(SYSTEM_APP_CENTER.parent / "@appmeta")
    candidates = [package / "meta", *(root.parent.parent / "@appmeta" / package.name
                                     for root in roots if root.parent.name == "@appcenter")]
    if system_meta is not None:
        candidates.append(system_meta / package.name)
    volume_meta = re.compile(r"/vol[0-9]+/@appmeta/" + re.escape(package.name))
    directories = {}
    for candidate in candidates:
        path = resolved_directory(candidate)
        if path is not None and (
                path.is_relative_to(roots[0]) or path == (system_meta / package.name if system_meta else None)
                or volume_meta.fullmatch(path.as_posix())):
            directories[path] = None
    return list(directories)


def package_file(path, roots, limit):
    try:
        resolved = path.resolve(strict=True)
        if any(resolved.is_relative_to(root) for root in roots):
            info = resolved.stat()
            if stat.S_ISREG(info.st_mode) and 0 < info.st_size <= limit:
                return resolved
    except (OSError, RuntimeError):
        pass
    return None


def read_package_file(path, roots, limit):
    flags = os.O_RDONLY
    for flag in ("O_NOFOLLOW", "O_NONBLOCK", "O_BINARY"):
        flags |= getattr(os, flag, 0)
    try:
        with os.fdopen(os.open(path, flags), "rb") as reader:
            fd = reader.fileno()
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                return b""
            if sys.platform == "linux":
                # 再核对打开的文件，防止检查后目录软链被替换。
                opened = Path(os.readlink(f"/proc/self/fd/{fd}"))
                if not any(opened.is_relative_to(root) for root in roots):
                    return b""
            data = reader.read(limit + 1)
            return data if len(data) <= limit else b""
    except OSError:
        return b""


def desktop_icons(ui, roots, primary):
    config = package_file(ui / "config", roots, MAX_UI_CONFIG_BYTES)
    if config is None:
        config = package_file(ui / "config.json", roots, MAX_UI_CONFIG_BYTES)
    if config is None:
        return
    try:
        settings = json.loads(read_package_file(config, roots, MAX_UI_CONFIG_BYTES).decode("utf-8-sig"))
    except (ValueError, RecursionError):
        return
    entries = settings.get(".url") if isinstance(settings, dict) else None
    if not isinstance(entries, dict):
        return
    ordered = sorted(entries, key=lambda key: (key != primary, bool(
        isinstance(entries[key], dict) and entries[key].get("noDisplay")
    )))
    for key in ordered:
        entry = entries[key]
        name = entry.get("icon") if isinstance(entry, dict) else None
        if not isinstance(name, str):
            continue
        if "{0}" in name:
            for size in DESKTOP_ICON_SIZES:
                icon = local_path(ui, name.replace("{0}", str(size)))
                if icon is not None and icon.suffix.lower() in IMAGE_SUFFIXES:
                    yield icon
        icon = local_path(ui, name)
        if icon is not None and icon.suffix.lower() in IMAGE_SUFFIXES:
            yield icon


def named_icons(directory, app_id, roots, *, numeric=False):
    """在已知的图标目录检查常见命名，且只在批准的安装路径内读取。"""
    directory = resolved_directory(directory)
    if directory is None or not any(directory.is_relative_to(root) for root in roots):
        return
    app_stem = re.sub(r"[._-]", "", app_id.lower())
    stems = (*ICON_STEMS, app_stem)
    if numeric:
        stems += tuple(map(str, DESKTOP_ICON_SIZES))
    order = {name: index for index, name in enumerate(stems)}
    candidates = []
    try:
        with os.scandir(directory) as entries:
            for entry in islice(entries, 1024):
                path = Path(entry.path)
                stem = re.sub(r"[._-]", "", path.stem.lower())
                if stem in order and path.suffix.lower() in IMAGE_SUFFIXES:
                    candidates.append((order[stem], path))
    except OSError:
        return
    for _, path in sorted(candidates):
        yield path


def app_icon_files(package, fields, roots, metadata):
    bases = dict.fromkeys((roots[0], package / "target", *roots[1:]))
    # 某些安装布局保留完整包目录，UI 会多一层 app。显式配置优先。
    payloads = dict.fromkeys(path for base in (package / "target", *roots) for path in (base, base / "app"))
    ui_dirs = dict.fromkeys(
        ui for base in payloads for dirname in (fields.get("desktop_uidir"), "ui")
        if dirname and (ui := local_path(base, dirname)) is not None and ui.is_dir()
    )
    for ui in ui_dirs:
        yield from desktop_icons(ui, roots, fields.get("desktop_applaunchname"))
    for base in bases:
        for filename in ICON_FILES:
            yield base / filename
    file_roots = [*roots, *metadata]
    # 旧版应用也可能将自己的图标放在随包发布的 Web 静态资源里。
    web_roots = (base / entry for base in payloads
                 for entry in ("www", "web", "public", "dist", "server/dist", "static", "static/static"))
    for directory in dict.fromkeys(
        path for base in (*ui_dirs, *payloads, *web_roots)
        if base.is_dir()
        for path in (base / "images", base / "icons", base / "img", base / "assets", base)
    ):
        yield from named_icons(directory, package.name, file_roots, numeric=directory.name in ("images", "icons", "img"))
    for meta in metadata:
        for directory in (meta / "icons", meta / "images", meta / "icon", meta):
            yield from named_icons(directory, package.name, file_roots, numeric=True)


def app_icons(package, fields, roots, metadata):
    if roots:
        seen = set()
        file_roots = [*roots, *metadata]
        for candidate in app_icon_files(package, fields, roots, metadata):
            icon = package_file(candidate, file_roots, MAX_ICON_BYTES)
            if icon is not None and icon not in seen:
                seen.add(icon)
                yield icon


def installed_apps(root):
    apps = []
    for entry in root.iterdir():
        if not ID.fullmatch(entry.name) or entry.name.lower() in PROTECTED_APPS:
            continue
        fields = app_manifest(entry)
        if fields is None:
            continue
        if fields.get("appname", entry.name) != entry.name or fields.get("ctl_stop", "").lower() == "false":
            continue
        label = display_name(entry, fields.get("display_name", ""))
        app = {"id": entry.name, "label": label[:128]}
        roots = package_roots(entry)
        if next(app_icons(entry, fields, roots, package_metadata(entry, roots)), None) is not None:
            app["icon"] = True
        apps.append(app)
    return sorted(apps, key=lambda app: (app["label"].casefold(), app["id"]))


def icon_media_type(icon, data):
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        return "image/webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if data.startswith(b"\x00\x00\x01\x00"):
        return "image/x-icon"
    if icon.suffix.lower() == ".svg" and b"\x00" not in data and b"<!DOCTYPE" not in data:
        try:
            if ET.fromstring(data).tag in ("svg", "{http://www.w3.org/2000/svg}svg"):
                return "image/svg+xml"
        except (ET.ParseError, ValueError, LookupError):
            pass
    return None


def read_app_icon(root, target, *, alternate=False):
    if not isinstance(target, str) or not ID.fullmatch(target):
        return None
    package = root / target
    roots = package_roots(package)
    if not roots:
        return None
    fields = app_manifest(package)
    if fields is None:
        return None
    metadata = package_metadata(package, roots)
    first_data = None
    for icon in app_icons(package, fields, roots, metadata):
        data = read_package_file(icon, [*roots, *metadata], MAX_ICON_BYTES)
        mime = icon_media_type(icon, data)
        if not mime:
            continue
        if not alternate:
            return mime, data
        if first_data is None:
            first_data = data
        elif data != first_data:
            return mime, data
    return None


def command(request):
    target = request.get("target")
    action = request.get("action")
    if request.get("kind") != "app":
        raise ValueError("无效的目标类型")
    if action not in ("start", "stop") or not isinstance(target, str) or not ID.fullmatch(target):
        raise ValueError("无效的操作或目标标识")
    if target.lower() in PROTECTED_APPS:
        raise ValueError("此应用是调度器或其必需组件")
    return ["appcenter-cli", action, target]


def execute(request):
    action = request.get("action")
    if request.get("kind") == "app" and action in ("icon", "icon-alternate"):
        icon = read_app_icon(APP_ROOT, request.get("target"), alternate=action == "icon-alternate")
        if icon is None:
            return {"ok": False, "message": "没有应用图标"}
        content_type, data = icon
        return {"ok": True, "type": content_type, "data": base64.b64encode(data).decode("ascii")}
    if request.get("kind") == "app" and action == "list":
        try:
            return {"ok": True, "items": installed_apps(APP_ROOT)}
        except OSError:
            return {"ok": False, "message": "应用账号无法读取飞牛的已安装应用清单"}

    args = command(request)
    status = run_command(["appcenter-cli", "status", args[2]])
    if not status["ok"]:
        return status
    try:
        message = check_app_state(action, status["message"].strip())
    except ValueError as error:
        return {"ok": False, "message": str(error)}
    if message:
        return {"ok": True, "message": message}
    if action == "stop" and args[2].casefold() == "qbittorrent":
        def checked_command(cmd):
            result = run_command(cmd)
            if not result["ok"]:
                raise ValueError("qBittorrent 退出后同步飞牛状态失败，请检查应用中心")
            return result["message"].strip()

        try:
            message = qbt_shutdown.stop(APP_ROOT / args[2],
                                        lambda: checked_command(["appcenter-cli", "status", args[2]]),
                                        lambda: checked_command(args))
        except ValueError as error:
            return {"ok": False, "message": str(error)}
        return {"ok": True, "message": message}
    return run_command(args)


def check_app_state(action, state):
    """只对明确处于相反状态的应用下发操作。已到位时按成功返回。"""
    if state not in ("running", "stopped"):
        raise ValueError("应用状态未知或正在切换，未提交启停操作")
    if action == "start" and state == "running":
        return "应用已在运行，未重复启动"
    if action == "stop" and state == "stopped":
        return "应用已停止，未重复停止"
    return None


def local_states(ids):
    """无 OAuth 时读取本机可访问的应用状态，不以管理员身份执行。"""
    result = []
    for target in sorted(ids):
        if not ID.fullmatch(target) or target.lower() in PROTECTED_APPS:
            continue
        reply = run_command(["appcenter-cli", "status", target])
        message = reply["message"].strip()
        if not reply["ok"] and ("permission denied" in message.casefold() or "无权" in message or "找不到飞牛" in message):
            raise ValueError("请在设置中授权飞牛应用中心")
        state = message if reply["ok"] and message in ("running", "stopped", "nostart") else "unknown"
        result.append({"id": target, "label": target, "state": state})
    return result


def run_command(args):
    try:
        result = subprocess.run(args, cwd="/",
                                env={"PATH": "/usr/local/bin:/usr/bin:/bin:/usr/local/sbin:/usr/sbin:/sbin",
                                     "LANG": "C.UTF-8"},
                                capture_output=True, encoding="utf-8", errors="replace", timeout=50)
    except FileNotFoundError:
        return {"ok": False, "message": "找不到飞牛的 appcenter-cli"}
    except PermissionError:
        return {"ok": False, "message": "应用账号无权运行 appcenter-cli"}
    except subprocess.TimeoutExpired:
        return {"ok": False, "message": "执行超时，请查看目标状态"}

    output = "\n".join(line for line in (result.stdout.strip(), result.stderr.strip()) if line)
    ok = result.returncode == 0 and "[error]" not in output.casefold()
    return {"ok": ok, "message": output[-12000:] or ("" if ok else f"退出码 {result.returncode}"),
            "exit_code": result.returncode}
