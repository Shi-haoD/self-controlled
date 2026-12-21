<script lang="ts" setup>
import type {
  AiWebConfig,
  AiWebProviderConfig,
  AiWebProviderOptionField,
  AiWebProviderPayload,
  AiWebTestResult,
} from '#/api/ai/platform';

import { computed, onMounted, reactive, ref } from 'vue';

import { useUserStore } from '@vben/stores';

import { ElMessage, ElMessageBox } from 'element-plus';

import { aiPlatformApi } from '#/api/ai/platform';

import { errText } from './utils';

defineOptions({ name: 'AiAgentWebResearchPanel' });

interface RegionOption {
  label: string;
  value: string;
}

interface WebProviderDraft {
  apiKey: string;
  clearing: boolean;
  enabled: boolean;
  options: Record<string, string>;
  saving: boolean;
  testError: string;
  testing: boolean;
  testQuery: string;
  testResult: AiWebTestResult | null;
}

interface WebProviderRow {
  draft: WebProviderDraft;
  fields: AiWebProviderOptionField[];
  provider: AiWebProviderConfig;
}

const REGION_OPTIONS: RegionOption[] = [
  { value: 'cn', label: '国内' },
  { value: 'intl', label: '国际' },
];

/** 后端未下发 optionFields 时，为已知服务商保留可用的配置项。 */
const FALLBACK_OPTION_FIELDS: Record<string, AiWebProviderOptionField[]> = {
  google: [
    {
      key: 'cseId',
      label: 'Google CSE ID',
      placeholder: '输入 Google 可编程搜索引擎 ID（cx）',
    },
  ],
  kimi: [{ key: 'region', label: '区域' }],
};

const userStore = useUserStore();
const isAdmin = computed(() => {
  const roles = userStore.userInfo?.roles;
  return Array.isArray(roles) && roles.includes('admin');
});

const loading = ref(true);
const error = ref('');
const config = ref<AiWebConfig | null>(null);
const savingMaster = ref(false);
const drafts = reactive<Record<string, WebProviderDraft>>({});
let loadInFlight = false;

function optionFieldsOf(provider: AiWebProviderConfig): AiWebProviderOptionField[] {
  const fields = Array.isArray(provider.optionFields) ? provider.optionFields : [];
  if (fields.length > 0) return fields;
  return FALLBACK_OPTION_FIELDS[provider.code] ?? [];
}

function optionValue(provider: AiWebProviderConfig, key: string): string {
  const raw =
    provider.options && typeof provider.options === 'object'
      ? provider.options[key]
      : undefined;
  const text = raw === undefined || raw === null ? '' : String(raw);
  if (!text && key === 'region') return 'cn';
  return text;
}

function buildOptions(provider: AiWebProviderConfig): Record<string, string> {
  const out: Record<string, string> = {};
  for (const field of optionFieldsOf(provider)) {
    out[field.key] = optionValue(provider, field.key);
  }
  return out;
}

function createDraft(provider: AiWebProviderConfig): WebProviderDraft {
  return {
    apiKey: '',
    clearing: false,
    enabled: provider.enabled === true,
    options: buildOptions(provider),
    saving: false,
    testError: '',
    testing: false,
    testQuery: '',
    testResult: null,
  };
}

const providerRows = computed<WebProviderRow[]>(() => {
  const providers = config.value?.providers ?? [];
  const rows: WebProviderRow[] = [];
  for (const provider of providers) {
    const draft = drafts[provider.code];
    if (draft) {
      rows.push({ provider, fields: optionFieldsOf(provider), draft });
    }
  }
  return rows;
});

const configuredCount = computed(() =>
  (config.value?.providers ?? []).filter((provider) => provider.configured).length,
);

/** 行内保存/清空密钥进行中时不要整体刷新，否则会丢失尚未提交的草稿。 */
const providerEditBusy = computed(() =>
  providerRows.value.some((row) => row.draft.saving || row.draft.clearing),
);

