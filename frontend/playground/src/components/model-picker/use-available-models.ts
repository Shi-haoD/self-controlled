/**
 * 可用模型目录（GET /ai/providers/available）的唯一前端入口。
 *
 * 这里不做持久化缓存，也不缓存已经拿到的结果：每次组件挂载、每次手动刷新都会
 * 重新请求后端。模块级只保留一个“正在进行中”的 Promise 用来合并同时发出的请求；
 * 请求结束后立即清空，下一次读取必须再问后端。
 *
 * 管理端保存运行时服务商后调用 invalidateAvailableModels()，已挂载的选择器会
 * 立即重新拉取，从而把刚被停用的服务商/模型从选项里移除。
 */
import type {
  AiAvailableCatalog,
  AiAvailableModel,
  AiAvailableProvider,
} from '#/api/ai';

import { computed, onMounted, onScopeDispose, ref, shallowRef, watch } from 'vue';

import { aiApi } from '#/api/ai';

export type AiAvailableProviderGroup = AiAvailableProvider;

export interface AvailableModelSelection {
  providerId: number;
  model: string;
}

export interface UseAvailableModelsOptions {
  /** 是否在组件挂载时自动拉取；默认 true。 */
  autoLoad?: boolean;
  /** 是否在管理端使目录失效时自动重新拉取；默认 true。 */
  watchInvalidation?: boolean;
}

/** 模块级失效信号：只用于通知已挂载的选择器重新请求，不保存任何目录数据。 */
const invalidationRevision = ref(0);

/** 仅保存正在进行的请求（in-flight dedupe），请求 settle 后立刻清空。 */
let inflight: null | Promise<AiAvailableCatalog> = null;

/** 管理端保存运行时服务商后调用：让已挂载的选择器重新拉取目录。 */
export function invalidateAvailableModels(): void {
  inflight = null;
  invalidationRevision.value += 1;
}

/**
 * 取得“当前正在进行中”的请求；没有就新发一个。force=true 时总是新发请求。
 * 即使复用了 in-flight 请求，每个调用方也会用自己的 token 判断结果是否仍然有效。
 */
function fetchCatalog(force: boolean): Promise<AiAvailableCatalog> {
  if (force) {
    inflight = null;
  }
  if (!inflight) {
    const request = aiApi.availableProviders();
    inflight = request;
    const settle = () => {
      if (inflight === request) {
        inflight = null;
      }
    };
    request.then(settle, settle);
  }
  return inflight;
}

/** 后端返回的目录做一层防御性归一化（防止空字段让模板报错）。 */
function normalizeCatalog(raw: AiAvailableCatalog): AiAvailableCatalog {
  const providers = (raw?.providers ?? []).map((p) => ({
    ...p,
    models: Array.isArray(p.models) ? p.models : [],
  }));
  return {
    ...raw,
    catalogVersion: raw?.catalogVersion ?? '',
    providers,
    defaultProviderId: raw?.defaultProviderId ?? null,
    defaultModel: raw?.defaultModel ?? '',
  };
}

function describeError(err: unknown): string {
  if (err && typeof err === 'object') {
    const anyErr = err as any;
    return (
      anyErr.response?.data?.message ||
      anyErr.message ||
      anyErr.msg ||
      ''
    );
  }
  return typeof err === 'string' ? err : '';
}

/**
 * 共享的可用模型目录状态。返回值中的 providers/groups 全部来自服务端；
 * 组件不得再直接调用 /ai/providers 或 /ai/providers/{id}/models 拼选项。
 */
export function useAvailableModels(options: UseAvailableModelsOptions = {}) {
  const { autoLoad = true, watchInvalidation = true } = options;

  const catalog = shallowRef<AiAvailableCatalog | null>(null);
  const loading = ref(false);
  const error = ref('');
  /** 本实例是否至少成功拉到过一次目录 */
  const loaded = ref(false);

  let active = true;
  let requestToken = 0;

  const providers = computed<AiAvailableProvider[]>(() => catalog.value?.providers ?? []);
  /** 只有真正带模型的服务商才会出现在选项里 */
  const groups = computed<AiAvailableProviderGroup[]>(() =>
    providers.value.filter((p) => p.models.length > 0),
  );
  const defaultProviderId = computed<null | number>(() => catalog.value?.defaultProviderId ?? null);
  const defaultModel = computed<string>(() => catalog.value?.defaultModel ?? '');
  const catalogVersion = computed<string>(() => catalog.value?.catalogVersion ?? '');

  function hasModel(providerId: null | number | undefined, model: string): boolean {
    if (providerId === null || providerId === undefined || !model) return false;
    const provider = providers.value.find((p) => p.id === Number(providerId));
    return !!provider?.models.some((m: AiAvailableModel) => m.id === model);
  }

  /** 服务端默认选择；目录为空/没有模型时返回 null。 */
  function defaultSelection(): AvailableModelSelection | null {
    const preferred = providers.value.find(
      (p) => p.id === defaultProviderId.value && p.models.length > 0,
    );
    const provider = preferred || groups.value[0];
    if (!provider) return null;
    const candidates = [
      provider.id === defaultProviderId.value ? defaultModel.value : '',
      provider.model,
      ...provider.models.map((m) => m.id),
    ].filter(Boolean);
    const model = candidates.find((id) => hasModel(provider.id, id));
    return model ? { providerId: provider.id, model } : null;
  }

  /** 从后端重新读取目录。load(false) 可复用正在进行的请求；load(true) 总是新发请求。 */
  async function load(force = false): Promise<boolean> {
    if (!active) return false;
    const token = ++requestToken;
    loading.value = true;
    error.value = '';
    try {
      const data = await fetchCatalog(force);
      if (!active || token !== requestToken) return false;
      catalog.value = normalizeCatalog(data);
      loaded.value = true;
      return true;
    } catch (err) {
      if (!active || token !== requestToken) return false;
      error.value = describeError(err) || '可用模型目录加载失败';
      return false;
    } finally {
      if (active && token === requestToken) {
        loading.value = false;
      }
    }
  }

  /** 手动刷新：一定重新请求后端。 */
  function refresh(): Promise<boolean> {
    return load(true);
  }

  if (autoLoad) {
    onMounted(() => {
      void load();
    });
  }

  if (watchInvalidation) {
    watch(invalidationRevision, () => {
      void load();
    });
  }

  onScopeDispose(() => {
    active = false;
    requestToken += 1;
  });

  return {
    catalog,
    loaded,
    loading,
    error,
    providers,
    groups,
    defaultProviderId,
    defaultModel,
    catalogVersion,
    hasModel,
    defaultSelection,
    load,
    refresh,
  };
}
