<script lang="ts" setup>
/**
 * AI 运行中心 → 提示词：查看提示词注册表（按层分组）、内容、变量、版本历史；
 * 具备 report.prompt.update 权限的管理员可以编辑、恢复默认与回滚。
 */
import type { AiPromptItem, AiPromptRevision } from '#/api/ai/prompt';

import { computed, onMounted, ref, watch } from 'vue';
import { ElMessage, ElMessageBox } from 'element-plus';

import { useAccessStore } from '@vben/stores';

import {
  aiPromptApi,
  promptApiErrorCode,
  promptApiErrorMessage,
} from '#/api/ai/prompt';

import { displayTime } from '#/components/ai-prompt-preview/prompt-preview';

defineOptions({ name: 'AiAgentPromptPanel' });

const UPDATE_PERMISSION = 'report.prompt.update';

interface PromptLayerGroup {
  description: string;
  key: string;
  /** 例如 “固定安全护栏（只读）” */
  title: string;
  items: AiPromptItem[];
}

interface DiffLine {
  kind: 'add' | 'del' | 'same';
  text: string;
}

interface PromptDiff {
  added: number;
  approximate: boolean;
  lines: DiffLine[];
  removed: number;
}

const LAYERS: Array<{ description: string; key: string; label: string }> = [
  {
    key: 'L0',
    label: '固定安全护栏（只读）',
    description: '平台内置的安全边界与只读说明，任何账号都不能编辑。',
  },
  {
    key: 'L1',
    label: '平台约定',
    description: '平台统一的对话约定，具备权限的管理员可以调整。',
  },
  {
    key: 'L2',
    label: '业务模板',
    description: '按业务场景使用的模板，具备权限的管理员可以调整。',
  },
];

const accessStore = useAccessStore();
const canUpdate = computed(
  () =>
    Array.isArray(accessStore.accessCodes) && accessStore.accessCodes.includes(UPDATE_PERMISSION),
);

const items = ref<AiPromptItem[]>([]);
const loading = ref(false);
const error = ref('');
const selectedKey = ref('');
const draft = ref('');
const saving = ref(false);
const resetting = ref(false);
const rollingId = ref<null | number>(null);
const actionError = ref('');
const diffOpen = ref(false);

const revisions = ref<AiPromptRevision[]>([]);
const revisionsLoading = ref(false);
const revisionsError = ref('');

let loadSeq = 0;
let revisionsSeq = 0;

const selected = computed(
  () => items.value.find((item) => item.key === selectedKey.value) ?? null,
);

/** 编辑必须同时满足：后端声明可编辑、非只读、且当前账号有保存权限。 */
const itemCanEdit = computed(
  () =>
    !!selected.value &&
    canUpdate.value &&
    selected.value.editable === true &&
    selected.value.readOnly !== true,
);

const draftDirty = computed(
  () => !!selected.value && draft.value !== selected.value.content,
);
const maxLength = computed(() => {
  const value = Number(selected.value?.maxLength);
  return Number.isFinite(value) && value > 0 ? value : 0;
});
const overLimit = computed(
  () => maxLength.value > 0 && draft.value.length > maxLength.value,
);
const canSave = computed(
  () =>
    itemCanEdit.value &&
    draftDirty.value &&
    !overLimit.value &&
    !saving.value &&
    draft.value.trim().length > 0,
);
const busy = computed(
  () => saving.value || resetting.value || rollingId.value !== null,
);

const layerGroups = computed<PromptLayerGroup[]>(() => {
  const known = LAYERS.map((layer) => layer.key);
  const dynamicKeys = items.value
    .map((item) => item.layer || 'L2')
    .filter((key) => !known.includes(key));
  const keys = [...new Set([...known, ...dynamicKeys])];
  return keys
    .map((key) => {
      const layerItems = items.value.filter((item) => (item.layer || 'L2') === key);
      const preset = LAYERS.find((layer) => layer.key === key);
      const layerLabel = layerItems[0]?.layerLabel?.trim() || '';
      let title = preset?.label ?? (layerLabel || key);
      if (key === 'L0' && !title.includes('只读')) title = `${title}（只读）`;
      return {
        key,
        title,
        description: preset?.description ?? layerLabel,
        items: layerItems,
      };
    })
    .filter((group) => group.items.length > 0);
});

