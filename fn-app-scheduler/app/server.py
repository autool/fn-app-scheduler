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
from functools import cache
from http.server import BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlsplit

if __name__ == "__main__":
    # 启动脚本使用 Python 隔离模式，只显式加载同目录的调度模块。
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from schedule_rules import legacy_workflow, manual_execution_keys, matching_triggers, next_scheduled, selected_steps, validate_plan
from container_icons import ContainerIcons


PREFIX = "/app/fn-app-scheduler"
ASSETS = Path(__file__).resolve().parent / "web"
ASSET_ROUTES = {"": ("index.html", "text/html"), "app.js": ("app.js", "text/javascript"),
                "style.css": ("style.css", "text/css"), "brand.png": ("brand.png", "image/png"),
                "icons/autool.png": ("icons/autool.png", "image/png")}
ANSI_ESCAPE = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
CLI_SPINNER = re.compile(r"(?i)(?<!\S)[\\|/-][ \t]*(?:starting|stopping)\.*(?!\S)")
GATEWAY_UNITS = {"trim_open_gateway.service", "trim_http_cgi.service"}
TASK_COLUMNS = "name,kind,target,action,time,days,enabled,owner,workflow"
# 执行器以 Base64 返回原图，上限为 2 MiB，再预留 JSON 包装的空间。
APP_ICON_RESPONSE_LIMIT = 2_800_000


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


def clean_command_output(message):
    text = ANSI_ESCAPE.sub("", message).replace("\x08", "").replace("\r", "\n")
    text = CLI_SPINNER.sub("", text)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())[-1000:]


