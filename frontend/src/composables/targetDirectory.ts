import { inject, provide, reactive, type InjectionKey } from "vue";
import { getTargets } from "../api/planner";
import type { Target, TargetKind } from "../domain/plan";

type TargetReference = { kind: TargetKind; target: string };
const directoryKey: InjectionKey<ReturnType<typeof createDirectory>> = Symbol("targetDirectory");

function createDirectory() {
  const targets = reactive<Partial<Record<TargetKind, Map<string, Target>>>>({});
  const loading = new Map<TargetKind, Promise<void>>();

  function loadKind(kind: TargetKind, refresh: boolean) {
    const pending = loading.get(kind);
    if (pending) return pending;
    if (targets[kind] && !refresh) return Promise.resolve();
    const request = getTargets(kind).then((items) => {
      targets[kind] = new Map(items.map((item) => [item.id, item]));
    }).catch(() => {
      // 目标后来被卸载或暂时无法列出时，保留现有名称或显示目标标识。
      targets[kind] ??= new Map();
    }).finally(() => loading.delete(kind));
    loading.set(kind, request);
    return request;
  }

  function prepare(references: TargetReference[], refresh = false) {
    return Promise.all([...new Set(references.map(({ kind }) => kind))].map((kind) => loadKind(kind, refresh)));
  }

  function targetName({ kind, target }: TargetReference) {
    return targets[kind]?.get(target)?.label || target;
  }

  return { prepare, targetName };
}

export function provideTargetDirectory() {
  provide(directoryKey, createDirectory());
}

export function useTargetDirectory() {
  return inject(directoryKey) ?? createDirectory();
}
