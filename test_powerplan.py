import datetime as dt
import base64
import importlib.util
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
        self.local_apps = load("fnos_apps_fixture", "app/fnos_apps.py")
        self.db = Path(self.tmp.name) / "data.sqlite3"
        self.plan = self.server.Plan(self.db)
        self.data = dict(name="关闭备份", kind="app", target="backup", action="stop",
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
        self.assertEqual(seen, [("app", "stop", "backup")])
        self.assertEqual(resumed.snapshot()["runs"][0]["state"], "success")

    def test_ikuai_schedules_an_existing_rule_and_verifies_its_state(self):
        from ikuai import Ikuai

        rule = {"id": 12, "tagname": "NAS", "lan_addr": "192.168.1.20", "lan_port": "5000",
                "wan_port": "8500", "interface": "wan1", "protocol": "tcp", "enabled": "yes"}

        def request(client, method, path, body=None):
            if method == "PATCH":
                self.assertEqual(path.rsplit("/", 1)[-1], "12")
                self.assertEqual(body, {"enabled": "no"})
                rule.update(body)
            return rule.copy() if path.endswith("/12") else [rule.copy()]

        with patch.object(Ikuai, "request", request):
            self.plan.configure_ikuai({"url": "https://192.168.1.1", "token": "fixture-token"})
            target, = self.plan.ikuai_targets()
            self.assertEqual(target["label"], "NAS")
            plan = self.server.Plan(self.db)
            self.assertNotIn("fixture-token", json.dumps(plan.ikuai_status()))
            plan.save(self.data | {"kind": "ikuai", "target": target["id"]}, "1000")
            plan.tick(dt.datetime(2026, 11, 30, 23, 5).astimezone())
            self.assertTrue(plan.run_one(plan.execute_step))
            self.assertEqual(rule["enabled"], "no")
            self.assertEqual(plan.snapshot()["runs"][0]["state"], "success")
            with patch.object(Ikuai, "request", return_value=rule.copy()) as remote:
                ok, message, _ = plan.execute_step("ikuai", "stop", target["id"])
                self.assertTrue(ok)
                self.assertIn("未重复", message)
                self.assertEqual([call.args[0] for call in remote.call_args_list], ["GET"])
            rule["lan_port"] = "5001"
            ok, message, _ = plan.execute_step("ikuai", "start", target["id"])
            self.assertFalse(ok)
            self.assertIn("已变化", message)
            self.assertEqual(rule["enabled"], "no")

    def test_ikuai_rejects_external_urls_and_checks_a_toggle_was_applied(self):
        from ikuai import Ikuai, endpoint

        for url in ("http://8.8.8.8", "http://127.0.0.1", "http://user@192.168.1.1",
                    "ftp://192.168.1.1", "http://192.168.1.1/api", "http://192.168.1.1?token=x"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                endpoint(url)
        self.assertEqual(endpoint("192.168.1.1:8080"), "http://192.168.1.1:8080")
        self.assertEqual(endpoint("http://[fd00::1]:80"), "http://[fd00::1]")
        router = Ikuai("http://192.168.1.1", "fixture-key")
        rule = {"id": 12, "tagname": "NAS", "lan_addr": "192.168.1.20", "enabled": "yes"}
        with patch.object(Ikuai, "request", side_effect=[rule, None, rule]) as remote:
            with self.assertRaisesRegex(ValueError, "未确认"):
                router.set_rule(router.target(rule)["id"], False)
            self.assertEqual([call.args[0] for call in remote.call_args_list], ["GET", "PATCH", "GET"])

    def test_execution_details_store_step_timing_exit_code_and_skip_reason(self):
        workflow = {"name": "两步", "enabled": True, "triggers": [], "steps": [
            {"kind": "app", "target": "backup", "action": "stop"},
            {"kind": "app", "target": "backup", "action": "start"},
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
        steps = [{"kind": "app", "target": "backup", "action": action, "trigger_ids": [key]}
                 for action, key in (("start", "noon"), ("stop", "night"))]
        data = {"name": "备份", "enabled": True, "resume_on_boot": True, "steps": steps,
                "triggers": [{"id": "daily", "type": "weekly", "days": list(range(7)),
                              "times": ["12:00", "22:00"], "time_ids": ["noon", "night"]}]}
        self.plan.save(data, "1000")
        when = dt.datetime(2026, 12, 7, 23).astimezone()
        self.plan.recover_on_boot("fixture-boot", when)
        seen = []
        self.assertTrue(self.plan.run_one(lambda *args: (seen.append(args) or True, "OK")))
        self.assertEqual(seen, [("app", "stop", "backup")])
        resumed = self.server.Plan(self.db)
        resumed.recover_on_boot("fixture-boot", when)
        self.assertFalse(resumed.run_one(lambda *args: (False, "duplicate")))

    def test_interval_preview_pages_without_repeating_time(self):
        self.plan.save({"name": "检查", "enabled": True, "triggers": [{"id": "i", "type": "interval", "minutes": 1}],
                        "steps": [{"kind": "app", "target": "demo", "action": "start"}]}, "1000")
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
            "steps": [{"kind": "app", "target": "old", "action": "stop"}],
        }]}

        def installed(kind):
            return {"ok": True, "items": [{"id": "new", "label": "新目标"}]}

        _, preview = inspect_backup(raw, installed)
        self.assertEqual(preview["missing"], [{"kind": "app", "target": "old"}])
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

    def test_native_app_cli_allows_only_actions_and_safe_targets(self):
        valid = dict(kind="app", action="stop", target="media-center")
        self.assertEqual(self.local_apps.command(valid), ["appcenter-cli", "stop", "media-center"])
        for request in [valid | {"target": "--help"}, valid | {"target": "a;id"},
                        valid | {"target": "fn-app-scheduler"}, valid | {"target": "python312"},
                        valid | {"action": "uninstall"}, valid | {"kind": "container"}]:
            with self.assertRaises(ValueError):
                self.local_apps.command(request)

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
        self.assertEqual(self.local_apps.installed_apps(root), [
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
        names = {app["id"]: app["label"] for app in self.local_apps.installed_apps(root)}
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
        with patch.object(self.local_apps.subprocess, "run", return_value=result):
            response = self.local_apps.execute(dict(kind="app", target="backup", action="stop"))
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
        with patch.object(self.local_apps, "APP_ROOT", root):
            self.assertTrue(self.local_apps.installed_apps(root)[0]["icon"])
            request = {"kind": "app", "action": "icon", "target": "trim.media"}
            reply = self.local_apps.execute(request)
            self.assertEqual(reply["type"], "image/png")
            self.assertEqual(base64.b64decode(reply["data"]), small)
            (package / "ICON.PNG").write_bytes(b"<svg></svg>")
            reply = self.local_apps.execute(request)
            self.assertEqual(reply["type"], "image/jpeg")
            self.assertEqual(base64.b64decode(reply["data"]), large)
            self.assertFalse(self.local_apps.execute(request | {"target": "../trim.media"})["ok"])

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
        self.assertTrue(self.local_apps.installed_apps(root)[0].get("icon"))
        self.assertEqual(self.local_apps.read_app_icon(root, "ikuai"), ("image/png", original))
        with patch.object(self.local_apps, "APP_ROOT", root):
            reply = self.local_apps.execute({"kind": "app", "action": "icon", "target": "ikuai"})
        self.assertEqual(base64.b64decode(reply["data"]), original)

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
        self.assertTrue(self.local_apps.installed_apps(root)[0]["icon"])
        self.assertEqual(self.local_apps.read_app_icon(root, "trim.media"), ("image/png", png))

        (package / "target" / "outside.png").write_bytes(png)
        entries = {"trim.media.Main": {"icon": "../outside.png"}}
        (ui / "config").write_text(json.dumps({".url": entries}), encoding="utf-8")
        self.assertNotIn("icon", self.local_apps.installed_apps(root)[0])
        self.assertIsNone(self.local_apps.read_app_icon(root, "trim.media"))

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
        self.assertTrue(self.local_apps.installed_apps(root)[0]["icon"])
        self.assertEqual(self.local_apps.read_app_icon(root, "code.editor"), ("image/png", png))

    def test_icon_finds_hyphenated_filename_when_desktop_configuration_is_missing(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "motrix"
        images = package / "target" / "ui" / "img"
        images.mkdir(parents=True)
        (package / "manifest").write_text("appname=motrix\n", encoding="utf-8")
        data = b"\x89PNG\r\n\x1a\nnative"
        (images / "Icon-64.PNG").write_bytes(data)
        self.assertEqual(self.local_apps.read_app_icon(root, "motrix"), ("image/png", data))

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
        self.assertEqual(self.local_apps.read_app_icon(root, "trim.text-editor"), ("image/png", desktop_icon))
        (ui / "images/icon_64.png").unlink()
        self.assertEqual(self.local_apps.read_app_icon(root, "trim.text-editor"), ("image/png", package_icon))

    def test_icon_can_use_the_fnos_apps_own_static_favicon(self):
        root = Path(self.tmp.name) / "apps"
        package = root / "trim.media"
        assets = package / "target/static/static"
        assets.mkdir(parents=True)
        (package / "manifest").write_text("appname=trim.media\n", encoding="utf-8")
        icon = b"\x89PNG\r\n\x1a\napplication favicon"
        (assets / "favicon.png").write_bytes(icon)
        self.assertEqual(self.local_apps.read_app_icon(root, "trim.media"), ("image/png", icon))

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
        with patch.object(self.local_apps, "SYSTEM_APP_CENTER", system_center, create=True):
            self.assertTrue(self.local_apps.installed_apps(root)[0]["icon"])
            self.assertEqual(self.local_apps.read_app_icon(root, "trim.photos"), ("image/svg+xml", icon))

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
        with patch.object(self.local_apps, "SYSTEM_APP_CENTER", system_center):
            self.assertTrue(self.local_apps.installed_apps(registration.parent)[0]["icon"])
            self.assertEqual(self.local_apps.read_app_icon(registration.parent, "trim.security"), ("image/png", data))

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
        self.assertEqual(self.local_apps.read_app_icon(root, "trim.media"), ("image/png", first))
        self.assertEqual(self.local_apps.read_app_icon(root, "trim.media", alternate=True), ("image/png", second))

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
                {"kind": "app", "target": "media", "action": "stop", "trigger_ids": ["night"]},
                {"kind": "app", "target": "photos", "action": "stop", "trigger_ids": ["night"]},
                {"kind": "app", "target": "media", "action": "start", "trigger_ids": ["night"]},
            ],
        }, "1000")
        seen = []
        def execute(kind, action, target):
            seen.append((kind, action, target))
            return target != "photos", action
        for hour in (8, 9, 23, 23):
            self.plan.tick(dt.datetime(2026, 12, 7, hour).astimezone())
            self.plan.run_one(execute)
        self.assertEqual([command[1] for command in seen], ["start", "start", "stop", "stop"])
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
            "kind": "app", "target": "backup", "action": "stop", "trigger_ids": [],
        }])
        plan.manual(task_id, "1000")
        self.assertTrue(plan.run_one(lambda *args: (args == ("app", "stop", "backup"), "")))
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
        with patch.object(self.local_apps, "APP_ROOT", root):
            self.assertFalse(self.local_apps.execute({"kind": "app", "action": "icon", "target": "trim.media"})["ok"])

    def test_legacy_docker_plan_is_paused_until_its_docker_step_is_disabled(self):
        when = dt.datetime(2026, 11, 30, 23, 5).astimezone()
        details = {
            "name": "旧容器计划", "enabled": True,
            "triggers": [{"id": "daily", "type": "weekly", "days": [0, 1, 2, 3, 4, 5, 6], "times": ["23:05"]}],
            "steps": [
                {"kind": "app", "action": "stop", "target": "trim.media"},
                {"kind": "container", "action": "update", "target": "backup"},
            ],
        }
        task_id = self.plan.save(details, "1000")
        task = self.plan.snapshot()["tasks"][0]
        self.assertTrue(task.get("blocked"))
        self.assertIsNone(task["next_run"])
        self.assertEqual(self.plan.preview(when - dt.timedelta(minutes=1), None)["events"], [])
        self.plan.tick(when)
        self.assertEqual(self.plan.snapshot()["runs"], [])
        with self.assertRaisesRegex(ValueError, "Docker"):
            self.plan.manual(task_id, "1000")
        details["steps"][1]["enabled"] = False
        self.plan.save(details, "1000", task_id)
        self.plan.tick(when)
        calls = []
        self.plan.run_one(lambda *args: (calls.append(args) or True, "OK"))
        self.assertEqual(calls, [("app", "stop", "trim.media")])


    def test_authorized_docker_resumes_existing_plan_and_resolves_current_id(self):
        from fnos_docker import Docker

        task_id = self.plan.save(self.data | {"kind": "container"}, "1000")
        self.assertTrue(self.plan.snapshot()["tasks"][0]["blocked"])
        calls = []
        state = "running"

        def cli(_, *parts, **options):
            nonlocal state
            calls.append(parts)
            if parts[:2] == ("login", "--authorize-only"):
                return {"authorization_pending": True, "authorization_url": "https://192.168.1.10:5667/signin"}
            if parts[0] == "login":
                return {"token_persisted": True, "refresh_token_persisted": True}
            if parts == ("app", "list"):
                raise ValueError("需要应用中心授权")
            if parts == ("docker", "container", "ls", "--all"):
                return {"items": [{"id": "a" * 64, "name": "backup", "state": state, "image": "redis:7"}]}
            if parts == ("docker", "container", "inspect", "a" * 64):
                return {"State": {"Status": state, "Running": state == "running"}}
            if parts == ("docker", "container", "stop", "a" * 64, "--yes"):
                state = "exited"
                return {"result": "succ"}
            self.fail(parts)

        with patch.object(Docker, "run", cli), patch.object(self.server, "local_address", return_value=("192.168.1.10", 5667)):
            self.plan.configure_docker("begin", {"url": "https://192.168.1.10:5667"}, owner="1000")
            with self.assertRaisesRegex(ValueError, "重新生成"):
                self.plan.configure_docker("confirm", {"code": "fixture-code"}, owner="1001")
            self.plan.configure_docker("confirm", {"code": "fixture-code"}, owner="1000")
            plan = self.server.Plan(self.db)
            self.assertFalse(plan.snapshot()["tasks"][0]["blocked"])
            when = dt.datetime(2026, 11, 30, 23, 5).astimezone()
            plan.tick(when)
            self.assertTrue(plan.run_one(plan.execute_step))
            self.assertEqual(plan.snapshot()["runs"][0]["state"], "success")
            self.assertEqual(plan.snapshot()["tasks"][0]["id"], task_id)
        self.assertIn(("docker", "container", "stop", "a" * 64, "--yes"), calls)


    def test_appcenter_rpc_denial_uses_authorized_fn_os_cli(self):
        denied = {"ok": False, "message": "unix /run/trim_app_cgi/rpcbroker: connect: permission denied", "exit_code": 2}
        with patch.object(self.server, "execute_app", return_value=denied), \
                patch.object(self.plan, "docker_connection", return_value={
                    "url": "https://192.168.1.10:5667", "tls_insecure": True}), \
                patch.object(self.plan.docker, "run", side_effect=[{"appName": "media", "status": "running"}, None]) as cli:
            self.assertTrue(self.plan.execute_step("app", "stop", "media")[0])
            self.assertEqual(cli.call_args_list[0].args, ("app", "status", "media"))
            cli.assert_called_with("app", "stop", "media", "--yes",
                                   address="https://192.168.1.10:5667", tls_insecure=True,
                                   timeout=180, json_output=False)

    def test_qbt_stop_does_not_force_after_timeout(self):
        import qbt_shutdown
        docker = self.plan.docker
        name = "qBittorrent"
        for state in ("running", "stopped"):
            with patch.object(qbt_shutdown, "shutdown", side_effect=ValueError("等待超时")) as shutdown, \
                    patch.object(docker, "run", return_value={"appName": name, "status": state}) as cli:
                if state == "running":
                    with self.assertRaisesRegex(ValueError, "等待超时"):
                        docker.execute_app("", True, "stop", name)
                    shutdown.assert_called_once()
                else:
                    self.assertIn("未重复", docker.execute_app("", True, "stop", name))
                    shutdown.assert_not_called()
                cli.assert_called_once_with("app", "status", name, address="", tls_insecure=True)
        with patch.object(qbt_shutdown, "shutdown", side_effect=ValueError("等待超时")), \
                patch.object(self.local_apps, "run_command", return_value={"ok": True, "message": "running"}) as cli:
            reply = self.local_apps.execute({"kind": "app", "target": name, "action": "stop"})
            self.assertFalse(reply["ok"])
            cli.assert_called_once_with(["appcenter-cli", "status", name])

    def test_qbt_syncs_stale_started_flag_only_after_exit(self):
        name = "qBittorrent"
        events = []
        states = iter(["running", "start", "stopped"])

        def run(*args, **kwargs):
            events.append(args[1])
            if args[1] == "status":
                return {"appName": name, "status": next(states)}

        with patch("qbt_shutdown.shutdown", side_effect=lambda _: events.append("exit") or "已退出"), \
                patch("qbt_shutdown.ensure_exited", side_effect=lambda _: events.append("check")), \
                patch.object(self.plan.docker, "run", side_effect=run):
            self.assertIn("已确认停止", self.plan.docker.execute_app("", True, "stop", name))
        self.assertEqual(events, ["status", "exit", "status", "check", "stop", "status", "check"])

    def test_qbt_never_stops_replacement_or_already_stopped_process(self):
        for state in ("running", "stopped"):
            with patch("qbt_shutdown.shutdown", return_value="已退出"), \
                    patch("qbt_shutdown.ensure_exited") as check, \
                    patch.object(self.local_apps, "run_command", side_effect=[
                        {"ok": True, "message": "running"}, {"ok": True, "message": state}]) as cli:
                if state == "running":
                    check.side_effect = ValueError("检测到新实例")
                reply = self.local_apps.execute({"kind": "app", "target": "qBittorrent", "action": "stop"})
                self.assertEqual(reply["ok"], state == "stopped")
                self.assertEqual([call.args[0][1] for call in cli.call_args_list], ["status", "status"])

    def test_qbt_web_request_stays_local_and_validates_version(self):
        import qbt_shutdown
        with patch("qbt_shutdown.http.client.HTTPConnection") as connection:
            response = connection.return_value.getresponse.return_value.__enter__.return_value
            for status, body in ((403, b""), (302, b""), (200, b"<html>")):
                response.status, response.read.return_value = status, body
                with self.assertRaises(ValueError):
                    qbt_shutdown.web_request(8085)
            response.read.return_value = b"v5.3.1"
            qbt_shutdown.web_request(8085)
            qbt_shutdown.web_request(8085, shutdown=True)
            connection.assert_called_with("127.0.0.1", 8085, timeout=5)
            self.assertEqual(connection.return_value.request.call_args.args, ("POST", "/api/v2/app/shutdown"))

    def test_qbt_waits_for_process_exit_not_just_web_response(self):
        import qbt_shutdown
        package = Path(self.tmp.name)
        (package / "var").mkdir()
        (package / "var" / "app.pid").write_bytes(b"1234\n")
        with patch("qbt_shutdown.os.pidfd_open", create=True, return_value=99), \
                patch("qbt_shutdown.os.close") as close, \
                patch("qbt_shutdown.select.poll", create=True) as poll, \
                patch("qbt_shutdown.select.POLLIN", create=True, new=1), \
                patch("qbt_shutdown.process_port", return_value=8085) as port, \
                patch("qbt_shutdown.web_request") as request:
            wait = poll.return_value.poll
            wait.side_effect = [[], [(99, 1)]]
            self.assertIn("退出", qbt_shutdown.shutdown(package))
            request.assert_called_with(8085, shutdown=True)
            wait.assert_called_with(qbt_shutdown.EXIT_TIMEOUT * 1000)
            close.assert_called_once_with(99)
            wait.side_effect = [[], []]
            with self.assertRaisesRegex(ValueError, "未强制结束"):
                qbt_shutdown.shutdown(package)
            wait.side_effect = [[], [(99, 1)]]
            request.side_effect = [None, ConnectionResetError()]
            self.assertIn("退出", qbt_shutdown.shutdown(package))
            request.reset_mock(side_effect=True)
            wait.side_effect = [[]]
            port.side_effect = [8085, 8086]
            with self.assertRaisesRegex(ValueError, "实例已变化"):
                qbt_shutdown.shutdown(package)
            request.assert_called_once_with(8085)

    def test_qbt_old_release_keeps_normal_start(self):
        with patch.object(self.plan, "docker_connection", return_value={
                "url": "https://192.168.1.10:5667", "tls_insecure": True, "app_center": True}), \
                patch.object(self.plan.docker, "run", side_effect=[{"appName": "qBittorrent", "status": "stopped"}, None]) as cli:
            self.assertTrue(self.plan.execute_step("app", "start", "qBittorrent")[0])
            self.assertEqual(cli.call_count, 2)
            cli.assert_called_with("app", "start", "qBittorrent", "--yes",
                                   address="https://192.168.1.10:5667", tls_insecure=True,
                                   timeout=180, json_output=False)

    def test_qbt_start_dependency_diagnostic(self):
        from fnos_docker import AppStartDependencyError
        error = "Error: app-center start has dependency app changes that require App Center UI"
        with patch("fnos_docker.Path.is_file", return_value=True), patch("fnos_docker.subprocess.run",
                return_value=subprocess.CompletedProcess([], 1, "", error)):
            with self.assertRaisesRegex(AppStartDependencyError, "应用依赖"):
                self.plan.docker.run("app", "start", "qBittorrent", "--yes", json_output=False)

    def test_app_preflight_already_done_and_unknown_status(self):
        for action, state in (("start", "running"), ("stop", "stopped"), ("stop", "starting"), ("start", None)):
            with self.subTest(action=action, state=state):
                with patch.object(self.plan.docker, "run", return_value={"appName": "media", "status": state}) as cli:
                    if state in ("running", "stopped"):
                        self.assertIn("未重复", self.plan.docker.execute_app("", True, action, "media"))
                    else:
                        with self.assertRaises(ValueError):
                            self.plan.docker.execute_app("", True, action, "media")
                    self.assertEqual([call.args for call in cli.call_args_list], [("app", "status", "media")])
                result = subprocess.CompletedProcess([], 0, state or "", "")
                with patch.object(self.local_apps.subprocess, "run", return_value=result) as local:
                    reply = self.local_apps.execute(dict(kind="app", target="media", action=action))
                    self.assertEqual(reply["ok"], state in ("running", "stopped"))
                    self.assertEqual(local.call_count, 1)
                    self.assertEqual(local.call_args.args[0], ["appcenter-cli", "status", "media"])

    def test_app_already_running_does_not_block_next_step(self):
        task_id = self.plan.save({"name": "启动服务", "enabled": True, "triggers": [], "steps": [
            {"kind": "app", "target": name, "action": "start"} for name in ("media", "backup")
        ]}, "1000")
        self.plan.manual(task_id, "1000")
        connection = {"app_center": True, "url": "", "tls_insecure": False}
        responses = [{"appName": "media", "status": "running"}, {"appName": "backup", "status": "stopped"}, None]
        with patch.object(self.plan, "docker_connection", return_value=connection), \
                patch.object(self.plan.docker, "run", side_effect=responses) as cli:
            self.assertTrue(self.plan.run_one(self.plan.execute_step))
        self.assertEqual([call.args for call in cli.call_args_list], [
            ("app", "status", "media"), ("app", "status", "backup"), ("app", "start", "backup", "--yes")])
        run = self.plan.snapshot()["runs"][0]
        self.assertEqual(run["state"], "success")
        self.assertIn("未重复", run["results"][0]["message"])

    @patch("fnos_docker.Docker._start_request")
    def test_app_compat_confirms_dependency_chain_and_target(self, request):
        from fnos_docker import AppStartDependencyError
        docker = self.plan.docker
        for name, runtime in (("qBittorrent", "python312"), ("notes", "nodejs_v22")):
            app = {"appName": name, "status": "stopped", "dependencyAppNames": [runtime],
                   "control": {"isStartStop": True}, "version": "1"}
            dep = {"appName": runtime, "version": "1", "status": "nostart", "control": {"isStartStop": False}}
            check = {"appName": runtime, "isInstalled": True, "isMatch": True, "installedAppInfo": dep}
            report = {"isSystemVersionMatch": True, "dependencyApps": [check]}
            request.return_value = report
            listing = {"list": [app, dep]}
            running = app | {"status": "running"}
            for response in (running, app | {"status": "starting"}, app | {"dependencyAppNames": ["other"]},
                             app | {"appName": "other"}, app | {"version": "2"}, app | {"control": {"isStartStop": False}}):
                request.reset_mock()
                with patch.object(docker, "run", side_effect=[app, AppStartDependencyError(), listing, response]) as cli:
                    if response == running:
                        self.assertIn("未重复", docker.execute_app("", True, "start", name))
                    else:
                        with self.assertRaises(ValueError):
                            docker.execute_app("", True, "start", name)
                    self.assertEqual(cli.call_count, 4)
                    request.assert_called_once_with(name, submit=False, address="", tls_insecure=True)
            request.reset_mock()
            with patch.object(docker, "run", side_effect=[app, AppStartDependencyError(), listing, app, running]) as cli:
                self.assertIn("已直接启动", docker.execute_app("", True, "start", name))
                self.assertEqual([call.args for call in cli.call_args_list], [
                    ("app", "status", name), ("app", "start", name, "--yes"), ("app", "list"),
                    ("app", "status", name), ("app", "status", name)])
                self.assertEqual([(call.args, call.kwargs["submit"]) for call in request.call_args_list],
                                 [((name,), False), ((name,), True)])
            for invalid in (None, report | {"isSystemVersionMatch": False}, report | {"dependencyApps": []},
                            *[report | {"dependencyApps": [check | change]} for change in (
                                {"isMatch": False}, {"isInstalled": False}, {"appName": "unexpected"},
                                {"installedAppInfo": dep | {"version": "2"}},
                                {"installedAppInfo": dep | {"status": "stopped"}})]):
                request.reset_mock()
                request.return_value = invalid
                with patch.object(docker, "run", side_effect=[app, AppStartDependencyError(), listing]), self.assertRaises(ValueError):
                    docker.execute_app("", True, "start", name)
                request.assert_called_once_with(name, submit=False, address="", tls_insecure=True)
            for unsafe in ([], [dep | {"status": "stopped"}], [dep | {"control": {"isStartStop": True}}],
                           [dep | {"dependencyAppNames": [name]}], [dep | {"dependencyAppNames": ["missing"]}]):
                with patch.object(docker, "run", side_effect=[app, AppStartDependencyError(), {"list": [app, *unsafe]}]) as cli:
                    with self.assertRaises(ValueError):
                        docker.execute_app("", True, "start", name)
                    self.assertEqual(cli.call_count, 3)
            service = {"appName": "service", "status": "running", "dependencyAppNames": [runtime]}
            docker.check_dependencies(name, {name: app | {"dependencyAppNames": [runtime, "service"]},
                                             runtime: dep, "service": service})

    def test_app_direct_start_only_uses_matching_local_session(self):
        docker = self.plan.docker
        session = {"host": "192.168.1.10", "port": 5667, "scheme": "https", "accessToken": "fixture",
                   "oauthScope": "trim.appcenter.all", "tls_insecure": False}
        options = {"address": "https://192.168.1.10:5667", "tls_insecure": False}
        with patch("fnos_docker.local_address", return_value=(session["host"], session["port"])), \
                patch("fnos_docker.Path.read_bytes") as read, patch("fnos_docker.http.client.HTTPSConnection") as https:
            for change in ({"host": "192.168.1.20"}, {"port": 443}, {"scheme": "http"}, {"tls_insecure": True},
                           {"oauthScope": "trim.docker.all"}, {"accessToken": ""}):
                read.return_value = json.dumps(session | change).encode()
                with self.assertRaises(ValueError):
                    docker._start_request("example", submit=True, **options)
            https.assert_not_called()
            read.return_value = json.dumps(session).encode()
            response = https.return_value.getresponse.return_value.__enter__.return_value
            response.status = 200
            response.read.return_value = b'{"code":0,"data":{}}'
            for submit, suffix in ((False, "check"), (True, "start")):
                docker._start_request("example", submit=submit, **options)
                call = https.return_value.request.call_args
                self.assertEqual(call.args, ("POST", "/ogh/ac/h/app-center/v1/start/" + suffix))
                self.assertEqual(json.loads(call.kwargs["body"])["appName"], "example")
            for status, body in ((403, b""), (302, b""), (200, b"{}"), (200, b'{"code":10500}'), (200, b"invalid")):
                response.status, response.read.return_value = status, body
                with self.assertRaises(ValueError):
                    docker._start_request("example", submit=True, **options)

    def test_target_states_reads_only_planned_targets(self):
        self.plan.save(self.data, "1000")
        with patch.object(self.plan, "docker_connection", return_value={"url": "", "tls_insecure": True}), \
                patch.object(self.plan.docker, "run", return_value={"list": [
                    {"appName": "backup", "name": "备份", "status": "running"},
                    {"appName": "other", "status": "stopped"}]}) as cli:
            self.assertEqual(self.plan.target_states("app"), [{"id": "backup", "label": "备份", "state": "running"}])
            self.assertEqual(self.plan.target_states("container"), [])
            self.assertEqual(cli.call_count, 1)

    def test_container_preflight_and_actual_state(self):
        docker = self.plan.docker
        row = {"id": "backup", "label": "backup", "state": "error", "container_id": "a"*64}
        with patch.object(docker, "targets", return_value=[row]), patch.object(docker, "run") as cli:
            for action, state in (("start", "running"), ("stop", "exited"), ("stop", "created"), ("start", "restarting")):
                with patch.object(docker, "inspect_container", return_value={"State": {"Status": state}}):
                    self.assertEqual(docker.container_states({"backup"}, {})[0]["state"], state)
                    if state == "restarting":
                        with self.assertRaises(ValueError):
                            docker.execute("", True, action, "backup")
                    else:
                        self.assertIn("未重复", docker.execute("", True, action, "backup"))
            cli.assert_not_called()

    def test_ikuai_https_certificate_option_survives_restart_and_reuses_key(self):
        from ikuai import Ikuai
        with patch.object(Ikuai, "rules_page", return_value=([], 0)):
            self.plan.configure_ikuai({"url": "https://192.168.1.1", "token": "fixture-token"})
            self.plan.configure_ikuai({"url": "https://192.168.1.1", "tls_insecure": True})
        saved = self.server.Plan(self.db)
        self.assertTrue(saved.ikuai_status()["tls_insecure"])
        self.assertEqual(saved.ikuai.token, "fixture-token")
        self.assertNotIn("fixture-token", str(saved.ikuai_status()))

    def test_moviepilot_stop_reads_state_after_plain_text_command_output(self):
        from fnos_docker import Docker
        docker = Docker(Path(self.tmp.name) / "cli")
        container_id = "a" * 64
        row = {"id": container_id, "name": "moviepilot", "state": "running"}
        def run(args, **_):
            if args[-4:] == ["docker", "container", "ls", "--all"]:
                return subprocess.CompletedProcess(args, 0, json.dumps({"data": [row]}), "")
            if args[-4:] == ["docker", "container", "inspect", container_id]:
                return subprocess.CompletedProcess(args, 0, json.dumps({"State": {"Status": row["state"]}}), "")
            self.assertEqual(args[-5:], ["docker", "container", "stop", container_id, "--yes"])
            row["state"] = "exited"
            return subprocess.CompletedProcess(args, 0, "container stopped\n", "")
        from fnos_docker import Path as CliPath
        with patch.object(CliPath, "is_file", return_value=True), patch("fnos_docker.local_address",
                return_value=("192.168.1.10", 5667)), patch("fnos_docker.subprocess.run", side_effect=run):
            result = docker.execute("https://192.168.1.10:5667", True, "stop", "moviepilot")
        self.assertIn("已读回确认", result)

    def test_docker_stop_waits_for_slow_container_even_if_list_stays_stale(self):
        from fnos_docker import Docker

        docker = Docker(Path(self.tmp.name) / "cli")
        container_id = "b" * 64
        address = "https://192.168.1.10:5667"
        elapsed = 0
        stopped_at = None
        submitted = 0

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        def cli(*parts, **kwargs):
            nonlocal stopped_at, submitted
            if parts == ("docker", "container", "ls", "--all"):
                return {"data": [{"id": container_id, "name": "ops-platform-kafka", "state": "running"}]}
            if parts == ("docker", "container", "inspect", container_id):
                running = stopped_at is None or elapsed < stopped_at
                return {"data": {"rsp": {"State": {"Running": running, "Status": "running" if running else "exited"}}}}
            self.assertEqual(parts, ("docker", "container", "stop", container_id, "--yes"))
            submitted += 1
            stopped_at = elapsed + 12

        with patch.object(docker, "run", side_effect=cli), patch("fnos_docker.time.monotonic", side_effect=lambda: elapsed), \
                patch("fnos_docker.time.sleep", side_effect=sleep):
            message = docker.execute(address, False, "stop", "ops-platform-kafka")
        self.assertIn("已停止", message)
        self.assertEqual(submitted, 1)
        self.assertGreaterEqual(elapsed, 12)

    def test_docker_stop_reports_current_state_when_container_does_not_exit(self):
        from fnos_docker import Docker

        docker = Docker(Path(self.tmp.name) / "cli")
        elapsed = 0

        def sleep(seconds):
            nonlocal elapsed
            elapsed += seconds

        with patch.object(docker, "inspect_container", return_value={"State": {"Running": True}}), \
                patch("fnos_docker.time.monotonic", side_effect=lambda: elapsed), \
                patch("fnos_docker.time.sleep", side_effect=sleep):
            with self.assertRaisesRegex(ValueError, "60 秒内未确认.*运行中"):
                docker.confirm_state("b" * 64, {}, {"exited"}, "running")
        self.assertEqual(elapsed, 60)


    def test_ikuai_checks_id_in_wrapped_detail_before_and_after_update(self):
        from ikuai import Ikuai

        router = Ikuai("https://192.168.1.1", "fixture-token")
        rule = {"id": 11, "tagname": "测试规则", "interface": "wan1", "protocol": "tcp",
                "wan_port": "8111", "lan_addr": "192.168.1.20", "lan_port": "8111", "enabled": "yes"}
        target = router.target(rule)["id"]
        wrapped = {"data": [rule], "total": 1}
        after = {"data": [dict(rule, enabled="no")], "total": 1}
        with patch.object(Ikuai, "request", side_effect=[wrapped, None, after]) as request:
            self.assertEqual(router.set_rule(target, False), "已停用 测试规则")
            self.assertEqual(request.call_args_list[1].args,
                             ("PATCH", "/api/v4.0/network/dnat/rules/11", {"enabled": "no"}))
        mislabeled = {"data": [dict(rule, id=10)], "total": 1}
        with patch.object(Ikuai, "request", return_value=mislabeled) as request:
            with self.assertRaisesRegex(ValueError, "重新选择规则"):
                router.set_rule(target, False)
            self.assertEqual(request.call_count, 1)


if __name__ == "__main__":
    unittest.main()
