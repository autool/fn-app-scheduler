"""校验计划，并按 NAS 本地时间计算触发规则。"""

import datetime as dt
import heapq
import re
from itertools import count, groupby

from ikuai import TARGET_ID as IKUAI_TARGET

TARGET = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,127}")
CLOCK = re.compile(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]")


def valid_days(values, first, last):
    if (not isinstance(values, list) or not 1 <= len(values) <= last - first + 1
            or any(type(day) is not int or not first <= day <= last for day in values)):
        raise ValueError("请选择执行日")
    return sorted(set(values))


def validate_trigger(raw):
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not TARGET.fullmatch(raw["id"]):
        raise ValueError("执行时间标识无效")
    mode = raw.get("type")
    entry = {"id": raw["id"], "type": mode}
    if mode == "interval":
        minutes = raw.get("minutes")
        if type(minutes) is not int or not 1 <= minutes <= 10080:
            raise ValueError("间隔应为 1 至 10080 分钟")
        return entry | {"minutes": minutes}
    times = raw.get("times")
    if (not isinstance(times, list) or not 1 <= len(times) <= 12
            or any(not isinstance(clock, str) or not CLOCK.fullmatch(clock) for clock in times)):
        raise ValueError("每条规则请选择 1 至 12 个有效时间")
    time_ids = raw.get("time_ids")
    if time_ids is None:
        entry["times"] = sorted(set(times))
    else:
        if (not isinstance(time_ids, list) or len(time_ids) != len(times)
                or any(not isinstance(key, str) or not TARGET.fullmatch(key) for key in time_ids)):
            raise ValueError("规则内的时间标识无效")
        if len(set(times)) != len(times):
            raise ValueError("同一条规则里的时间不能重复")
        # 时间排序时同步移动标识，保证子任务仍然绑定原来的时间点。
        entry["times"], entry["time_ids"] = map(list, zip(*sorted(zip(times, time_ids))))
    if mode == "weekly":
        return entry | {"days": valid_days(raw.get("days"), 0, 6)}
    if mode == "monthly":
        return entry | {"days": valid_days(raw.get("days"), 1, 31)}
    if mode == "once":
        date = raw.get("date")
        if not isinstance(date, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise ValueError("请选择执行日期")
        try:
            day = dt.date.fromisoformat(date)
        except ValueError:
            raise ValueError("请选择有效的执行日期") from None
        if not 1970 <= day.year <= 9998:
            raise ValueError("请选择 1970 至 9998 年之间的日期")
        return entry | {"date": day.isoformat()}
    raise ValueError("请选择执行周期")


def validate_step(raw, trigger_ids):
    if not isinstance(raw, dict):
        raise ValueError("子任务格式无效")
    kind, target, action = (raw.get(key) for key in ("kind", "target", "action"))
    if kind not in ("app", "container", "ikuai"):
        raise ValueError("请选择目标类型")
    actions = ("start", "stop", "pull", "rebuild", "update") if kind == "container" else ("start", "stop")
    if action not in actions:
        raise ValueError("请选择有效的动作")
    if not isinstance(target, str) or not TARGET.fullmatch(target):
        raise ValueError("请从列表选择目标")
    if kind == "ikuai" and not IKUAI_TARGET.fullmatch(target):
        raise ValueError("请从列表选择爱快端口映射")
    if kind == "app" and target.lower() in ("fn-app-scheduler", "python312"):
        raise ValueError("此应用是调度器或其必需组件")
    enabled = raw.get("enabled", True)
    if type(enabled) is not bool:
        raise ValueError("子任务的启用状态无效")
    selected = raw.get("trigger_ids", [])
    if (not isinstance(selected, list) or len(selected) > len(trigger_ids)
            or any(not isinstance(key, str) or key not in trigger_ids for key in selected)):
        raise ValueError("子任务的执行时间已不存在")
    return {"kind": kind, "target": target, "action": action, "enabled": enabled,
            "trigger_ids": list(dict.fromkeys(selected))}


def validate_plan(data):
    name, enabled = data.get("name"), data.get("enabled")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise ValueError("任务名称应为 1 到 60 个字符")
    if type(enabled) is not bool:
        raise ValueError("启用状态无效")
    raw_triggers, raw_steps = data.get("triggers"), data.get("steps")
    if "triggers" not in data and "steps" not in data:
        raw_triggers = [{"id": "weekly", "type": "weekly", "days": data.get("days"), "times": [data.get("time")]}]
        # 旧格式的 enabled 控制计划，子任务仍可手动执行。
        raw_steps = [data | {"enabled": True}]
    if not isinstance(raw_triggers, list) or len(raw_triggers) > 12:
        raise ValueError("最多添加 12 条执行时间规则")
    if not isinstance(raw_steps, list) or not 1 <= len(raw_steps) <= 16:
        raise ValueError("请添加 1 至 16 个子任务")
    triggers = [validate_trigger(raw) for raw in raw_triggers]
    all_keys = [key for rule in triggers for key in (rule["id"], *rule.get("time_ids", []))]
    keys = set(all_keys)
    if len(keys) != len(all_keys):
        raise ValueError("执行时间标识重复")
    steps = [validate_step(raw, keys) for raw in raw_steps]
    for rule in triggers:
        if "time_ids" in rule:
            for clock, key in zip(rule["times"], rule["time_ids"]):
                if not selected_steps(steps, {rule["id"], key}, include_disabled=True):
                    raise ValueError(f"规则中的 {clock} 还没有分配子任务")
        elif not selected_steps(steps, {rule["id"]}, include_disabled=True):
            raise ValueError("每条执行规则至少要分配一个子任务")
    resume_on_boot = data.get("resume_on_boot", False)
    if type(resume_on_boot) is not bool:
        raise ValueError("开机恢复设置无效")
    workflow = {"triggers": triggers, "steps": steps, "resume_on_boot": resume_on_boot}
    if resume_on_boot and not daily_window(workflow):
        raise ValueError("开机恢复需要同一目标的每天启动和每天停止各一条")
    return name.strip(), enabled, workflow


def legacy_trigger(task):
    return {
        "id": "weekly", "type": "weekly", "times": [task["time"]],
        "days": [day for day in range(7) if task["days"] & (1 << day)],
    }


def legacy_workflow(task):
    return {
        "triggers": [legacy_trigger(task)],
        "steps": [{key: task[key] for key in ("kind", "target", "action")} | {"trigger_ids": []}],
    }


def selected_steps(steps, active=None, *, include_disabled=False):
    """选取本次执行的子任务。校验绑定时同时检查已停用的子任务。"""
    return [
        step for step in steps
        if (include_disabled or step.get("enabled", True))
        and (active is None or not step["trigger_ids"] or active.intersection(step["trigger_ids"]))
    ]


def manual_execution_keys(triggers, key):
    for rule in triggers:
        times = rule.get("time_ids", [])
        if rule["id"] == key:
            return {key, *times}
        if key in times:
            return {rule["id"], key}
    raise ValueError("找不到此执行时间")


def matches_date(trigger, date):
    mode = trigger["type"]
    if mode == "once":
        return trigger["date"] == date.isoformat()
    day = date.weekday() if mode == "weekly" else date.day
    return day in trigger["days"]


def matching_triggers(triggers, now):
    """返回命中的规则及其时间点，兼容依然绑定整条规则的子任务。"""
    clock = now.strftime("%H:%M")
    minute = int(now.timestamp()) // 60
    matched = set()
    for trigger in triggers:
        if trigger["type"] == "interval":
            if minute % trigger["minutes"] == 0:
                matched.add(trigger["id"])
        elif clock in trigger["times"] and matches_date(trigger, now.date()):
            matched.add(trigger["id"])
            if "time_ids" in trigger:
                matched.add(trigger["time_ids"][trigger["times"].index(clock)])
    return matched


def date_candidates(trigger, today):
    if trigger["type"] == "once":
        date = dt.date.fromisoformat(trigger["date"])
        if date >= today:
            yield date
        return
    # 跨过较短的月份，也能算到每月 29/30/31 日的下一次执行。
    horizon = 15 if trigger["type"] == "weekly" else 63
    for offset in range(horizon):
        date = today + dt.timedelta(days=offset)
        if matches_date(trigger, date):
            yield date


def local_slots(trigger, now):
    if trigger["type"] == "interval":
        minutes = trigger["minutes"]
        first = (int(now.timestamp()) // 60 // minutes + 1) * minutes
        for offset in count():
            yield dt.datetime.fromtimestamp((first + offset * minutes) * 60).astimezone()
        return
    times = [dt.time.fromisoformat(clock) for clock in trigger["times"]]
    for date in date_candidates(trigger, now.date()):
        candidates = set()
        for clock in times:
            local = dt.datetime.combine(date, clock)
            for fold in (0, 1):
                candidate = local.replace(fold=fold).astimezone()
                if candidate.replace(tzinfo=None) == local:
                    candidates.add(candidate)
        yield from sorted(candidates)


def slot_key(slot):
    return slot.strftime("%Y-%m-%d %H:%M")


def held(task, now):
    pause = task.get("pause_until")
    return bool(task.get("blocked") or (pause and now.astimezone() < dt.datetime.fromisoformat(pause))
                or task.get("skip_slot") == slot_key(now))


def active_triggers(triggers, steps):
    """只保留至少分配给一条启用子任务的规则和时刻。"""
    for trigger in triggers:
        if "time_ids" in trigger:
            clocks = [clock for clock, key in zip(trigger["times"], trigger["time_ids"])
                      if selected_steps(steps, {trigger["id"], key})]
            if clocks:
                yield trigger | {"times": clocks}
        elif selected_steps(steps, {trigger["id"]}):
            yield trigger


def scheduled_events(task, now, seen, end=None):
    """按实际调度时序生成未跳过、未暂停的计划触发时刻。"""
    if not task["enabled"] or task.get("blocked"):
        return
    workflow = task.get("workflow")
    triggers = workflow["triggers"] if workflow else [legacy_trigger(task)]
    steps = selected_steps(workflow["steps"]) if workflow else [{"trigger_ids": []}]
    start = now.astimezone()
    if task.get("pause_until"):
        resume = dt.datetime.fromisoformat(task["pause_until"])
        start = max(start, resume - dt.timedelta(microseconds=1)).astimezone()
    if end and start >= end:
        return
    candidates = heapq.merge(*(local_slots(rule, start) for rule in active_triggers(triggers, steps)))
    for slot, _ in groupby(candidates):
        if end and slot >= end:
            return
        if slot <= now.astimezone() or held(task, slot) or (task["id"], slot_key(slot)) in seen:
            continue
        yield slot


def next_scheduled(task, now, seen):
    slot = next(scheduled_events(task, now, seen), None)
    return slot.isoformat(timespec="seconds") if slot else None


def daily_window(workflow):
    """两个有效子任务必须指向同一目标，并各有一个不同的每天时刻。"""
    steps = selected_steps(workflow["steps"])
    if len(steps) != 2 or {step["action"] for step in steps} != {"start", "stop"}:
        return {}
    if len({(step["kind"], step["target"]) for step in steps}) != 1:
        return {}
    window = {}
    for step in steps:
        clocks = set()
        for rule in workflow["triggers"]:
            keys = {rule["id"], *rule.get("time_ids", [])}
            if not selected_steps([step], keys):
                continue
            if rule["type"] != "weekly" or set(rule["days"]) != set(range(7)):
                return {}
            for index, clock in enumerate(rule["times"]):
                active = {rule["id"]}
                if rule.get("time_ids"):
                    active.add(rule["time_ids"][index])
                if selected_steps([step], active):
                    clocks.add(clock)
        if len(clocks) != 1:
            return {}
        window[clocks.pop()] = step
    return window if len(window) == 2 else {}


def recovery_step(task, now):
    """按最近的启停时刻恢复状态，主动跳过的时刻不在启动时补做。"""
    workflow = task["workflow"]
    if not task["enabled"] or not workflow.get("resume_on_boot") or held(task, now):
        return None
    window = daily_window(workflow)
    if not window:
        return None
    clock = now.strftime("%H:%M")
    if clock in window:
        return None  # 本分钟交给正常调度，避免重复执行。
    recent = max((key for key in window if key < clock), default=None)
    day = now.date() if recent else now.date() - dt.timedelta(days=1)
    recent = recent or max(window)
    return None if task.get("skip_slot") == f"{day} {recent}" else window[recent]


def preview_events(tasks, now, seen, after=None):
    """按触发时刻分页，同一分钟内的计划作为一组保留。"""
    end = dt.datetime.fromtimestamp(now.timestamp() + 86400).astimezone()

    def for_task(task):
        for slot in scheduled_events(task, after or now, seen, end):
            yield slot, task["id"], task

    events = []
    cursor = None
    for slot, batch_iter in groupby(heapq.merge(*(for_task(task) for task in tasks)), key=lambda item: item[0]):
        batch = list(batch_iter)
        if events and len(events) + len(batch) > 200:
            cursor = events[-1]["at"]
            break
        rows = []
        actions = {}
        for _, task_id, task in batch:
            workflow = task["workflow"]
            steps = selected_steps(workflow["steps"], matching_triggers(workflow["triggers"], slot))
            rows.append({"at": slot.isoformat(timespec="seconds"), "id": task_id, "name": task["name"], "steps": steps})
            for step in steps:
                if step["action"] in ("start", "stop"):
                    target = step["kind"], step["target"]
                    actions.setdefault(target, {"start": set(), "stop": set()})[step["action"]].add(task_id)
        conflicts = {key for key, pair in actions.items() if pair["start"] and pair["stop"]
                     and len(pair["start"] | pair["stop"]) > 1}
        for row in rows:
            row["conflicts"] = sorted({step["target"] for step in row["steps"]
                                       if (step["kind"], step["target"]) in conflicts})
            events.append(row)
    return {"start": now.isoformat(timespec="seconds"), "end": end.isoformat(timespec="seconds"),
            "events": events, "next": cursor}