function diffText(text: string): string {
  return text.replace(/\r\n/g, '\n');
}

/** 简单的行级差异（LCS）；行数过多时退化为集合对比。 */
function buildPromptDiff(before: string, after: string): PromptDiff {
  if (before === after) return { added: 0, removed: 0, approximate: false, lines: [] };
  const a = diffText(before).split('\n');
  const b = diffText(after).split('\n');
  let prefix = 0;
  while (prefix < a.length && prefix < b.length && a[prefix] === b[prefix]) prefix += 1;
  let suffix = 0;
  while (
    suffix < a.length - prefix &&
    suffix < b.length - prefix &&
    a[a.length - 1 - suffix] === b[b.length - 1 - suffix]
  ) {
    suffix += 1;
  }
  const aMid = a.slice(prefix, a.length - suffix);
  const bMid = b.slice(prefix, b.length - suffix);
  const out: DiffLine[] = [];
  for (let i = 0; i < prefix; i += 1) out.push({ kind: 'same', text: a[i] ?? '' });
  let added = 0;
  let removed = 0;
  let approximate = false;
  if (aMid.length * bMid.length > 250_000) {
    approximate = true;
    const aSet = new Set(aMid);
    const bSet = new Set(bMid);
    for (const line of aMid) {
      if (!bSet.has(line)) { out.push({ kind: 'del', text: line }); removed += 1; }
    }
    for (const line of bMid) {
      if (!aSet.has(line)) { out.push({ kind: 'add', text: line }); added += 1; }
    }
  } else {
    const n = aMid.length;
    const m = bMid.length;
    const table: Uint32Array[] = Array.from({ length: n + 1 }, () => new Uint32Array(m + 1));
    for (let i = n - 1; i >= 0; i -= 1) {
      const row = table[i]!;
      const nextRow = table[i + 1]!;
      for (let j = m - 1; j >= 0; j -= 1) {
        row[j] =
          aMid[i] === bMid[j]
            ? (nextRow[j + 1] ?? 0) + 1
            : Math.max(nextRow[j] ?? 0, row[j + 1] ?? 0);
      }
    }
    let i = 0;
    let j = 0;
    while (i < n && j < m) {
      if (aMid[i] === bMid[j]) {
        out.push({ kind: 'same', text: aMid[i] ?? '' });
        i += 1;
        j += 1;
      } else if ((table[i + 1]![j] ?? 0) >= (table[i]![j + 1] ?? 0)) {
        out.push({ kind: 'del', text: aMid[i] ?? '' });
        removed += 1;
        i += 1;
      } else {
        out.push({ kind: 'add', text: bMid[j] ?? '' });
        added += 1;
        j += 1;
      }
    }
    while (i < n) {
      out.push({ kind: 'del', text: aMid[i] ?? '' });
      removed += 1;
      i += 1;
    }
    while (j < m) {
      out.push({ kind: 'add', text: bMid[j] ?? '' });
      added += 1;
      j += 1;
    }
  }
  const tail = a.slice(a.length - suffix);
  for (const line of tail) out.push({ kind: 'same', text: line });
  return { added, removed, approximate, lines: out };
}

const promptDiff = computed(() =>
  buildPromptDiff(selected.value?.defaultContent ?? '', selected.value?.content ?? ''),
);

function diffLineText(line: DiffLine): string {
  const prefix = line.kind === 'add' ? '+' : line.kind === 'del' ? '-' : ' ';
  return `${prefix} ${line.text}\n`;
}

function actionLabel(action: string): string {
  switch (String(action || '').toLowerCase()) {
    case 'save': return '保存';
    case 'reset': return '恢复默认';
    case 'rollback': return '回滚';
    default: return action || '变更';
  }
}

function actionErr(e: unknown, fallback: string): string {
  const code = promptApiErrorCode(e);
  const raw = promptApiErrorMessage(e, fallback);
  if (String(code) === '4030' || /permission|权限|forbidden/i.test(raw)) {
    return `${raw}（保存、恢复默认与回滚提示词需要 ${UPDATE_PERMISSION} 权限，请联系管理员授权）`;
  }
  return raw;
}

