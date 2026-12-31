<script setup lang="ts">
import { computed, ref, watch } from 'vue';
import { ElMessage } from 'element-plus';
import { aiLearningApi, type AiLearningPreview, type AiLearningPreviewPayload, type AiLearningStudioStatus } from '#/api/ai/r9';

const props = defineProps<{
  modelValue: boolean;
  targetType: 'doc' | 'lesson';
  targetId?: string | number;
  title?: string;
  instruction?: string;
  draft?: Record<string, any>;
}>();
const emit = defineEmits<{
  (e: 'update:modelValue', value: boolean): void;
  (e: 'done', value: any): void;
}>();
const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
});
const stage = ref<'input' | 'preview' | 'working'>('input');
const instruction = ref('');
const useWeb = ref(true);
const loading = ref(false);
const error = ref('');
const status = ref<AiLearningStudioStatus | null>(null);
const preview = ref<AiLearningPreview | null>(null);
const examples = ['补充最新版本、官方文档与可验证的例子', '检查旧版本与不准确的说法，给出修正后的完整正文', '面向初学者重写，保留实操步骤、命令与常见坑'];

function errorText(exc: any) {
  return exc?.response?.data?.message || exc?.message || '请求失败，请稍后重试';
}
async function loadStatus() {
  try { status.value = await aiLearningApi.getStudioStatus(); } catch { status.value = null; }
}
watch(() => props.modelValue, (open) => {
  if (!open) return;
  stage.value = 'input'; preview.value = null; error.value = ''; loading.value = false;
  instruction.value = props.instruction || ''; useWeb.value = true;
  void loadStatus();
});
function payload(): AiLearningPreviewPayload {
  const data: AiLearningPreviewPayload = { targetType: props.targetType, instruction: instruction.value.trim(), useWeb: useWeb.value };
  if (props.targetId !== undefined && props.targetId !== '') data.targetId = String(props.targetId);
  if (props.draft) data.draft = props.draft;
  return data;
}
async function buildPreview() {
  if (!instruction.value.trim()) { error.value = '请先告诉 AI 要补充或修正什么内容。'; return; }
  if (status.value && !status.value.aiReady) { error.value = '当前没有可用的 AI 模型，请管理员先启用模型服务商。'; return; }
  loading.value = true; error.value = '';
  try {
    const result = await aiLearningApi.previewLearning(payload());
    preview.value = result; stage.value = 'preview';
  } catch (exc) { error.value = errorText(exc); } finally { loading.value = false; }
}
async function confirmPreview() {
  if (!preview.value) return;
  loading.value = true; error.value = ''; stage.value = 'working';
  try {
    const result = await aiLearningApi.confirmLearning(preview.value.previewId, preview.value.previewHash);
    ElMessage.success('AI 已生成学习内容并保存为新版本');
    emit('done', result); visible.value = false;
  } catch (exc) { error.value = errorText(exc); stage.value = 'preview'; } finally { loading.value = false; }
}
function backToEdit() { preview.value = null; stage.value = 'input'; error.value = ''; }
function modelLabel(p: AiLearningPreview) { return (p.providerName || '未指定服务商') + ' / ' + (p.resolvedModel || p.model || '未指定模型'); }
</script>

