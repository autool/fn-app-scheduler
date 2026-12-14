"""fnOS gateway interface and durable task queue."""

import base64
import contextlib
import datetime as dt
import json
import os
import re
import socket
import socketserver
import sqlite3
import struct
import sys
import threading
import time
from dataclasses import replace
from functools import cache
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

if __name__ == "__main__":
    # 启动脚本使用 Python 隔离模式，只显式加载同目录的调度模块。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from schedule_rules import (held, legacy_workflow, manual_execution_keys, matching_triggers,
                            next_scheduled, preview_events, recovery_step, selected_steps, slot_key, validate_plan)
from container_icons import ContainerIcons
from plan_backup import inspect_backup
from failure_notifications import Destination, FailureNotifications, failure_text, load_webhook
from ikuai import Ikuai, configuration
from fnos_apps import command as app_command, execute as execute_app, local_states
from fnos_docker import ACTIONS as DOCKER_ACTIONS, AUTH_REQUIRED, UNSUPPORTED, Docker, local_address


PREFIX = "/app/fn-app-scheduler"
ASSETS = Path(__file__).resolve().parent / "web"
ASSET_ROUTES = {"": ("index.html", "text/html"), "app.js": ("app.js", "text/javascript"),
                "style.css": ("style.css", "text/css"), "brand.png": ("brand.png", "image/png"),
                "icons/autool.png": ("icons/autool.png", "image/png")}
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CLI_SPINNER = re.compile(r"(?i)(?<!\S)[\\|/-][ \t]*(?:starting|stopping)\.*(?!\S)")
GATEWAY_UNITS = {"trim_open_gateway.service", "trim_http_cgi.service"}
TASK_COLUMNS = "name,kind,target,action,time,days,enabled,owner,workflow"
APP_AUTH_REQUIRED = "飞牛应用中心拒绝本机包账号，请在设置的「飞牛授权」中勾选「应用中心」"


def administrator(headers):
    users = headers.get_all("X-Trim-Userid", [])
    if (headers.get_all("X-Trim-Isadmin", []) == ["true"] and len(users) == 1
            and re.fullmatch(r"[0-9]{1,12}", users[0])):
        return users[0]
    return None


def gateway_profile(headers, uid):
    """从已通过管理员检查的网关请求取展示名称。"""
    values = headers.get_all("X-Trim-Username", [])
    name = values[0].strip() if len(values) == 1 else ""
    # http.server 以 Latin-1 保存原始头字段，网关也可能发送 UTF-8 名称。
    try:
        name = name.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        pass
    username = name if 0 < len(name) <= 128 and all(char.isprintable() for char in name) else None
    return {"uid": uid, "username": username}


def gateway_peer(connection):
    size = struct.calcsize("3i")
    pid, uid, _ = struct.unpack("3i", connection.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, size))
    if uid == 0:
        return True
    try:
        groups = Path(f"/proc/{pid}/cgroup").read_text().splitlines()
    except OSError:
        return False
    return any(line.split(":")[-1].startswith("/system.slice/")
               and GATEWAY_UNITS.intersection(line.split(":")[-1].split("/")) for line in groups)


@cache
def asset(route):
    filename, content_type = ASSET_ROUTES[route]
    if content_type.startswith("text/"):
        content_type += "; charset=utf-8"
    return (ASSETS / filename).read_bytes(), content_type


