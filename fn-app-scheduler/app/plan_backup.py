"""校验计划备份并核对本版本可执行的目标。"""

from schedule_rules import validate_plan


def inspect_backup(data, list_targets):
    if data.get("format") != "fn-app-scheduler" or type(data.get("version")) is not int or data["version"] != 1:
        raise ValueError("请选择由定时启停导出的计划备份")
    raw = data.get("plans")
    if not isinstance(raw, list) or not 1 <= len(raw) <= 200:
        raise ValueError("备份中应包含 1 至 200 条计划")
    plans = []
    requested = {}
    for index, item in enumerate(raw, 1):
        if not isinstance(item, dict) or not all(key in item for key in ("triggers", "steps")):
            raise ValueError(f"第 {index} 条计划格式不正确")
        try:
            name, _, workflow = validate_plan(item)
        except ValueError as error:
            raise ValueError(f"第 {index} 条计划：{error}") from None
        plans.append((name, workflow))
        for step in workflow["steps"]:
            if step["kind"] != "container":
                requested.setdefault(step["kind"], set()).add(step["target"])
    missing, available = [], {}
    for kind, ids in requested.items():
        result = list_targets(kind)
        if not result.get("ok"):
            raise ValueError(result.get("message") or "无法读取 NAS 上的目标列表")
        items = result["items"]
        absent = sorted(ids - {item["id"] for item in items})
        if absent:
            available[kind] = [{"id": item["id"], "label": item["label"]} for item in items]
            missing.extend({"kind": kind, "target": target} for target in absent)
    return plans, {"count": len(plans), "missing": missing, "available": available}