async function loadRevisions(key: string) {
  const seq = ++revisionsSeq;
  revisionsLoading.value = true;
  revisionsError.value = '';
  try {
    const list = await aiPromptApi.listPromptRevisions(key);
    if (seq !== revisionsSeq || selectedKey.value !== key) return;
    revisions.value = Array.isArray(list) ? list : [];
  } catch (e) {
    if (seq !== revisionsSeq || selectedKey.value !== key) return;
    revisions.value = [];
    revisionsError.value = promptApiErrorMessage(e, '加载版本历史失败');
  } finally {
    if (seq === revisionsSeq) revisionsLoading.value = false;
  }
}

function applyUpdated(
  key: string,
  updated: AiPromptItem | null | undefined,
  fallbackContent?: string,
) {
  const index = items.value.findIndex((item) => item.key === key);
  if (index >= 0 && updated && updated.key) {
    items.value.splice(index, 1, { ...items.value[index], ...updated });
  }
  if (selectedKey.value === key) {
    draft.value = updated?.content ?? fallbackContent ?? selected.value?.content ?? '';
  }
}

watch(selectedKey, (key) => {
  const current = items.value.find((item) => item.key === key) ?? null;
  draft.value = current?.content ?? '';
  actionError.value = '';
  diffOpen.value = false;
  revisions.value = [];
  revisionsError.value = '';
  revisionsLoading.value = false;
  revisionsSeq += 1;
  if (key) void loadRevisions(key);
});

async function loadPrompts(options: { keepDraft?: boolean } = {}) {
  const seq = ++loadSeq;
  loading.value = true;
  error.value = '';
  try {
    const list = await aiPromptApi.listPrompts();
    if (seq !== loadSeq) return;
    items.value = Array.isArray(list) ? list : [];
    const stillExists = items.value.some((item) => item.key === selectedKey.value);
    if (!stillExists) {
      selectedKey.value = items.value[0]?.key ?? '';
      if (!selectedKey.value) {
        draft.value = '';
        revisions.value = [];
      }
    } else {
      if (!options.keepDraft) {
        draft.value = selected.value?.content ?? '';
      }
      if (selectedKey.value) void loadRevisions(selectedKey.value);
    }
  } catch (e) {
    if (seq !== loadSeq) return;
    items.value = [];
    revisions.value = [];
    error.value = promptApiErrorMessage(e, '加载提示词失败');
  } finally {
    if (seq === loadSeq) loading.value = false;
  }
}

async function refreshAll() {
  if (draftDirty.value && itemCanEdit.value) {
    try {
      await ElMessageBox.confirm(
        '当前有未保存的修改，刷新后会丢失。',
        '刷新提示词',
        { type: 'warning', confirmButtonText: '丢弃修改并刷新', cancelButtonText: '取消' },
      );
    } catch {
      return;
    }
  }
  await loadPrompts();
}

function selectPrompt(key: string) {
  if (key === selectedKey.value) return;
  const target = items.value.find((item) => item.key === key);
  if (!target) return;
  if (draftDirty.value && itemCanEdit.value) {
    void ElMessageBox.confirm(
      '当前有未保存的修改，切换后修改会丢失。',
      '切换提示词',
      { type: 'warning', confirmButtonText: '丢弃修改并切换', cancelButtonText: '取消' },
    )
      .then(() => {
        selectedKey.value = key;
      })
      .catch(() => {});
    return;
  }
  selectedKey.value = key;
}

function discardDraft() {
  draft.value = selected.value?.content ?? '';
  actionError.value = '';
}

async function savePrompt() {
  const current = selected.value;
  if (!current || !itemCanEdit.value || !canSave.value || busy.value) return;
  saving.value = true;
  actionError.value = '';
  try {
    const updated = await aiPromptApi.updatePrompt(current.key, draft.value);
    applyUpdated(current.key, updated, draft.value);
    ElMessage.success('提示词已保存，下一次预览与发送将使用新内容。');
    await loadRevisions(current.key);
  } catch (e) {
    actionError.value = actionErr(e, '保存提示词失败');
  } finally {
    saving.value = false;
  }
}

