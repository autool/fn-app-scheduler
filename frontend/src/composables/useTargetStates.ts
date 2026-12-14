import { computed, onMounted, onUnmounted, reactive, watch } from "vue";
import { getTargetStates } from "../api/planner";
import { kindNames, type Target, type TargetKind, type Task } from "../domain/plan";

export function useTargetStates(props: { tasks: Task[]; active: boolean; ready: boolean; latestRun: string }) {
  const states = reactive<Partial<Record<TargetKind, Map<string, Target>>>>({});
  const failures = reactive<Partial<Record<TargetKind, string>>>({});
  const pending = reactive(new Set<TargetKind>());
  const retry = new Set<TargetKind>();
  const kinds = computed(() => [...new Set(props.tasks.flatMap(task => task.steps.map(step => step.kind)))]);
  const loading = computed(() => pending.size > 0);
  const error = computed(() => kinds.value.filter(kind => failures[kind])
    .map(kind => kindNames[kind] + "状态未知，" + failures[kind]).join("。"));

  async function query(kind: TargetKind) {
    if (pending.has(kind)) {
      retry.add(kind);
      return;
    }
    pending.add(kind);
    try {
      const items = await getTargetStates(kind);
      states[kind] = new Map(items.map(item => [item.id, item]));
      delete failures[kind];
    } catch (e) {
      delete states[kind];
      failures[kind] = e instanceof Error ? e.message : "读取失败";
    } finally {
      pending.delete(kind);
      if (retry.delete(kind) && props.active && props.ready && kinds.value.includes(kind)) void query(kind);
    }
  }

  function refresh() {
    if (props.active && props.ready && !document.hidden) kinds.value.forEach(kind => void query(kind));
  }
  const signature = computed(() => JSON.stringify(props.tasks.map(task => task.steps.map(s => [s.kind, s.target]))));
  watch([signature, () => props.latestRun, () => props.active, () => props.ready], refresh, { immediate: true });
  let timer: ReturnType<typeof setInterval>;
  onMounted(() => {
    timer = setInterval(() => { if (!loading.value) refresh(); }, 30000);
    document.addEventListener("visibilitychange", refresh);
  });
  onUnmounted(() => {
    clearInterval(timer);
    document.removeEventListener("visibilitychange", refresh);
    retry.clear();
  });

  function currentTargets(task: Task) {
    const unique = new Map(task.steps.map(step => [step.kind + ":" + step.target, step]));
    return [...unique].map(([key, { kind, target }]) => {
      const item = states[kind]?.get(target);
      const label = item?.label || (kind === "ikuai" ? "端口映射 #" + target.split("-").at(-1) : target);
      const state = !props.ready || failures[kind] ? "unknown" : item?.state ||
        (pending.has(kind) ? "loading" : item ? "unknown" : "missing");
      return { key, label, state, title: kindNames[kind] + " · " + label };
    });
  }
  return { loading, error, refresh, currentTargets };
}
