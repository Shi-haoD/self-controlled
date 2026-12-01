<script lang="ts" setup>
/**
 * 工作记录 · 年度计划
 * 按年拆分展示 / 可增删改 / 导出多 sheet / AI 分析给建议并采纳
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { bizApi } from '#/api/biz';
import ModelPicker from '#/components/model-picker/index.vue';
import { requestClient } from '#/api/request';

const loading = ref(false);
const years = ref<number[]>([]);
const activeYear = ref<number>(new Date().getFullYear());
const byYear = ref<any[]>([]);
const rows = ref<any[]>([]);
const keyword = ref('');
const resultFilter = ref('');

const options = ref<Record<string, string[]>>({});

/* ---------- 新增 / 编辑 ---------- */
const dialog = ref(false);
const saving = ref(false);
const form = reactive<any>({
  id: null,
  year: new Date().getFullYear(),
  month: null,
  category: '工作计划',
  title: '',
  node_estimate: '',
  has_doc: false,
  goal: '',
  result: '未开始',
  remark: '',
  finish_date: null,
  actual_hours: null,
  difficulty: '',
});

// 结果选项：优先用配置管理里的字典，兜底带上历史值（未完成等）
const RESULT_FALLBACK = ['未开始', '未完成', '进行中', '完成', '放弃'];
const resultOptions = computed(() => {
  const fromDict = options.value.planResults || [];
  const merged = [...new Set([...fromDict, ...RESULT_FALLBACK])];
  return merged;
});

const resultTags: Record<string, string> = {
  未开始: 'info',
  进行中: 'warning',
  完成: 'success',
  放弃: 'danger',
};

/** 行底色：完成=淡绿 / 未完成=淡黄 / 放弃=淡红 */
function rowTone(r: any) {
  const v = (r?.result || '').trim();
  if (v === '完成') return 'bg-emerald-50 hover:bg-emerald-100 dark:bg-emerald-900/20';
  if (v === '放弃') return 'bg-rose-50 hover:bg-rose-100 dark:bg-rose-900/20';
  if (!v || v === '未开始' || v === '未完成' || v === '进行中') {
    return 'bg-amber-50 hover:bg-amber-100 dark:bg-amber-900/20';
  }
  return 'hover:bg-gray-50 dark:hover:bg-gray-800';
}

const filteredRows = computed(() =>
  rows.value.filter((r) => {
    if (resultFilter.value && r.result !== resultFilter.value) return false;
    if (!keyword.value) return true;
    const k = keyword.value.toLowerCase();
    return (
      (r.title || '').toLowerCase().includes(k) ||
      (r.category || '').toLowerCase().includes(k) ||
      (r.goal || '').toLowerCase().includes(k)
    );
  }),
);

async function loadBasics() {
  const [ys, by] = await Promise.all([
    requestClient.get('/plan/years'),
    requestClient.get('/plan/by-year'),
  ]);
  years.value = (ys as any) || [];
  byYear.value = (by as any) || [];
  if (!years.value.includes(activeYear.value)) {
    activeYear.value = years.value[0] ?? new Date().getFullYear();
  }
}

/** 排序：按月份从小到大（1 月在前面），同月按 id 升序，没月份排最后 */
function sortPlan(a: any, b: any) {
  const ma = Number(a.month) || 99;
  const mb = Number(b.month) || 99;
  if (ma !== mb) return ma - mb;
  return Number(a.id || 0) - Number(b.id || 0);
}

async function loadRows() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/biz/plans', {
      params: { page: 1, pageSize: 2000, year: activeYear.value },
    });
    rows.value = (res?.items || [])
      .filter((r: any) => Number(r.year) === Number(activeYear.value))
      .sort(sortPlan);
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

async function switchYear(y: number) {
  activeYear.value = y;
  await loadRows();
}

async function refresh() {
  await loadBasics();
  await loadRows();
}

/* ---------- 表单 ---------- */
function openCreate() {
  Object.assign(form, {
    id: null,
    year: activeYear.value,
    month: new Date().getMonth() + 1,
    category: '工作计划',
    title: '',
    node_estimate: '',
    has_doc: false,
    goal: '',
    result: '未开始',
  remark: '',
    finish_date: null,
    actual_hours: null,
    difficulty: '',
  });
  dialog.value = true;
}

