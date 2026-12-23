<script lang="ts" setup>
import { computed, onMounted, reactive, ref, watch } from 'vue';
import { useRoute } from 'vue-router';

import { ElMessage } from 'element-plus';

import {
  aiKnowledgeApi,
  type AiKnowledgeChunk,
  type AiKnowledgeRetrievalHit,
  type AiKnowledgeRetrievalResult,
  type AiKnowledgeSource,
  type AiKnowledgeSourceDetail,
  type AiKnowledgeSourcePreview,
} from '#/api/ai/r9';
import { aiPlatformApi, type AiKnowledge } from '#/api/ai/platform';

defineOptions({ name: 'AiKnowledgeSourcesPanel' });

const route = useRoute();
const loading = ref(false);
const error = ref('');
const docs = ref<AiKnowledge[]>([]);
const sources = ref<AiKnowledgeSource[]>([]);
const logs = ref<any[]>([]);
const usedToday = ref(0);
const dayLimit = ref(120);
const busyId = ref<number | null>(null);

const kind = ref<'text' | 'upload' | 'url'>('text');
const form = reactive({ title: '', content: '', url: '', tags: 'R9', visibility: 'private', roleId: null as number | null });
const pickedFile = ref<File | null>(null);
const previewBusy = ref(false);
const previewError = ref('');
const preview = ref<AiKnowledgeSourcePreview | null>(null);
const previewDetail = ref<AiKnowledgeSourceDetail | null>(null);
const previewChunk = ref<AiKnowledgeChunk | null>(null);

const query = ref('');
const queryLimit = ref(5);
const retrieving = ref(false);
const retrievalError = ref('');
const retrieval = ref<AiKnowledgeRetrievalResult | null>(null);
const queryMode = ref<'enabled' | 'preview'>('enabled');
const selectedHit = ref<AiKnowledgeRetrievalHit | null>(null);
const selectedChunk = ref<AiKnowledgeChunk | null>(null);
const chunkError = ref('');
const chunkLoading = ref(false);

const currentSource = computed(() => previewDetail.value?.source || preview.value?.source || null);

function msg(e: unknown, fallback: string) {
  const x = e as any;
  return x?.response?.data?.message || x?.message || fallback;
}

function tagsOf(value: unknown): string[] {
  if (Array.isArray(value)) return value.map(String);
  try { const a = JSON.parse(String(value || '[]')); return Array.isArray(a) ? a.map(String) : []; } catch { return []; }
}

