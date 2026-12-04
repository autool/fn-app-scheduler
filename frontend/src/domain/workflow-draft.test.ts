import assert from "node:assert/strict";
import { test } from "node:test";
import { buildSchedule, dailyTemplateSteps, firstDraftIssue, loadSteps, newStep } from "./workflow-draft.ts";

test("daily template creates two independent actions for the selected container", () => {
  const draft = { kind: "container" as const, target: "backup", label: "备份", start: "12:00", stop: "22:00" };
  const steps = dailyTemplateSteps(draft);
  const { triggers } = buildSchedule(steps, true);
  assert.deepEqual(steps.map(({ kind, target, action, enabled }) => [kind, target, action, enabled]),
    [["container", "backup", "start", true], ["container", "backup", "stop", true]]);
  assert.equal(triggers.length, 1);
  const [rule] = triggers;
  assert.ok(rule.type === "weekly");
  assert.deepEqual(rule.days, [0, 1, 2, 3, 4, 5, 6]);
  assert.deepEqual(rule.times, ["12:00", "22:00"]);
});

test("new steps reuse the chosen target and require a separately entered time", () => {
  const start = newStep(1);
  assert.deepEqual(firstDraftIssue([start], true), {
    step: 1, field: "target", message: "第 1 条子任务请选择应用或容器",
  });
  Object.assign(start, { target: "trim.media", label: "影视" });
  assert.ok("times" in start.schedules[0]);
  start.schedules[0].times = ["12:00"];
  const stop = newStep(2, start);
  stop.action = "stop";
  assert.equal(stop.target, start.target);
  assert.equal(firstDraftIssue([start, stop], true)?.message, "第 2 条子任务请填写执行时间");
  assert.ok("times" in stop.schedules[0]);
  stop.schedules[0].times = ["22:00"];
  assert.equal(firstDraftIssue([start, stop], true), undefined);
  const payload = buildSchedule([start, stop], true);
  assert.ok("times" in payload.triggers[0]);
  assert.deepEqual(payload.triggers[0].times, ["12:00", "22:00"]);
  assert.deepEqual(payload.steps.map(({ trigger_ids }) => trigger_ids),
    payload.triggers[0].time_ids.map((id) => [id]));
});

test("old whole-rule and individual-time bindings keep their effective schedules", () => {
  const triggers = [
    { type: "weekly" as const, id: "old", days: [0, 2], times: ["08:00", "20:00"], time_ids: ["am", "pm"] },
    { type: "interval" as const, id: "interval", minutes: 60 },
  ];
  const old = [
    { kind: "app" as const, action: "start" as const, target: "a", trigger_ids: [] },
    { kind: "app" as const, action: "stop" as const, target: "a", trigger_ids: ["pm"] },
    { kind: "container" as const, action: "pull" as const, target: "b", trigger_ids: ["interval"] },
    { kind: "app" as const, action: "stop" as const, target: "c", trigger_ids: ["old"] },
  ];
  const steps = loadSteps(triggers, old);
  assert.equal(firstDraftIssue(steps, true), undefined);
  const result = buildSchedule(steps, true);
  assert.deepEqual(result.triggers, triggers);
  assert.deepEqual(result.steps.map(({ trigger_ids }) => trigger_ids),
    [["am", "pm", "interval"], ["pm"], ["interval"], ["am", "pm"]]);
  assert.deepEqual(buildSchedule(steps, false).steps.map(({ trigger_ids }) => trigger_ids), [[], [], [], []]);
  assert.deepEqual(buildSchedule(steps, false).triggers, []);
});

test("adding a step to an existing daily time shares the same manual run option", () => {
  const rule = { id: "rule-1", type: "weekly" as const, days: [0, 1, 2, 3, 4, 5, 6],
    times: ["22:00"], time_ids: ["old-10pm"] };
  const [stop] = loadSteps([rule], [{ kind: "app", target: "demo", action: "stop", trigger_ids: ["old-10pm"] }]);
  const start = newStep(2, stop);
  assert.ok("times" in start.schedules[0]);
  start.schedules[0].times = ["22:00"];
  const result = buildSchedule([stop, start], true);
  assert.deepEqual(result.triggers, [rule]);
  assert.deepEqual(result.steps.map((step) => step.trigger_ids), [["old-10pm"], ["old-10pm"]]);
});