def dump(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


class Plan:
    def __init__(self, path):
        self.path = path
        self.changed = threading.Condition()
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
            """)
            db.execute("BEGIN IMMEDIATE")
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
            if "results" not in {row["name"] for row in db.execute("PRAGMA table_info(runs)")}:
                db.execute("ALTER TABLE runs ADD COLUMN results TEXT")
            db.execute("UPDATE runs SET state='skipped',message='服务重启，未补跑' WHERE state='queued'")
            db.execute("UPDATE runs SET state='unknown',message='服务中断，请检查目标状态' WHERE state='running'")
            state = self.read_state(db)
            self.seen = {(row["task_id"], row["slot"]) for row in db.execute("SELECT task_id,slot FROM seen")}
        self.tasks, self.runs, self.queued = state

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
        tasks = []
        for row in db.execute("SELECT * FROM tasks ORDER BY time, id"):
            task = dict(row)
            task["workflow"] = json.loads(task["workflow"]) if task["workflow"] else legacy_workflow(task)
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
        return {"tasks": tasks, "runs": runs, "clock": now.isoformat(timespec="seconds")}

    def save(self, data, owner, task_id=None):
        name, enabled, workflow = validate_plan(data)
        first = workflow["steps"][0]
        weekly = next((rule for rule in workflow["triggers"] if rule["type"] == "weekly"), None)
        # 原有字段继续提供单动作摘要。完整配置集中保存在 workflow 中。
        clock = weekly["times"][0] if weekly else ""
        days = sum(1 << day for day in weekly["days"]) if weekly else 0
        values = (name, first["kind"], first["target"], first["action"], clock, days, enabled, owner, dump(workflow))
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

    def delete(self, task_id):
        with self.write() as db:
            changed = db.execute("DELETE FROM tasks WHERE id=?", (task_id,)).rowcount
            self.cancel_pending(db, task_id, changed)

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
            workflow = task["workflow"]
            steps = workflow["steps"]
            if trigger_id is not None:
                steps = selected_steps(steps, manual_execution_keys(workflow["triggers"], trigger_id))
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
        slot = now.strftime("%Y-%m-%d %H:%M")
        with self.changed:
            due = []
            for task in self.tasks:
                if not task["enabled"] or (task["id"], slot) in self.seen:
                    continue
                workflow = task["workflow"]
                matched = matching_triggers(workflow["triggers"], now)
                if matched:
                    due.append((task, selected_steps(workflow["steps"], matched)))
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
                db.execute("UPDATE runs SET state='running' WHERE id=?", (item["id"],))
                started = dt.datetime.now().astimezone().isoformat(timespec="seconds")
                db.execute("UPDATE tasks SET last_run=? WHERE id=?", (started, item["task_id"]))
        results = json.loads(item["results"]) if item["results"] else [
            {key: item[key] for key in ("kind", "action", "target")} | {"state": "queued", "message": ""}
        ]
        ok, message = True, ""
        for result in results:
            if not ok:
                result["state"] = "skipped"
                continue
            result["state"] = "running"
            with self.write() as db:
                db.execute("UPDATE runs SET results=? WHERE id=?", (dump(results), item["id"]))
            try:
                ok, output = execute(result["kind"], result["action"], result["target"])
            except Exception as error:
                ok, output = False, str(error)
            message = clean_command_output(output)
            result.update(state="success" if ok else "failure", message=message)
        with self.write() as db:
            db.execute("UPDATE runs SET state=?,message=?,results=? WHERE id=?",
                       ("success" if ok else "failure", message, dump(results), item["id"]))
            db.execute("""DELETE FROM runs WHERE state NOT IN ('queued','running')
                          AND id < (SELECT min(id) FROM (SELECT id FROM runs ORDER BY id DESC LIMIT 1000))""")
        return True


def request_broker(path, kind, action, target=None):
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(910 if action in ("pull", "rebuild") else 55)
            conn.connect(path)
            conn.sendall(json.dumps({"kind": kind, "action": action, "target": target}).encode() + b"\n")
            with conn.makefile("rb") as response:
                limit = APP_ICON_RESPONSE_LIMIT if action in ("icon", "icon-alternate") else 1024 * 1024
                line = response.readline(limit)
        return json.loads(line)
    except (OSError, ValueError):
        return {"ok": False, "message": "无法取得本机执行器的结果，请检查应用日志与目标状态"}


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
        docker_icon = re.fullmatch(r"api/docker-icons/([a-z0-9][a-z0-9-]{1,63})", route)
        if docker_icon:
            icon = self.server.container_icons.resolve(docker_icon[1])
            if icon:
                return self.send(200, *icon, "private, max-age=86400")
            return self.json(404, {"error": "未找到对应图标"})
        if route in ("api/targets/app", "api/targets/container"):
            result = self.server.broker(route.rsplit("/", 1)[1], "list")
            return self.json(200, result)
        icon = re.fullmatch(r"api/targets/app/([A-Za-z0-9][A-Za-z0-9_.-]{0,127})/(icon|icon-alternate)", route)
        if icon:
            result = self.server.broker("app", icon[2], icon[1])
            if result.get("ok") and result.get("type") in (
                    "image/png", "image/jpeg", "image/webp", "image/svg+xml", "image/gif", "image/x-icon"):
                return self.send(200, base64.b64decode(result["data"], validate=True),
                                 result["type"], "private, max-age=900")
            return self.json(404, {"error": "没有应用图标"})
        return self.json(404, {"error": "接口不存在"})

    def post_route(self, route, owner):
        if (self.headers.get_all("X-Powerplan-Request", []) != ["1"]
                or self.headers.get_content_type() != "application/json"
                or self.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site")):
            return self.json(403, {"error": "仅接受管理界面发出的操作"})
        length = int(self.headers.get("Content-Length", "0"))
        if not 0 < length <= 32768:
            raise ValueError("请求长度不正确")
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError("请求格式不正确")
        plan = self.server.plan
        if route == "api/tasks":
            return self.json(200, {"id": plan.save(data, owner)})
        match = re.fullmatch(r"api/tasks/([1-9][0-9]{0,11})/(edit|delete|run|enabled)", route)
        if not match:
            return self.json(404, {"error": "接口不存在"})
        task_id, action = int(match[1]), match[2]
        if action == "edit":
            plan.save(data, owner, task_id)
        elif action == "delete":
            plan.delete(task_id)
        elif action == "enabled":
            plan.set_enabled(task_id, data.get("enabled"))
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


def work(plan, broker):
    def run(kind, action, target):
        reply = broker(kind, action, target)
        return reply["ok"], reply["message"]

    while True:
        plan.wait_for_work()
        try:
            plan.run_one(run)
        except sqlite3.Error as error:
            print(f"任务队列暂不可用 {error}", file=sys.stderr)
            time.sleep(1)


if __name__ == "__main__":
    web_socket, broker_socket, database = sys.argv[1:]
    os.umask(0o077)
    Path(web_socket).unlink(missing_ok=True)
    plan = Plan(database)
    with Server(web_socket, Handler) as server:
        server.plan = plan
        server.container_icons = ContainerIcons()
        def broker(kind, action, target=None):
            return request_broker(broker_socket, kind, action, target)
        server.broker = broker
        threading.Thread(target=schedule, args=(server.plan,), daemon=True).start()
        threading.Thread(target=work, args=(server.plan, broker), daemon=True).start()
        os.chmod(web_socket, 0o666)
        server.serve_forever()