/** 用服务端配置重建草稿；resetDrafts=false 时保留尚未保存的输入。 */
function applyConfig(raw: AiWebConfig, resetDrafts: boolean) {
  const providers = Array.isArray(raw?.providers) ? raw.providers : [];
  config.value = { ...raw, providers };
  const codes = new Set(providers.map((provider) => provider.code));
  for (const code of Object.keys(drafts)) {
    if (!codes.has(code)) delete drafts[code];
  }
  for (const provider of providers) {
    const existing = drafts[provider.code];
    if (!existing || resetDrafts) {
      drafts[provider.code] = createDraft(provider);
      continue;
    }
    for (const field of optionFieldsOf(provider)) {
      if (existing.options[field.key] === undefined) {
        existing.options[field.key] = optionValue(provider, field.key);
      }
    }
  }
}

async function load() {
  if (loadInFlight || savingMaster.value || providerEditBusy.value) return;
  loadInFlight = true;
  loading.value = true;
  error.value = '';
  try {
    const res = await aiPlatformApi.getWebConfig();
    applyConfig(res, true);
  } catch (e: unknown) {
    error.value = errText(e, '加载联网研究配置失败');
  } finally {
    loading.value = false;
    loadInFlight = false;
  }
}

async function toggleMaster(value: boolean | number | string) {
  if (!config.value || savingMaster.value) return;
  const next = value === true;
  if (next === config.value.enabled) return;
  const previous = config.value.enabled;
  config.value.enabled = next;
  savingMaster.value = true;
  try {
    const res = await aiPlatformApi.updateWebConfig({ enabled: next });
    applyConfig(res, false);
    ElMessage.success(next ? '联网研究已启用' : '联网研究已停用');
  } catch (e: unknown) {
    if (config.value) config.value.enabled = previous;
    ElMessage.error(errText(e, '更新联网研究总开关失败'));
  } finally {
    savingMaster.value = false;
  }
}

/** 用保存后返回的脱敏服务商更新配置，并丢弃该行已提交的密钥输入。 */
function applyProvider(provider: AiWebProviderConfig, saved: AiWebProviderConfig) {
  const merged: AiWebProviderConfig = {
    ...provider,
    ...saved,
    code: provider.code,
    options: saved.options ?? provider.options ?? {},
    optionFields: saved.optionFields?.length
      ? saved.optionFields
      : provider.optionFields,
  };
  if (config.value) {
    const index = config.value.providers.findIndex(
      (item) => item.code === provider.code,
    );
    if (index >= 0) config.value.providers[index] = merged;
  }
  const draft = drafts[provider.code];
  if (draft) {
    draft.apiKey = '';
    draft.enabled = merged.enabled === true;
    draft.options = buildOptions(merged);
  }
}

async function saveProvider(row: WebProviderRow) {
  const { provider, draft } = row;
  if (draft.saving || draft.clearing) return;
  const fields = optionFieldsOf(provider);
  const options: Record<string, string> = {};
  for (const field of fields) {
    options[field.key] = String(draft.options[field.key] ?? '').trim();
  }
  const payload: AiWebProviderPayload = { enabled: draft.enabled === true };
  // 只有声明了可选字段的服务商才提交 options，避免给无选项的服务商发空对象。
  if (fields.length > 0) payload.options = options;
  // 空 apiKey 不发送：留空即保持原有密钥，清空必须走单独的 clearApiKey 操作。
  const apiKey = draft.apiKey.trim();
  if (apiKey) payload.apiKey = apiKey;
  const name = provider.label || provider.code;
  draft.saving = true;
  try {
    const saved = await aiPlatformApi.saveWebProvider(provider.code, payload);
    applyProvider(provider, saved);
    draft.testResult = null;
    draft.testError = '';
    ElMessage.success(name + ' 配置已保存');
  } catch (e: unknown) {
    ElMessage.error(errText(e, '保存 ' + name + ' 配置失败'));
  } finally {
    draft.saving = false;
  }
}

