import type { DashboardState, PlanDraft, PreviewPage, Target, TargetKind, TaskAction, TimingAction } from "../domain/plan";

export interface PlanBackup {
  format: "fn-app-scheduler";
  version: 1;
  plans: PlanDraft[];
}

export interface BackupPreview {
  count: number;
  missing: { kind: TargetKind; target: string }[];
  available: Partial<Record<TargetKind, Target[]>>;
}

export type NotificationChannel = "off" | "webhook";
export interface NotificationDestination {
  id: number;
  name: string;
  enabled: boolean;
  provider: "feishu" | "dingtalk" | "wecom";
  last: { ok: boolean; message: string; at: string } | null;
}
export interface NotificationSettings {
  channel: NotificationChannel;
  destinations: NotificationDestination[];
}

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

export function getNotifications() {
  return request<NotificationSettings>("notifications");
}

export function saveNotifications(channel: NotificationChannel) {
  return request<NotificationSettings>("notifications", { channel });
}

const destinationsPath = "notifications/destinations";

export function saveNotificationDestination(id: number | undefined, data: { name: string; url: string; secret: string }) {
  return request<NotificationSettings>(id === undefined ? destinationsPath : `${destinationsPath}/${id}/edit`, data);
}

export function changeNotificationDestination(id: number, action: "enabled" | "test" | "remove", enabled?: boolean) {
  return request<NotificationSettings>(`${destinationsPath}/${id}/${action}`, { enabled });
}

export function getPreview(start?: string, after?: string) {
  const query = new URLSearchParams();
  if (start) query.set("start", start);
  if (after) query.set("after", after);
  return request<PreviewPage>("preview?" + query.toString());
}

export function inspectBackup(backup: PlanBackup) {
  return request<BackupPreview>("plans/import/preview", backup);
}

export function importBackup(backup: PlanBackup) {
  return request<{ count: number }>("plans/import", backup);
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

export function setTiming(id: number, action: TimingAction, until?: string) {
  return request<{ id: number }>("tasks/" + id + "/timing", { action, until });
}

export function performAction(id: number, action: TaskAction, triggerId?: string) {
  return request<{ id: number }>("tasks/" + id + "/" + action, { trigger_id: triggerId });
}
