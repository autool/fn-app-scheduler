"""校验计划，并按 NAS 本地时间计算触发规则。"""

import datetime as dt
import re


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
    if kind not in ("app", "container"):
        raise ValueError("请选择目标类型")
    actions = ("start", "stop", "pull", "rebuild") if kind == "container" else ("start", "stop")
    if action not in actions:
        raise ValueError("请选择有效的动作")
    if not isinstance(target, str) or not TARGET.fullmatch(target):
        raise ValueError("请从目标列表选择应用或容器")
    if kind == "app" and target.lower() in ("fn-app-scheduler", "python312"):
        raise ValueError("此应用是调度器或其必需组件")
    selected = raw.get("trigger_ids", [])
    if (not isinstance(selected, list) or len(selected) > len(trigger_ids)
            or any(not isinstance(key, str) or key not in trigger_ids for key in selected)):
        raise ValueError("子任务的执行时间已不存在")
    return {"kind": kind, "target": target, "action": action, "trigger_ids": list(dict.fromkeys(selected))}


def validate_plan(data):
    name, enabled = data.get("name"), data.get("enabled")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 60:
        raise ValueError("任务名称应为 1 到 60 个字符")
    if type(enabled) is not bool:
        raise ValueError("启用状态无效")
    raw_triggers, raw_steps = data.get("triggers"), data.get("steps")
    if "triggers" not in data and "steps" not in data:
        raw_triggers = [{"id": "weekly", "type": "weekly", "days": data.get("days"), "times": [data.get("time")]}]
        raw_steps = [data]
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
                if not selected_steps(steps, {rule["id"], key}):
                    raise ValueError(f"规则中的 {clock} 还没有分配子任务")
        elif not selected_steps(steps, {rule["id"]}):
            raise ValueError("每条执行规则至少要分配一个子任务")
    return name.strip(), enabled, {"triggers": triggers, "steps": steps}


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


def selected_steps(steps, active):
    return [step for step in steps if not step["trigger_ids"] or active.intersection(step["trigger_ids"])]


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
        for offset in range(122):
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


def next_scheduled(task, now, seen):
    if not task["enabled"]:
        return None
    workflow = task.get("workflow") or {"triggers": [legacy_trigger(task)]}
    upcoming = []
    for trigger in workflow["triggers"]:
        for slot in local_slots(trigger, now):
            if slot > now and (task["id"], slot.strftime("%Y-%m-%d %H:%M")) not in seen:
                upcoming.append(slot)
                break
    return min(upcoming).isoformat(timespec="seconds") if upcoming else None