/** 后端仅返回掩码；没有掩码说明服务端并未保存密钥（如无需密钥的 searchfree）。 */
function hasSavedKey(provider: AiWebProviderConfig): boolean {
  return (
    typeof provider.apiKeyMasked === 'string' &&
    provider.apiKeyMasked.trim().length > 0
  );
}

async function clearKey(row: WebProviderRow) {
  const { provider, draft } = row;
  if (draft.clearing || draft.saving) return;
  const name = provider.label || provider.code;
  const confirmText =
    provider.code === 'searchfree'
      ? '确定清空 ' + name + ' 已保存的 API Key？该服务商无需密钥也可使用。'
      : '确定清空 ' + name + ' 已保存的 API Key？清空后该服务商将显示为未配置，需要重新填写密钥。';
  try {
    await ElMessageBox.confirm(confirmText, '清空 API Key', {
      type: 'warning',
      confirmButtonText: '清空密钥',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  draft.clearing = true;
  try {
    const saved = await aiPlatformApi.saveWebProvider(provider.code, {
      clearApiKey: true,
    });
    applyProvider(provider, saved);
    draft.testResult = null;
    draft.testError = '';
    ElMessage.success(name + ' 的 API Key 已清空');
  } catch (e: unknown) {
    ElMessage.error(errText(e, '清空 ' + name + ' 的 API Key 失败'));
  } finally {
    draft.clearing = false;
  }
}

async function testProvider(row: WebProviderRow) {
  const { provider, draft } = row;
  if (draft.testing || draft.saving || draft.clearing) return;
  const name = provider.label || provider.code;
  draft.testing = true;
  draft.testError = '';
  try {
    const query = draft.testQuery.trim();
    const result = await aiPlatformApi.testWebProvider(
      provider.code,
      query || undefined,
    );
    draft.testResult = result;
    if (result.ok) {
      ElMessage.success(
        name + ' 测试通过，返回 ' + (result.resultCount ?? 0) + ' 条结果',
      );
    } else {
      ElMessage.warning(result.message || name + ' 测试未通过');
    }
  } catch (e: unknown) {
    draft.testResult = null;
    draft.testError = errText(e, '测试 ' + name + ' 失败');
    ElMessage.error(draft.testError);
  } finally {
    draft.testing = false;
  }
}

function apiKeyPlaceholder(provider: AiWebProviderConfig): string {
  if (!provider.configured) return '尚未配置，请输入 API Key';
  const mask =
    typeof provider.apiKeyMasked === 'string' ? provider.apiKeyMasked.trim() : '';
  return mask ? '已配置（' + mask + '），留空保持不变' : '已配置，留空保持不变';
}

/** 测试结果里的链接只允许 http/https，其余按纯文本展示。 */
function safeExternalUrl(value: unknown): string | undefined {
  if (typeof value !== 'string') return undefined;
  const raw = value.trim();
  if (!raw) return undefined;
  try {
    const url = new URL(raw);
    return url.protocol === 'http:' || url.protocol === 'https:'
      ? url.href
      : undefined;
  } catch {
    return undefined;
  }
}

function formatBytes(value: unknown): string {
  const n = Number(value);
  if (!Number.isFinite(n) || n <= 0) return '—';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) {
    const kb = n / 1024;
    return (Number.isInteger(kb) ? String(kb) : kb.toFixed(1)) + ' KB';
  }
  return (n / 1024 / 1024).toFixed(1) + ' MB';
}

onMounted(() => {
  if (isAdmin.value) {
    void load();
  } else {
    loading.value = false;
  }
});
</script>

<template>
  <section v-if="!isAdmin" class="aia-panel" aria-label="联网研究">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">联网研究</h2>
        <p class="aia-panel-sub">联网搜索服务商配置仅管理员可见。</p>
      </div>
    </div>
    <div class="aia-empty" role="status">
      <p class="aia-empty-title">仅管理员可以查看和配置联网研究</p>
      <p class="aia-muted aia-small">如需启用或调整联网检索，请联系管理员。</p>
    </div>
  </section>

  <section v-else class="aia-panel wr-panel" aria-label="联网研究">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">联网研究</h2>
        <p class="aia-panel-sub">
          管理联网搜索服务商与密钥。服务商的开关、可选字段和密钥修改后需点击该行“保存”生效；测试使用已保存的配置。
        </p>
      </div>
      <div class="aia-panel-actions">
        <el-button
          size="small"
          :loading="loading"
          :disabled="savingMaster || providerEditBusy"
          @click="load"
        >
          刷新
        </el-button>
      </div>
    </div>

    <div v-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button
        size="small"
        :loading="loading"
        :disabled="savingMaster || providerEditBusy"
        @click="load"
      >
        重试
      </el-button>
    </div>

    <div v-if="loading && !config" class="wr-loading" role="status" aria-live="polite">
      <span class="wr-loading__dot" aria-hidden="true"></span>
      正在加载联网研究配置…
    </div>

    <template v-else-if="config">
      <div class="wr-master">
        <div class="wr-master__copy">
          <div class="wr-master__title">
            <span>联网研究总开关</span>
            <span class="wr-state" :class="config.enabled ? 'is-on' : 'is-off'">
              {{ config.enabled ? '已启用' : '未启用' }}
            </span>
          </div>
          <p class="wr-master__desc">
            关闭后，所有专家都无法调用联网搜索或网页抓取；已保存的服务商配置与密钥不会删除。未授予权限的账号也不能使用。
          </p>
        </div>
        <el-switch
          :model-value="config.enabled"
          :loading="savingMaster"
          active-text="启用"
          inactive-text="停用"
          aria-label="联网研究总开关"
          @change="toggleMaster"
        />
      </div>

      <div class="aia-notice wr-rules">
        <p class="wr-rules__line">
          账号需要同时具备 <code class="aia-mono">ai.chat.web</code> 联网权限与
          <code class="aia-mono">report.tools.use</code>
          工具使用权限，才能调用联网搜索与网页抓取；仅配置服务商不会自动授权。
        </p>
        <p class="wr-rules__line">
          每日额度：联网搜索 <strong>{{ config.quota?.searchPerDay ?? '—' }}</strong> 次，网页抓取
          <strong>{{ config.quota?.fetchPerDay ?? '—' }}</strong> 篇；单次最多返回
          {{ config.limits?.maxResults ?? '—' }} 条，搜索请求超时
          {{ config.limits?.timeoutSeconds ?? '—' }} 秒，网页抓取超时
          {{ config.limits?.fetchTimeoutSeconds ?? '—' }} 秒，单页上限
          {{ formatBytes(config.limits?.fetchMaxBytes) }}，结果缓存
          {{ config.limits?.cacheTtlSeconds ?? '—' }} 秒。
        </p>
      </div>

      <div class="wr-list-head">
        <span class="aia-small aia-muted">
          共 {{ providerRows.length }} 个服务商，{{ configuredCount }} 个已配置
        </span>
        <span class="aia-small aia-muted">密钥只写不读，接口仅返回掩码。</span>
      </div>

      <div
        v-if="!loading && providerRows.length === 0"
        class="aia-empty"
        role="status"
      >
        <p class="aia-empty-title">暂无可配置的联网研究服务商</p>
        <p class="aia-muted aia-small">服务端没有返回服务商列表，可稍后重试。</p>
        <el-button size="small" @click="load">重试</el-button>
      </div>

      <ul v-else class="wr-list" aria-label="联网研究服务商">
        <li
          v-for="row in providerRows"
          :key="row.provider.code"
          class="wr-provider"
        >
          <div class="wr-provider__head">
            <div class="wr-provider__identity">
              <h3 class="wr-provider__name">
                {{ row.provider.label || row.provider.code }}
              </h3>
              <span class="wr-provider__code aia-small aia-mono">
                {{ row.provider.code }}
              </span>
              <el-tag
                size="small"
                effect="plain"
                :type="row.provider.configured ? 'success' : 'info'"
              >
                {{ row.provider.configured ? '已配置' : '未配置' }}
              </el-tag>
            </div>
            <label class="wr-provider__toggle">
              <span class="aia-small aia-muted">
                {{ row.draft.enabled ? '已启用' : '未启用' }}
              </span>
              <el-switch
                v-model="row.draft.enabled"
                :disabled="row.draft.saving || row.draft.clearing"
                :aria-label="'启用 ' + (row.provider.label || row.provider.code)"
              />
            </label>
          </div>

          <div class="wr-fields">
            <label class="wr-field">
              <span class="wr-field__label">API Key</span>
              <el-input
                v-model="row.draft.apiKey"
                type="password"
                show-password
                size="small"
                autocomplete="new-password"
                :placeholder="apiKeyPlaceholder(row.provider)"
                :disabled="row.draft.saving || row.draft.clearing"
                :aria-label="(row.provider.label || row.provider.code) + ' API Key'"
              />
              <span class="wr-field__hint">
                留空保持已有密钥；提交后不回显完整密钥。
              </span>
            </label>

            <label v-for="field in row.fields" :key="field.key" class="wr-field">
              <span class="wr-field__label">{{ field.label || field.key }}</span>
              <el-select
                v-if="field.key === 'region'"
                v-model="row.draft.options[field.key]"
                size="small"
                class="wr-field__control"
                :placeholder="field.placeholder || '请选择地区'"
                :aria-label="field.label || field.key"
              >
                <el-option
                  v-for="opt in REGION_OPTIONS"
                  :key="opt.value"
                  :label="opt.label"
                  :value="opt.value"
                />
              </el-select>
              <el-input
                v-else
                v-model="row.draft.options[field.key]"
                size="small"
                :placeholder="field.placeholder || '请输入'"
                :aria-label="field.label || field.key"
              />
              <span v-if="field.key === 'region'" class="wr-field__hint">
                cn = 国内，intl = 国际。
              </span>
            </label>
          </div>

          <div class="wr-provider__foot">
            <div class="wr-test">
              <el-input
                v-model="row.draft.testQuery"
                size="small"
                clearable
                placeholder="测试关键词（可选）"
                :aria-label="(row.provider.label || row.provider.code) + ' 测试关键词'"
                @keyup.enter="testProvider(row)"
              />
              <el-button
                size="small"
                :loading="row.draft.testing"
                :disabled="row.draft.saving || row.draft.clearing"
                @click="testProvider(row)"
              >
                测试
              </el-button>
            </div>
            <div class="wr-actions">
              <el-button
                type="primary"
                size="small"
                :loading="row.draft.saving"
                :disabled="row.draft.clearing || row.draft.testing"
                @click="saveProvider(row)"
              >
                保存
              </el-button>
              <el-button
                v-if="hasSavedKey(row.provider)"
                size="small"
                type="danger"
                plain
                :loading="row.draft.clearing"
                :disabled="row.draft.saving || row.draft.testing"
                @click="clearKey(row)"
              >
                清空密钥
              </el-button>
            </div>
          </div>

          <div
            v-if="row.draft.testResult || row.draft.testError"
            class="wr-result"
            :class="row.draft.testError || !row.draft.testResult?.ok ? 'is-bad' : 'is-ok'"
            role="status"
          >
            <template v-if="row.draft.testError">
              <p class="wr-result__head">测试失败：{{ row.draft.testError }}</p>
            </template>
            <template v-else-if="row.draft.testResult">
              <p class="wr-result__head">
                <span class="wr-result__state">
                  {{ row.draft.testResult.ok ? '测试通过' : '测试未通过' }}
                </span>
                <span>耗时 {{ row.draft.testResult.elapsedMs ?? '—' }} ms</span>
                <span>返回 {{ row.draft.testResult.resultCount ?? 0 }} 条</span>
              </p>
              <p v-if="row.draft.testResult.message" class="wr-result__message">
                {{ row.draft.testResult.message }}
              </p>
              <ul
                v-if="(row.draft.testResult.results || []).length > 0"
                class="wr-result__items"
              >
                <li
                  v-for="(item, i) in (row.draft.testResult.results || []).slice(0, 3)"
                  :key="i"
                >
                  <a
                    v-if="safeExternalUrl(item.url)"
                    :href="safeExternalUrl(item.url)"
                    target="_blank"
                    rel="noopener noreferrer"
                  >
                    {{ item.title || item.url }}
                  </a>
                  <span v-else class="wr-result__title">
                    {{ item.title || '（无标题）' }}
                  </span>
                  <span v-if="item.snippet" class="wr-result__snippet">
                    {{ item.snippet }}
                  </span>
                </li>
              </ul>
              <p
                v-if="row.draft.testResult.ok && (row.draft.testResult.results || []).length === 0"
                class="wr-result__message"
              >
                测试通过，但没有返回结果条目。
              </p>
            </template>
          </div>
        </li>
      </ul>
    </template>

    <div v-else-if="!loading && !error" class="aia-empty" role="status">
      <p class="aia-empty-title">暂无联网研究配置</p>
      <p class="aia-muted aia-small">还没有读取到服务端配置。</p>
      <el-button size="small" @click="load">重试</el-button>
    </div>
  </section>
</template>

<style scoped>
.wr-panel {
  min-width: 0;
}

.wr-loading {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 8px;
  padding: 28px 12px;
  border: 1px dashed var(--el-border-color);
  border-radius: 10px;
  color: var(--el-text-color-secondary);
  font-size: 12.5px;
}

.wr-loading__dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: var(--el-color-primary);
  animation: wr-pulse 1s ease-in-out infinite alternate;
}

@keyframes wr-pulse {
  from {
    opacity: 0.3;
    transform: scale(0.8);
  }
  to {
    opacity: 1;
    transform: scale(1.1);
  }
}

.wr-master {
  display: flex;
  align-items: center;
  justify-content: space-between;
  flex-wrap: wrap;
  gap: 10px 16px;
  padding: 12px 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  background: var(--el-fill-color-light);
}

.wr-master__copy {
  flex: 1 1 260px;
  min-width: 0;
}

.wr-master__title {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  color: var(--el-text-color-primary);
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.5;
}

.wr-master__desc {
  margin: 4px 0 0;
  color: var(--el-text-color-secondary);
  font-size: 12px;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.wr-state {
  padding: 1px 8px;
  border-radius: 999px;
  font-size: 11px;
  font-weight: 500;
  line-height: 1.6;
}

.wr-state.is-on {
  background: var(--el-color-success-light-9);
  color: var(--el-color-success);
}

.wr-state.is-off {
  background: var(--el-fill-color);
  color: var(--el-text-color-secondary);
}

.wr-rules {
  display: flex;
  flex-direction: column;
  gap: 4px;
}

.wr-rules__line {
  margin: 0;
  line-height: 1.7;
  overflow-wrap: anywhere;
}

.wr-rules .aia-mono {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--el-fill-color);
  font-size: 12px;
}

.wr-list-head {
  display: flex;
  flex-wrap: wrap;
  justify-content: space-between;
  gap: 4px 12px;
  min-width: 0;
}

.wr-list {
  margin: 0;
  padding: 0;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 12px;
  background: var(--el-bg-color);
  list-style: none;
  overflow: hidden;
}

.wr-provider {
  display: flex;
  flex-direction: column;
  gap: 10px;
  min-width: 0;
  padding: 14px 16px;
  border-bottom: 1px solid var(--el-border-color-extra-light);
}

.wr-provider:last-child {
  border-bottom: 0;
}

.wr-provider__head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
}