function openEdit(row: any) {
  Object.assign(form, {
    id: row.id,
    year: row.year ?? activeYear.value,
    month: row.month ?? null,
    category: row.category || '工作计划',
    title: row.title || '',
    node_estimate: row.node_estimate || '',
    has_doc: !!row.has_doc,
    goal: row.goal || '',
    result: row.result || '未开始',
    remark: row.remark || '',
    finish_date: row.finish_date || null,
    actual_hours: row.actual_hours ?? null,
    difficulty: row.difficulty || '',
  });
  dialog.value = true;
}

async function saveRow() {
  if (!form.title) return ElMessage.warning('请填写计划内容');
  saving.value = true;
  try {
    const body: any = {
      year: Number(form.year) || activeYear.value,
      month: form.month ?? null,
      category: form.category || null,
      title: form.title,
      node_estimate: form.node_estimate || null,
      has_doc: form.has_doc ? 1 : 0,
      goal: form.goal || null,
      result: form.result || '未开始',
      finish_date: form.finish_date || null,
      actual_hours: form.actual_hours ?? null,
      difficulty: form.difficulty || null,
      remark: form.remark || null,
    };
    if (form.id) {
      await bizApi.update('biz', 'plans', form.id, body);
    } else {
      await bizApi.create('biz', 'plans', body);
    }
    ElMessage.success('已保存');
    dialog.value = false;
    await refresh();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function removeRow(row: any) {
  try {
    await ElMessageBox.confirm(`删除计划「${row.title}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  await bizApi.remove('biz', 'plans', row.id);
  ElMessage.success('已删除');
  await refresh();
}

/** 表格里直接改「实现结果」 */
async function quickResult(row: any, val: string) {
  try {
    await bizApi.update('biz', 'plans', row.id, { result: val });
    row.result = val;
    await loadBasics();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  }
}

/* ---------- 导出 ---------- */
async function exportExcel() {
  try {
    const token = JSON.parse(localStorage.getItem('undefined-5.5.9-prod-access') || '{}')?.accessToken;
    const base = (window as any)._VBEN_ADMIN_PRO_APP_CONF_?.VITE_GLOB_API_URL || '/api';
    const resp = await fetch(`${base}/plan/export`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!resp.ok) throw new Error(`导出失败 ${resp.status}`);
    const blob = await resp.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = '年度计划.xlsx';
    a.click();
    URL.revokeObjectURL(url);
    ElMessage.success('已导出（每年一个 sheet）');
  } catch (e: any) {
    ElMessage.error(e.message || '导出失败');
  }
}

/* ---------- AI ---------- */
const aiOpen = ref(false);

/* ---------------- AI 生成年报（用上一年数据覆盖下一年计划） ---------------- */
const genOpen = ref(false);
const genLoading = ref(false);
const genProviderId = ref<number | null>(null);
const genForm = reactive<any>({ year: new Date().getFullYear() + 1, model: '' });

function openGen() {
  genForm.year = new Date().getFullYear() + 1;
  genOpen.value = true;
}

async function runGen() {
  genLoading.value = true;
  try {
    const res: any = await requestClient.post('/plan/ai-generate', {
      year: genForm.year,
      sourceYear: Number(genForm.year) - 1,
      providerId: genProviderId.value || undefined,
      model: genForm.model || undefined,
    });
    ElMessage.success(res?.message || '已生成');
    genOpen.value = false;
    activeYear.value = Number(genForm.year);
    await refresh();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '生成失败（检查模型配置）');
  } finally {
    genLoading.value = false;
  }
}
const aiLoading = ref(false);
const aiItems = ref<any[]>([]);
const selected = ref<Record<number, boolean>>({});
const aiForm = reactive({
  year: new Date().getFullYear(),
  model: '',
  multiDim: true,
  online: false,
});
const models = ref<string[]>([]);
const aiProviderId = ref<number | null>(null);

async function openAi() {
  aiForm.year = activeYear.value;
  aiItems.value = [];
  selected.value = {};
  aiOpen.value = true;
  try {
    const res: any = await requestClient.get('/ai/providers');
    const list = res?.items || res || [];
    models.value = list
      .filter((p: any) => p.enabled !== 0)
      .map((p: any) => `${p.name} · ${p.model}`)
      .slice(0, 30);
  } catch {
    models.value = [];
  }
}

async function runAi() {
  aiLoading.value = true;
  try {
    const res: any = await requestClient.post(
      '/plan/ai',
      {
        year: aiForm.year,
        model: aiForm.model,
        providerId: aiProviderId.value,
        multiDim: aiForm.multiDim,
        online: aiForm.online,
      },
      { timeout: 180_000 },
    );
    aiItems.value = res?.items || [];
    selected.value = {};
    aiItems.value.forEach((_: any, i: number) => (selected.value[i] = true));
    ElMessage.success(res?.byAI ? 'AI 已生成建议' : '已按数据规则生成建议');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '分析失败');
  } finally {
    aiLoading.value = false;
  }
}

async function adopt() {
  const picked = aiItems.value.filter((_, i) => selected.value[i]);
  if (!picked.length) return ElMessage.warning('先勾选要采纳的建议');
  try {
    const res: any = await requestClient.post('/plan/adopt', { year: aiForm.year, items: picked });
    ElMessage.success(`已采纳 ${res?.created ?? picked.length} 条`);
    aiOpen.value = false;
    await refresh();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '采纳失败');
  }
}

function rateOf(y: number) {
  const hit = byYear.value.find((x) => Number(x.year) === Number(y));
  return hit ? hit.rate : 0;
}

onMounted(async () => {
  await loadBasics();
  await loadRows();
  try {
    options.value = await bizApi.options();
  } catch {
    options.value = {};
  }
});
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <!-- 顶栏 -->
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">年度计划</span>
      <el-radio-group :model-value="activeYear" size="small" @change="switchYear">
        <el-radio-button v-for="y in years" :key="y" :value="y">
          {{ y }}（{{ rateOf(y) }}%）
        </el-radio-button>
      </el-radio-group>
      <el-input v-model="keyword" placeholder="搜索计划/目标" clearable size="small" style="width: 160px" />
      <el-select v-model="resultFilter" placeholder="结果" clearable size="small" style="width: 110px">
        <el-option v-for="s in resultOptions" :key="s" :label="s" :value="s" />
      </el-select>
      <div class="ml-auto flex flex-wrap gap-2">
        <el-button size="small" @click="refresh">刷新</el-button>
        <el-button size="small" @click="exportExcel">导出 Excel（分年 sheet）</el-button>
        <el-button size="small" type="primary" plain @click="openAi">AI 分析建议</el-button>
        <el-button size="small" type="warning" plain @click="openGen">AI 生成年报</el-button>
        <el-button size="small" type="primary" @click="openCreate">+ 新增计划</el-button>
      </div>
    </div>

    <!-- 年份概览 -->
    <div class="grid grid-cols-2 gap-2 md:grid-cols-4 xl:grid-cols-6">
      <div
        v-for="y in byYear"
        :key="y.year"
        class="cursor-pointer rounded-lg border bg-white px-3 py-2 transition hover:border-primary dark:border-gray-700 dark:bg-gray-900"
        :class="Number(activeYear) === Number(y.year) ? 'border-primary' : ''"
        @click="switchYear(Number(y.year))"
      >
        <div class="text-xs text-gray-400">{{ y.year }} 年</div>
        <div class="text-lg font-semibold">{{ y.total }} 项</div>
        <div class="text-[11px] text-gray-400">
          完成 {{ y.done }} · 进行中 {{ y.doing }} · 完成率 {{ y.rate }}%
        </div>
      </div>
    </div>

    <!-- 列表（可点行编辑） -->
    <div
      v-loading="loading"
      class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <table class="w-full min-w-[1560px] text-sm">
        <thead class="sticky top-0 z-10 bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
          <tr>
            <th class="w-16 border-b px-2 py-2 text-left font-normal">月份</th>
            <th class="w-24 border-b px-2 py-2 text-left font-normal">类别</th>
            <th class="border-b px-2 py-2 text-left font-normal">计划内容</th>
            <th class="w-24 border-b px-2 py-2 text-left font-normal">时间节点</th>
            <th class="w-20 border-b px-2 py-2 text-center font-normal">产出文档</th>
            <th class="w-28 border-b px-2 py-2 text-left font-normal">实现结果</th>
            <th class="w-28 border-b px-2 py-2 text-left font-normal">实现日期</th>
            <th class="w-20 border-b px-2 py-2 text-right font-normal">用时</th>
            <th class="min-w-[240px] border-b px-2 py-2 text-left font-normal">备注</th>
            <th class="sticky right-0 z-20 w-24 border-b bg-gray-50 px-2 py-2 text-right font-normal dark:bg-gray-800">
              操作
            </th>
          </tr>
        </thead>
        <tbody>
          <tr
            v-for="r in filteredRows"
            :key="r.id"
            class="cursor-pointer transition-colors"
            :class="rowTone(r)"
            @click="openEdit(r)"
          >
            <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800">{{ r.month ? r.month + ' 月' : '-' }}</td>
            <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800">
              <el-tag size="small" type="info">{{ r.category || '未分类' }}</el-tag>
            </td>
            <td class="border-b px-2 py-1.5 dark:border-gray-800">
              <div class="line-clamp-2">{{ r.title }}</div>
              <div v-if="r.goal" class="truncate text-[11px] text-gray-400">目标：{{ r.goal }}</div>
            </td>
            <td class="border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800">
              {{ r.node_estimate || '-' }}
            </td>
            <td class="border-b px-2 py-1.5 text-center text-xs dark:border-gray-800">
              {{ r.has_doc ? '是' : '否' }}
            </td>
            <td class="border-b px-2 py-1.5 text-xs dark:border-gray-800" @click.stop>
              <el-select
                :model-value="r.result || '未开始'"
                size="small"
                style="width: 100px"
                @change="(v: string) => quickResult(r, v)"
              >
                <el-option v-for="s in resultOptions" :key="s" :label="s" :value="s" />
              </el-select>
            </td>
            <td class="border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800">
              {{ r.finish_date || '-' }}
            </td>
            <td class="border-b px-2 py-1.5 text-right text-xs dark:border-gray-800">
              {{ r.actual_hours ? r.actual_hours + 'h' : '-' }}
            </td>
            <td class="border-b px-2 py-1.5 text-xs text-gray-500 dark:border-gray-800" :title="r.remark">
              <div class="line-clamp-2">{{ r.remark || '-' }}</div>
            </td>
            <td
              class="sticky right-0 z-10 border-b bg-white px-2 py-1.5 text-right dark:border-gray-800 dark:bg-gray-900"
              :class="rowTone(r)"
              @click.stop
            >
              <el-button link size="small" type="primary" @click="openEdit(r)">编辑</el-button>
              <el-button link size="small" type="danger" @click="removeRow(r)">删</el-button>
            </td>
          </tr>
          <tr v-if="!filteredRows.length">
            <td colspan="10" class="py-16 text-center text-xs text-gray-400">
              这一年还没有计划，点右上角「+ 新增计划」，或用「AI 分析建议」生成
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 新增 / 编辑计划 -->
    <el-dialog
      v-model="dialog"
      :title="form.id ? '编辑计划' : '新增计划'"
      width="620px"
      draggable
      append-to-body
    >
      <el-form label-width="100px" size="small">
        <el-form-item label="年份 / 月份">
          <el-input-number v-model="form.year" :min="2000" :max="2100" size="small" style="width: 130px" />
          <el-select v-model="form.month" clearable placeholder="月份" size="small" style="width: 110px" class="ml-2">
            <el-option v-for="m in 12" :key="m" :label="m + ' 月'" :value="m" />
          </el-select>
        </el-form-item>
        <el-form-item label="类别">
          <el-select v-model="form.category" filterable allow-create default-first-option style="width: 200px">
            <el-option v-for="c in options.planCategories || []" :key="c" :label="c" :value="c" />
          </el-select>
        </el-form-item>
        <el-form-item label="计划内容" required>
          <el-input v-model="form.title" type="textarea" :rows="2" placeholder="要做什么" />
        </el-form-item>
        <el-form-item label="时间节点估算">
          <el-input v-model="form.node_estimate" placeholder="如：2 周 / 3 月前" />
        </el-form-item>
        <el-form-item label="实现目标">
          <el-input v-model="form.goal" type="textarea" :rows="2" placeholder="做到什么程度算完成" />
        </el-form-item>
        <el-form-item label="实现结果">
          <el-radio-group v-model="form.result">
            <el-radio-button v-for="s in resultOptions" :key="s" :value="s">
              {{ s }}
            </el-radio-button>
          </el-radio-group>
        </el-form-item>
        <el-form-item label="实现日期">
          <el-date-picker v-model="form.finish_date" type="date" value-format="YYYY-MM-DD" style="width: 180px" />
        </el-form-item>
        <el-form-item label="实际用时(h)">
          <el-input-number v-model="form.actual_hours" :min="0" :precision="1" :step="0.5" style="width: 150px" />
          <span class="ml-4 text-xs text-gray-500">难度</span>
          <el-select v-model="form.difficulty" clearable size="small" style="width: 110px" class="ml-1">
            <el-option v-for="d in ['低', '中', '高']" :key="d" :label="d" :value="d" />
          </el-select>
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" placeholder="补充说明、风险、资源等" style="width: 100%" />
        </el-form-item>
        <el-form-item label="产出文档">
          <el-switch v-model="form.has_doc" />
          <span class="ml-2 text-xs text-gray-400">是否要留下文档/总结</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="dialog = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="saveRow">保存</el-button>
      </template>
    </el-dialog>

    <!-- AI 生成年报 -->
    <el-dialog v-model="genOpen" title="AI 生成年报计划" width="600px" draggable append-to-body>
      <div class="mb-3 rounded bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:bg-amber-900/20">
        会用「{{ Number(genForm.year) - 1 }} 年」的全部数据（工作记录、项目工时、计划完成情况）生成
        「{{ genForm.year }} 年」计划，并<strong>覆盖</strong>该年份现有计划。
      </div>
      <el-form label-width="100px" size="small">
        <el-form-item label="目标年份">
          <el-input-number v-model="genForm.year" :min="2000" :max="2100" style="width: 160px" />
          <span class="ml-2 text-xs text-gray-400">取 {{ Number(genForm.year) - 1 }} 年的数据</span>
        </el-form-item>
        <el-form-item label="模型">
          <div style="width: 340px">
            <ModelPicker v-model:provider-id="genProviderId" v-model:model="genForm.model" placeholder="选择模型（必选）" />
          </div>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="genOpen = false">取消</el-button>
        <el-button size="small" type="primary" :loading="genLoading" @click="runGen">
          {{ genLoading ? '生成中…（约 20-40 秒）' : '生成并覆盖' }}
        </el-button>
      </template>
    </el-dialog>

    <!-- AI 建议 -->
    <el-dialog v-model="aiOpen" title="AI 分析 · 建议计划" width="720px" draggable append-to-body>
      <el-form label-width="92px" size="small">
        <el-form-item label="年份">
          <el-select v-model="aiForm.year" style="width: 140px">
            <el-option v-for="y in years" :key="y" :label="y" :value="y" />
          </el-select>
        </el-form-item>
        <el-form-item label="模型">
          <div style="width: 360px">
            <ModelPicker v-model:provider-id="aiProviderId" v-model:model="aiForm.model" placeholder="选模型（留空用规则）" />
          </div>
        </el-form-item>
        <el-form-item label="使用多维数据">
          <el-switch v-model="aiForm.multiDim" />
          <span class="ml-2 text-xs text-gray-400">带上项目/工作类型统计</span>
        </el-form-item>
        <el-form-item label="允许联网">
          <el-switch v-model="aiForm.online" />
          <span class="ml-2 text-xs text-gray-400">让模型参考行业实践</span>
        </el-form-item>
      </el-form>

      <div class="mt-2 flex items-center gap-2">
        <el-button size="small" type="primary" :loading="aiLoading" @click="runAi">开始分析</el-button>
        <span class="text-xs text-gray-400">{{ aiItems.length }} 条建议</span>
      </div>

      <div class="mt-2 max-h-[40vh] overflow-auto">
        <div
          v-for="(it, i) in aiItems"
          :key="i"
          class="mb-1 flex items-start gap-2 rounded border px-2 py-1.5 text-xs dark:border-gray-700"
        >
          <el-checkbox v-model="selected[i]" />
          <div class="min-w-0 flex-1">
            <div class="font-medium">{{ it.title }}</div>
            <div class="text-gray-400">
              {{ it.category }} · {{ it.month }} 月
              <span v-if="it.reason">· {{ it.reason }}</span>
            </div>
          </div>
        </div>
        <div v-if="!aiItems.length" class="py-8 text-center text-xs text-gray-400">
          点「开始分析」生成建议
        </div>
      </div>

      <template #footer>
        <el-button size="small" @click="aiOpen = false">关闭</el-button>
        <el-button size="small" type="primary" @click="adopt">采纳勾选项</el-button>
      </template>
    </el-dialog>
  </div>
</template>
