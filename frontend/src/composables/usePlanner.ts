import { onMounted, onUnmounted, reactive, ref } from "vue";
import { getDashboard, updateEnabled } from "../api/planner";
import { formatTime, type GatewayUser, type Run, type Task } from "../domain/plan";

export function usePlanner() {
  const tasks = ref<Task[]>([]);
  const runs = ref<Run[]>([]);
  const clock = ref("");
  const user = ref<GatewayUser | null>(null);
  const ready = ref(false);
  const notice = ref("");
  const operationError = ref("");
  const changing = reactive(new Set<number>());
  let refreshing: Promise<void> | undefined;
  let timer: ReturnType<typeof setInterval>;

  /** 页面轮询只读后端的内存快照。同一时刻最多发出一次状态查询。 */
  function refresh(): Promise<void> {
    refreshing ??= getDashboard().then((state) => {
      tasks.value = state.tasks;
      runs.value = state.runs;
      clock.value = formatTime(state.clock) + " " + state.clock.slice(19);
      user.value = state.user;
      ready.value = true;
      notice.value = "";
    }).catch((error: unknown) => {
      ready.value = false;
      user.value = null;
      notice.value = error instanceof Error ? error.message : "连接失败";
    }).finally(() => { refreshing = undefined; });
    return refreshing;
  }

  async function refreshAfterWrite() {
    // 写入前发出的请求可能返回旧结果，在它结束后重新读一份快照。
    await refreshing;
    await refresh();
  }

  async function toggle(task: Task, enabled: boolean) {
    if (changing.has(task.id)) return;
    changing.add(task.id);
    operationError.value = "";
    try {
      await updateEnabled(task.id, enabled);
      await refreshAfterWrite();
    } catch (error: unknown) {
      operationError.value = error instanceof Error ? error.message : "更新状态失败";
    } finally {
      changing.delete(task.id);
    }
  }

  onMounted(() => {
    refresh();
    timer = setInterval(refresh, 5000);
  });
  onUnmounted(() => clearInterval(timer));
  return { tasks, runs, clock, user, ready, notice, operationError, changing, refreshAfterWrite, toggle };
}
