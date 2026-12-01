<script lang="ts" setup>
/**
 * AI 助手 · 自动化中心
 * 左：任务列表；右：所选任务的 触发器→条件→动作 三段式详情 + 最近执行
 * 顶部切换：任务 / 特殊休息日 / 执行日志
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

type MetaField = { key: string; label: string; type: string; options?: string[]; default?: any; max?: number; min?: number };
type TriggerDef = { fields: MetaField[]; label: string; value: string };
type ActionDef = { desc?: string; fields: MetaField[]; label: string; value: string };

type Job = {
  action_config: Record<string, any>;
  action_type: string;
  condition_config: Record<string, any>;
  enabled: boolean;
  id: number;
  last_message?: null | string;
  last_run_at?: null | string;
  last_status?: null | string;
  name: string;
  remark?: string;
  trigger_config: Record<string, any>;
  trigger_type: string;
};

type LogRow = { create_time: string; id: number; job_name: string; message: string; status: string };
type RestDay = { day: string; hours: number; id: number; remark?: string; rest_type: string };

const tab = ref<'jobs' | 'logs'>('jobs'); // TAB_REST_REMOVED
const jobs = ref<Job[]>([]);
const logs = ref<LogRow[]>([]);
const restDays = ref<RestDay[]>([]);
const triggers = ref<TriggerDef[]>([]);
const actions = ref<ActionDef[]>([]);
const conditions = ref<{ label: string; value: string }[]>([]);
const loading = ref(false);
const running = ref<null | number>(null);
const activeId = ref<null | number>(null);

const editOpen = ref(false);
const saving = ref(false);
const form = reactive<any>({
  id: null,
  name: '',
  action_type: 'rest_fill',
  trigger_type: 'daily',
  enabled: true,
  remark: '',
  trigger: {},
  condition: 'always',
  action: {},
});

const dayOpen = ref(false);
const dayForm = reactive<any>({ day: '', rest_type: '法定节假日', hours: 8, remark: '' });

const activeJob = computed(() => jobs.value.find((j) => j.id === activeId.value) || null);
const activeActionDef = computed(() => actions.value.find((a) => a.value === activeJob.value?.action_type));
const activeTriggerDef = computed(() => triggers.value.find((t) => t.value === activeJob.value?.trigger_type));
const jobLogs = computed(() => logs.value.filter((l) => l.job_name === activeJob.value?.name).slice(0, 6));
const editActionDef = computed(() => actions.value.find((a) => a.value === form.action_type));
const editTriggerDef = computed(() => triggers.value.find((t) => t.value === form.trigger_type));

function bizErr(res: any): null | string {
  return res && typeof res === 'object' && 'code' in res && res.code !== 0 ? res.message || '操作失败' : null;
}

async function loadAll() {
  loading.value = true;
  try {
    const [j, l, d, m] = await Promise.all([
      requestClient.get('/ai/automation/jobs'),
      requestClient.get('/ai/automation/logs', { params: { limit: 50 } }),
      requestClient.get('/ai/automation/rest-days'),
      requestClient.get('/ai/automation/meta'),
    ]);
    jobs.value = Array.isArray(j) ? j : [];
    logs.value = Array.isArray(l) ? l : [];
    restDays.value = Array.isArray(d) ? d : [];
    if (m) {
      triggers.value = m.triggers || [];
      actions.value = m.actions || [];
      conditions.value = m.conditions || [];
    }
    if (!activeId.value && jobs.value.length) activeId.value = jobs.value[0]!.id;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

function defaultsFor(defs: MetaField[]): Record<string, any> {
  const out: Record<string, any> = {};
  for (const f of defs) out[f.key] = f.default ?? (f.type === 'switch' ? false : f.type === 'number' ? 1 : '');
  return out;
}

function syncTriggerDefaults() {
  const t = triggers.value.find((x) => x.value === form.trigger_type);
  form.trigger = { ...defaultsFor(t?.fields || []) };
}
function syncActionDefaults() {
  const a = actions.value.find((x) => x.value === form.action_type);
  form.action = { ...defaultsFor(a?.fields || []) };
}

function openCreate() {
  Object.assign(form, {
    id: null,
    name: '新的自动化任务',
    action_type: 'rest_fill',
    trigger_type: 'daily',
    enabled: true,
    remark: '',
    condition: 'always',
  });
  syncTriggerDefaults();
  syncActionDefaults();
  editOpen.value = true;
}

function openEdit(job: Job) {
  Object.assign(form, {
    id: job.id,
    name: job.name,
    action_type: job.action_type,
    trigger_type: job.trigger_type,
    enabled: job.enabled,
    remark: job.remark || '',
    condition: job.condition_config?.type || 'always',
    trigger: { ...defaultsFor(triggers.value.find((x) => x.value === job.trigger_type)?.fields || []), ...(job.trigger_config || {}) },
    action: { ...defaultsFor(actions.value.find((x) => x.value === job.action_type)?.fields || []), ...(job.action_config || {}) },
  });
  editOpen.value = true;
}

async function save() {
  if (!form.name) return ElMessage.warning('请填写任务名称');
  saving.value = true;
  try {
    const body = {
      name: form.name,
      action_type: form.action_type,
      trigger_type: form.trigger_type,
      trigger_config: form.trigger,
      condition_config: { type: form.condition },
      action_config: form.action,
      enabled: form.enabled,
      remark: form.remark,
    };
    const res: any = form.id
      ? await requestClient.put(`/ai/automation/jobs/${form.id}`, body)
      : await requestClient.post('/ai/automation/jobs', body);
    if (bizErr(res)) return ElMessage.error(bizErr(res)!);
    ElMessage.success('已保存');
    editOpen.value = false;
    await loadAll();
    if (res?.data?.id) activeId.value = res.data.id;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function toggleJob(job: Job, enabled: boolean) {
  try {
    const res: any = await requestClient.put(`/ai/automation/jobs/${job.id}`, { enabled });
    if (bizErr(res)) return ElMessage.error(bizErr(res)!);
    job.enabled = enabled;
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '操作失败');
  }
}

async function runNow(job: Job) {
  running.value = job.id;
  try {
    const res: any = await requestClient.post(`/ai/automation/jobs/${job.id}/run`, {});
    if (bizErr(res)) return ElMessage.error(bizErr(res)!);
    const st = res?.status;
    ElMessage({ type: st === '成功' ? 'success' : st === '跳过' ? 'warning' : 'error', message: `${st}：${res?.message || ''}`, duration: 4000 });
    await loadAll();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '执行失败');
  } finally {
    running.value = null;
  }
}

async function removeJob(job: Job) {
  try {
    await ElMessageBox.confirm(`删除自动化任务「${job.name}」？`, '确认', { type: 'warning' });
  } catch {
    return;
  }
  try {
    const res: any = await requestClient.delete(`/ai/automation/jobs/${job.id}`);
    if (bizErr(res)) return ElMessage.error(bizErr(res)!);
    ElMessage.success('已删除');
    activeId.value = null;
    await loadAll();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

async function addRestDay() {
  if (!dayForm.day) return ElMessage.warning('请选择日期');
  const res: any = await requestClient.post('/ai/automation/rest-days', { ...dayForm });
  if (bizErr(res)) return ElMessage.error(bizErr(res)!);
  ElMessage.success('已保存');
  dayOpen.value = false;
  Object.assign(dayForm, { day: '', rest_type: '法定节假日', hours: 8, remark: '' });
  await loadAll();
}

async function delRestDay(r: RestDay) {
  try {
    await ElMessageBox.confirm(`删除 ${r.day} 的休息日设置？`, '确认', { type: 'warning' });
  } catch {
    return;
  }
  const res: any = await requestClient.delete(`/ai/automation/rest-days/${r.id}`);
  if (bizErr(res)) return ElMessage.error(bizErr(res)!);
  await loadAll();
}

function triggerText(job: Job) {
  const c = job.trigger_config || {};
  if (job.trigger_type === 'weekly') return `每周${c.weekday || '周一'} ${c.time || '09:00'}`;
  if (job.trigger_type === 'monthly') return `每月 ${c.day || 1} 号 ${c.time || '09:00'}`;
  if (job.trigger_type === 'interval') return `每 ${c.minutes || 60} 分钟`;
  return `每天 ${c.time || '10:00'}`;
}
function conditionText(job: Job) {
  const t = job.condition_config?.type;
  if (t === 'rest_day') return '仅休息日';
  if (t === 'workday') return '仅工作日';
  return '无条件';
}
function fieldLabel(key: string) {
  for (const a of actions.value) {
    const f = a.fields?.find((x) => x.key === key);
    if (f) return f.label;
  }
  return key;
}

function actionLabel(v: string) {
  return actions.value.find((a) => a.value === v)?.label || v;
}
function statusDot(s?: null | string) {
  if (s === '成功') return 'bg-emerald-500';
  if (s === '失败') return 'bg-rose-500';
  if (s === '跳过') return 'bg-amber-400';
  return 'bg-gray-300';
}
function statusTag(s?: null | string) {
  if (s === '成功') return 'bg-emerald-50 text-emerald-600';
  if (s === '失败') return 'bg-rose-50 text-rose-600';
  if (s === '跳过') return 'bg-amber-50 text-amber-600';
  return 'bg-gray-100 text-gray-500';
}

onMounted(loadAll);
</script>

<template>
  <div class="flex h-full min-h-0 w-full flex-col gap-2 overflow-hidden">
    <!-- 顶部 -->
    <div class="flex flex-wrap items-center gap-3 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900">
      <span class="text-sm font-medium">自动化中心</span>
      <div class="flex gap-1">
        <button
          class="rounded px-2.5 py-1 text-xs"
          :class="tab === 'jobs' ? 'bg-blue-600 text-white' : 'text-gray-600 hover:bg-gray-100 dark:hover:bg-gray-800'"
          @click="tab = 'jobs'"
        >任务 {{ jobs.length }}</button>

        <button
          class="rounded px-2.5 py-1 text-xs"
          :class="tab === 'logs' ? 'bg-blue-600 text-white' : 'text-gray-600 hover:bg-gray-100 dark:hover:bg-gray-800'"
          @click="tab = 'logs'"
        >执行日志</button>
      </div>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="loadAll">刷新</el-button>
        <el-button size="small" type="primary" @click="openCreate">+ 新建自动化</el-button>
      </div>
    </div>

    <!-- 任务：左列表 + 右详情 -->
    <div v-show="tab === 'jobs'" class="flex min-h-0 flex-1 gap-2">
      <!-- 左：列表 -->
      <div class="flex w-80 shrink-0 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
        <div class="border-b px-3 py-2 text-[11px] text-gray-400 dark:border-gray-700">共 {{ jobs.length }} 个自动化任务</div>
        <div class="min-h-0 flex-1 overflow-auto">
          <div
            v-for="job in jobs"
            :key="job.id"
            class="flex cursor-pointer items-start gap-2 border-b px-3 py-2.5 text-sm transition last:border-0 dark:border-gray-800"
            :class="activeId === job.id ? 'bg-blue-50 dark:bg-gray-800' : 'hover:bg-gray-50 dark:hover:bg-gray-800'"
            @click="activeId = job.id"
          >
            <span class="mt-1.5 size-2 shrink-0 rounded-full" :class="statusDot(job.last_status)"></span>
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-1.5">
                <span class="truncate font-medium">{{ job.name }}</span>
                <span v-if="!job.enabled" class="shrink-0 rounded bg-gray-100 px-1 text-[10px] text-gray-400">已停用</span>
              </div>
              <div class="mt-0.5 truncate text-[11px] text-gray-400">{{ triggerText(job) }} · {{ conditionText(job) }}</div>
            </div>
          </div>
          <div v-if="!jobs.length" class="py-10 text-center text-xs text-gray-400">
            {{ loading ? '加载中…' : '还没有任务，点右上角新建' }}
          </div>
        </div>
      </div>

      <!-- 右：详情 -->
      <div class="flex min-h-0 min-w-0 flex-1 flex-col overflow-hidden rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
        <template v-if="activeJob">
          <div class="flex items-center gap-2 border-b px-4 py-2.5 dark:border-gray-700">
            <div class="min-w-0">
              <div class="truncate text-sm font-semibold">{{ activeJob.name }}</div>
              <div class="text-[11px] text-gray-400">{{ activeActionDef?.desc }}</div>
            </div>
            <div class="ml-auto flex items-center gap-2">
              <span class="text-[11px] text-gray-400">启用</span>
              <el-switch :model-value="activeJob.enabled" @change="(v: any) => toggleJob(activeJob!, !!v)" />
            </div>
          </div>

          <div class="min-h-0 flex-1 overflow-auto p-4">
            <!-- 三段式流程 -->
            <div class="space-y-2">
              <div class="flex items-start gap-3 rounded-lg border border-blue-100 bg-blue-50/40 px-3 py-2.5 dark:border-gray-700 dark:bg-gray-800">
                <span class="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-blue-600 text-[11px] font-bold text-white">1</span>
                <div class="min-w-0">
                  <div class="text-[11px] font-medium text-gray-500">触发器</div>
                  <div class="text-sm">{{ activeTriggerDef?.label || activeJob.trigger_type }} · {{ triggerText(activeJob) }}</div>
                </div>
              </div>

              <div class="flex items-start gap-3 rounded-lg border border-amber-100 bg-amber-50/40 px-3 py-2.5 dark:border-gray-700 dark:bg-gray-800">
                <span class="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-amber-500 text-[11px] font-bold text-white">2</span>
                <div class="min-w-0">
                  <div class="text-[11px] font-medium text-gray-500">条件</div>
                  <div class="text-sm">{{ conditionText(activeJob) }}</div>
                </div>
              </div>

              <div class="flex items-start gap-3 rounded-lg border border-emerald-100 bg-emerald-50/40 px-3 py-2.5 dark:border-gray-700 dark:bg-gray-800">
                <span class="mt-0.5 flex size-6 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-[11px] font-bold text-white">3</span>
                <div class="min-w-0">
                  <div class="text-[11px] font-medium text-gray-500">动作</div>
                  <div class="text-sm">{{ actionLabel(activeJob.action_type) }}</div>
                  <div class="mt-1 flex flex-wrap gap-x-4 gap-y-0.5 text-[11px] text-gray-500">
                    <span v-for="(v, k) in activeJob.action_config" :key="k">
                      {{ fieldLabel(k) }}：{{ typeof v === 'boolean' ? (v ? '是' : '否') : v }}
                    </span>
                  </div>
                </div>
              </div>
            </div>

            <div class="mt-3 flex gap-2">
              <el-button size="small" type="primary" :loading="running === activeJob.id" @click="runNow(activeJob)">立即执行</el-button>
              <el-button size="small" @click="openEdit(activeJob)">编辑</el-button>
              <el-button size="small" text type="danger" @click="removeJob(activeJob)">删除</el-button>
            </div>

            <!-- 特殊休息日（休息日填报类任务的输入） -->
            <div v-if="activeJob.action_type === 'rest_fill'" class="mt-4 rounded-lg border border-amber-200 bg-amber-50/40 p-3 dark:border-gray-700 dark:bg-gray-800">
              <div class="flex items-center gap-2">
                <span class="text-[12px] font-medium">特殊休息日（本任务的判定依据）</span>
                <span class="text-[11px] text-gray-400">周末之外的休息日，勾选后这个任务当天也会填报</span>
                <el-button class="ml-auto" size="small" @click="dayOpen = true">+ 添加</el-button>
              </div>
              <div class="mt-2 flex flex-wrap gap-1.5">
                <span
                  v-for="d in restDays"
                  :key="d.id"
                  class="group inline-flex items-center gap-1 rounded bg-white px-2 py-0.5 text-[11px] dark:bg-gray-900"
                >
                  <span class="font-mono">{{ d.day }}</span>
                  <span class="text-amber-600">{{ d.rest_type }}</span>
                  <span class="text-gray-400">{{ d.hours }}h</span>
                  <button class="text-rose-400 opacity-0 group-hover:opacity-100" @click="delRestDay(d)">✕</button>
                </span>
                <span v-if="!restDays.length" class="text-[11px] text-gray-400">还没有特殊休息日（周末会自动判定）</span>
              </div>
            </div>

            <!-- 最近执行 -->
            <div class="mt-4">
              <div class="mb-1 text-[11px] text-gray-400">最近执行</div>
              <div class="space-y-1">
                <div
                  v-for="l in jobLogs"
                  :key="l.id"
                  class="flex items-start gap-2 rounded border px-2 py-1.5 text-[11px] dark:border-gray-800"
                >
                  <span class="shrink-0 rounded px-1" :class="statusTag(l.status)">{{ l.status }}</span>
                  <span class="shrink-0 font-mono text-gray-400">{{ l.create_time?.slice(5, 16) }}</span>
                  <span class="min-w-0 flex-1 text-gray-600 dark:text-gray-300">{{ l.message }}</span>
                </div>
                <div v-if="!jobLogs.length" class="py-4 text-center text-[11px] text-gray-400">这个任务还没执行过</div>
              </div>
            </div>
          </div>
        </template>
        <div v-else class="flex flex-1 items-center justify-center text-xs text-gray-400">左侧选一个任务查看详情</div>
      </div>
    </div>

    <!-- 全部日志 -->
    <div v-show="tab === 'logs'" class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <div class="flex items-center gap-2 border-b px-3 py-2 dark:border-gray-700">
        <span class="text-sm font-medium">执行日志</span>
        <span class="text-[11px] text-gray-400">最近 50 条</span>
      </div>
      <table class="w-full text-xs">
        <thead class="sticky top-0 bg-gray-50 text-gray-500 dark:bg-gray-800">
          <tr>
            <th class="w-40 border-b px-3 py-1.5 text-left font-normal">时间</th>
            <th class="w-44 border-b px-3 py-1.5 text-left font-normal">任务</th>
            <th class="w-20 border-b px-3 py-1.5 text-left font-normal">结果</th>
            <th class="border-b px-3 py-1.5 text-left font-normal">说明</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="l in logs" :key="l.id" class="hover:bg-gray-50 dark:hover:bg-gray-800">
            <td class="border-b px-3 py-1.5 font-mono text-gray-500 dark:border-gray-800">{{ l.create_time }}</td>
            <td class="border-b px-3 py-1.5 dark:border-gray-800">{{ l.job_name }}</td>
            <td class="border-b px-3 py-1.5 dark:border-gray-800">
              <span class="rounded px-1.5 py-0.5 text-[11px]" :class="statusTag(l.status)">{{ l.status }}</span>
            </td>
            <td class="border-b px-3 py-1.5 text-gray-500 dark:border-gray-800">{{ l.message }}</td>
          </tr>
          <tr v-if="!logs.length">
            <td colspan="4" class="py-12 text-center text-[11px] text-gray-400">还没有执行记录</td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 编排弹窗 -->
    <el-dialog v-model="editOpen" :title="form.id ? '编辑自动化' : '新建自动化'" width="660px" draggable append-to-body>
      <el-form label-width="92px" size="small">
        <el-form-item label="任务名称" required><el-input v-model="form.name" /></el-form-item>

        <div class="mb-1 mt-2 text-[11px] font-semibold text-blue-600">① 触发器</div>
        <el-form-item label="触发方式">
          <el-select v-model="form.trigger_type" style="width: 180px" @change="syncTriggerDefaults">
            <el-option v-for="t in triggers" :key="t.value" :label="t.label" :value="t.value" />
          </el-select>
        </el-form-item>
        <el-form-item v-for="f in editTriggerDef?.fields || []" :key="f.key" :label="f.label">
          <el-time-picker v-if="f.type === 'time'" v-model="form.trigger[f.key]" format="HH:mm" value-format="HH:mm" style="width: 150px" />
          <el-select v-else-if="f.type === 'select'" v-model="form.trigger[f.key]" style="width: 180px">
            <el-option v-for="o in f.options" :key="o" :label="o" :value="o" />
          </el-select>
          <el-input-number v-else v-model="form.trigger[f.key]" :min="f.min ?? 1" :max="f.max ?? 1440" style="width: 150px" />
        </el-form-item>

        <div class="mb-1 mt-2 text-[11px] font-semibold text-amber-600">② 条件</div>
        <el-form-item label="执行条件">
          <el-radio-group v-model="form.condition">
            <el-radio v-for="c in conditions" :key="c.value" :value="c.value">{{ c.label }}</el-radio>
          </el-radio-group>
        </el-form-item>

        <div class="mb-1 mt-2 text-[11px] font-semibold text-emerald-600">③ 动作</div>
        <el-form-item label="动作类型">
          <el-select v-model="form.action_type" style="width: 260px" @change="syncActionDefaults">
            <el-option v-for="a in actions" :key="a.value" :label="a.label" :value="a.value" />
          </el-select>
        </el-form-item>
        <div v-if="editActionDef?.desc" class="-mt-1 mb-2 pl-24 text-[11px] text-gray-400">{{ editActionDef.desc }}</div>
        <el-form-item v-for="f in editActionDef?.fields || []" :key="f.key" :label="f.label">
          <el-select v-if="f.type === 'select'" v-model="form.action[f.key]" style="width: 180px">
            <el-option v-for="o in f.options" :key="o" :label="o" :value="o" />
          </el-select>
          <el-switch v-else-if="f.type === 'switch'" v-model="form.action[f.key]" />
          <el-input-number v-else-if="f.type === 'number'" v-model="form.action[f.key]" :min="f.min ?? 0" :max="f.max ?? 9999" style="width: 150px" />
          <el-input v-else v-model="form.action[f.key]" />
        </el-form-item>

        <el-form-item label="启用"><el-switch v-model="form.enabled" /></el-form-item>
        <el-form-item label="备注"><el-input v-model="form.remark" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="editOpen = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <!-- 添加特殊休息日 -->
    <el-dialog v-model="dayOpen" title="添加特殊休息日" width="460px" draggable append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="日期" required>
          <el-date-picker v-model="dayForm.day" type="date" value-format="YYYY-MM-DD" style="width: 180px" />
        </el-form-item>
        <el-form-item label="休息类型">
          <el-select v-model="dayForm.rest_type" style="width: 180px">
            <el-option v-for="o in ['法定节假日', '双休', '单休', '调休', '请假']" :key="o" :label="o" :value="o" />
          </el-select>
        </el-form-item>
        <el-form-item label="工时"><el-input-number v-model="dayForm.hours" :min="0" :max="24" style="width: 130px" /> h</el-form-item>
        <el-form-item label="备注"><el-input v-model="dayForm.remark" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dayOpen = false">取消</el-button>
        <el-button size="small" type="primary" @click="addRestDay">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>