async function resetDefault() {
  const current = selected.value;
  if (!current || !itemCanEdit.value || busy.value) return;
  try {
    await ElMessageBox.confirm(
      `确认将「${current.title || current.key}」恢复默认？当前自定义内容会被替换为平台默认，并保留在版本历史中。`,
      '恢复默认提示词',
      { type: 'warning', confirmButtonText: '恢复默认', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  resetting.value = true;
  actionError.value = '';
  try {
    const updated = await aiPromptApi.resetPrompt(current.key);
    applyUpdated(current.key, updated);
    ElMessage.success('已恢复默认提示词。');
    await loadRevisions(current.key);
  } catch (e) {
    actionError.value = actionErr(e, '恢复默认失败');
  } finally {
    resetting.value = false;
  }
}

async function rollbackRevision(revision: AiPromptRevision) {
  const current = selected.value;
  if (!current || !itemCanEdit.value || busy.value) return;
  try {
    await ElMessageBox.confirm(
      `确认将「${current.title || current.key}」回滚到 v${revision.version}（${actionLabel(revision.action)} · ${revision.actorName || '系统'} · ${displayTime(revision.createTime)}）？当前内容会先记录到版本历史。`,
      '回滚提示词版本',
      { type: 'warning', confirmButtonText: '确认回滚', cancelButtonText: '取消' },
    );
  } catch {
    return;
  }
  rollingId.value = revision.id;
  actionError.value = '';
  try {
    const updated = await aiPromptApi.rollbackPrompt(current.key, revision.id);
    applyUpdated(current.key, updated);
    ElMessage.success(`已回滚到 v${revision.version}。`);
    await loadRevisions(current.key);
  } catch (e) {
    actionError.value = actionErr(e, '回滚提示词失败');
  } finally {
    rollingId.value = null;
  }
}

onMounted(() => {
  void loadPrompts();
});
</script>

<template>
  <section class="aia-panel prompt-panel" aria-label="提示词管理">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">提示词</h2>
        <p class="aia-panel-sub">
          查看平台最终生效的提示词、可用变量与版本历史。修改仅对具备保存权限的管理员开放；所有登录账号均可阅读。
        </p>
      </div>
      <div class="aia-panel-actions">
        <span class="prompt-access-badge" :class="canUpdate ? 'is-editable' : 'is-readonly'">
          {{ canUpdate ? '可编辑提示词' : '只读' }}
        </span>
        <el-button size="small" :loading="loading" @click="refreshAll">刷新</el-button>
      </div>
    </div>

    <div v-if="!canUpdate" class="prompt-readonly-note" role="note">
      <span>当前账号为只读：可查看全部提示词和版本历史。若需修改，请联系管理员授予 <code>report.prompt.update</code> 权限。</span>
    </div>

    <div v-if="loading && !items.length" class="prompt-loading" role="status" aria-live="polite" aria-busy="true">
      <el-skeleton animated :rows="5" />
      <span class="aia-small aia-muted">正在加载提示词…</span>
    </div>

    <div v-else-if="error" class="aia-error" role="alert">
      <span>{{ error }}</span>
      <el-button size="small" @click="loadPrompts()">重试</el-button>
    </div>

    <div v-else-if="!items.length" class="aia-empty">
      <div class="aia-empty-title">暂无提示词</div>
      <div class="aia-small">当前部署没有返回任何提示词注册项。</div>
    </div>

    <div v-else class="prompt-workspace">
      <aside class="prompt-list" aria-label="提示词分组列表">
        <div v-for="group in layerGroups" :key="group.key" class="prompt-group">
          <div class="prompt-group-head">
            <span class="prompt-layer-tag">{{ group.key }}</span>
            <span class="prompt-layer-label">{{ group.title }}</span>
          </div>
          <p v-if="group.description" class="prompt-group-desc">{{ group.description }}</p>
          <ul class="prompt-items">
            <li v-for="item in group.items" :key="item.key">
              <button
                type="button"
                class="prompt-item"
                :class="{ 'is-active': item.key === selectedKey }"
                :aria-pressed="item.key === selectedKey ? 'true' : 'false'"
                :aria-label="'查看提示词 ' + (item.title || item.name || item.key)"
                @click="selectPrompt(item.key)"
              >
                <span class="prompt-item-title">{{ item.title || item.name || item.key }}</span>
                <code class="prompt-item-key">{{ item.key }}</code>
                <span class="prompt-item-desc">{{ item.description }}</span>
                <span class="prompt-item-tags">
                  <span class="prompt-chip">{{ item.chars }} 字</span>
                  <span class="prompt-chip" :class="{ 'is-custom': item.custom }">
                    {{ item.custom ? '已自定义' : '默认' }}
                  </span>
                  <span class="prompt-chip" :class="{ 'is-inuse': item.inUse }">
                    {{ item.inUse ? '使用中' : '未使用' }}
                  </span>
                </span>
              </button>
            </li>
          </ul>
        </div>
      </aside>

      <div v-if="selected" class="prompt-detail" aria-live="polite">
        <header class="prompt-detail-head">
          <div class="prompt-detail-title-row">
            <h3 class="prompt-detail-title">{{ selected.title || selected.name || selected.key }}</h3>
            <span class="prompt-chip" :class="{ 'is-custom': selected.custom }">
              {{ selected.custom ? '已自定义' : '默认内容' }}
            </span>
            <span class="prompt-chip" :class="{ 'is-inuse': selected.inUse }">
              {{ selected.inUse ? '使用中' : '未使用' }}
            </span>
          </div>
          <p v-if="selected.description" class="prompt-detail-desc">{{ selected.description }}</p>
          <dl class="prompt-meta">
            <div class="prompt-meta-item">
              <dt>Key</dt>
              <dd><code>{{ selected.key }}</code></dd>
            </div>
            <div class="prompt-meta-item">
              <dt>分组</dt>
              <dd>{{ selected.group || "—" }}</dd>
            </div>
            <div class="prompt-meta-item">
              <dt>层级</dt>
              <dd>{{ selected.layer }} {{ selected.layerLabel }}</dd>
            </div>
            <div class="prompt-meta-item">
              <dt>字符</dt>
              <dd>{{ selected.chars }} 字<span v-if="selected.defaultChars !== selected.chars">（默认 {{ selected.defaultChars }} 字）</span></dd>
            </div>
            <div class="prompt-meta-item">
              <dt>版本</dt>
              <dd>v{{ selected.version ?? 0 }}</dd>
            </div>
            <div class="prompt-meta-item">
              <dt>更新</dt>
              <dd>
                {{ selected.updatedBy || "系统" }} ·
                {{ displayTime(selected.updateTime || selected.updatedAt) }}
              </dd>
            </div>
          </dl>
        </header>

        <div v-if="selected.usageNote || selected.inUse === false" class="prompt-usage-note" role="note">
          <strong>使用说明：</strong>{{ selected.usageNote || "当前未被任何已启用的能力引用。" }}
        </div>

        <div v-if="!selected.editable || selected.readOnly" class="prompt-readonly-banner" role="note">
          <strong>只读：</strong>{{ selected.readOnlyReason || "该提示词由平台固定，不能编辑。" }}
        </div>

        <section class="prompt-section" aria-label="当前生效内容">
          <div class="prompt-section-head">
            <h4>当前生效内容</h4>
            <span class="prompt-section-hint">下一次预览与发送使用这里的内容</span>
          </div>
          <pre class="prompt-content" tabindex="0">{{ selected.content || "（空内容）" }}</pre>
        </section>

        <section class="prompt-section" aria-label="可用变量">
          <div class="prompt-section-head">
            <h4>可用变量</h4>
          </div>
          <div v-if="selected.variables && selected.variables.length" class="prompt-variables">
            <code v-for="variable in selected.variables" :key="variable" class="prompt-variable">{{ variable }}</code>
          </div>
          <p v-else class="prompt-section-hint">该提示词没有可用的模板变量。</p>
        </section>

        <section class="prompt-section" aria-label="与默认差异">
          <div class="prompt-section-head">
            <h4>与默认差异</h4>
            <el-button
              text
              size="small"
              :aria-expanded="diffOpen ? 'true' : 'false'"
              @click="diffOpen = !diffOpen"
            >
              {{ diffOpen ? '收起差异' : '与默认差异' }}
            </el-button>
            <span v-if="promptDiff.lines.length" class="prompt-diff-summary">
              +{{ promptDiff.added }} 行 / -{{ promptDiff.removed }} 行
              <span v-if="promptDiff.approximate">（差异较多，仅按行集合对比）</span>
            </span>
          </div>
          <template v-if="diffOpen">
            <p v-if="!promptDiff.lines.length" class="prompt-section-hint">当前生效内容与默认内容一致。</p>
            <pre v-else class="prompt-diff" tabindex="0" aria-label="与默认提示词的行级差异"><span
              v-for="(line, index) in promptDiff.lines"
              :key="index"
              class="prompt-diff-line"
              :class="'is-' + line.kind"
            >{{ diffLineText(line) }}</span></pre>
          </template>
        </section>

        <section v-if="itemCanEdit" class="prompt-section prompt-editor-section" aria-label="编辑提示词">
          <div class="prompt-section-head">
            <h4><label for="prompt-editor">编辑内容</label></h4>
            <span class="prompt-charcount" :class="{ 'is-over': overLimit }" aria-live="polite">
              {{ draft.length }} / {{ maxLength || "无限制" }} 字符
            </span>
          </div>
          <el-input
            id="prompt-editor"
            v-model="draft"
            type="textarea"
            :rows="14"
            resize="vertical"
            :disabled="saving"
            aria-label="编辑提示词内容"
            placeholder="输入提示词内容"
          />
          <p v-if="overLimit" class="prompt-limit-error" role="alert">
            已超出最大长度 {{ maxLength }} 字符，请删减后再保存。
          </p>
          <p v-else-if="draft.trim().length === 0 && draftDirty" class="prompt-limit-error" role="alert">
            提示词内容不能为空。
          </p>
          <div class="prompt-editor-actions">
            <el-button
              type="primary"
              size="small"
              :loading="saving"
              :disabled="!canSave || busy"
              @click="savePrompt"
            >
              保存修改
            </el-button>
            <el-button size="small" :loading="resetting" :disabled="!selected.custom || busy" @click="resetDefault">
              恢复默认
            </el-button>
            <el-button size="small" :disabled="!draftDirty || busy" @click="discardDraft">放弃修改</el-button>
            <span v-if="draftDirty" class="prompt-dirty-hint">有未保存的修改</span>
          </div>
          <p class="prompt-section-hint">保存后立即对下一次发送生效；每次保存、恢复默认或回滚都会记录版本。</p>
        </section>

        <div v-if="actionError" class="aia-error prompt-action-error" role="alert">
          <span>{{ actionError }}</span>
        </div>

        <section class="prompt-section prompt-history" aria-label="版本历史">
          <div class="prompt-section-head">
            <h4>版本历史</h4>
            <el-button text size="small" :loading="revisionsLoading" @click="loadRevisions(selected.key)">刷新历史</el-button>
          </div>
          <div v-if="revisionsLoading && !revisions.length" class="prompt-history-loading" role="status">
            <el-skeleton animated :rows="2" />
          </div>
          <div v-else-if="revisionsError" class="aia-error" role="alert">
            <span>{{ revisionsError }}</span>
            <el-button size="small" @click="loadRevisions(selected.key)">重试</el-button>
          </div>
          <p v-else-if="!revisions.length" class="prompt-section-hint">
            暂无版本记录：当前使用平台默认内容。
          </p>
          <ol v-else class="prompt-revisions">
            <li v-for="revision in revisions" :key="revision.id" class="prompt-revision">
              <div class="prompt-rev-head">
                <span class="prompt-rev-version">v{{ revision.version }}</span>
                <span class="prompt-chip">{{ actionLabel(revision.action) }}</span>
                <span class="prompt-rev-meta">
                  {{ revision.actorName || "系统" }} · {{ displayTime(revision.createTime) }} · {{ revision.chars }} 字
                </span>
                <el-button
                  v-if="itemCanEdit"
                  size="small"
                  :loading="rollingId === revision.id"
                  :disabled="busy && rollingId !== revision.id"
                  @click="rollbackRevision(revision)"
                >
                  回滚到此版本
                </el-button>
              </div>
              <details class="prompt-rev-details">
                <summary>查看该版本内容</summary>
                <pre tabindex="0">{{ revision.content || "（空内容）" }}</pre>
              </details>
            </li>
          </ol>
        </section>
      </div>
    </div>
  </section>
</template>

<style scoped>
.prompt-panel {
  min-width: 0;
}

.prompt-readonly-note {
  padding: 8px 12px;
  border: 1px solid var(--el-color-info-light-7, #d3d4d6);
  border-radius: 8px;
  background: var(--el-fill-color-lighter, #fafafa);
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.6;
}

.prompt-access-badge {
  display: inline-flex;
  align-items: center;
  padding: 2px 8px;
  border-radius: 999px;
  font-size: 12px;
  line-height: 1.6;
  white-space: nowrap;
}

.prompt-access-badge.is-readonly {
  background: var(--el-fill-color, #f0f2f5);
  color: var(--el-text-color-secondary, #909399);
}

.prompt-access-badge.is-editable {
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
}

.prompt-loading {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 4px 0;
}

.prompt-workspace {
  display: grid;
  grid-template-columns: minmax(220px, 300px) minmax(0, 1fr);
  gap: 12px;
  height: clamp(460px, 68vh, 820px);
  min-height: 0;
  min-width: 0;
}

.prompt-list,
.prompt-detail {
  min-width: 0;
  min-height: 0;
  overflow-y: auto;
  overscroll-behavior: contain;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 10px;
  scrollbar-width: thin;
}

.prompt-list {
  padding: 8px;
  background: var(--el-fill-color-lighter, #fafafa);
}

.prompt-group + .prompt-group {
  margin-top: 10px;
}

.prompt-group-head {
  display: flex;
  align-items: center;
  gap: 6px;
  padding: 4px 4px 2px;
}

.prompt-layer-tag {
  display: inline-flex;
  padding: 1px 6px;
  border-radius: 4px;
  background: var(--el-color-primary-light-9, #ecf5ff);
  color: var(--el-color-primary, #409eff);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  font-weight: 700;
}

.prompt-layer-label {
  font-size: 12px;
  font-weight: 600;
  color: var(--el-text-color-regular, #606266);
  overflow-wrap: anywhere;
}

.prompt-group-desc {
  margin: 0 4px 6px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  line-height: 1.5;
}

.prompt-items {
  display: flex;
  flex-direction: column;
  gap: 4px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.prompt-item {
  display: flex;
  flex-direction: column;
  gap: 3px;
  width: 100%;
  padding: 8px 9px;
  border: 1px solid transparent;
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
}

.prompt-item:hover {
  background: var(--el-fill-color-light, #f5f7fa);
}

.prompt-item.is-active {
  border-color: var(--el-color-primary-light-7, #b3d8ff);
  background: var(--el-color-primary-light-9, #ecf5ff);
}

.prompt-item-title {
  font-size: 13px;
  font-weight: 600;
  line-height: 1.35;
  overflow-wrap: anywhere;
}

.prompt-item-key {
  color: var(--el-text-color-secondary, #909399);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11px;
  overflow-wrap: anywhere;
}

.prompt-item-desc {
  display: -webkit-box;
  overflow: hidden;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  line-height: 1.45;
  overflow-wrap: anywhere;
}

.prompt-item-tags {
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
  margin-top: 2px;
}

.prompt-chip {
  display: inline-flex;
  align-items: center;
  padding: 1px 6px;
  border-radius: 999px;
  background: var(--el-fill-color, #f0f2f5);
  color: var(--el-text-color-regular, #606266);
  font-size: 11px;
  line-height: 1.6;
  white-space: nowrap;
}

.prompt-chip.is-custom {
  background: var(--el-color-warning-light-9, #fdf6ec);
  color: var(--el-color-warning-dark-2, #b88230);
}

.prompt-chip.is-inuse {
  background: var(--el-color-success-light-9, #f0f9eb);
  color: var(--el-color-success-dark-2, #529b2e);
}

.prompt-detail {
  display: flex;
  flex-direction: column;
  gap: 14px;
  padding: 14px 16px;
}

.prompt-detail-head {
  display: flex;
  flex-direction: column;
  gap: 6px;
}

.prompt-detail-title-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
}

.prompt-detail-title {
  margin: 0;
  font-size: 17px;
  font-weight: 650;
  line-height: 1.4;
  overflow-wrap: anywhere;
}

.prompt-detail-desc {
  margin: 0;
  color: var(--el-text-color-regular, #606266);
  font-size: 13px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.prompt-meta {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
  gap: 6px 14px;
  margin: 2px 0 0;
}

.prompt-meta-item {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 4px 6px;
  min-width: 0;
  font-size: 12px;
}

.prompt-meta-item dt {
  flex: none;
  color: var(--el-text-color-secondary, #909399);
}

.prompt-meta-item dd {
  margin: 0;
  color: var(--el-text-color-regular, #606266);
  overflow-wrap: anywhere;
}

.prompt-meta-item code {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 11.5px;
}

.prompt-readonly-banner,
.prompt-usage-note {
  padding: 8px 12px;
  border-radius: 8px;
  font-size: 12px;
  line-height: 1.6;
  overflow-wrap: anywhere;
}

.prompt-readonly-banner {
  border: 1px solid var(--el-color-info-light-7, #d3d4d6);
  background: var(--el-fill-color-lighter, #fafafa);
  color: var(--el-text-color-regular, #606266);
}

.prompt-usage-note {
  border: 1px dashed var(--el-border-color, #dcdfe6);
  background: transparent;
  color: var(--el-text-color-secondary, #909399);
}

.prompt-section {
  display: flex;
  flex-direction: column;
  gap: 8px;
  min-width: 0;
}

.prompt-section-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 4px 10px;
}

.prompt-section-head h4 {
  margin: 0;
  font-size: 13.5px;
  font-weight: 600;
  line-height: 1.5;
}

.prompt-section-hint {
  margin: 0;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.55;
}

.prompt-content {
  margin: 0;
  padding: 12px 14px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
  background: var(--el-fill-color-light, #f5f7fa);
  color: var(--el-text-color-primary, #303133);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.65;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
  tab-size: 2;
}

.prompt-variables {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.prompt-variable {
  padding: 2px 8px;
  border: 1px solid var(--el-border-color, #dcdfe6);
  border-radius: 6px;
  background: var(--el-fill-color-light, #f5f7fa);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  overflow-wrap: anywhere;
}

.prompt-diff-summary {
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
}

.prompt-diff {
  max-height: 320px;
  margin: 0;
  padding: 8px 0;
  overflow: auto;
  overscroll-behavior: contain;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
  background: var(--el-fill-color-lighter, #fafafa);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

.prompt-diff-line {
  display: block;
  padding: 0 10px;
}

.prompt-diff-line.is-add {
  background: var(--el-color-success-light-9, #f0f9eb);
  color: var(--el-color-success-dark-2, #529b2e);
}

.prompt-diff-line.is-del {
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger-dark-2, #c45656);
}

.prompt-diff-line.is-same {
  color: var(--el-text-color-secondary, #909399);
}

.prompt-editor-section :deep(.el-textarea__inner) {
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
}

.prompt-charcount {
  margin-left: auto;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  font-variant-numeric: tabular-nums;
}

.prompt-charcount.is-over {
  color: var(--el-color-danger, #f56c6c);
  font-weight: 600;
}

.prompt-limit-error {
  margin: 0;
  color: var(--el-color-danger, #f56c6c);
  font-size: 12px;
  line-height: 1.55;
}

.prompt-editor-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 8px;
}

.prompt-editor-actions .el-button + .el-button {
  margin-left: 0;
}

.prompt-dirty-hint {
  color: var(--el-color-warning-dark-2, #b88230);
  font-size: 12px;
}

.prompt-action-error {
  margin: 0;
}

.prompt-history-loading {
  padding: 2px 0;
}

.prompt-revisions {
  display: flex;
  flex-direction: column;
  gap: 8px;
  margin: 0;
  padding: 0;
  list-style: none;
}

.prompt-revision {
  padding: 8px 10px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
}

.prompt-rev-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px 8px;
}

.prompt-rev-version {
  font-size: 12.5px;
  font-weight: 600;
}

.prompt-rev-meta {
  margin-right: auto;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.prompt-rev-details {
  margin-top: 4px;
}

.prompt-rev-details summary {
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.6;
  cursor: pointer;
}

.prompt-rev-details pre {
  max-height: 240px;
  margin: 6px 0 0;
  padding: 8px 10px;
  overflow: auto;
  overscroll-behavior: contain;
  border-radius: 6px;
  background: var(--el-fill-color-light, #f5f7fa);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  overflow-wrap: anywhere;
}

@media (max-width: 860px) {
  .prompt-workspace {
    grid-template-columns: minmax(0, 1fr);
    grid-template-rows: minmax(160px, 34%) minmax(0, 1fr);
    height: clamp(480px, 72vh, 820px);
  }
}
</style>
