export type TargetKind = "app" | "container";
export type PlanAction = "start" | "stop" | "pull" | "rebuild";
export type TaskAction = "run" | "delete";
export type RunState = "queued" | "running" | "success" | "failure" | "skipped" | "unknown";

export interface Target {
  id: string;
  label: string;
  icon?: boolean;
  state?: string;
  image?: string;
}

export interface PlanDraft {
  name: string;
  enabled: boolean;
  triggers: ScheduleTrigger[];
  steps: PlanStep[];
}

type DatedTrigger = { id: string; times: string[]; time_ids?: string[] };
export type ScheduleTrigger =
  | (DatedTrigger & { type: "weekly" | "monthly"; days: number[] })
  | (DatedTrigger & { type: "once"; date: string })
  | { id: string; type: "interval"; minutes: number };

export interface PlanStep {
  kind: TargetKind;
  target: string;
  action: PlanAction;
  trigger_ids: string[];
}

export interface Task extends PlanDraft {
  id: number;
  kind: TargetKind;
  action: PlanAction;
  target: string;
  last_run: string | null;
  next_run: string | null;
}

export interface Run {
  id: number;
  name: string;
  target: string;
  kind: TargetKind;
  action: PlanAction;
  queued: string;
  slot: string | null;
  state: RunState;
  message: string;
  results: StepResult[];
}

export type StepResult = Pick<PlanStep, "action" | "target" | "kind"> & Pick<Run, "state" | "message">;

export interface DashboardState {
  tasks: Task[];
  runs: Run[];
  clock: string;
  user: GatewayUser;
}

export interface GatewayUser {
  uid: string;
  username: string | null;
}

export interface TaskRequest {
  task: Task;
  action: TaskAction;
}

export const weekdays = ["一", "二", "三", "四", "五", "六", "日"];
export const kindNames: Record<TargetKind, string> = { app: "飞牛应用", container: "Docker 容器" };
export const actionNames: Record<PlanAction, string> = {
  start: "启动", stop: "停止", pull: "拉取镜像", rebuild: "重建容器"
};
export const stateColors: Partial<Record<RunState, string>> = {
  queued: "blue", running: "processing", success: "success", failure: "error", unknown: "warning"
};

/** 旧版本可能把应用名占位符保存成任务名，显示时用可识别的目标代替。 */
export function savedName(record: Pick<Task, "name" | "kind" | "target">, fallback = record.target): string {
  const unresolved = record.kind === "app" && /^(?:(?:启动|停止)\s+)?\$\{[\w.-]+\}$/.test(record.name);
  return unresolved ? fallback : record.name;
}

export function matchesQuery(query: string, ...values: string[]): boolean {
  const search = query.trim().toLowerCase();
  return values.some((value) => value.toLowerCase().includes(search));
}

export function scheduleDays(days: number[]): string {
  if (!days.length) return "自选星期";
  return days.length === 7 ? "每天" : "周" + days.map((day) => weekdays[day]).join("、");
}

export function ruleLabel(rule: ScheduleTrigger): string {
  if (rule.type === "interval") return rule.minutes % 60 === 0
    ? "每 " + rule.minutes / 60 + " 小时"
    : "每 " + rule.minutes + " 分钟";
  if (rule.type === "once") return rule.date || "仅一次";
  if (rule.type === "monthly") return rule.days.length ? "每月 " + rule.days.join("、") + " 日" : "每月指定日期";
  return scheduleDays(rule.days);
}

export function executionOptions(rules: ScheduleTrigger[]) {
  return rules.flatMap((rule, index) => {
    const prefix = `规则 ${index + 1} · ${ruleLabel(rule)}`;
    const ids = "times" in rule ? rule.time_ids ?? [] : [];
    const whole = { value: rule.id, label: ids.length ? prefix + "（全部时间）" : prefix,
      keys: [rule.id, ...ids] };
    if (!("times" in rule)) return [whole];
    return [whole, ...ids.map((id, slot) => ({
      value: id, label: prefix + " " + (rule.times[slot] || "待填写"), keys: [rule.id, id],
    }))];
  });
}

export function scheduleSummary(task: Task): [string, string] {
  if (!task.triggers.length) return ["手动执行", ""];
  if (task.triggers.length > 1) return [task.triggers.length + " 条时间规则", ""];
  const rule = task.triggers[0];
  const label = ruleLabel(rule);
  if (rule.type === "interval") return [label, ""];
  const clocks = rule.times.length > 2 ? rule.times[0] + " 等 " + rule.times.length + " 个时间" : rule.times.join("、");
  return [clocks, label];
}

export function runStatus(run: Pick<Run, "action" | "state"> & { results?: StepResult[] }): string {
  const action = actionNames[run.action];
  const group = (run.results?.length ?? 0) > 1;
  switch (run.state) {
    case "success": return group ? "执行完成" : "已" + action;
    case "failure": return group ? "执行失败" : action + "失败";
    case "running": return group ? "执行中" : "正在" + action;
    case "queued": return "等待执行";
    case "skipped": return "已跳过";
    default: return "结果未知";
  }
}

// 接口已经使用 NAS 的时区，界面只裁剪显示格式。
export const formatTime = (iso: string, seconds = false): string => iso.slice(0, seconds ? 19 : 16).replace("T", " ");
export const planTime = (iso: string | null): string => iso ? iso.slice(5, 16).replace("T", " ") : "—";