.wr-provider__identity {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
  min-width: 0;
}

.wr-provider__name {
  margin: 0;
  color: var(--el-text-color-primary);
  font-size: 14px;
  font-weight: 600;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.wr-provider__code {
  padding: 1px 5px;
  border-radius: 4px;
  background: var(--el-fill-color-light);
  overflow-wrap: anywhere;
}

.wr-provider__toggle {
  display: inline-flex;
  align-items: center;
  flex: 0 0 auto;
  gap: 8px;
}

.wr-fields {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 14px;
  min-width: 0;
}

.wr-field {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
}

.wr-field__label {
  color: var(--el-text-color-regular);
  font-size: 12px;
  font-weight: 500;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.wr-field__hint {
  color: var(--el-text-color-secondary);
  font-size: 11.5px;
  line-height: 1.55;
  overflow-wrap: anywhere;
}

.wr-field__control {
  width: 100%;
}

.wr-provider__foot {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 12px;
}

.wr-test {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  flex: 1 1 220px;
  gap: 6px;
  min-width: 0;
  max-width: 420px;
}

.wr-test .el-input {
  flex: 1 1 140px;
  min-width: 0;
}

.wr-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  flex: 0 1 auto;
  gap: 8px;
  margin-left: auto;
}

.wr-actions :deep(.el-button + .el-button) {
  margin-left: 0;
}

.wr-result {
  min-width: 0;
  padding: 8px 10px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 8px;
  background: var(--el-fill-color-lighter);
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.65;
}

.wr-result.is-ok {
  border-color: var(--el-color-success-light-7);
  background: var(--el-color-success-light-9);
}

.wr-result.is-bad {
  border-color: var(--el-color-danger-light-7);
  background: var(--el-color-danger-light-9);
}

.wr-result__head {
  display: flex;
  flex-wrap: wrap;
  gap: 4px 12px;
  margin: 0;
  font-weight: 500;
  overflow-wrap: anywhere;
}

.wr-result__state {
  font-weight: 600;
}

.wr-result.is-ok .wr-result__state {
  color: var(--el-color-success);
}

.wr-result.is-bad .wr-result__state {
  color: var(--el-color-danger);
}

.wr-result__message {
  margin: 4px 0 0;
  overflow-wrap: anywhere;
}

.wr-result__items {
  display: flex;
  flex-direction: column;
  gap: 4px;
  min-width: 0;
  margin: 6px 0 0;
  padding-left: 18px;
}

.wr-result__items li {
  min-width: 0;
  overflow-wrap: anywhere;
}

.wr-result__items a {
  color: var(--el-color-primary);
  text-decoration: underline;
  text-underline-offset: 2px;
  overflow-wrap: anywhere;
  word-break: break-word;
}

.wr-result__items a:focus-visible {
  border-radius: 2px;
  outline: 2px solid var(--el-color-primary);
  outline-offset: 2px;
}

.wr-result__title {
  color: var(--el-text-color-regular);
  font-weight: 500;
}

.wr-result__snippet {
  display: block;
  margin-top: 1px;
  color: var(--el-text-color-secondary);
  font-size: 11.5px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

@media (max-width: 760px) {
  .wr-fields {
    grid-template-columns: minmax(0, 1fr);
  }

  .wr-provider {
    padding: 12px;
  }

  .wr-provider__foot {
    align-items: stretch;
  }

  .wr-test {
    flex-basis: 100%;
    max-width: none;
  }

  .wr-actions {
    width: 100%;
    margin-left: 0;
  }

  .wr-actions :deep(.el-button) {
    flex: 1 1 auto;
  }

  .wr-master {
    align-items: flex-start;
  }
}

@media (prefers-reduced-motion: reduce) {
  .wr-loading__dot {
    animation: none;
  }
}
</style>
