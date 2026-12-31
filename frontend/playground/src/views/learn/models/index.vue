<script setup lang="ts">
import { computed, onMounted, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { aiLearningApi, type AiLearningBoardState, type AiLearningModelBoard } from '#/api/ai/r9';

const state = ref<AiLearningBoardState | null>(null);
const loading = ref(true);
const error = ref('');
const activeId = ref('');
const query = ref('');
const refreshing = ref(false);
const showCheck = ref(false);
const boards = computed<AiLearningModelBoard[]>(() => state.value?.boards || []);
const activeBoard = computed(() => boards.value.find((item) => item.id === activeId.value) || boards.value[0] || null);
const leader = computed(() => activeBoard.value?.rows?.[0] || null);

function errorText(exc: any) { return exc?.response?.data?.message || exc?.message || '加载失败，请稍后重试'; }
function timeText(value?: string | null) { if (!value) return '—'; const d = new Date(value); return Number.isNaN(d.getTime()) ? value : d.toLocaleString('zh-CN', { hour12: false }); }
async function load() {
  loading.value = true; error.value = '';
  try {
    state.value = await aiLearningApi.getModelBoard();
    if (!boards.value.some((item) => item.id === activeId.value)) activeId.value = boards.value[0]?.id || '';
  } catch (exc) { error.value = errorText(exc); } finally { loading.value = false; }
}
async function refresh() {
  if (!state.value?.permissions?.canRefresh) { ElMessage.warning('只有管理员可以联网核对模型榜单'); return; }
  if (!state.value.webAvailable) { ElMessage.warning(state.value.webReason || '当前未开启联网检索，请管理员先启用可用的搜索服务'); return; }
  refreshing.value = true;
  try {
    const result = await aiLearningApi.refreshModelBoard(query.value.trim());
    state.value = result.board;
    ElMessage.success(result.check?.ok ? '已保存本次联网核对来源；榜单快照分数未自动改写' : '本次没有检索到结果，原榜单保持不变');
  } catch (exc) { ElMessage.warning(errorText(exc)); } finally { refreshing.value = false; }
}
// 不同榜单的分值量纲不同：这里只展示各自原生排名，绝不把 Elo 与百分比相加成“总分”。
onMounted(load);
</script>

<template>
  <div class="models-page">
    <header class="mb-hero">
      <div class="mb-hero-copy">
        <div class="mb-eyebrow">AI MODEL BOARD · 独立原始分</div>
        <h1>{{ state?.title || 'AI 模型对比：看原始分，不混算' }}</h1>
        <p>{{ state?.intro || '按各榜单的指标分别比较，不用跨量纲的总分。' }}</p>
        <div class="mb-meta"><span>榜单快照 {{ state?.asOf || '—' }}</span><span>版本 {{ state?.version || '—' }}</span><span>更新说明：{{ state?.updateNote || '静态快照，需对照来源核对' }}</span></div>
      </div>
      <div class="mb-hero-actions">
        <button class="mb-btn primary" type="button" :disabled="loading" @click="load">刷新页面快照</button>
        <button class="mb-btn" type="button" :disabled="refreshing" @click="showCheck = !showCheck">联网核对最新榜单</button>
        <div class="mb-hint">{{ state?.permissions?.canRefresh ? '管理员可联网检索来源；核对记录不自动替换快照分数' : '联网核对仅管理员可操作；可查看已有核对记录' }}</div>
      </div>
    </header>

    <section v-if="showCheck" class="mb-check-panel">
      <div class="mb-section-title">联网核对最新榜单</div>
      <p class="mb-small">发起一次真实的联网搜索并保存结果。这里只提供人工复核的来源线索，不自动改写分数；如果当前没有可用搜索服务，会直接说明原因。</p>
      <div class="mb-check-form"><input v-model="query" maxlength="300" type="text" placeholder="可留空：默认搜索 Artificial Analysis 与 LMArena 最新榜单" @keyup.enter="refresh" /><button class="mb-btn primary" type="button" :disabled="refreshing" @click="refresh">{{ refreshing ? '正在联网检索…' : '开始联网核对' }}</button></div>
      <div class="mb-check-state" :class="{ ok: state?.webAvailable }">{{ state?.webAvailable ? '当前有已启用的联网检索，可核对。' : '当前不可联网核对：' + (state?.webReason || '管理员尚未启用搜索服务') }}</div>
    </section>

    <div v-if="loading" class="mb-state">正在加载各榜单快照…</div>
    <div v-else-if="error" class="mb-state error"><span>{{ error }}</span><button class="mb-btn" type="button" @click="load">重试</button></div>
    <template v-else-if="state">
      <section v-if="state.lastCheck" class="mb-last-check">
        <div class="mb-section-title">最近一次联网核对</div>
        <p class="mb-small">{{ timeText(state.lastCheck.checkedAt) }} · {{ state.lastCheck.providerCode }} · 搜索词 “{{ state.lastCheck.query }}” · 结果 {{ state.lastCheck.resultCount }} 条</p>
        <p class="mb-small">{{ state.lastCheck.note }}</p>
        <ul v-if="state.lastCheck.results?.length" class="mb-check-results"><li v-for="item in state.lastCheck.results" :key="item.url"><a :href="item.url" target="_blank" rel="noopener noreferrer">{{ item.title }}</a><p>{{ item.snippet }}</p></li></ul>
      </section>

      <section class="mb-card">
        <div class="mb-card-head"><div><div class="mb-section-title">按口径独立比较</div><p class="mb-small">{{ state.methodNotes?.[0] || '不同榜单不可直接相加。' }}</p></div></div>
        <div class="mb-tabs" role="tablist" aria-label="模型榜单">
          <button v-for="board in boards" :key="board.id" type="button" role="tab" :aria-selected="board.id === activeId" class="mb-tab" :class="{ active: board.id === activeId }" @click="activeId = board.id"><span class="mb-tab-name">{{ board.shortName || board.name }}</span><span class="mb-tab-sub">{{ board.scoreLabel }}</span></button>
        </div>
        <template v-if="activeBoard">
          <div class="mb-board-top">
            <div><h2>{{ activeBoard.name }}</h2><p>{{ activeBoard.description }}</p></div>
            <div class="mb-board-tags"><span>指标：{{ activeBoard.metric }}</span><span>快照：{{ activeBoard.snapshotDate }}</span><span>版本：{{ activeBoard.version }}</span></div>
          </div>
          <div class="mb-note"><b>口径提醒：</b>{{ activeBoard.caveat }}</div>
          <div v-if="leader" class="mb-leader"><span>本榜最高原始分</span><b>{{ leader.model }}</b><strong>{{ leader.score }} <small>{{ activeBoard.unit }}</small></strong></div>
          <div class="mb-rows" role="table" :aria-label="activeBoard.name + ' 排名'">
            <div class="mb-row mb-row-head" role="row"><span role="columnheader">名次</span><span role="columnheader">模型 / 厂商</span><span role="columnheader">原始分（{{ activeBoard.unit }}）</span><span role="columnheader">来源备注</span></div>
            <div v-for="row in activeBoard.rows" :key="row.rank" class="mb-row" role="row">
              <span class="mb-rank" role="cell">#{{ row.rank }}</span>
              <span class="mb-model" role="cell"><b>{{ row.model }}</b><small>{{ row.vendor }}</small></span>
              <span class="mb-score" role="cell"><strong>{{ row.score }}</strong> {{ activeBoard.unit }}</span>
              <span class="mb-row-note" role="cell">{{ row.note || '—' }}</span>
            </div>
          </div>
          <div class="mb-sources"><b>来源与快照日期：</b><div><a v-for="source in activeBoard.sources" :key="source.url" :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }}</a></div><a :href="activeBoard.sourceUrl" target="_blank" rel="noopener noreferrer">原始榜单入口：{{ activeBoard.sourceName }} ↗</a></div>
        </template>
        <div v-else class="mb-state">暂无榜单数据。</div>
      </section>

      <section class="mb-method"><div class="mb-section-title">怎么用这些分数选型</div><ol><li v-for="note in state.methodNotes" :key="note">{{ note }}</li></ol><p class="mb-small">分数是会变化的快照，不是绝对能力证明。重要选择应结合自己的任务做小规模实测；本页的“榜单快照日期”和可点击来源用于复核，空结果或未启用联网时不会伪造最新结论。</p></section>
    </template>
  </div>