def clean_command_output(message, limit=1000):
    text = ANSI_ESCAPE.sub("", message).replace("\x08", "").replace("\r", "\n")
    text = CLI_SPINNER.sub("", text)
    return "\n".join(line.rstrip() for line in text.splitlines() if line.strip())[-limit:]


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Plan:
    def __init__(self, path):
        self.path = path
        self.changed = threading.Condition()
        self.notifications = FailureNotifications()
        self.ikuai_lock = threading.Lock()
        self.docker = Docker(Path(path).parent / "fnos-cli")
        self.docker_setup_lock = threading.Lock()
        self.docker_pending = None
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, kind TEXT NOT NULL,
                    target TEXT NOT NULL, action TEXT NOT NULL, time TEXT NOT NULL,
                    days INTEGER NOT NULL, enabled INTEGER NOT NULL, owner TEXT NOT NULL,
                    last_run TEXT
                );
                CREATE TABLE IF NOT EXISTS runs (
                    id INTEGER PRIMARY KEY, task_id INTEGER NOT NULL, name TEXT NOT NULL,
                    kind TEXT NOT NULL, target TEXT NOT NULL, action TEXT NOT NULL,
                    slot TEXT, queued TEXT NOT NULL, owner TEXT NOT NULL, state TEXT NOT NULL,
                    message TEXT NOT NULL DEFAULT '', UNIQUE(task_id, slot)
                );
                CREATE INDEX IF NOT EXISTS runs_state ON runs(state, id);
                CREATE TABLE IF NOT EXISTS seen (
                    task_id INTEGER NOT NULL, slot TEXT NOT NULL, PRIMARY KEY(task_id, slot)
                );
                CREATE TABLE IF NOT EXISTS task_timing (
                    task_id INTEGER PRIMARY KEY, pause_until TEXT, skip_slot TEXT
                );
                CREATE TABLE IF NOT EXISTS scheduler_state (
                    key TEXT PRIMARY KEY, value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notification_preferences (
                    id INTEGER PRIMARY KEY CHECK(id=1), channel TEXT NOT NULL, url TEXT NOT NULL, secret TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS notification_destinations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL,
                    enabled INTEGER NOT NULL, url TEXT NOT NULL UNIQUE, secret TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS ikuai_connection (
                    id INTEGER PRIMARY KEY CHECK(id=1), url TEXT NOT NULL, token TEXT NOT NULL,
                    tls_insecure INTEGER NOT NULL DEFAULT 0
                );
            """)
            db.execute("BEGIN IMMEDIATE")
            ikuai_columns = {row["name"] for row in db.execute("PRAGMA table_info(ikuai_connection)")}
            if "tls_insecure" not in ikuai_columns:
                db.execute("ALTER TABLE ikuai_connection ADD COLUMN tls_insecure INTEGER NOT NULL DEFAULT 0")
            task_columns = {row["name"] for row in db.execute("PRAGMA table_info(tasks)")}
            if "last_run" not in task_columns:
                db.execute("ALTER TABLE tasks ADD COLUMN last_run TEXT")
                db.execute("""
                    UPDATE tasks SET last_run = (
                        SELECT queued FROM runs WHERE task_id=tasks.id
                            AND state IN ('running','success','failure','unknown')
                        ORDER BY id DESC LIMIT 1
                    )
                """)
            if "workflow" not in task_columns:
                db.execute("ALTER TABLE tasks ADD COLUMN workflow TEXT")
            run_columns = {row["name"] for row in db.execute("PRAGMA table_info(runs)")}
            for column, kind in (("results", "TEXT"), ("started_at", "TEXT"), ("finished_at", "TEXT"), ("elapsed_ms", "INTEGER")):
                if column not in run_columns:
                    db.execute(f"ALTER TABLE runs ADD COLUMN {column} {kind}")
            db.execute("UPDATE runs SET state='skipped',message='服务重启，未补跑' WHERE state='queued'")
            db.execute("UPDATE runs SET state='unknown',message='服务中断，请检查目标状态' WHERE state='running'")
            state = self.read_state(db)
            self.seen = {(row["task_id"], row["slot"]) for row in db.execute("SELECT task_id,slot FROM seen")}
            preference = db.execute("SELECT channel,url,secret FROM notification_preferences WHERE id=1").fetchone()
            self.notification_channel = "webhook" if preference and preference["channel"] == "webhook" else "off"
            if preference and preference["url"]:
                hook = load_webhook(preference["url"], preference["secret"])
                db.execute("INSERT OR IGNORE INTO notification_destinations(name,enabled,url,secret) VALUES (?,?,?,?)",
                           ("原有机器人", True, hook.url, hook.secret))
                db.execute("UPDATE notification_preferences SET url='',secret='' WHERE id=1")
            self.destinations = {
                row["id"]: Destination(row["id"], row["name"], bool(row["enabled"]),
                                       load_webhook(row["url"], row["secret"]))
                for row in db.execute("SELECT * FROM notification_destinations ORDER BY id")
            }
            device = db.execute("SELECT url,token,tls_insecure FROM ikuai_connection WHERE id=1").fetchone()
            self.ikuai = Ikuai(device["url"], device["token"], bool(device["tls_insecure"])) if device else None
        self.tasks, self.runs, self.queued = state

    def ikuai_status(self):
        with self.ikuai_lock:
            return {"url": self.ikuai.url if self.ikuai else "", "configured": self.ikuai is not None,
                    "tls_insecure": bool(self.ikuai and self.ikuai.tls_insecure)}

    def configure_ikuai(self, data, *, test_only=False):
        with self.ikuai_lock:
            device = configuration(data, self.ikuai)
            rules, total = device.rules_page()
            for rule in rules:
                device.target(rule)
            if not test_only:
                with self.connection() as db:
                    db.execute("INSERT OR REPLACE INTO ikuai_connection VALUES (1,?,?,?)",
                               (device.url, device.token, device.tls_insecure))
                self.ikuai = device
            return {"rule_count": total, "visible_count": len(rules)}

    def ikuai_targets(self):
        with self.ikuai_lock:
            if self.ikuai is None:
                raise ValueError("请先在设置中连接爱快路由器")
            return self.ikuai.targets()

    @staticmethod
    def docker_setting(db):
        row = db.execute("SELECT value FROM scheduler_state WHERE key='docker_connection'").fetchone()
        return json.loads(row["value"]) if row else None

    def docker_connection(self):
        with self.connection() as db:
            return self.docker_setting(db)

    def docker_status(self):
        connection = self.docker_connection()
        return {"configured": connection is not None, "url": connection["url"] if connection else "",
                "tls_insecure": bool(connection and connection["tls_insecure"]),
                "docker": bool(connection and connection.get("docker", True)),
                "app_center": bool(connection and connection.get("app_center"))}

    def docker_targets(self):
        connection = self.docker_connection()
        if not connection or not connection.get("docker", True):
            raise ValueError(AUTH_REQUIRED)
        return [{key: value for key, value in item.items() if key != "container_id"}
                for item in self.docker.targets(connection["url"], connection["tls_insecure"])]

    def target_states(self, kind):
        """按类型批量读取计划目标的实际状态，不占用调度锁等待外部服务。"""
        with self.changed:
            ids = {step["target"] for task in self.tasks for step in task["workflow"]["steps"]
                   if step["kind"] == kind}
        if not ids:
            return []
        if kind == "ikuai":
            with self.ikuai_lock:
                device = self.ikuai
            if not device:
                raise ValueError("请先在设置中连接爱快路由器")
            return [{"id": r["id"], "label": r["label"], "state": r["state"]}
                    for r in device.targets() if r["id"] in ids]

        connection = self.docker_connection()
        if not connection:
            if kind == "app":
                return local_states(ids)
            raise ValueError(AUTH_REQUIRED)
        options = {"address": connection["url"], "tls_insecure": connection["tls_insecure"]}
        if kind == "app":
            apps = self.docker.installed_apps(**options, timeout=12)
            return [{"id": name, "label": row.get("name") or name, "state": row.get("status") or "unknown"}
                    for name, row in apps.items() if name in ids]
        if not connection.get("docker", True):
            raise ValueError(AUTH_REQUIRED)
        return self.docker.container_states(ids, options)

    def check_fnos_access(self, url, tls_insecure):
        count = None
        docker_error = app_center_error = ""
        try:
            count = len(self.docker.targets(url, tls_insecure))
        except ValueError as error:
            docker_error = str(error)
        try:
            self.docker.run("app", "list", address=url, tls_insecure=tls_insecure)
        except ValueError as error:
            app_center_error = str(error)
        access = {"docker": count is not None, "app_center": not app_center_error}
        if not any(access.values()):
            raise ValueError(f"应用中心：{app_center_error}。Docker：{docker_error}")
        return access, count

    def configure_docker(self, action, data, owner):
        with self.docker_setup_lock:
            if action == "begin":
                url, tls_insecure = data.get("url"), data.get("tls_insecure", False)
                host, port = local_address(url)
                if type(tls_insecure) is not bool:
                    raise ValueError("证书选项无效")
                url = f"https://{f'[{host}]' if ':' in host else host}:{port}"
                authorization = self.docker.begin(url, tls_insecure)
                self.docker_pending = (owner, url, tls_insecure, time.monotonic() + 300)
                return {"authorization_url": authorization}
            if action == "confirm":
                pending = self.docker_pending
                if not pending or pending[0] != owner or pending[3] <= time.monotonic():
                    raise ValueError("请重新生成飞牛授权链接")
                _, url, tls_insecure, _ = pending
                self.docker.confirm(url, tls_insecure, data.get("code"))
                self.docker_pending = None
                access, count = self.check_fnos_access(url, tls_insecure)
                with self.write() as db:
                    db.execute("INSERT OR REPLACE INTO scheduler_state VALUES ('docker_connection',?)",
                               (dump({"url": url, "tls_insecure": tls_insecure} | access),))
                return self.docker_status() | {"count": count}
            if action == "check":
                connection = self.docker_connection()
                if not connection:
                    raise ValueError("请先完成飞牛授权")
                access, count = self.check_fnos_access(connection["url"], connection["tls_insecure"])
                detected = {name: True for name, allowed in access.items() if allowed and not connection.get(name, name == "docker")}
                if detected:
                    with self.write() as db:
                        db.execute("UPDATE scheduler_state SET value=? WHERE key='docker_connection'",
                                   (dump(connection | detected),))
                return self.docker_status() | access | {"count": count}
            with self.write() as db:
                db.execute("DELETE FROM scheduler_state WHERE key='docker_connection'")
            self.docker_pending = None
            self.docker.run("logout")
            return self.docker_status()

    def execute_step(self, kind, action, target):
        if kind == "ikuai":
            if action not in ("start", "stop"):
                return False, "爱快端口映射只支持启用或停用", None
            with self.ikuai_lock:
                if self.ikuai is None:
                    return False, "请先在设置中连接爱快路由器", None
                try:
                    return True, self.ikuai.set_rule(target, action == "start"), None
                except ValueError as error:
                    return False, str(error), None
        if kind == "container":
            connection = self.docker_connection()
            if not connection or not connection.get("docker", True):
                return False, AUTH_REQUIRED, None
            try:
                return True, self.docker.execute(connection["url"], connection["tls_insecure"], action, target), None
            except ValueError as error:
                return False, str(error), None
        request = {"kind": kind, "action": action, "target": target}
        app_command(request)
        connection = self.docker_connection()
        if not (connection and connection.get("app_center")):
            reply = execute_app(request)
            output = reply["message"].casefold()
            denied = ("rpcbroker" in output and "permission denied" in output
                      or reply["message"] in ("应用账号无权运行 appcenter-cli", "找不到飞牛的 appcenter-cli"))
            if reply["ok"] or not denied:
                return reply["ok"], reply["message"], reply.get("exit_code")
            if not connection:
                return False, APP_AUTH_REQUIRED, reply.get("exit_code")
        try:
            message = self.docker.execute_app(connection["url"], connection["tls_insecure"], action, target)
        except ValueError as error:
            return False, str(error), None
        return True, message, None

    def active_destinations(self):
        with self.changed:
            if self.notification_channel == "off":
                return ()
            return tuple(item for item in self.destinations.values() if item.enabled)

    def notification_status(self):
        with self.changed:
            return {"channel": self.notification_channel, "destinations": [
                {"id": item.id, "name": item.name, "enabled": item.enabled, "provider": item.hook.provider,
                 "last": self.notifications.status(item)} for item in self.destinations.values()
            ]}

    def save_notifications(self, data):
        channel = data.get("channel")
        if channel not in ("off", "webhook"):
            raise ValueError("请选择通知渠道")
        with self.changed:
            with self.connection() as db:
                db.execute("INSERT OR REPLACE INTO notification_preferences VALUES (1,?,'','')", (channel,))
            self.notification_channel = channel

    def save_destination(self, data, destination_id=None):
        name = data.get("name", "")
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 40:
            raise ValueError("请输入 1 到 40 个字符的接收地址名称")
        name = name.strip()
        with self.changed:
            previous = self.destination(destination_id) if destination_id is not None else None
            url = data.get("url", "")
            secret = data.get("secret", "")
            hook = previous.hook if previous and url == "" and secret == "" else load_webhook(url, secret)
            if not hook:
                raise ValueError("请填写群机器人 Webhook 地址")
            if any(item.id != destination_id and item.hook.url == hook.url for item in self.destinations.values()):
                raise ValueError("该 Webhook 地址已添加")
            with self.connection() as db:
                if previous is None:
                    destination_id = db.execute(
                        "INSERT INTO notification_destinations(name,enabled,url,secret) VALUES (?,1,?,?)",
                        (name, hook.url, hook.secret),
                    ).lastrowid
                else:
                    db.execute("UPDATE notification_destinations SET name=?,url=?,secret=? WHERE id=?",
                               (name, hook.url, hook.secret, destination_id))
            self.destinations[destination_id] = Destination(destination_id, name, previous.enabled if previous else True, hook)

    def destination(self, destination_id):
        item = self.destinations.get(destination_id)
        if item is None:
            raise ValueError("接收地址已删除，请刷新设置")
        return item

    def change_destination(self, destination_id, action, data):
        with self.changed:
            item = self.destination(destination_id)
            if action == "enabled":
                enabled = data.get("enabled")
                if type(enabled) is not bool:
                    raise ValueError("启用状态无效")
                with self.connection() as db:
                    db.execute("UPDATE notification_destinations SET enabled=? WHERE id=?", (enabled, destination_id))
                self.destinations[destination_id] = replace(item, enabled=enabled)
            elif action == "remove":
                with self.connection() as db:
                    db.execute("DELETE FROM notification_destinations WHERE id=?", (destination_id,))
                del self.destinations[destination_id]
                self.notifications.last_status.pop(destination_id, None)
        if action == "test":
            self.notifications.send(item, "定时启停测试通知。收到这条消息表示群机器人配置有效。")

    @contextlib.contextmanager
    def connection(self):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        try:
            with db:
                yield db
        finally:
            db.close()

    @staticmethod
    def read_state(db):
        connection = Plan.docker_setting(db)
        docker_connected = bool(connection and connection.get("docker", True))
        tasks = []
        for row in db.execute("""
            SELECT tasks.*, task_timing.pause_until, task_timing.skip_slot
            FROM tasks LEFT JOIN task_timing ON tasks.id=task_timing.task_id ORDER BY tasks.time, tasks.id
        """):
            task = dict(row)
            task["workflow"] = json.loads(task["workflow"]) if task["workflow"] else legacy_workflow(task)
            container_steps = [step for step in task["workflow"]["steps"]
                               if step["kind"] == "container" and step.get("enabled", True)]
            if any(step["action"] not in DOCKER_ACTIONS for step in container_steps):
                task["block_reason"] = UNSUPPORTED
            elif container_steps and not docker_connected:
                task["block_reason"] = AUTH_REQUIRED
            task["blocked"] = "block_reason" in task
            tasks.append(task)
        runs = []
        for row in db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 100"):
            run = dict(row)
            run["message"] = clean_command_output(run["message"])
            run["results"] = json.loads(run["results"]) if run["results"] else []
            if run["state"] in ("unknown", "skipped"):
                for step in run["results"]:
                    if step["state"] == "running":
                        step["state"] = "unknown"
                    if step["state"] == "queued":
                        step["state"] = "skipped"
                    if step["state"] in ("skipped", "unknown") and not step.get("message"):
                        step["message"] = run["message"]
            if run["state"] == "success" and run["kind"] == "app" and "[error]" in run["message"].casefold():
                run["state"] = "failure"
            runs.append(run)
        queued = db.execute("SELECT 1 FROM runs WHERE state='queued' LIMIT 1").fetchone() is not None
        return tuple(tasks), runs, queued

    @contextlib.contextmanager
    def write(self):
        with self.changed:
            with self.connection() as db:
                db.execute("BEGIN IMMEDIATE")
                yield db
                state = self.read_state(db)
            self.tasks, self.runs, self.queued = state
            if self.queued:
                self.changed.notify()

    def snapshot(self):
        now = dt.datetime.now().astimezone()
        with self.changed:
            tasks = [dict(task) for task in self.tasks]
            runs = [dict(run) for run in self.runs]
            seen = self.seen
        for task in tasks:
            task["next_run"] = next_scheduled(task, now, seen)
            task.update(task.pop("workflow"))
            task["days"] = [day for day in range(7) if task["days"] & (1 << day)]
            task["enabled"] = bool(task["enabled"])
            if task["pause_until"] and dt.datetime.fromisoformat(task["pause_until"]) <= now:
                task["pause_until"] = None
            if task["skip_slot"] and task["skip_slot"] < slot_key(now):
                task["skip_slot"] = None
        return {"tasks": tasks, "runs": runs, "clock": now.isoformat(timespec="seconds")}

    def preview(self, now, after):
        with self.changed:
            tasks, seen = self.tasks, self.seen
        return preview_events(tasks, now, seen, after)

    @staticmethod
    def task_values(name, enabled, workflow, owner):
        first = workflow["steps"][0]
        weekly = next((rule for rule in workflow["triggers"] if rule["type"] == "weekly"), None)
        # 原有字段继续提供单动作摘要。完整配置集中保存在 workflow 中。
        clock = weekly["times"][0] if weekly else ""
        days = sum(1 << day for day in weekly["days"]) if weekly else 0
        return name, first["kind"], first["target"], first["action"], clock, days, enabled, owner, dump(workflow)

    def save(self, data, owner, task_id=None):
        name, enabled, workflow = validate_plan(data)
        values = self.task_values(name, enabled, workflow, owner)
        placeholders = ",".join("?" for _ in values)
        with self.write() as db:
            if task_id is None:
                if db.execute("SELECT count(*) FROM tasks").fetchone()[0] >= 200:
                    raise ValueError("计划数量上限为 200")
                return db.execute(f"INSERT INTO tasks ({TASK_COLUMNS}) VALUES ({placeholders})",
                                  values).lastrowid
            changed = db.execute(f"UPDATE tasks SET ({TASK_COLUMNS})=({placeholders}) WHERE id=?",
                                 values + (task_id,)).rowcount
            self.cancel_pending(db, task_id, changed)
        return task_id

    def import_plans(self, plans, owner):
        values = [self.task_values(name, False, workflow, owner) for name, workflow in plans]
        with self.write() as db:
            if db.execute("SELECT count(*) FROM tasks").fetchone()[0] + len(values) > 200:
                raise ValueError("导入后会超过 200 条计划，请缩小备份范围")
            db.executemany(f"INSERT INTO tasks ({TASK_COLUMNS}) VALUES (?,?,?,?,?,?,?,?,?)", values)

    def delete(self, task_id):
        with self.write() as db:
            changed = db.execute("DELETE FROM tasks WHERE id=?", (task_id,)).rowcount
            self.cancel_pending(db, task_id, changed)
            db.execute("DELETE FROM task_timing WHERE task_id=?", (task_id,))

    def set_timing(self, task_id, action, until, now=None):
        now = now or dt.datetime.now().astimezone()
        with self.write() as db:
            task = next((item for item in self.tasks if item["id"] == task_id), None)
            if not task:
                raise ValueError("找不到此任务")
            pause, skip = task["pause_until"], task["skip_slot"]
            if action == "pause":
                if not isinstance(until, str) or not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d", until):
                    raise ValueError("请填写恢复日期和时间")
                resume = dt.datetime.fromisoformat(until).astimezone()
                if resume.strftime("%Y-%m-%dT%H:%M") != until or resume <= now:
                    raise ValueError("恢复时间必须晚于当前 NAS 时间")
                pause = resume.isoformat(timespec="seconds")
                db.execute("""UPDATE runs SET state='skipped',message='计划已暂停'
                              WHERE task_id=? AND slot IS NOT NULL AND state='queued'""", (task_id,))
            elif action == "resume":
                pause = None
            elif action == "undo":
                skip = None
            elif action == "skip":
                if not skip or skip < slot_key(now):
                    upcoming = next_scheduled(task, now, self.seen)
                    if not upcoming:
                        raise ValueError("这条计划没有下一次定时执行")
                    skip = slot_key(dt.datetime.fromisoformat(upcoming))
            else:
                raise ValueError("无法识别此临时操作")
            db.execute("INSERT OR REPLACE INTO task_timing VALUES (?,?,?)", (task_id, pause, skip))

    def recover_on_boot(self, boot_id, now, started_at=None):
        with self.changed:
            regular = set()
            candidates = {}
            recent = {run["task_id"] for run in self.runs if started_at and run["state"] != "skipped"
                      and dt.datetime.fromisoformat(run["queued"]).astimezone() >= started_at}
            for task in self.tasks:
                if task["enabled"] and not held(task, now):
                    workflow = task["workflow"]
                    matched = matching_triggers(workflow["triggers"], now)
                    if matched:
                        regular.update((step["kind"], step["target"])
                                       for step in selected_steps(workflow["steps"], matched))
                step = recovery_step(task, now)
                if step and task["id"] not in recent:
                    candidates.setdefault((step["kind"], step["target"]), []).append((task, step))
            with self.write() as db:
                previous = db.execute("SELECT value FROM scheduler_state WHERE key='boot'").fetchone()
                if previous and previous["value"] == boot_id:
                    return
                for key, matches in candidates.items():
                    # 多条计划对同一目标给出相反状态时，保留给正常调度和预览处理。
                    if key in regular or len({step["action"] for _, step in matches}) > 1:
                        continue
                    task, step = matches[0]
                    self.enqueue(db, task, [step], now.isoformat(timespec="seconds"), task["owner"], "boot:" + boot_id)
                db.execute("INSERT OR REPLACE INTO scheduler_state VALUES ('boot',?)", (boot_id,))

    def set_enabled(self, task_id, enabled):
        if type(enabled) is not bool:
            raise ValueError("状态无效")
        with self.write() as db:
            updated = db.execute("UPDATE tasks SET enabled=? WHERE id=?", (enabled, task_id)).rowcount
            if not updated:
                raise ValueError("找不到此任务")
            if not enabled:
                db.execute("""
                    UPDATE runs SET state='skipped',message='任务已停用'
                    WHERE task_id=? AND slot IS NOT NULL AND state='queued'
                """, (task_id,))

    @staticmethod
    def cancel_pending(db, task_id, changed):
        if not changed:
            raise ValueError("找不到此任务")
        db.execute("UPDATE runs SET state='skipped',message='任务已变更' WHERE task_id=? AND state='queued'",
                   (task_id,))

    def manual(self, task_id, owner, trigger_id=None):
        now = dt.datetime.now().astimezone().isoformat(timespec="seconds")
        with self.write() as db:
            if db.execute("SELECT 1 FROM runs WHERE task_id=? AND state IN ('queued','running')",
                          (task_id,)).fetchone():
                raise ValueError("此任务已有执行请求")
            task = next((task for task in self.tasks if task["id"] == task_id), None)
            if task is None:
                raise ValueError("找不到此任务")
            if task["blocked"]:
                raise ValueError(task["block_reason"])
            workflow = task["workflow"]
            keys = None if trigger_id is None else manual_execution_keys(workflow["triggers"], trigger_id)
            steps = selected_steps(workflow["steps"], keys)
            if not steps:
                raise ValueError("没有已启用的子任务")
            self.enqueue(db, task, steps, now, owner)

    @staticmethod
    def enqueue(db, task, steps, now, owner, slot=None, skipped=""):
        first = steps[0]
        state = "skipped" if skipped else "queued"
        results = [step | {"state": state, "message": ""} for step in steps]
        db.execute("""
            INSERT OR IGNORE INTO runs (task_id,name,kind,target,action,owner,slot,queued,state,message,results)
            VALUES (?,?,?,?,?,?,?,?,?,?,?)
        """, (task["id"], task["name"], first["kind"], first["target"], first["action"],
              owner, slot, now, state, skipped, dump(results)))

    def tick(self, now):
        slot = slot_key(now)
        with self.changed:
            due = []
            for task in self.tasks:
                if not task["enabled"] or held(task, now) or (task["id"], slot) in self.seen:
                    continue
                workflow = task["workflow"]
                matched = matching_triggers(workflow["triggers"], now)
                if matched:
                    steps = selected_steps(workflow["steps"], matched)
                    if steps:
                        due.append((task, steps))
            if not due:
                return
            cutoff = (now.date() - dt.timedelta(days=32)).isoformat()
            with self.write() as db:
                for task, steps in due:
                    marked = db.execute("INSERT OR IGNORE INTO seen VALUES (?,?)", (task["id"], slot)).rowcount
                    if marked:
                        busy = db.execute("SELECT 1 FROM runs WHERE task_id=? AND state IN ('queued','running')",
                                          (task["id"],)).fetchone()
                        self.enqueue(db, task, steps, now.isoformat(timespec="seconds"), task["owner"], slot,
                                     "上一轮尚未完成" if busy else "")
                db.execute("DELETE FROM seen WHERE slot < ?", (cutoff,))
            self.seen = {entry for entry in self.seen if entry[1] >= cutoff} | {
                (task["id"], slot) for task, _ in due
            }

    def wait_for_work(self):
        with self.changed:
            self.changed.wait_for(lambda: self.queued)

    def run_one(self, execute):
        with self.changed:
            if not self.queued:
                return False
            with self.write() as db:
                item = db.execute("SELECT * FROM runs WHERE state='queued' ORDER BY id LIMIT 1").fetchone()
                if item is None:
                    return False
                started = dt.datetime.now().astimezone().isoformat(timespec="milliseconds")
                start_counter = time.monotonic()
                db.execute("UPDATE runs SET state='running',started_at=? WHERE id=?", (started, item["id"]))
                db.execute("UPDATE tasks SET last_run=? WHERE id=?", (started, item["task_id"]))
        results = json.loads(item["results"]) if item["results"] else [
            {key: item[key] for key in ("kind", "action", "target")} | {"state": "queued", "message": ""}
        ]
        ok, message = True, ""
        for result in results:
            if not ok:
                result["state"] = "skipped"
                result["message"] = "前序子任务失败，已跳过"
                continue
            result["state"] = "running"
            result["started_at"] = dt.datetime.now().astimezone().isoformat(timespec="milliseconds")
            step_counter = time.monotonic()
            with self.write() as db:
                db.execute("UPDATE runs SET results=? WHERE id=?", (dump(results), item["id"]))
            try:
                ok, output, *diagnostics = execute(result["kind"], result["action"], result["target"])
            except Exception as error:
                ok, output, diagnostics = False, str(error), []
            output = clean_command_output(output, 12000)
            message = output[-1000:]
            result.update(state="success" if ok else "failure", message=output,
                          finished_at=dt.datetime.now().astimezone().isoformat(timespec="milliseconds"),
                          elapsed_ms=round((time.monotonic() - step_counter) * 1000))
            if diagnostics and type(diagnostics[0]) is int:
                result["exit_code"] = diagnostics[0]
        finished = dt.datetime.now().astimezone().isoformat(timespec="milliseconds")
        elapsed = round((time.monotonic() - start_counter) * 1000)
        with self.write() as db:
            db.execute("UPDATE runs SET state=?,message=?,results=?,finished_at=?,elapsed_ms=? WHERE id=?",
                       ("success" if ok else "failure", message, dump(results), finished, elapsed, item["id"]))
            db.execute("""DELETE FROM runs WHERE state NOT IN ('queued','running')
                          AND id < (SELECT min(id) FROM (SELECT id FROM runs ORDER BY id DESC LIMIT 1000))""")
        destinations = self.active_destinations() if not ok else ()
        if destinations:
            failed = next(result for result in results if result["state"] == "failure")
            now = dt.datetime.now().astimezone().isoformat(sep=" ", timespec="seconds")
            self.notifications.offer(destinations, failure_text(item["name"], failed, now))
        return True


class Server(socketserver.ThreadingMixIn, socketserver.TCPServer):
    address_family = getattr(socket, "AF_UNIX", None)
    daemon_threads = True
    request_queue_size = 64

    def server_bind(self):
        self.socket.bind(self.server_address)

    def verify_request(self, request, address):
        return gateway_peer(request)


class Handler(BaseHTTPRequestHandler):
    def setup(self):
        self.request.settimeout(12)
        super().setup()

    def log_request(self, *args):
        pass

    def address_string(self):
        return "fnOS gateway"

    def send(self, code, body, content_type, cache_control="no-store"):
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache_control)
        self.send_header("X-Content-Type-Options", "nosniff")
        if content_type == "image/svg+xml":
            # SVG 也可能被直接打开。禁止脚本、外部资源、表单和同源权限。
            self.send_header("Content-Security-Policy", "sandbox; default-src 'none'; style-src 'unsafe-inline'; "
                             "base-uri 'none'; form-action 'none'")
        else:
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self' 'unsafe-inline'; object-src 'none'; "
                             "base-uri 'none'; frame-ancestors 'self'; form-action 'none'")
        self.end_headers()
        self.wfile.write(body)

    def json(self, code, item):
        self.send(code, json.dumps(item, ensure_ascii=False).encode(), "application/json; charset=utf-8")

    def do_GET(self):
        self.route()

    def do_POST(self):
        self.route()

    def route(self):
        owner = administrator(self.headers)
        if owner is None:
            return self.json(403, {"error": "请用飞牛管理员账号打开此应用"})
        path = urlsplit(self.path).path
        if path != PREFIX and not path.startswith(PREFIX + "/"):
            return self.json(404, {"error": "页面不存在"})
        route = path[len(PREFIX):].strip("/")
        try:
            if self.command == "GET":
                return self.get_route(route, owner)
            return self.post_route(route, owner)
        except ValueError as error:
            return self.json(400, {"error": str(error)})
        except sqlite3.Error:
            return self.json(503, {"error": "任务数据库暂不可用，请稍后再试"})

    def get_route(self, route, owner):
        if route in ASSET_ROUTES:
            return self.send(200, *asset(route))
        if re.fullmatch(r"icons/(?:docker/[a-z0-9-]{1,64}\.png|docker-catalog/[a-z0-9-]{1,64}\.webp)", route):
            try:
                data = (ASSETS / route).read_bytes()
            except FileNotFoundError:
                return self.json(404, {"error": "没有图标"})
            mime = "image/webp" if route.endswith(".webp") else "image/png"
            return self.send(200, data, mime, "private, max-age=86400")
        if route == "api/state":
            return self.json(200, self.server.plan.snapshot() | {"user": gateway_profile(self.headers, owner)})
        if route == "api/notifications":
            return self.json(200, self.server.plan.notification_status())
        if route == "api/ikuai":
            return self.json(200, self.server.plan.ikuai_status())
        if route == "api/docker":
            return self.json(200, self.server.plan.docker_status())
        states = re.fullmatch(r"api/target-states/(app|container|ikuai)", route)
        if states:
            return self.json(200, {"items": self.server.plan.target_states(states[1])})
        if route == "api/preview":
            query = parse_qs(urlsplit(self.path).query)
            now = dt.datetime.now().astimezone()
            start, after = (dt.datetime.fromisoformat(query[key][0]).astimezone() if key in query else None
                            for key in ("start", "after"))
            if start and not now - dt.timedelta(days=1) <= start <= now + dt.timedelta(minutes=1):
                raise ValueError("预览已过期，请刷新")
            if after and (not start or not 0 <= after.timestamp() - start.timestamp() <= 86400):
                raise ValueError("预览时间无效")
            return self.json(200, self.server.plan.preview(start or now, after))
        docker_icon = re.fullmatch(r"api/docker-icons/([a-z0-9][a-z0-9-]{1,63})", route)
        if docker_icon:
            icon = self.server.container_icons.resolve(docker_icon[1])
            if icon:
                return self.send(200, *icon, "private, max-age=86400")
            return self.json(404, {"error": "未找到对应图标"})
        if route in ("api/targets/app", "api/targets/container", "api/targets/ikuai"):
            return self.json(200, self.targets(route.rsplit("/", 1)[1]))
        icon = re.fullmatch(r"api/targets/app/([A-Za-z0-9][A-Za-z0-9_.-]{0,127})/(icon|icon-alternate)", route)
        if icon:
            result = execute_app({"kind": "app", "action": icon[2], "target": icon[1]})
            if result.get("ok") and result.get("type") in (
                    "image/png", "image/jpeg", "image/webp", "image/svg+xml", "image/gif", "image/x-icon"):
                return self.send(200, base64.b64decode(result["data"], validate=True),
                                 result["type"], "private, max-age=900")
            return self.json(404, {"error": "没有应用图标"})
        return self.json(404, {"error": "接口不存在"})

    def targets(self, kind):
        if kind == "ikuai":
            return {"ok": True, "items": self.server.plan.ikuai_targets()}
        if kind == "container":
            try:
                return {"ok": True, "items": self.server.plan.docker_targets()}
            except ValueError as error:
                return {"ok": False, "message": str(error)}
        return execute_app({"kind": "app", "action": "list"})

    def post_route(self, route, owner):
        if (self.headers.get_all("X-Powerplan-Request", []) != ["1"]
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")):
            return self.json(403, {"error": "仅接受管理界面发出的操作"})
        length = int(self.headers.get("Content-Length", "0"))
        import_route = route in ("api/plans/import/preview", "api/plans/import")
        if not 0 < length <= (8 * 1024 * 1024 if import_route else 32768):
            raise ValueError("请求长度不正确")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("请求格式不正确")
        plan = self.server.plan
        docker_action = re.fullmatch(r"api/docker/(begin|confirm|check|disconnect)", route)
        if docker_action:
            return self.json(200, plan.configure_docker(docker_action[1], data, owner))
        if route in ("api/ikuai", "api/ikuai/test"):
            check = plan.configure_ikuai(data, test_only=route.endswith("/test"))
            return self.json(200, plan.ikuai_status() | check)
        if route == "api/notifications":
            plan.save_notifications(data)
            return self.json(200, plan.notification_status())
        if route == "api/notifications/destinations":
            plan.save_destination(data)
            return self.json(200, plan.notification_status())
        destination_action = re.fullmatch(r"api/notifications/destinations/([1-9][0-9]{0,11})/(edit|enabled|remove|test)", route)
        if destination_action:
            destination_id, action = int(destination_action[1]), destination_action[2]
            if action == "edit":
                plan.save_destination(data, destination_id)
            else:
                plan.change_destination(destination_id, action, data)
            return self.json(200, plan.notification_status())
        if import_route:
            plans, info = inspect_backup(data, self.targets)
            if route.endswith("/preview"):
                return self.json(200, info)
            if info["missing"]:
                raise ValueError("还有目标需要重新选择，请先核对导入预览")
            plan.import_plans(plans, owner)
            return self.json(200, {"count": len(plans)})
        if route == "api/tasks":
            return self.json(200, {"id": plan.save(data, owner)})
        match = re.fullmatch(r"api/tasks/([1-9][0-9]{0,11})/(edit|delete|run|enabled|timing)", route)
        if not match:
            return self.json(404, {"error": "接口不存在"})
        task_id, action = int(match[1]), match[2]
        if action == "edit":
            plan.save(data, owner, task_id)
        elif action == "delete":
            plan.delete(task_id)
        elif action == "enabled":
            plan.set_enabled(task_id, data.get("enabled"))
        elif action == "timing":
            plan.set_timing(task_id, data.get("action"), data.get("until"))
        else:
            plan.manual(task_id, owner, data.get("trigger_id"))
        return self.json(200, {"id": task_id})


def schedule(plan):
    last_minute = None
    while True:
        now = dt.datetime.now().astimezone()
        minute = now.strftime("%Y-%m-%d %H:%M")
        if minute != last_minute:
            try:
                plan.tick(now)
                last_minute = minute
            except sqlite3.Error as error:
                print(f"计划扫描失败 {error}", file=sys.stderr)
        time.sleep(max(0.1, min(5, 60 - now.second - now.microsecond / 1_000_000)))


def startup_recovery(plan):
    # 让 fnOS 和 Docker 先完成启动。同一次开机内服务重启不会重复恢复。
    started_at = dt.datetime.now().astimezone()
    time.sleep(30)
    try:
        boot_id = Path("/proc/sys/kernel/random/boot_id").read_text(encoding="ascii").strip()
        if re.fullmatch(r"[a-f0-9-]{36}", boot_id):
            plan.recover_on_boot(boot_id, dt.datetime.now().astimezone(), started_at)
    except (OSError, sqlite3.Error) as error:
        print(f"开机恢复未执行 {error}", file=sys.stderr)


def work(plan):
    while True:
        plan.wait_for_work()
        try:
            plan.run_one(plan.execute_step)
        except sqlite3.Error as error:
            print(f"任务队列暂不可用 {error}", file=sys.stderr)
            time.sleep(1)


if __name__ == "__main__":
    if os.geteuid() == 0:
        sys.exit("定时启停必须使用飞牛分配的普通应用账号运行")
    web_socket, database = sys.argv[1:]
    os.umask(0o077)
    Path(web_socket).unlink(missing_ok=True)
    plan = Plan(database)
    with Server(web_socket, Handler) as server:
        server.plan = plan
        server.container_icons = ContainerIcons()
        threading.Thread(target=schedule, args=(server.plan,), daemon=True).start()
        threading.Thread(target=work, args=(server.plan,), daemon=True).start()
        threading.Thread(target=plan.notifications.work, args=(plan.active_destinations,), daemon=True).start()
        threading.Thread(target=startup_recovery, args=(server.plan,), daemon=True).start()
        os.chmod(web_socket, 0o666)
        server.serve_forever()
