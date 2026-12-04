import { ruleLabel, weekdays, type PlanStep, type ScheduleTrigger } from "./plan.ts";

type ScheduleShape = Omit<Extract<ScheduleTrigger, { type: "interval" }>, "id">
  | Omit<Extract<ScheduleTrigger, { type: "once" }>, "id" | "time_ids">
  | Omit<Extract<ScheduleTrigger, { type: "weekly" | "monthly" }>, "id" | "time_ids">;

export type WeeklyMode = "daily" | "workdays" | "weekly";
export type StepSchedule = ScheduleShape & { origin?: ScheduleTrigger; weeklyMode?: WeeklyMode };
type BuiltTrigger = (Exclude<ScheduleTrigger, { type: "interval" }> & { time_ids: string[] })
  | Extract<ScheduleTrigger, { type: "interval" }>;

export interface StepDraft extends Omit<PlanStep, "trigger_ids" | "enabled"> {
  key: number;
  label: string;
  enabled: boolean;
  schedules: StepSchedule[];
}

export interface DraftIssue {
  step: number;
  field: "target" | "schedule";
  schedule?: number;
  message: string;
}

export interface DailyTemplateDraft {
  kind: StepDraft["kind"];
  target: string;
  label: string;
  start: string;
  stop: string;
}

export const week = weekdays.map((_, index) => index);

export function dailySchedule() {
  return { type: "weekly" as const, days: [...week], times: [""], weeklyMode: "daily" as const };
}

export function newStep(key: number, previous?: StepDraft): StepDraft {
  return { key, kind: previous?.kind ?? "app", target: previous?.target ?? "",
    action: "start", label: previous?.label ?? "", enabled: true, schedules: [dailySchedule()] };
}

export function dailyTemplateSteps(draft: DailyTemplateDraft): StepDraft[] {
  const { kind, target, label } = draft;
  return (["start", "stop"] as const).map((action, index) => ({
    ...newStep(index + 1), kind, target, label, action,
    schedules: [{ ...dailySchedule(), times: [draft[action]] }],
  }));
}

/** 只有目标、动作和每天的两个时间都明确时才允许在开机后恢复。 */
export function canRecoverDaily(drafts: StepDraft[]) {
  const steps = drafts.filter((step) => step.enabled);
  if (steps.length !== 2 || new Set(steps.map((step) => step.action)).size !== 2
    || steps.some((step) => !["start", "stop"].includes(step.action) || !step.target)
    || steps[0].kind !== steps[1].kind || steps[0].target !== steps[1].target) return false;
  const times = steps.map((step) => {
    const rule = step.schedules[0];
    return step.schedules.length === 1 && rule.type === "weekly" && rule.days.length === 7
      && rule.times.length === 1 && !issueWithSchedule(rule) ? rule.times[0] : "";
  });
  return Boolean(times[0] && times[1] && times[0] !== times[1]);
}

export function copySchedule(schedule: StepSchedule): StepSchedule {
  if (schedule.type === "interval") return { ...schedule };
  if (schedule.type === "once") return { ...schedule, times: [...schedule.times] };
  return { ...schedule, days: [...schedule.days], times: [...schedule.times] };
}

/** 把已有绑定还原成每条子任务实际执行的日期和时间。 */
export function loadSteps(triggers: ScheduleTrigger[], steps: PlanStep[]): StepDraft[] {
  return steps.map(({ kind, action, target, trigger_ids, enabled = true }, index) => {
    const schedules: StepSchedule[] = [];
    for (const rule of triggers) {
      const wholeRule = !trigger_ids.length || trigger_ids.includes(rule.id);
      if (rule.type === "interval") {
        if (wholeRule) schedules.push({ type: rule.type, minutes: rule.minutes, origin: rule });
        continue;
      }
      const times = wholeRule ? [...rule.times] : rule.times.filter((_, slot) =>
        rule.time_ids?.[slot] && trigger_ids.includes(rule.time_ids[slot]));
      if (!times.length) continue;
      if (rule.type === "once") schedules.push({ type: rule.type, date: rule.date, times, origin: rule });
      else if (rule.type === "monthly") schedules.push({ type: rule.type, days: [...rule.days], times, origin: rule });
      else schedules.push({ type: rule.type, days: [...rule.days], times, origin: rule,
        weeklyMode: rule.days.length === 7 ? "daily" : rule.days.join() === "0,1,2,3,4" ? "workdays" : "weekly" });
    }
    return { key: index + 1, kind, action, target, label: target, enabled,
      schedules: schedules.length ? schedules : [dailySchedule()] };
  });
}

function recurrence(schedule: StepSchedule) {
  const suffix = "days" in schedule ? [...schedule.days].sort((a, b) => a - b).join(",")
    : schedule.type === "once" ? schedule.date : schedule.minutes;
  return schedule.type + ":" + suffix;
}

export function scheduleText(schedule: StepSchedule) {
  const label = ruleLabel({ ...schedule, id: "" });
  return schedule.type === "interval" ? label : label + " " + (schedule.times.filter(Boolean).join("、") || "待填时间");
}