</template>

<style scoped>
.models-page { display: flex; flex-direction: column; gap: 14px; box-sizing: border-box; height: calc(100dvh - 88px); min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 16px 20px 28px; color: var(--text, #1f2937); }
.mb-hero { display: flex; justify-content: space-between; gap: 18px; flex-wrap: wrap; padding: 20px 22px; border: 1px solid var(--border, #e3e8f0); border-radius: 14px; background: var(--card, #fff); }
.mb-hero-copy { flex: 1 1 480px; min-width: 0; }
.mb-eyebrow { font-size: 11px; letter-spacing: .09em; font-weight: 650; color: var(--primary, #1677ff); }
.mb-hero h1 { margin: 4px 0 6px; font-size: 24px; line-height: 1.3; }
.mb-hero p { margin: 0; font-size: 13px; line-height: 1.75; color: var(--muted-foreground, #64748b); }
.mb-meta { display: flex; flex-wrap: wrap; gap: 6px 16px; margin-top: 10px; font-size: 12px; color: #64748b; }
.mb-hero-actions { display: flex; flex-wrap: wrap; align-content: flex-start; gap: 8px; max-width: 330px; }
.mb-btn { padding: 7px 13px; border: 1px solid #cbd5e1; border-radius: 8px; background: var(--card, #fff); color: #334155; cursor: pointer; font-size: 13px; }
.mb-btn:hover { border-color: #60a5fa; }
.mb-btn.primary { background: #2563eb; border-color: #2563eb; color: #fff; }
.mb-btn:disabled { opacity: .55; cursor: not-allowed; }
.mb-hint { flex: 1 1 100%; font-size: 11px; line-height: 1.6; color: #64748b; }
.mb-check-panel, .mb-last-check, .mb-card, .mb-method { padding: 16px 20px; border: 1px solid var(--border, #e3e8f0); border-radius: 14px; background: var(--card, #fff); }
.mb-check-panel { background: #f8fafc; }
.mb-section-title { font-size: 15px; font-weight: 650; }
.mb-small { margin: 4px 0 0; font-size: 12px; line-height: 1.7; color: #64748b; overflow-wrap: anywhere; }
.mb-check-form { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
.mb-check-form input { flex: 1 1 300px; min-width: 0; padding: 7px 10px; border: 1px solid #cbd5e1; border-radius: 8px; background: #fff; color: #1f2937; font: inherit; font-size: 13px; }
.mb-check-state { margin-top: 8px; font-size: 12px; color: #9a3412; }
.mb-check-state.ok { color: #166534; }
.mb-check-results { margin: 8px 0 0; padding-left: 18px; font-size: 12px; }
.mb-check-results li { margin-bottom: 6px; overflow-wrap: anywhere; }
.mb-check-results p { margin: 2px 0 0; color: #64748b; }
.mb-check-results a, .mb-sources a { color: #1d4ed8; }
.mb-card { display: flex; flex-direction: column; gap: 12px; }
.mb-tabs { display: flex; flex-wrap: wrap; gap: 8px; }
.mb-tab { display: flex; flex-direction: column; align-items: flex-start; gap: 2px; padding: 9px 14px; border: 1px solid #cbd5e1; border-radius: 10px; background: #f8fafc; color: #334155; cursor: pointer; text-align: left; }
.mb-tab.active { border-color: #2563eb; background: #eff6ff; color: #1e40af; box-shadow: 0 0 0 1px #2563eb inset; }
.mb-tab-name { font-weight: 650; font-size: 13px; }
.mb-tab-sub { font-size: 11px; opacity: .8; }
.mb-board-top { display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }
.mb-board-top h2 { margin: 0; font-size: 20px; }
.mb-board-top p { margin: 5px 0 0; max-width: 780px; font-size: 13px; line-height: 1.75; }
.mb-board-tags { display: flex; flex-wrap: wrap; align-content: flex-start; gap: 6px; font-size: 11px; color: #475569; }
.mb-board-tags span { padding: 3px 8px; border-radius: 999px; background: #f1f5f9; }
.mb-note { padding: 9px 12px; border-radius: 8px; background: #fff7ed; color: #9a3412; font-size: 12px; line-height: 1.7; }
.mb-leader { display: flex; flex-wrap: wrap; align-items: baseline; gap: 6px 12px; padding: 10px 14px; border-radius: 10px; background: #eff6ff; color: #1e40af; font-size: 13px; }
.mb-leader strong { font-size: 24px; }
.mb-leader small { font-size: 12px; font-weight: 400; }
.mb-rows { display: flex; flex-direction: column; }
.mb-row { display: grid; grid-template-columns: 52px minmax(180px, 1.3fr) minmax(130px, .65fr) minmax(160px, 1.6fr); gap: 10px; align-items: center; padding: 10px 4px; border-bottom: 1px solid #eef2f7; font-size: 13px; }
.mb-row-head { color: #64748b; font-size: 11px; font-weight: 600; }
.mb-rank { font-weight: 650; color: #64748b; }
.mb-model { display: flex; flex-direction: column; min-width: 0; }
.mb-model b { font-weight: 600; overflow-wrap: anywhere; }
.mb-model small { margin-top: 2px; color: #64748b; font-size: 11px; }
.mb-score strong { font-size: 17px; color: #1d4ed8; }
.mb-row-note { color: #64748b; font-size: 12px; line-height: 1.65; }
.mb-sources { display: flex; flex-direction: column; gap: 5px; padding-top: 8px; font-size: 12px; overflow-wrap: anywhere; }
.mb-sources div { display: flex; flex-wrap: wrap; gap: 5px 12px; }
.mb-state { padding: 28px; text-align: center; color: #64748b; font-size: 13px; }
.mb-state.error { display: flex; justify-content: center; gap: 10px; color: #991b1b; }
.mb-method ol { margin: 8px 0 0; padding-left: 22px; font-size: 13px; line-height: 1.8; }
@media (max-width: 760px) {
  .models-page { padding: 10px 12px 20px; } .mb-hero { padding: 15px; } .mb-hero h1 { font-size: 20px; }
  .mb-hero-actions { max-width: none; width: 100%; } .mb-check-panel, .mb-last-check, .mb-card, .mb-method { padding: 13px 14px; }
  .mb-row { grid-template-columns: 42px minmax(0, 1fr) auto; gap: 7px; } .mb-row-head { display: none; }
  .mb-row-note { grid-column: 2 / -1; font-size: 11px; }
}
</style>
