import { weekdays, type PlanStep, type ScheduleTrigger } from "./plan";

export interface StepDraft extends PlanStep {
  key: number;
  label: string;
}

export type TriggerDraft =
  | (Exclude<ScheduleTrigger, { type: "interval" }> & { time_ids: string[] })
  | Extract<ScheduleTrigger, { type: "interval" }>;

export function newTrigger(id: string, timeId: string): TriggerDraft {
  return { id, type: "weekly", days: weekdays.map((_, index) => index), times: [""], time_ids: [timeId] };
}

export function newStep(key: number): StepDraft {
  return { key, kind: "app", target: "", action: "start", trigger_ids: [], label: "" };
}
