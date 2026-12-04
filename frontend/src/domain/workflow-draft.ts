import { weekdays, type PlanStep, type ScheduleTrigger } from "./plan";

export interface StepDraft extends PlanStep {
  key: number;
  label: string;
}

export function newTrigger(id: string): ScheduleTrigger {
  return { id, type: "weekly", days: weekdays.map((_, index) => index), times: [""] };
}

export function newStep(key: number): StepDraft {
  return { key, kind: "app", target: "", action: "start", trigger_ids: [], label: "" };
}
