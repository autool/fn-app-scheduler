import type { DashboardState, PlanDraft, Target, TargetKind, TaskAction } from "../domain/plan";

const apiRoot = "/app/fn-app-scheduler/api/";

async function request<T>(path: string, payload?: object): Promise<T> {
  const options: RequestInit = { cache: "no-store" };
  if (payload !== undefined) {
    options.method = "POST";
    options.headers = { "Content-Type": "application/json", "X-Powerplan-Request": "1" };
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(apiRoot + path, options);
  if (!response.headers.get("content-type")?.includes("application/json")) {
    throw new Error("连接失败，请从飞牛桌面重新打开。");
  }
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "操作失败");
  return result as T;
}

export function getDashboard() {
  return request<DashboardState>("state");
}

export async function getTargets(kind: TargetKind): Promise<Target[]> {
  const result = await request<{ ok: true; items: Target[] } | { ok: false; message: string }>("targets/" + kind);
  if (!result.ok) throw new Error(result.message);
  return result.items;
}

export function appIcon(id: string, revision?: number, alternate = false) {
  const path = alternate ? "/icon-alternate" : "/icon";
  return apiRoot + "targets/app/" + encodeURIComponent(id) + path + (revision ? "?refresh=" + revision : "");
}

export function dockerIcon(name: string) {
  return apiRoot + "docker-icons/" + encodeURIComponent(name);
}

export function saveTask(task: PlanDraft, id?: number) {
  return request<{ id: number }>(id ? "tasks/" + id + "/edit" : "tasks", task);
}

export function updateEnabled(id: number, enabled: boolean) {
  return request<{ id: number }>("tasks/" + id + "/enabled", { enabled });
}

export function performAction(id: number, action: TaskAction, triggerId?: string) {
  return request<{ id: number }>("tasks/" + id + "/" + action, { trigger_id: triggerId });
}