export function issueWithSchedule(schedule: StepSchedule): string | undefined {
  if (schedule.type === "interval") {
    if (!Number.isInteger(schedule.minutes) || schedule.minutes < 1 || schedule.minutes > 10080) {
      return "请填写 1 至 10080 分钟的间隔";
    }
    return;
  }
  if ("days" in schedule && !schedule.days.length) return "请选择执行日";
  if (schedule.type === "once") {
    const date = new Date(schedule.date + "T00:00:00Z");
    if (!/^\d{4}-\d{2}-\d{2}$/.test(schedule.date) || !Number.isFinite(date.getTime())
      || date.getUTCFullYear() < 1970 || date.getUTCFullYear() > 9998
      || date.toISOString().slice(0, 10) !== schedule.date) return "请选择有效的执行日期";
  }
  if (!schedule.times.length || schedule.times.some((time) => !/^(?:[01]\d|2[0-3]):[0-5]\d$/.test(time))) {
    return "请填写执行时间";
  }
  if (new Set(schedule.times).size !== schedule.times.length) return "同一周期的时间不能重复";
}

export function firstDraftIssue(steps: StepDraft[], automatic: boolean): DraftIssue | undefined {
  for (const [index, step] of steps.entries()) {
    const prefix = `第 ${index + 1} 条子任务`;
    if (!step.target) return { step: step.key, field: "target", message: prefix + "请选择应用或容器" };
    if (!automatic) continue;
    for (const [scheduleIndex, schedule] of step.schedules.entries()) {
      const message = issueWithSchedule(schedule);
      const position = step.schedules.length > 1 ? `的第 ${scheduleIndex + 1} 个周期` : "";
      if (message) return { step: step.key, field: "schedule", schedule: scheduleIndex,
        message: prefix + position + message };
    }
  }
}

/** 保存时按执行周期合并时间，保证同一时间的动作仍按子任务顺序运行。 */
export function buildSchedule(drafts: StepDraft[], automatic: boolean) {
  const triggers: BuiltTrigger[] = [];
  const groups = new Map<string, BuiltTrigger[]>();
  const schedules = drafts.flatMap((step) => step.schedules);
  const reserved = new Set(schedules.flatMap(({ origin }) =>
    origin ? [origin.id, ...("times" in origin ? origin.time_ids ?? [] : [])] : []));
  const stored = new Map<string, Map<string, ScheduleTrigger>>();
  for (const schedule of schedules) {
    const { origin } = schedule;
    const frequency = recurrence(schedule);
    if (!origin || recurrence(origin) !== frequency) continue;
    const matching = stored.get(frequency) ?? new Map<string, ScheduleTrigger>();
    matching.set(origin.id, origin);
    stored.set(frequency, matching);
  }
  let serial = 0;
  function nextId(prefix: string) {
    let id: string;
    do { id = `editor-${prefix}-${++serial}`; } while (reserved.has(id));
    return id;
  }

  const steps = drafts.map(({ kind, target, action, enabled, schedules }): PlanStep => {
    const triggerIds = new Set<string>();
    for (const schedule of automatic ? schedules : []) {
      const { origin } = schedule;
      const frequency = recurrence(schedule);
      const matching = stored.get(frequency);
      // 新子任务可复用已有的同周期规则。多条旧规则分别保留，方便按原规则手动执行。
      const original = origin && recurrence(origin) === frequency ? origin
        : matching?.size === 1 ? matching.values().next().value : undefined;
      const groupKey = original ? "stored:" + original.id : "new:" + frequency;
      const group = groups.get(groupKey) ?? [];
      groups.set(groupKey, group);
      if (schedule.type === "interval") {
        const id = group[0]?.id ?? original?.id ?? nextId("rule");
        if (!group.length) {
          const trigger = { id, type: schedule.type, minutes: schedule.minutes };
          group.push(trigger);
          triggers.push(trigger);
        }
        triggerIds.add(id);
        continue;
      }
      const dated = group.filter((rule) => "times" in rule);
      for (const clock of schedule.times) {
        let rule = dated.find((item) => item.times.includes(clock))
          ?? dated.find((item) => item.times.length < 12);
        if (!rule) {
          const id = !group.length && original ? original.id : nextId("rule");
          const common = { id, times: [], time_ids: [] };
          rule = schedule.type === "once" ? { ...common, type: schedule.type, date: schedule.date }
            : { ...common, type: schedule.type, days: [...schedule.days] };
          dated.push(rule);
          group.push(rule);
          triggers.push(rule);
        }
        const slot = rule.times.indexOf(clock);
        if (slot !== -1) {
          triggerIds.add(rule.time_ids[slot]);
          continue;
        }
        const oldId = original && "times" in original ? original.time_ids?.[original.times.indexOf(clock)] : undefined;
        const timeId = oldId ?? nextId("time");
        rule.times.push(clock);
        rule.time_ids.push(timeId);
        triggerIds.add(timeId);
      }
    }
    return { kind, target, action, enabled, trigger_ids: [...triggerIds] };
  });
  return { triggers, steps };
}
