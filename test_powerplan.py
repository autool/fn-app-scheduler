import datetime as dt
import base64
import importlib.util
import io
import json
import os
import tempfile
import unittest
import subprocess
import sys
from email.message import Message
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

PACKAGE = Path(__file__).parent / "fn-app-scheduler"


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, PACKAGE / path)
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str((PACKAGE / path).parent))
    try:
        spec.loader.exec_module(module)
    finally:
        sys.path.pop(0)
    return module


class PowerPlanTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.server = load("powerplan", "app/server.py")
        self.broker = load("broker", "cmd/broker.py")
        self.db = Path(self.tmp.name) / "data.sqlite3"
        self.plan = self.server.Plan(self.db)
        self.data = dict(name="关闭备份", kind="container", target="backup", action="stop",
                         time="23:05", days=[0, 2], enabled=True)

    def test_background_without_session_and_deduplication_after_restart(self):
        self.plan.save(self.data, "1000")
        when = dt.datetime(2026, 11, 30, 23, 5, tzinfo=dt.timezone(dt.timedelta(hours=8)))
        self.plan.tick(when)
        self.plan.tick(when)
        seen = []
        self.plan.run_one(lambda *args: (seen.append(args) or True, "OK"))
        resumed = self.server.Plan(self.db)
        resumed.tick(when)
        self.assertFalse(resumed.run_one(lambda *args: (False, "unexpected")))
        self.assertEqual(seen, [("container", "stop", "backup")])
        self.assertEqual(resumed.snapshot()["runs"][0]["state"], "success")

    def test_execution_details_store_step_timing_exit_code_and_skip_reason(self):
        workflow = {"name": "两步", "enabled": True, "triggers": [], "steps": [
            {"kind": "container", "target": "backup", "action": "stop"},
            {"kind": "container", "target": "backup", "action": "start"},
        ]}
        task_id = self.plan.save(workflow, "1000")
        self.plan.manual(task_id, "1000")
        self.assertTrue(self.plan.run_one(lambda *_: (False, "docker failure", 126)))
        run = self.server.Plan(self.db).snapshot()["runs"][0]
        self.assertTrue(run["started_at"] and run["finished_at"])
        self.assertGreaterEqual(run["elapsed_ms"], 0)
        self.assertEqual(run["results"][0]["exit_code"], 126)
        self.assertTrue(run["results"][0]["started_at"] and run["results"][0]["finished_at"])
        self.assertEqual(run["results"][1]["state"], "skipped")
        self.assertIn("失败", run["results"][1]["message"])

    def test_disabled_wrong_day_and_unconfirmed_run(self):
        task = self.plan.save(self.data | {"enabled": False}, "1000")
        self.plan.tick(dt.datetime(2026, 11, 30, 23, 5))
        self.assertEqual(self.plan.snapshot()["runs"], [])
        self.plan.manual(task, "1000")
        recovered = self.server.Plan(self.db)
        self.assertFalse(recovered.run_one(lambda *args: (True, "unexpected")))
        self.assertEqual(recovered.snapshot()["runs"][0]["state"], "skipped")

    def test_switch_pauses_schedule_and_keeps_manual_execution_available(self):
        task = self.plan.save(self.data, "1000")
        when = dt.datetime(2026, 11, 30, 23, 5).astimezone()
        self.plan.tick(when)
        self.plan.set_enabled(task, False)
        state = self.plan.snapshot()
        self.assertFalse(state["tasks"][0]["enabled"])
        self.assertIsNone(state["tasks"][0]["next_run"])
        self.assertIsNone(state["tasks"][0]["last_run"])
        self.assertEqual(state["runs"][0]["state"], "skipped")
        self.plan.manual(task, "1000")
        self.plan.run_one(lambda *args: (True, "OK"))
        self.assertIsNotNone(self.plan.snapshot()["tasks"][0]["last_run"])
        self.plan.set_enabled(task, True)
        self.assertIsNotNone(self.plan.snapshot()["tasks"][0]["next_run"])

    def test_skip_and_pause_use_nas_time_and_survive_service_restart(self):
        task_id = self.plan.save(self.data, "1000")
        monday = dt.datetime(2026, 11, 30, 23, 4).astimezone()
        self.plan.set_timing(task_id, "skip", None, monday)
        plan = self.server.Plan(self.db)
        plan.tick(monday.replace(minute=5))
        self.assertEqual(plan.snapshot()["runs"], [])
        self.assertTrue(self.server.next_scheduled(plan.tasks[0], monday, set()).startswith("2026-12-02T23:05"))
        plan.set_timing(task_id, "pause", "2026-12-02T23:06", monday)
        self.assertTrue(self.server.next_scheduled(plan.tasks[0], monday, set()).startswith("2026-12-07T23:05"))
        plan.manual(task_id, "1000")
        self.assertTrue(plan.run_one(lambda *args: (True, "OK")))

    def test_preview_flags_opposing_actions_across_tasks(self):
        self.plan.save(self.data, "1000")
        self.plan.save(self.data | {"name": "启动备份", "action": "start"}, "1000")
        before = dt.datetime(2026, 11, 30, 23, 4).astimezone()
        page = self.plan.preview(before, None)
        self.assertEqual(len(page["events"]), 2)
        self.assertEqual([row["conflicts"] for row in page["events"]], [["backup"], ["backup"]])

    def test_boot_reconciles_daily_window_once_per_machine_boot(self):
        steps = [{"kind": "container", "target": "backup", "action": action, "trigger_ids": [key]}
                 for action, key in (("start", "noon"), ("stop", "night"))]
        data = {"name": "备份", "enabled": True, "resume_on_boot": True, "steps": steps,
                "triggers": [{"id": "daily", "type": "weekly", "days": list(range(7)),
                              "times": ["12:00", "22:00"], "time_ids": ["noon", "night"]}]}
        self.plan.save(data, "1000")
        when = dt.datetime(2026, 12, 7, 23).astimezone()
        self.plan.recover_on_boot("fixture-boot", when)
        seen = []
        self.assertTrue(self.plan.run_one(lambda *args: (seen.append(args) or True, "OK")))
        self.assertEqual(seen, [("container", "stop", "backup")])
        resumed = self.server.Plan(self.db)
        resumed.recover_on_boot("fixture-boot", when)
        self.assertFalse(resumed.run_one(lambda *args: (False, "duplicate")))

    def test_interval_preview_pages_without_repeating_time(self):
        self.plan.save({"name": "检查", "enabled": True, "triggers": [{"id": "i", "type": "interval", "minutes": 1}],
                        "steps": [{"kind": "container", "target": "demo", "action": "start"}]}, "1000")
        now = dt.datetime(2026, 11, 30, 12).astimezone()
        first = self.plan.preview(now, None)
        self.assertEqual(len(first["events"]), 200)
        second = self.plan.preview(now, dt.datetime.fromisoformat(first["next"]))
        self.assertEqual(len(second["events"]), 200)
        self.assertGreater(second["events"][0]["at"], first["events"][-1]["at"])

    def test_backup_checks_missing_targets_and_imports_disabled(self):
        from plan_backup import inspect_backup
        raw = {"format": "fn-app-scheduler", "version": 1, "plans": [{
            "name": "备用任务", "enabled": True, "triggers": [],
            "steps": [{"kind": "container", "target": "old", "action": "stop"}],
        }]}

        def installed(kind):
            return {"ok": True, "items": [{"id": "new", "label": "新目标"}]}

        _, preview = inspect_backup(raw, installed)
        self.assertEqual(preview["missing"], [{"kind": "container", "target": "old"}])
        raw["plans"][0]["steps"][0]["target"] = "new"
        plans, preview = inspect_backup(raw, installed)
        self.assertEqual(preview["missing"], [])
        self.plan.import_plans(plans, "1000")
        task = self.plan.snapshot()["tasks"][0]
        self.assertFalse(task["enabled"])
        self.assertEqual(task["steps"][0]["target"], "new")

    def test_notifications_require_explicit_channel_and_no_credentials_in_status(self):
        self.assertEqual(self.plan.notification_status()["channel"], "off")
        self.plan.save_destination({"name": "企业微信", "url": "https://qyapi.weixin.qq.com/cgi-bin/webhook/send?key=test-only"})
        self.plan.save_destination({"name": "钉钉", "url": "https://oapi.dingtalk.com/robot/send?access_token=test-token",
                                    "secret": "test-secret"})
        self.assertEqual(self.plan.active_destinations(), ())
        self.plan.save_notifications({"channel": "webhook"})
        self.assertEqual(len(self.plan.active_destinations()), 2)
        identifier = self.plan.active_destinations()[0].id
        self.plan.change_destination(identifier, "enabled", {"enabled": False})
        self.plan.save_destination({"name": "改名"}, identifier)
        self.assertEqual([item.hook.provider for item in self.plan.active_destinations()], ["dingtalk"])
        self.assertNotIn("test-only", json.dumps(self.plan.notification_status()))
        self.assertNotIn("test-secret", json.dumps(self.plan.notification_status()))
        task_id = self.plan.save(self.data, "1000")
        with patch.object(self.plan.notifications, "offer") as offer:
            self.plan.manual(task_id, "1000")
            self.plan.run_one(lambda *_: (False, "fixture failure"))
            offer.assert_called_once()
            self.assertEqual([item.name for item in offer.call_args.args[0]], ["钉钉"])
            self.plan.save_notifications({"channel": "off"})
            self.plan.manual(task_id, "1000")
            self.plan.run_one(lambda *_: (False, "other failure"))
            offer.assert_called_once()
        status = self.server.Plan(self.db).notification_status()
        self.assertEqual(status["channel"], "off")
        self.assertEqual([(item["name"], item["enabled"]) for item in status["destinations"]],
                         [("改名", False), ("钉钉", True)])

    def test_single_notification_destination_is_migrated_once(self):
        with self.plan.connection() as db:
            db.execute("INSERT INTO notification_preferences VALUES (1,'webhook',?,?)",
                       ("https://open.feishu.cn/open-apis/bot/v2/hook/saved-address", "saved-secret"))
        upgraded = self.server.Plan(self.db)
        again = self.server.Plan(self.db)
        self.assertEqual(upgraded.active_destinations(), again.active_destinations())
        destination, = upgraded.active_destinations()
        self.assertEqual(destination.hook.secret, "saved-secret")
        self.assertNotIn("saved-address", json.dumps(upgraded.notification_status()))
        upgraded.change_destination(destination.id, "remove", {})
        self.assertEqual(self.server.Plan(self.db).active_destinations(), ())

    def test_dingtalk_webhook_signs_request_and_checks_result(self):
        import failure_notifications as notifications

        hook = notifications.load_webhook("https://oapi.dingtalk.com/robot/send?access_token=test-token", "test-secret")
        with patch.object(notifications.time, "time", return_value=1700000000), patch.object(notifications, "build_opener") as build:
            opener = build.return_value
            response = opener.open.return_value.__enter__.return_value
            response.read.return_value = b'{"errcode":0}'
            notifications.send_webhook(hook, "测试发送")
            request = opener.open.call_args.args[0]
            query = parse_qs(urlsplit(request.full_url).query)
            self.assertEqual(query["timestamp"], ["1700000000000"])
            self.assertEqual(query["sign"], ["BYMqUCZnSqbfPf1GCfZftO7Rg2g6P+Rp3/4+bLNtSGA="])
            self.assertEqual(json.loads(request.data), {"msgtype": "text", "text": {"content": "测试发送"}})
            response.read.return_value = b'{"errcode":310000}'
            with self.assertRaisesRegex(ValueError, "未接受消息"):
                notifications.send_webhook(hook, "测试发送")

    def test_next_schedule_uses_the_selected_nas_weekdays(self):
        task = {"id": 1, "enabled": True, "time": "23:05", "days": (1 << 0) | (1 << 2)}
        before = dt.datetime(2026, 11, 30, 23, 4).astimezone()
        self.assertTrue(self.server.next_scheduled(task, before, set()).startswith("2026-11-30T23:05"))
        seen = {(1, "2026-11-30 23:05")}
        self.assertTrue(self.server.next_scheduled(task, before, seen).startswith("2026-12-02T23:05"))

    def test_upgrade_uses_historical_execution_for_last_run(self):
        task = self.plan.save(self.data, "1000")
        self.plan.manual(task, "1000")
        self.plan.run_one(lambda *args: (True, "OK"))
        with self.plan.connection() as db:
            historical = db.execute("SELECT queued FROM runs WHERE task_id=?", (task,)).fetchone()[0]
            db.execute("ALTER TABLE tasks DROP COLUMN last_run")
        upgraded = self.server.Plan(self.db)
        self.assertEqual(upgraded.snapshot()["tasks"][0]["last_run"], historical)

    def test_gateway_admin_and_unique_headers_required(self):
        headers = Message()
        headers["X-Trim-Userid"] = "1000"
        headers["X-Trim-Isadmin"] = "false"
        self.assertIsNone(self.server.administrator(headers))
        headers.replace_header("X-Trim-Isadmin", "true")
        self.assertEqual(self.server.administrator(headers), "1000")
        headers["X-Trim-Isadmin"] = "true"
        self.assertIsNone(self.server.administrator(headers))

    def test_broker_allows_only_actions_and_safe_targets(self):
        valid = dict(kind="app", action="stop", target="media-center")
        self.assertEqual(self.broker.command(valid), ["appcenter-cli", "stop", "media-center"])
        for request in [valid | {"target": "--help"}, valid | {"target": "a;id"},
                        valid | {"target": "fn-app-scheduler"}, valid | {"target": "python312"},
                        valid | {"action": "uninstall"}, valid | {"kind": "other"}]:
            with self.assertRaises(ValueError):
                self.broker.command(request)

    def test_installed_apps_come_from_registration_manifests(self):
        root = Path(self.tmp.name) / "apps"
        root.mkdir()
        manifests = {
            "trim.media": 'appname="trim.media"\ndisplay_name = "飞牛影视"\nctl_stop=true\n',
            "immich": "appname=immich\ndisplay_name=Immich\n",
            "static-site": "appname=static-site\nctl_stop=false\n",
            "python312": "appname=python312\ndisplay_name=Python 3.12\n",
            "wrong-id": "appname=other\ndisplay_name=Other\n",
        }
        for name, manifest in manifests.items():
            directory = root / name
            directory.mkdir()
            (directory / "manifest").write_text(manifest, encoding="utf-8")
        (root / "stray").mkdir()
        self.assertEqual(self.broker.installed_apps(root), [
            {"id": "immich", "label": "Immich"},
            {"id": "trim.media", "label": "飞牛影视"},
        ])

    def test_deferred_names_read_locale_or_fall_back_without_placeholder(self):
        root = Path(self.tmp.name) / "apps"
        for package, key, folders, locale, content in (
            ("trim.media", "display_name", "i18n", "zh-CN", '[common]\ndisplay_name="本机影视"\n'),
            ("fygo-browser", "display_name", None, None, None),
            ("trim.music", "display_name", None, None, None),
            ("trim.preview", "display_name", None, None, None),
            ("third-party", "displayName", "target/i18n", "en-US", '[common]\ndisplayName="Example App"\n'),
            ("missing", "display_name", "i18n", "zh-CN", '[other]\ndisplay_name="Wrong section"\n'),
        ):
            app_dir = root / package
            app_dir.mkdir(parents=True)
            (app_dir / "manifest").write_text('display_name="${common.' + key + '}"\n', encoding="utf-8")
            if folders:
                translations = app_dir / folders
                translations.mkdir(parents=True)
                (translations / locale).write_text(content, encoding="utf-8-sig")
        names = {app["id"]: app["label"] for app in self.broker.installed_apps(root)}
        self.assertEqual(names, {"trim.media": "本机影视", "fygo-browser": "Chrome 浏览器",
                                 "trim.music": "飞牛音乐", "trim.preview": "文件预览",
                                 "third-party": "Example App", "missing": "missing"})

    def test_idle_status_timer_and_worker_do_not_open_plan_database(self):
        self.plan.save(self.data, "1000")
        start = dt.datetime(2026, 11, 30, 20, 0)
        with patch.object(self.server.sqlite3, "connect", wraps=self.server.sqlite3.connect) as connect:
            for minute in range(90):
                self.plan.tick(start + dt.timedelta(minutes=minute))
                self.assertEqual(len(self.plan.snapshot()["tasks"]), 1)
                self.assertFalse(self.plan.run_one(lambda *args: self.fail("Unexpected execution")))
            connect.assert_not_called()

    def test_repeated_due_slot_does_not_reopen_database(self):
        self.plan.save(self.data, "1000")
        when = dt.datetime(2026, 11, 30, 23, 5)
        self.plan.tick(when)
        with patch.object(self.server.sqlite3, "connect", wraps=self.server.sqlite3.connect) as connect:
            self.plan.tick(when)
            self.assertEqual(len(self.plan.snapshot()["runs"]), 1)
            connect.assert_not_called()

    def test_command_spinner_is_hidden_in_old_and_new_records(self):
        task = self.plan.save(self.data, "1000")
        self.plan.manual(task, "1000")
        output = "\x1b[?25l\\ stopping. | stopping.. / stopping... - stopping....\r\x1b[?25h" \
                 "[Info]Application [backup] stop success"
        self.plan.run_one(lambda *args: (True, output))
        with self.plan.connection() as db:
            self.assertEqual(db.execute("SELECT message FROM runs").fetchone()[0],
                             "[Info]Application [backup] stop success")
            db.execute("UPDATE runs SET message=?", (output,))
        reopened = self.server.Plan(self.db)
        self.assertEqual(reopened.snapshot()["runs"][0]["message"], "[Info]Application [backup] stop success")

    def test_application_error_text_takes_precedence_over_exit_zero(self):
        result = subprocess.CompletedProcess([], 0, "\\ stopping.\r[Error]Application [backup] is not installed", "")
        with patch.object(self.broker.subprocess, "run", return_value=result):
            response = self.broker.execute(dict(kind="app", target="backup", action="stop"))
        self.assertFalse(response["ok"])
        self.assertIn("is not installed", response["message"])

    def test_icons_prefer_the_small_package_image_and_allow_large_fallback(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.media"
        package.mkdir(parents=True)
        (package / "manifest").write_text("appname=trim.media\n", encoding="utf-8")
        small = b"\x89PNG\r\n\x1a\nsample"
        large = b"\xff\xd8\xffsample"
        (package / "ICON.PNG").write_bytes(small)
        (package / "ICON_256.PNG").write_bytes(large)
        with patch.object(self.broker, "APP_ROOT", root):
            self.assertTrue(self.broker.installed_apps(root)[0]["icon"])
            request = {"kind": "app", "action": "icon", "target": "trim.media"}
            reply = self.broker.execute(request)
            self.assertEqual(reply["type"], "image/png")
            self.assertEqual(base64.b64decode(reply["data"]), small)
            (package / "ICON.PNG").write_bytes(b"<svg></svg>")
            reply = self.broker.execute(request)
            self.assertEqual(reply["type"], "image/jpeg")
            self.assertEqual(base64.b64decode(reply["data"]), large)
            self.assertFalse(self.broker.execute(request | {"target": "../trim.media"})["ok"])

    def test_large_ikuai_desktop_icon_remains_available(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "ikuai"
        images = package / "target/ui/images"
        images.mkdir(parents=True)
        (package / "manifest").write_text("appname=ikuai\ndesktop_uidir=ui\n", encoding="utf-8")
        (images.parent / "config").write_text(
            json.dumps({".url": {"ikuai.main": {"icon": "images/icon_{0}.png"}}}), encoding="utf-8"
        )
        original = b"\x89PNG\r\n\x1a\n" + bytes(1_260_356 - 8)
        (images / "icon_64.png").write_bytes(original)
        self.assertTrue(self.broker.installed_apps(root)[0].get("icon"))
        self.assertEqual(self.broker.read_app_icon(root, "ikuai"), ("image/png", original))
        with patch.object(self.broker, "APP_ROOT", root):
            reply = self.broker.execute({"kind": "app", "action": "icon", "target": "ikuai"})
        unix = getattr(self.server.socket, "AF_UNIX", 1)
        with patch.object(self.server.socket, "AF_UNIX", unix, create=True), \
                patch.object(self.server.socket, "socket") as connection:
            client = connection.return_value.__enter__.return_value
            client.makefile.return_value = io.BytesIO(json.dumps(reply).encode() + b"\n")
            icon = self.server.request_broker("/tmp/executor.sock", "app", "icon", "ikuai")
        self.assertEqual(base64.b64decode(icon["data"]), original)

    def test_desktop_icon_uses_primary_entry_and_safe_local_paths(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.media"
        ui = package / "target" / "desktop"
        ui.mkdir(parents=True)
        (package / "manifest").write_text(
            "appname=trim.media\ndesktop_uidir=desktop\ndesktop_applaunchname=trim.media.Main\n",
            encoding="utf-8",
        )
        png = b"\x89PNG\r\n\x1a\nprimary"
        (ui / "main_256.png").write_bytes(png)
        (ui / "other.png").write_bytes(b"\x89PNG\r\n\x1a\nother")
        entries = {
            "trim.media.Other": {"icon": "other.png"},
            "trim.media.Main": {"icon": "main_{0}.png"},
        }
        (ui / "config").write_text(json.dumps({".url": entries}), encoding="utf-8")
        self.assertTrue(self.broker.installed_apps(root)[0]["icon"])
        self.assertEqual(self.broker.read_app_icon(root, "trim.media"), ("image/png", png))

        (package / "target" / "outside.png").write_bytes(png)
        entries = {"trim.media.Main": {"icon": "../outside.png"}}
        (ui / "config").write_text(json.dumps({".url": entries}), encoding="utf-8")
        self.assertNotIn("icon", self.broker.installed_apps(root)[0])
        self.assertIsNone(self.broker.read_app_icon(root, "trim.media"))

    def test_docker_target_includes_image_for_icon_matching(self):
        line = json.dumps({"Names": "backup", "State": "running", "Image": "lscr.io/linuxserver/qbittorrent:latest"})
        with patch.object(self.broker.subprocess, "run", return_value=subprocess.CompletedProcess([], 0, line, "")):
            result = self.broker.execute({"kind": "container", "action": "list"})
        self.assertEqual(result["items"][0]["image"], "lscr.io/linuxserver/qbittorrent:latest")

    def test_icon_reads_nested_payload_and_size_in_directory(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "code.editor"
        ui = package / "target" / "app" / "ui"
        actual = ui / "images" / "96" / "editor.png"
        actual.parent.mkdir(parents=True)
        (package / "manifest").write_text("appname=code.editor\ndesktop_uidir=ui\n", encoding="utf-8")
        (ui / "config").write_text(
            json.dumps({".url": {"code.editor.Main": {"icon": "images/{0}/editor.png"}}}), encoding="utf-8"
        )
        png = b"\x89PNG\r\n\x1a\nnative"
        actual.write_bytes(png)
        self.assertTrue(self.broker.installed_apps(root)[0]["icon"])
        self.assertEqual(self.broker.read_app_icon(root, "code.editor"), ("image/png", png))

    def test_icon_finds_hyphenated_filename_when_desktop_configuration_is_missing(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "motrix"
        images = package / "target" / "ui" / "img"
        images.mkdir(parents=True)
        (package / "manifest").write_text("appname=motrix\n", encoding="utf-8")
        data = b"\x89PNG\r\n\x1a\nnative"
        (images / "Icon-64.PNG").write_bytes(data)
        self.assertEqual(self.broker.read_app_icon(root, "motrix"), ("image/png", data))

    def test_desktop_entry_icon_precedes_the_app_center_package_icon(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.text-editor"
        ui = package / "target/ui"
        (ui / "images").mkdir(parents=True)
        (package / "manifest").write_text("appname=trim.text-editor\ndesktop_uidir=ui\n", encoding="utf-8")
        (ui / "config").write_text(
            json.dumps({".url": {"trim.text-editor": {"icon": "images/icon_{0}.png"}}}), encoding="utf-8"
        )
        package_icon = b"\x89PNG\r\n\x1a\npackage"
        desktop_icon = b"\x89PNG\r\n\x1a\ndesktop"
        (package / "ICON.PNG").write_bytes(package_icon)
        (ui / "images/icon_64.png").write_bytes(desktop_icon)
        self.assertEqual(self.broker.read_app_icon(root, "trim.text-editor"), ("image/png", desktop_icon))
        (ui / "images/icon_64.png").unlink()
        self.assertEqual(self.broker.read_app_icon(root, "trim.text-editor"), ("image/png", package_icon))

    def test_icon_can_use_the_fnos_apps_own_static_favicon(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.media"
        assets = package / "target/static/static"
        assets.mkdir(parents=True)
        (package / "manifest").write_text("appname=trim.media\n", encoding="utf-8")
        icon = b"\x89PNG\r\n\x1a\napplication favicon"
        (assets / "favicon.png").write_bytes(icon)
        self.assertEqual(self.broker.read_app_icon(root, "trim.media"), ("image/png", icon))

    def test_system_package_svg_can_be_read_from_its_app_center_payload(self):
        root = Path(self.tmp.name) / "apps"
        system_center = Path(self.tmp.name) / "@appcenter"
        registration = root / "trim.photos"
        registration.mkdir(parents=True)
        (registration / "manifest").write_text("appname=trim.photos\n", encoding="utf-8")
        ui = system_center / "trim.photos" / "ui"
        (ui / "images").mkdir(parents=True)
        icon = b'<svg xmlns="http://www.w3.org/2000/svg" width="64" height="64"><rect width="64" height="64"/></svg>'
        (ui / "images" / "icon.svg").write_bytes(icon)
        with patch.object(self.broker, "SYSTEM_APP_CENTER", system_center, create=True):
            self.assertTrue(self.broker.installed_apps(root)[0]["icon"])
            self.assertEqual(self.broker.read_app_icon(root, "trim.photos"), ("image/svg+xml", icon))

    def test_gateway_profile_uses_the_request_username(self):
        headers = Message()
        headers["X-Trim-Userid"] = "1000"
        headers["X-Trim-Isadmin"] = "true"
        headers["X-Trim-Username"] = "nas-admin"
        self.assertEqual(self.server.gateway_profile(headers, "1000"), {"uid": "1000", "username": "nas-admin"})
        headers["X-Trim-Username"] = "duplicate"
        self.assertEqual(self.server.gateway_profile(headers, "1000"), {"uid": "1000", "username": None})

    def test_app_icon_can_use_the_matching_app_metadata_cache(self):
        files = Path(self.tmp.name)
        registration = files / "apps" / "trim.security"
        registration.mkdir(parents=True)
        (registration / "manifest").write_text("appname=trim.security\n", encoding="utf-8")
        system_center = files / "system" / "@appcenter"
        system_center.mkdir(parents=True)
        cache = system_center.parent / "@appmeta" / "trim.security" / "icons"
        cache.mkdir(parents=True)
        data = b"\x89PNG\r\n\x1a\napp metadata"
        (cache / "64.png").write_bytes(data)
        with patch.object(self.broker, "SYSTEM_APP_CENTER", system_center):
            self.assertTrue(self.broker.installed_apps(registration.parent)[0]["icon"])
            self.assertEqual(self.broker.read_app_icon(registration.parent, "trim.security"), ("image/png", data))

    def test_app_icon_exposes_a_second_distinct_original_without_losing_the_first(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.media"
        images = package / "target" / "ui" / "images"
        images.mkdir(parents=True)
        (package / "manifest").write_text("appname=trim.media\n", encoding="utf-8")
        first = b"\x89PNG\r\n\x1a\nprimary"
        second = b"\x89PNG\r\n\x1a\nalternate"
        (package / "ICON.PNG").write_bytes(first)
        (package / "ICON_256.PNG").write_bytes(first)
        (images / "icon_64.png").write_bytes(second)
        self.assertEqual(self.broker.read_app_icon(root, "trim.media"), ("image/png", first))
        self.assertEqual(self.broker.read_app_icon(root, "trim.media", alternate=True), ("image/png", second))

    def test_docker_online_lookup_only_downloads_public_catalogue_matches_and_caches(self):
        calls = []
        data = b"RIFF\x08\x00\x00\x00WEBPtest"
        def fetch(path, limit):
            calls.append(path)
            if path.endswith("metadata.json"):
                return b'{"ceph": {"aliases": ["Ceph Storage"]}}'
            if path.endswith("index-consolidated.json"):
                return b'[["Secondary", "secondary", "N", "Y", "Y"]]'
            if path.endswith("/ceph.webp"):
                return data
            if path.endswith("/secondary.png"):
                return b"\x89PNG\r\n\x1a\nalternate format"
            return None

        icons = self.server.ContainerIcons(fetch)
        self.assertEqual(icons.resolve("ceph-storage"), (data, "image/webp"))
        self.assertEqual(icons.resolve("ceph-storage"), (data, "image/webp"))
        self.assertIn("/webp/ceph.webp", calls[-1])
        self.assertEqual(len(calls), 2)
        self.assertIsNone(icons.resolve("private-build-123"))
        self.assertIsNone(icons.resolve("private-build-123"))
        self.assertIsNone(icons.resolve("../wrong"))
        self.assertEqual(len(calls), 3)
        self.assertNotIn("private-build", " ".join(calls))
        self.assertEqual(icons.resolve("secondary")[1], "image/png")

    def test_plan_runs_only_steps_assigned_to_each_trigger_in_saved_order(self):
        self.plan.save({
            "name": "影音", "enabled": True,
            "triggers": [
                {"id": "day", "type": "weekly", "days": [0], "times": ["08:00", "09:00"]},
                {"id": "night", "type": "once", "date": "2026-12-07", "times": ["23:00"]},
            ],
            "steps": [
                {"kind": "app", "target": "trim.media", "action": "start", "trigger_ids": ["day"]},
                {"kind": "container", "target": "media", "action": "stop", "trigger_ids": ["night"]},
                {"kind": "container", "target": "media", "action": "pull", "trigger_ids": ["night"]},
                {"kind": "container", "target": "media", "action": "rebuild", "trigger_ids": ["night"]},
            ],
        }, "1000")
        seen = []
        def execute(kind, action, target):
            seen.append((kind, action, target))
            return action != "pull", action
        for hour in (8, 9, 23, 23):
            self.plan.tick(dt.datetime(2026, 12, 7, hour).astimezone())
            self.plan.run_one(execute)
        self.assertEqual([command[1] for command in seen], ["start", "start", "stop", "pull"])
        states = [step["state"] for step in self.plan.snapshot()["runs"][0]["results"]]
        self.assertEqual(states, ["success", "failure", "skipped"])

    def test_matching_rules_coalesce_and_busy_plan_skips_the_next_event(self):
        self.plan.save({
            "name": "影音", "enabled": True,
            "triggers": [
                {"id": "monthly", "type": "monthly", "days": [7, 31], "times": ["08:00", "09:00"]},
                {"id": "interval", "type": "interval", "minutes": 1},
            ],
            "steps": [{"kind": "app", "target": "trim.media", "action": "start", "trigger_ids": []}],
        }, "1000")
        self.plan.tick(dt.datetime(2026, 12, 7, 8).astimezone())
        self.plan.tick(dt.datetime(2026, 12, 7, 8, 1).astimezone())
        runs = self.plan.snapshot()["runs"]
        self.assertEqual([(run["state"], len(run["results"])) for run in runs], [("skipped", 1), ("queued", 1)])

    def test_one_daily_rule_can_start_at_noon_and_stop_at_night(self):
        target = {"kind": "app", "target": "trim.media"}
        draft = {
            "name": "白天运行", "enabled": True,
            "triggers": [{"id": "daily", "type": "weekly", "days": list(range(7)),
                          "times": ["22:00", "12:00"], "time_ids": ["night", "noon"]}],
            "steps": [
                target | {"action": "start", "trigger_ids": ["noon"]},
                target | {"action": "stop", "trigger_ids": ["night"]},
            ],
        }
        task_id = self.plan.save(draft, "1000")
        plan = self.server.Plan(self.db)
        trigger = plan.snapshot()["tasks"][0]["triggers"][0]
        self.assertEqual(list(zip(trigger["times"], trigger["time_ids"])), [("12:00", "noon"), ("22:00", "night")])
        actions = []

        def execute(kind, action, target):
            actions.append((kind, action, target))
            return True, ""

        for hour in (12, 22):
            plan.tick(dt.datetime(2026, 12, 7, hour).astimezone())
            self.assertTrue(plan.run_one(execute))
            self.assertFalse(plan.run_one(execute))
        plan.manual(task_id, "1000", "night")
        plan.run_one(execute)
        self.assertEqual(actions, [
            ("app", "start", "trim.media"), ("app", "stop", "trim.media"), ("app", "stop", "trim.media"),
        ])
        with self.assertRaisesRegex(ValueError, "22:00"):
            self.plan.save(draft | {"steps": draft["steps"][:1]}, "1000")

    def test_upgrade_converts_an_original_single_action_row(self):
        task_id = self.plan.save(self.data, "1000")
        with self.plan.connection() as db:
            db.execute("ALTER TABLE tasks DROP COLUMN workflow")
            db.execute("ALTER TABLE runs DROP COLUMN results")
        plan = self.server.Plan(self.db)
        task = plan.snapshot()["tasks"][0]
        self.assertEqual(task["triggers"][0]["times"], [self.data["time"]])
        self.assertEqual(task["triggers"][0]["days"], self.data["days"])
        self.assertEqual(task["steps"], [{
            "kind": "container", "target": "backup", "action": "stop", "trigger_ids": [],
        }])
        plan.manual(task_id, "1000")
        self.assertTrue(plan.run_one(lambda *args: (args == ("container", "stop", "backup"), "")))
        self.assertEqual(plan.snapshot()["runs"][0]["state"], "success")

    def test_disabled_steps_keep_their_schedule_but_do_not_run_until_reenabled(self):
        step = {"kind": "app", "target": "trim.media"}
        draft = {
            "name": "启停", "enabled": True,
            "triggers": [{"id": "daily", "type": "weekly", "days": list(range(7)),
                          "times": ["12:00", "22:00"], "time_ids": ["noon", "night"]}],
            "steps": [
                step | {"action": "start", "trigger_ids": ["noon"]},
                step | {"action": "stop", "trigger_ids": ["night"], "enabled": False},
            ],
        }
        task_id = self.plan.save(draft, "1000")
        plan = self.server.Plan(self.db)
        self.assertIs(plan.snapshot()["tasks"][0]["steps"][1]["enabled"], False)
        before = dt.datetime(2026, 12, 7, 21, 55).astimezone()
        self.assertTrue(self.server.next_scheduled(plan.tasks[0], before, set()).startswith("2026-12-08T12:00"))
        plan.tick(before.replace(hour=22, minute=0))
        self.assertEqual(plan.snapshot()["runs"], [])
        with self.assertRaisesRegex(ValueError, "没有已启用"):
            plan.manual(task_id, "1000", "night")

        seen = []
        def execute(kind, action, target):
            seen.append((kind, action, target))
            return True, "OK"

        plan.manual(task_id, "1000")
        self.assertTrue(plan.run_one(execute))
        draft["steps"][1]["enabled"] = True
        plan.save(draft, "1000", task_id)
        plan.tick(before.replace(hour=22, minute=0))
        self.assertTrue(plan.run_one(execute))
        self.assertEqual(seen, [("app", "start", "trim.media"), ("app", "stop", "trim.media")])

        for item in draft["steps"]:
            item["enabled"] = False
        plan.save(draft, "1000", task_id)
        self.assertIsNone(plan.snapshot()["tasks"][0]["next_run"])
        with self.assertRaisesRegex(ValueError, "没有已启用"):
            plan.manual(task_id, "1000")

    def test_container_pull_uses_image_from_inspect(self):
        inspect = {"Config": {"Image": "example.test/my/image:stable"}, "Id": "a" * 64, "State": {"Running": False}}
        responses = [
            subprocess.CompletedProcess([], 0, json.dumps(inspect), ""),
            subprocess.CompletedProcess([], 0, "Downloaded newer image", ""),
        ]
        with patch.object(self.broker.subprocess, "run", side_effect=responses) as run:
            reply = self.broker.execute({"kind": "container", "action": "pull", "target": "backup"})
        self.assertTrue(reply["ok"])
        self.assertEqual(run.call_args.args[0][-4:], ["image", "pull", "--", "example.test/my/image:stable"])

    def test_container_update_keeps_running_container_when_image_matches(self):
        image = "sha256:" + "a" * 64
        container = {"Config": {"Image": "example.test/app:stable"}, "Image": image,
                     "Id": "original", "State": {"Running": True}}
        responses = [subprocess.CompletedProcess([], 0, json.dumps(container), ""),
                     subprocess.CompletedProcess([], 0, "fetched", ""),
                     subprocess.CompletedProcess([], 0, image, ""),
                     subprocess.CompletedProcess([], 0, json.dumps(container), "")]
        with patch.object(self.broker.subprocess, "run", side_effect=responses) as run:
            reply = self.broker.execute({"kind": "container", "action": "update", "target": "test-app"})
        self.assertTrue(reply["ok"])
        self.assertIn("无需重建", reply["message"])
        self.assertEqual(run.call_count, 4)

    def test_container_update_verifies_the_recreated_service_uses_pulled_image(self):
        path = Path(self.tmp.name) / "compose.yaml"
        path.touch()
        project = "test"
        service = "app"
        target = "test-app-1"
        ref = "example.test/app:stable"
        old = "sha256:" + "a" * 64
        new = "sha256:" + "b" * 64
        prefix = "com.docker.compose."
        labels = {prefix + "project": project, prefix + "service": service,
                  prefix + "project.working_dir": str(path.parent), prefix + "project.config_files": str(path)}
        compose = {"services": {service: {"image": ref}}}
        for running in (False, True):
            with self.subTest(running=running):
                container = {"Config": {"Image": ref, "Labels": labels}, "Image": old,
                             "Id": "original", "State": {"Running": running}}
                values = [json.dumps(container), "pulled", new, json.dumps(container), "original",
                          json.dumps(compose), new, "recreated",
                          json.dumps(container | {"Id": "recreated", "Image": new})]
                responses = [subprocess.CompletedProcess([], 0, value, "") for value in values]
                with patch.object(self.broker.subprocess, "run", side_effect=responses) as run:
                    reply = self.broker.execute({"kind": "container", "action": "update", "target": target})
                self.assertTrue(reply["ok"])
                self.assertIn("容器实际使用：" + new, reply["message"])
                args = next(call.args[0] for call in run.call_args_list if "--force-recreate" in call.args[0])
                self.assertIn("--force-recreate", args)
                self.assertIn("--no-deps", args)
                self.assertEqual("--no-start" in args, not running)
                self.assertEqual(args[-1], service)

        def attempt(current, tag, rebuilt=None):
            values = ["pulled", new, json.dumps(current), current["Id"], json.dumps(compose), tag]
            if rebuilt:
                values.extend(["recreated", json.dumps(rebuilt)])
            return values

        still_old = container | {"Id": "recreated-with-old-image"}
        with_new = still_old | {"Id": "recreated-with-new-image", "Image": new}
        values = [json.dumps(container), *attempt(container, old), *attempt(container, new, still_old),
                  *attempt(still_old, new, with_new)]
        responses = [subprocess.CompletedProcess([], 0, value, "") for value in values]
        with patch.object(self.broker.subprocess, "run", side_effect=responses):
            reply = self.broker.execute({"kind": "container", "action": "update", "target": target})
        self.assertTrue(reply["ok"])
        self.assertIn("自动重试 2 次", reply["message"])
        self.assertIn("容器实际使用：" + new, reply["message"])

        values = [json.dumps(container), *attempt(container, old) * 3]
        responses = [subprocess.CompletedProcess([], 0, value, "") for value in values]
        with patch.object(self.broker.subprocess, "run", side_effect=responses) as run:
            reply = self.broker.execute({"kind": "container", "action": "update", "target": target})
        self.assertFalse(reply["ok"])
        self.assertIn("自动重试后仍未换成新镜像", reply["message"])
        self.assertFalse(any("--force-recreate" in call.args[0] for call in run.call_args_list))

    def test_failed_pull_does_not_stop_or_recreate_the_container(self):
        image = "sha256:" + "a" * 64
        container = {"Config": {"Image": "example.test/app:stable"}, "Image": image, "Id": "original"}
        responses = [subprocess.CompletedProcess([], 0, json.dumps(container), ""),
                     subprocess.CompletedProcess([], 1, "", "registry unavailable")]
        with patch.object(self.broker.subprocess, "run", side_effect=responses) as run:
            reply = self.broker.execute({"kind": "container", "action": "update", "target": "test-app"})
        self.assertFalse(reply["ok"])
        self.assertEqual(run.call_count, 2)

    def test_upgrade_ignores_legacy_notification_settings_and_records_failures(self):
        task_id = self.plan.save(self.data, "1000")
        with self.plan.connection() as db:
            db.execute("CREATE TABLE notification_settings (id INTEGER PRIMARY KEY, url TEXT, secret TEXT)")
            db.execute("INSERT INTO notification_settings VALUES (1, ?, '')", ("https://example.test/old",))
        plan = self.server.Plan(self.db)
        plan.manual(task_id, "1000")
        self.assertTrue(plan.run_one(lambda *_: (False, "operation failed")))
        self.assertEqual(plan.snapshot()["runs"][0]["state"], "failure")
        self.assertEqual(plan.snapshot()["runs"][0]["message"], "operation failed")

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "Linux symlink check")
    def test_icon_file_symlinks_are_not_served(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.media"
        package.mkdir(parents=True)
        (package / "manifest").write_text("appname=trim.media\n", encoding="utf-8")
        unrelated = Path(self.tmp.name) / "private.png"
        unrelated.write_bytes(b"\x89PNG\r\n\x1a\nsample")
        (package / "ICON.PNG").symlink_to(unrelated)
        with patch.object(self.broker, "APP_ROOT", root):
            self.assertFalse(self.broker.execute({"kind": "app", "action": "icon", "target": "trim.media"})["ok"])


if __name__ == "__main__":
    unittest.main()