<template>
  <el-dialog v-model="visible" class="lai-dialog" modal-class="lai-modal" title="AI 编写学习内容" width="920px" append-to-body destroy-on-close :close-on-click-modal="false" :show-close="stage !== 'working'">
    <div class="lai-body">
      <div class="lai-context">目标：{{ title || (targetType === 'lesson' ? '课程小节' : '学习文档') }} <span v-if="targetId">· {{ targetId }}</span></div>
      <div class="lai-status" :class="{ warn: status && !status.aiReady }">
        <template v-if="status"><span>模型：{{ status.aiReady ? status.providerName + ' / ' + status.model : '暂无可用模型' }}</span><span>联网：{{ status.web.available ? '已启用，可在预览中查看搜索来源' : '未启用或当前账号不可用：' + (status.web.reason || '需管理员配置') }}</span></template>
        <span v-else>正在检查 AI 与联网可用性…</span>
      </div>
      <template v-if="stage === 'input'">
        <label class="lai-label" for="lai-instruction">你想让 AI 怎么补充或更新？</label>
        <textarea id="lai-instruction" v-model="instruction" class="lai-textarea" maxlength="2000" rows="5" placeholder="例如：补充最新的官方版本变化，增加一个可运行的数据库实操例子，并说明适用场景与限制…"></textarea>
        <div class="lai-examples"><span>试试：</span><button v-for="text in examples" :key="text" type="button" @click="instruction = text">{{ text }}</button></div>
        <div class="lai-options">
          <label><input v-model="useWeb" type="checkbox" /> 联网检索补充来源（真实可用的搜索才执行；失败会明确告知，不会伪造网址）</label>
        </div>
        <div class="lai-note">点击“生成预览”只会冻结提示词、模型与检索结果，<b>尚未发送给 AI</b>。请先核对完整提示词，再确认生成；生成后会保存为新的内容版本。</div>
      </template>
      <template v-else-if="stage === 'preview' && preview">
        <div class="lai-summary">
          <div><b>{{ preview.title }}</b></div>
          <div>{{ preview.targetType === 'lesson' ? (preview.creating ? '将为课程小节生成首份内容版本' : '将保存为课程小节的新内容版本') : (preview.creating ? '将创建新文档' : '将更新学习文档并保留旧版本') }} · 模型 {{ modelLabel(preview) }}</div>
          <div class="lai-hash">冻结哈希 {{ preview.previewHash.slice(0, 16) }}… · 共 {{ preview.totalChars }} 字符 · {{ preview.messageCount }} 条提示</div>
        </div>
        <div v-for="warning in preview.warnings" :key="warning" class="lai-warning">{{ warning }}</div>
        <section class="lai-section">
          <div class="lai-section-title">联网检索与来源</div>
          <div v-if="preview.retrieval?.used" class="lai-ok">已通过 {{ preview.retrieval.providerCode }} 搜索：{{ preview.retrieval.query }}（{{ preview.retrieval.checkedAt }}）</div>
          <div v-else class="lai-warn-text">本次未联网：{{ preview.retrieval?.reason || '当前未开启联网检索' }}。将基于模型内置知识生成，最新版本和事实请对照官方文档核对。</div>
          <ul v-if="preview.sources?.length" class="lai-links">
            <li v-for="source in preview.sources" :key="source.url"><a :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }}</a><span v-if="source.publisher"> · {{ source.publisher }}</span><span v-if="source.accessedAt"> · {{ source.accessedAt }}</span></li>
          </ul>
          <details v-if="preview.retrieval?.used && preview.retrieval.results?.length" class="lai-message"><summary>查看搜索摘要（{{ preview.retrieval.results.length }} 条，外部内容不可信）</summary><div v-for="item in preview.retrieval.results" :key="item.url" class="lai-search-result"><a :href="item.url" target="_blank" rel="noopener noreferrer">{{ item.title }}</a><p>{{ item.snippet }}</p></div></details>
        </section>
        <section class="lai-section">
          <div class="lai-section-title">将发送给 AI 的完整提示词</div>
          <details v-for="msg in preview.messages" :key="msg.index" class="lai-message" :open="msg.role === 'user'">
            <summary>{{ msg.label || msg.role }} · {{ msg.chars }} 字符</summary>
            <pre>{{ msg.content }}</pre>
          </details>
          <div class="lai-note">确认后只使用这一份冻结快照调用一次模型。提示词一旦冻结不能修改；要调整请返回修改并重新生成预览。</div>
        </section>
      </template>
      <div v-else class="lai-working"><span class="lai-spinner"></span> AI 正在生成完整学习内容，请稍候…（会保留原来的小测与学习进度）</div>
      <div v-if="error" class="lai-error"><span>{{ error }}</span><button v-if="preview && stage === 'preview'" type="button" @click="error = ''">知道了</button></div>
    </div>
    <template #footer>
      <div class="lai-footer">
        <template v-if="stage === 'input'"><button type="button" class="lai-btn" @click="visible = false">取消</button><button type="button" class="lai-btn primary" :disabled="loading" @click="buildPreview">{{ loading ? '正在准备预览…' : '生成预览（尚未发送）' }}</button></template>
        <template v-else-if="stage === 'preview'"><button type="button" class="lai-btn" :disabled="loading" @click="backToEdit">返回修改</button><button type="button" class="lai-btn primary" :disabled="loading" @click="confirmPreview">确认并生成内容</button></template>
        <template v-else><button type="button" class="lai-btn" disabled>正在生成…</button></template>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.lai-body { display: flex; flex-direction: column; gap: 12px; font-size: 13px; line-height: 1.65; color: var(--text, #1f2937); }
.lai-context { font-weight: 600; word-break: break-word; }
.lai-status { display: flex; flex-wrap: wrap; gap: 4px 16px; padding: 8px 10px; border-radius: 8px; background: #eff6ff; color: #1e40af; font-size: 12px; }
.lai-status.warn { background: #fff7ed; color: #9a3412; }
.lai-label { font-weight: 600; }
.lai-textarea { box-sizing: border-box; width: 100%; padding: 10px; border: 1px solid #cbd5e1; border-radius: 8px; background: var(--background, #fff); color: inherit; font: inherit; resize: vertical; }
.lai-examples { display: flex; flex-wrap: wrap; gap: 6px; align-items: center; font-size: 12px; color: #64748b; }
.lai-examples button { padding: 4px 8px; border: 1px solid #dbe3ef; border-radius: 6px; background: #f8fafc; color: #334155; cursor: pointer; font-size: 12px; text-align: left; }
.lai-options label { display: flex; align-items: flex-start; gap: 6px; }
.lai-note { padding: 8px 10px; border-radius: 8px; background: #f8fafc; color: #475569; font-size: 12px; }
.lai-summary { display: flex; flex-direction: column; gap: 3px; padding: 10px; border: 1px solid #bfdbfe; border-radius: 8px; background: #f0f9ff; }
.lai-hash { font-size: 11px; color: #64748b; word-break: break-all; }
.lai-warning { padding: 8px 10px; border-radius: 8px; background: #fff7ed; color: #9a3412; font-size: 12px; }
.lai-section { border-top: 1px solid #e2e8f0; padding-top: 10px; }
.lai-section-title { font-weight: 600; margin-bottom: 6px; }
.lai-ok { color: #166534; font-size: 12px; }
.lai-warn-text { color: #92400e; font-size: 12px; }
.lai-links { margin: 6px 0 0; padding-left: 18px; font-size: 12px; word-break: break-word; }
.lai-links a, .lai-search-result a { color: #1d4ed8; }
.lai-message { margin: 6px 0; border: 1px solid #e2e8f0; border-radius: 8px; background: #f8fafc; }
.lai-message summary { padding: 7px 10px; cursor: pointer; font-size: 12px; font-weight: 600; }
.lai-message pre { margin: 0; padding: 10px; max-height: 280px; overflow: auto; border-top: 1px solid #e2e8f0; white-space: pre-wrap; overflow-wrap: anywhere; font: 12px/1.7 ui-monospace, SFMono-Regular, Consolas, monospace; }
.lai-search-result { padding: 6px 10px; border-top: 1px solid #e2e8f0; font-size: 12px; }
.lai-search-result p { margin: 3px 0 0; color: #475569; }
.lai-working { display: flex; align-items: center; gap: 10px; padding: 26px 12px; }
.lai-spinner { width: 18px; height: 18px; flex: 0 0 18px; border: 2px solid #bfdbfe; border-top-color: #2563eb; border-radius: 50%; animation: lai-spin 1s linear infinite; }
@keyframes lai-spin { to { transform: rotate(360deg); } }
.lai-error { display: flex; justify-content: space-between; gap: 10px; padding: 8px 10px; border: 1px solid #fecaca; border-radius: 8px; background: #fef2f2; color: #991b1b; font-size: 12px; }
.lai-error button { border: 0; background: transparent; color: inherit; cursor: pointer; text-decoration: underline; }
.lai-footer { display: flex; justify-content: flex-end; flex-wrap: wrap; gap: 8px; }
.lai-btn { padding: 7px 14px; border: 1px solid #cbd5e1; border-radius: 8px; background: #fff; color: #334155; cursor: pointer; font-size: 13px; }
.lai-btn.primary { border-color: #2563eb; background: #2563eb; color: #fff; }
.lai-btn:disabled { opacity: .55; cursor: not-allowed; }
</style>

<style>
.lai-modal .lai-dialog { max-width: calc(100vw - 24px); max-height: calc(100dvh - 24px); margin-top: 12px !important; margin-bottom: 12px !important; display: flex; flex-direction: column; }
.lai-modal .lai-dialog .el-dialog__body { min-height: 0; overflow-y: auto; overscroll-behavior: contain; }
@media (max-width: 780px) { .lai-modal .lai-dialog { width: calc(100vw - 16px) !important; max-height: calc(100dvh - 16px); margin-top: 8px !important; margin-bottom: 8px !important; } .lai-modal .lai-examples button { width: 100%; } }
</style>