function shortHash(s: string) { return s ? s.slice(0, 16) + '…' : '—'; }
function fmt(s: null | string | undefined) { return s ? String(s).replace('T', ' ').slice(0, 19) : '—'; }
function safeUrl(s?: string) { return !!s && /^https?:\/\//i.test(s); }
function bytesToB64(buf: ArrayBuffer) {
  const bytes = new Uint8Array(buf);
  let binary = '';
  const step = 0x8000;
  for (let i = 0; i < bytes.length; i += step) binary += String.fromCharCode(...bytes.subarray(i, i + step));
  return btoa(binary);
}

async function loadLists() {
  loading.value = true;
  error.value = '';
  try {
    const res: any = await aiPlatformApi.listKnowledge({ limit: 50, offset: 0 });
    docs.value = (res.items || []) as AiKnowledge[];
    const out: AiKnowledgeSource[] = [];
    for (const doc of docs.value.filter((d) => tagsOf((d as any).tags).includes('R9-source')).slice(0, 30)) {
      try {
        const ls = await aiKnowledgeApi.listDocSources(doc.id);
        out.push(...(ls.items || []));
      } catch { /* 单条失败不阻塞其他来源 */ }
    }
    sources.value = out;
    try {
      const lg = await aiKnowledgeApi.listRetrievalLogs(20);
      logs.value = lg.items || [];
      usedToday.value = lg.usedToday || 0;
      dayLimit.value = lg.limit || 120;
    } catch { /* 权限错误/网络错误由测试按钮再显示 */ }
  } catch (e: unknown) {
    error.value = msg(e, '加载知识源失败');
  } finally { loading.value = false; }
}

function chooseKind(k: 'text' | 'upload' | 'url') { kind.value = k; previewError.value = ''; }
function onFilePick(e: Event) { const f = (e.target as HTMLInputElement).files?.[0] || null; pickedFile.value = f; }

async function makePreview() {
  if (previewBusy.value) return;
  previewError.value = '';
  if (kind.value === 'text' && !form.content.trim()) { previewError.value = '请填写要导入的文本内容'; return; }
  if (kind.value === 'url' && !form.url.trim()) { previewError.value = '请填写公网 http(s) URL'; return; }
  if (kind.value === 'upload' && !pickedFile.value) { previewError.value = '请选择 txt / md / docx / pdf 文件'; return; }
  if (kind.value === 'upload' && pickedFile.value!.size > 10 * 1024 * 1024) { previewError.value = '单个文件不能超过 10 MiB'; return; }
  previewBusy.value = true;
  try {
    const base = {
      title: form.title.trim(), tags: form.tags.split(/[,，;\n]/).map((s) => s.trim()).filter(Boolean),
      visibility: form.visibility, roleId: form.visibility === 'role' ? form.roleId : null,
    };
    let payload: any = { ...base, kind: kind.value };
    if (kind.value === 'text') payload = { ...payload, content: form.content };
    else if (kind.value === 'url') payload = { ...payload, url: form.url.trim() };
    else {
      const f = pickedFile.value!;
      const buf = await f.arrayBuffer();
      payload = { ...payload, fileName: f.name, contentBase64: bytesToB64(buf) };
    }
    const p = await aiKnowledgeApi.previewSource(payload);
    preview.value = p;
    previewDetail.value = await aiKnowledgeApi.getSource(p.source.id);
    previewChunk.value = null;
    queryMode.value = 'preview';
    query.value = '';
    ElMessage.success('已生成解析预览；尚未启用，不会进入检索');
    await loadLists();
  } catch (e: unknown) {
    previewError.value = msg(e, '解析预览失败');
    ElMessage.error(previewError.value);
  } finally { previewBusy.value = false; }
}

function openPreviewDetail(s: AiKnowledgeSource) {
  preview.value = null;
  previewDetail.value = null;
  void aiKnowledgeApi.getSource(s.id).then((d) => { previewDetail.value = d; previewChunk.value = null; }).catch((e) => { previewError.value = msg(e, '加载知识源失败'); });
}

async function enableSource(s: AiKnowledgeSource) {
  if (busyId.value === s.id) return;
  busyId.value = s.id;
  try {
    const d = await aiKnowledgeApi.enableSource(s.id);
    previewDetail.value = d; preview.value = preview.value ? { ...preview.value, source: d.source, doc: d.doc } : null;
    ElMessage.success('已启用：现在可以被检索召回');
    await loadLists();
  } catch (e: unknown) { ElMessage.error(msg(e, '启用失败')); }
  finally { busyId.value = null; }
}

async function disableSource(s: AiKnowledgeSource) {
  if (busyId.value === s.id) return;
  busyId.value = s.id;
  try {
    const d = await aiKnowledgeApi.disableSource(s.id);
    previewDetail.value = d; preview.value = preview.value ? { ...preview.value, source: d.source, doc: d.doc } : null;
    ElMessage.success('已停用：停用或删除的资料不再被召回');
    await loadLists();
  } catch (e: unknown) { ElMessage.error(msg(e, '停用失败')); }
  finally { busyId.value = null; }
}

async function rebuildSource(s: AiKnowledgeSource) {
  if (busyId.value === s.id) return;
  busyId.value = s.id;
  try {
    await aiKnowledgeApi.rebuildSource(s.id);
    if (previewDetail.value?.source.id === s.id) previewDetail.value = await aiKnowledgeApi.getSource(s.id);
    ElMessage.success('已按当前正文重建片段');
    await loadLists();
  } catch (e: unknown) { ElMessage.error(msg(e, '重建失败')); }
  finally { busyId.value = null; }
}

async function runRetrieval(mode: 'enabled' | 'preview' = 'enabled') {
  if (retrieving.value) return;
  if (!query.value.trim()) { retrievalError.value = '请输入检索关键词'; return; }
  if (mode === 'preview' && !currentSource.value) { retrievalError.value = '请先生成并打开一个知识源预览'; return; }
  queryMode.value = mode;
  retrieving.value = true; retrievalError.value = ''; selectedHit.value = null; selectedChunk.value = null; chunkError.value = '';
  try {
    const body: any = { query: query.value.trim(), limit: Number(queryLimit.value) || 5 };
    if (mode === 'preview') body.sourceId = currentSource.value!.id;
    retrieval.value = await aiKnowledgeApi.retrievalTest(body);
    await loadLists();
  } catch (e: unknown) { retrievalError.value = msg(e, '检索测试失败'); retrieval.value = null; }
  finally { retrieving.value = false; }
}

async function viewHitChunk(hit: AiKnowledgeRetrievalHit) {
  selectedHit.value = hit; selectedChunk.value = null; chunkError.value = '';
  if (!hit.chunkId) return;
  chunkLoading.value = true;
  try { selectedChunk.value = (await aiKnowledgeApi.getChunk(hit.chunkId)).chunk; }
  catch (e: unknown) { chunkError.value = msg(e, '加载引用片段失败'); }
  finally { chunkLoading.value = false; }
}

async function viewChunk(s: AiKnowledgeChunk) {
  selectedChunk.value = null; chunkError.value = '';
  chunkLoading.value = true;
  try { selectedChunk.value = (await aiKnowledgeApi.getChunk(s.id)).chunk; }
  catch (e: unknown) { chunkError.value = msg(e, '加载片段失败'); }
  finally { chunkLoading.value = false; }
}

/** 从对话引用或手填的引用链接进入时，直接按 chunkId 读取该片段的真实原文。 */
async function loadCitedChunk(raw: unknown) {
  const first = Array.isArray(raw) ? raw[0] : raw;
  const chunkId = Number(first);
  if (!Number.isInteger(chunkId) || chunkId <= 0) return;
  selectedHit.value = null;
  selectedChunk.value = null;
  chunkError.value = '';
  chunkLoading.value = true;
  try {
    const d = await aiKnowledgeApi.getChunk(chunkId);
    selectedChunk.value = d.chunk;
    selectedHit.value = {
      docId: d.doc.id,
      title: d.doc.title,
      source: d.source.title || d.source.sourceUrl || d.doc.source || '',
      tags: d.doc.tags || [],
      preview: d.chunk.preview || '',
      snippet: d.chunk.preview || '',
      chunkId: d.chunk.id,
      chunkIndex: d.chunk.chunkIndex,
      page: d.chunk.page,
      lineStart: d.chunk.lineStart,
      lineEnd: d.chunk.lineEnd,
      sourceId: d.source.id,
      sourceUrl: d.source.sourceUrl || '',
      sourceVersion: d.source.version,
    };
    previewDetail.value = await aiKnowledgeApi.getSource(d.source.id);
    previewChunk.value = null;
    preview.value = null;
  } catch (e: unknown) {
    chunkError.value = msg(e, '加载引用片段失败');
  } finally {
    chunkLoading.value = false;
  }
}

onMounted(() => {
  void loadLists();
  if (route.query.chunk !== undefined) void loadCitedChunk(route.query.chunk);
});
watch(
  () => route.query.chunk,
  (raw) => {
    if (raw !== undefined) void loadCitedChunk(raw);
  },
);
</script>

<template>
  <section class="aia-panel r9ks" aria-label="知识源与 RAG 闭环">
    <div class="aia-panel-head">
      <div>
        <h2 class="aia-panel-title">知识源与 RAG 闭环</h2>
        <p class="aia-panel-sub">加资料 → 解析预览 → 确认启用 → 检索测试 → 对话按片段引用。未启用的预览不会进入检索，停用/删除后不再召回；证据不足必须明确说未找到。</p>
      </div>
      <div class="aia-panel-actions">
        <el-button size="small" :loading="loading" @click="loadLists">刷新资料与日志</el-button>
      </div>
    </div>

    <div v-if="error" class="aia-error" role="alert"><span>{{ error }}</span><el-button size="small" @click="loadLists">重试</el-button></div>

    <div class="r9ks-grid">
      <div class="r9ks-left">
        <h3 class="r9ks-h3">添加资料（先解析，未启用）</h3>
        <div class="r9ks-kind">
          <button :class="{ 'is-active': kind === 'text' }" @click="chooseKind('text')">粘贴文本 / MD</button>
          <button :class="{ 'is-active': kind === 'upload' }" @click="chooseKind('upload')">上传 TXT / MD / DOCX / PDF</button>
          <button :class="{ 'is-active': kind === 'url' }" @click="chooseKind('url')">网页 URL</button>
        </div>
        <div class="r9ks-form">
          <label>标题（URL/文件可空）<input v-model="form.title" maxlength="200" placeholder="例如：R9 验收资料" /></label>
          <div class="r9ks-row">
            <label>可见性
              <select v-model="form.visibility"><option value="private">私有</option><option value="team">团队</option><option value="role">角色</option></select>
            </label>
            <label v-if="form.visibility === 'role'">角色 ID<input v-model.number="form.roleId" type="number" min="1" /></label>
            <label>标签（逗号分隔）<input v-model="form.tags" placeholder="R9, 运维" /></label>
          </div>
          <label v-if="kind === 'text'">正文<textarea v-model="form.content" rows="6" placeholder="粘贴要优先引用的知识正文；最多 100000 字符" /></label>
          <label v-else-if="kind === 'url'">网页 URL<input v-model="form.url" placeholder="必须是公网 http(s) URL；SSRF 校验拒绝内网/回环" /></label>
          <label v-else>文件<input type="file" accept=".txt,.md,.markdown,.docx,.pdf" @change="onFilePick" /><span class="r9ks-help">{{ pickedFile ? pickedFile.name + ' · ' + pickedFile.size + ' bytes' : '单个 ≤10 MiB；DOCX/PDF 会解析为带页码/段落的片段' }}</span></label>
          <div class="r9ks-actions">
            <button class="r9ks-primary" :disabled="previewBusy" @click="makePreview">{{ previewBusy ? '正在解析与切片…' : '解析并生成预览（尚未启用）' }}</button>
            <span class="r9ks-help">预览会创建禁用文档与不可变来源版本；只有确认启用后才可检索。</span>
          </div>
          <div v-if="previewError" class="r9ks-bad" role="alert">{{ previewError }}</div>
        </div>

        <div v-if="preview || previewDetail" class="r9ks-card">
          <div class="r9ks-card-head">
            <div><strong>{{ (previewDetail || preview)?.source.title }}</strong> <span class="r9ks-muted">doc #{{ (previewDetail || preview)?.doc.id }} · 来源 #{{ (previewDetail || preview)?.source.id }} · v{{ (previewDetail || preview)?.source.version }}</span></div>
            <span class="r9ks-pill" :class="(previewDetail || preview)?.source.enabled ? 'is-ok' : ''">{{ (previewDetail || preview)?.source.enabled ? '已启用 · 进入检索' : '未启用 · 仅在预览' }}</span>
          </div>
          <div class="r9ks-meta">
            <span>{{ (previewDetail || preview)?.source.kind }} / {{ (previewDetail || preview)?.source.format }}</span>
            <span>版本 v{{ (previewDetail || preview)?.source.version }}</span>
            <span>{{ (previewDetail || preview)?.source.charCount }} 字 · {{ (previewDetail || preview)?.source.chunkCount }} 片段</span>
            <span>hash {{ shortHash((previewDetail || preview)?.source.contentHash || '') }}</span>
            <span>状态 {{ (previewDetail || preview)?.source.parseStatus }}</span>
            <span v-if="(previewDetail || preview)?.source.truncated" class="r9ks-warn">内容已截断</span>
          </div>
          <ol v-if="previewDetail?.source.chunks?.length" class="r9ks-chunks">
            <li v-for="c in previewDetail.source.chunks" :key="c.id">
              <button @click="viewChunk(c)">片段 #{{ c.chunkIndex }} · {{ c.heading || '无标题' }} · {{ c.charCount }} 字 · 约 {{ c.tokenEstimate }} token{{ c.page ? ' · 第 ' + c.page + ' 页' : '' }}</button>
              <div class="r9ks-help">{{ c.preview }}</div>
            </li>
          </ol>
          <div class="r9ks-actions">
            <button v-if="!(previewDetail || preview)?.source.enabled" class="r9ks-primary" :disabled="busyId === (previewDetail || preview)?.source.id" @click="enableSource((previewDetail || preview)!.source)">确认启用该知识源</button>
            <button v-else :disabled="busyId === (previewDetail || preview)?.source.id" @click="disableSource((previewDetail || preview)!.source)">停用该知识源</button>
            <button :disabled="busyId === (previewDetail || preview)?.source.id" @click="rebuildSource((previewDetail || preview)!.source)">重建片段</button>
          </div>
        </div>

        <h3 class="r9ks-h3">已保存的 R9 知识源</h3>
        <div v-if="!sources.length" class="r9ks-muted">还没有 R9 知识源。旧知识库文档仍可在“知识库”标签管理；本页仅显示带版本/片段的 R9 来源。</div>
        <div v-for="s in sources" :key="s.id" class="r9ks-row-card">
          <div><button class="r9ks-link" @click="openPreviewDetail(s)">{{ s.title }}</button> <span class="r9ks-muted">来源 #{{ s.id }} · doc #{{ s.docId }} · v{{ s.version }} · {{ s.chunkCount }} 片段</span></div>
          <div class="r9ks-actions"><span class="r9ks-pill" :class="s.enabled ? 'is-ok' : ''">{{ s.enabled ? '启用' : '未启用' }}</span>
            <button v-if="!s.enabled" :disabled="busyId === s.id" @click="enableSource(s)">启用</button>
            <button v-else :disabled="busyId === s.id" @click="disableSource(s)">停用</button>
            <button :disabled="busyId === s.id" @click="rebuildSource(s)">重建</button>
          </div>
        </div>
      </div>

      <div class="r9ks-right">
        <h3 class="r9ks-h3">检索测试与引用片段</h3>
        <div class="r9ks-test">
          <input v-model="query" placeholder="输入检索关键词…" @keyup.enter="runRetrieval('enabled')" />
          <input v-model.number="queryLimit" type="number" min="1" max="8" aria-label="返回数量" />
          <button class="r9ks-primary" :disabled="retrieving" @click="runRetrieval('enabled')">{{ retrieving ? '检索中…' : '检索已启用资料' }}</button>
          <button :disabled="retrieving || !currentSource" @click="runRetrieval('preview')">仅测当前预览源</button>
        </div>
        <div class="r9ks-muted">今日检索 {{ usedToday }} / {{ dayLimit }} 次；仅匹配已启用文档的启用片段；没有命中时返回“未找到依据”的提示。</div>
        <div v-if="retrievalError" class="r9ks-bad">{{ retrievalError }}</div>
        <div v-if="retrieval" class="r9ks-result">
          <div><strong>命中 {{ retrieval.count }} 个片段</strong> · 模式 {{ retrieval.mode }} · 今日 {{ retrieval.usage.usedToday }}/{{ retrieval.usage.limit }}</div>
          <div class="r9ks-muted">{{ retrieval.notice }}</div>
          <div v-if="!retrieval.items.length" class="r9ks-empty">没有证据：请回答“现有知识库找不到依据”，不要编造引用。</div>
          <article v-for="(h, i) in retrieval.items" :key="h.chunkId || i" class="r9ks-hit">
            <button class="r9ks-link" @click="viewHitChunk(h)"><strong>{{ i + 1 }}. {{ h.title }}</strong> <span class="r9ks-muted">片段 #{{ h.chunkIndex ?? '—' }}{{ h.page ? ' · 第 ' + h.page + ' 页' : '' }}</span></button>
            <div class="r9ks-snippet">{{ h.snippet || h.preview }}</div>
            <div class="r9ks-meta"><span>doc #{{ h.docId }} · 来源 #{{ h.sourceId ?? '—' }} · v{{ h.sourceVersion ?? '—' }}</span><span v-if="h.source">{{ h.source }}</span>
              <a v-if="safeUrl(h.sourceUrl)" :href="h.sourceUrl" target="_blank" rel="noopener noreferrer">打开原文 ↗</a>
              <span v-else class="r9ks-muted">原文为导入资料（点击片段查看）</span>
              <button v-if="h.chunkId" class="r9ks-link" @click="viewHitChunk(h)">查看引用片段 →</button>
            </div>
          </article>
        </div>

        <div v-if="selectedHit || selectedChunk || chunkLoading || chunkError" class="r9ks-card">
          <div class="r9ks-card-head"><strong>引用片段原文</strong><button @click="selectedChunk = null; selectedHit = null">收起</button></div>
          <div v-if="chunkLoading" class="r9ks-muted">正在加载片段…</div>
          <div v-if="chunkError" class="r9ks-bad">{{ chunkError }}</div>
          <template v-if="selectedChunk">
            <div class="r9ks-meta">{{ selectedHit?.title || '—' }} · 片段 #{{ selectedChunk.chunkIndex }} · {{ selectedChunk.heading || '无标题' }} · {{ selectedChunk.charCount }} 字{{ selectedChunk.page ? ' · 第 ' + selectedChunk.page + ' 页' : '' }}</div>
            <pre class="r9ks-chunk-text">{{ selectedChunk.text || selectedChunk.preview }}</pre>
          </template>
        </div>

        <h3 class="r9ks-h3">最近检索日志</h3>
        <div v-if="!logs.length" class="r9ks-muted">还没有检索测试。每次检索（包括无命中）都会记录真实查询、命中数、耗时与今日用量。</div>
        <table v-else class="r9ks-log-table"><thead><tr><th>时间</th><th>查询</th><th>命中</th><th>耗时</th></tr></thead><tbody>
          <tr v-for="l in logs" :key="l.id"><td>{{ fmt(l.createdAt) }}</td><td>{{ l.query }}</td><td>{{ l.hitCount }}</td><td>{{ l.durationMs }} ms</td></tr>
        </tbody></table>
        <div class="r9ks-help">对话中的回答引用来自 search_knowledge 工具返回的 chunkId/snippet；只展示真实记录，不补造证据或思考链。</div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.r9ks { min-width: 0; }
.r9ks-grid { display: grid; grid-template-columns: minmax(0, 1.05fr) minmax(0, 0.95fr); gap: 16px; align-items: start; }
.r9ks-left, .r9ks-right { min-width: 0; }
.r9ks-h3 { margin: 16px 0 8px; font-size: 14px; font-weight: 650; }
.r9ks-kind { display: flex; gap: 6px; flex-wrap: wrap; margin-bottom: 8px; }
.r9ks-kind button, .r9ks-actions button, .r9ks-test button, .r9ks-card button { padding: 5px 10px; border: 1px solid var(--border, #d5dce8); border-radius: 6px; background: #fff; color: #334155; font-size: 12px; cursor: pointer; }
.r9ks-kind button.is-active { border-color: var(--primary, #1677ff); color: var(--primary, #1677ff); background: #eff6ff; }
.r9ks-form { display: flex; flex-direction: column; gap: 8px; }
.r9ks-form label { display: flex; flex-direction: column; gap: 4px; font-size: 12px; color: #475569; }
.r9ks-form input:not([type='file']), .r9ks-form select, .r9ks-form textarea, .r9ks-test input { box-sizing: border-box; width: 100%; padding: 7px 9px; border: 1px solid #d5dce8; border-radius: 6px; background: #fff; color: inherit; font-size: 13px; }
.r9ks-form textarea { resize: vertical; font-family: inherit; }
.r9ks-row { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 8px; }
.r9ks-actions { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; margin-top: 6px; }
.r9ks-primary { background: var(--primary, #1677ff) !important; border-color: var(--primary, #1677ff) !important; color: #fff !important; }
.r9ks-primary:disabled { opacity: .5; }
.r9ks-help, .r9ks-muted { font-size: 12px; color: #64748b; line-height: 1.6; }
.r9ks-bad { margin: 6px 0; padding: 8px 10px; border-radius: 6px; background: #fff1f2; color: #991b1b; font-size: 12px; line-height: 1.6; }
.r9ks-warn { color: #b45309; }
.r9ks-card, .r9ks-row-card, .r9ks-result { margin-top: 8px; padding: 10px 12px; border: 1px solid var(--border, #d5dce8); border-radius: 8px; background: var(--card, #fff); min-width: 0; }
.r9ks-card-head { display: flex; justify-content: space-between; gap: 8px; align-items: center; flex-wrap: wrap; }
.r9ks-pill { padding: 1px 7px; border-radius: 999px; background: #f1f5f9; font-size: 11px; color: #475569; }
.r9ks-pill.is-ok { background: #e9f8ef; color: #14783e; }
.r9ks-meta { display: flex; flex-wrap: wrap; gap: 4px 12px; margin: 4px 0; font-size: 11px; color: #64748b; }
.r9ks-chunks { margin: 8px 0; padding-left: 18px; font-size: 12px; }
.r9ks-chunks li { margin-bottom: 6px; }
.r9ks-chunks button, .r9ks-link { border: 0 !important; padding: 0 !important; background: none !important; color: var(--primary, #1677ff) !important; text-align: left; cursor: pointer; }
.r9ks-test { display: flex; flex-wrap: wrap; gap: 6px; margin: 6px 0; }
.r9ks-test input:first-child { flex: 1 1 170px; }
.r9ks-test input[type='number'] { width: 56px; flex: 0 0 auto; }
.r9ks-result { background: #f8fafc; }
.r9ks-empty { padding: 12px; font-size: 13px; color: #92400e; background: #fffbeb; border-radius: 6px; }
.r9ks-hit { padding: 8px 0; border-top: 1px solid #e2e8f0; }
.r9ks-snippet { margin-top: 3px; font-size: 12px; line-height: 1.7; white-space: pre-wrap; word-break: break-word; }
.r9ks-chunk-text { max-height: 320px; overflow: auto; margin: 6px 0 0; padding: 9px; border-radius: 6px; background: #f8fafc; white-space: pre-wrap; word-break: break-word; font-size: 12px; line-height: 1.6; }
.r9ks-log-table { width: 100%; border-collapse: collapse; font-size: 12px; }
.r9ks-log-table th, .r9ks-log-table td { padding: 4px 6px; border-bottom: 1px solid #e2e8f0; text-align: left; vertical-align: top; }
@media (max-width: 1080px) { .r9ks-grid { grid-template-columns: 1fr; } }
@media (max-width: 560px) { .r9ks-row { grid-template-columns: 1fr; } }
</style>
