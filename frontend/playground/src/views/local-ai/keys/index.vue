<script lang="ts" setup>
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { localAiGet, localAiPost, localAiDelete } from '#/api/local-ai';

import ChartBox from '../components/ChartBox.vue';
import { CARD_CLASS, fmtNum, fmtTime, money } from '../utils';

const SCOPE_LABELS: Record<string, string> = { chat: '对话', models: '模型列表', usage: '用量', ops: '运维' };
const SCOPE_OPTIONS = Object.entries(SCOPE_LABELS).map(([value, label]) => ({ value, label }));

const loading = ref(false);
const rows = ref<any[]>([]);

const edit = reactive({ show: false, mode: 'create' as 'create' | 'edit', id: '' });
const form = reactive<any>({ name: '', balance: 10, dailyTokenLimit: 100000, expiresAt: null as any, scopes: ['chat', 'models', 'usage'] });
const saving = ref(false);
const revealed = reactive({ show: false, key: '', name: '' });

const topup = reactive({ show: false, id: '', name: '', amount: 10 });
const detail = reactive<any>({ show: false, loading: false, data: null });

const detailChart = computed(() => {
  const days = detail.data?.days || [];
  return {
    grid: { left: 60, right: 24, top: 20, bottom: 30 },
    tooltip: { trigger: 'axis' },
    xAxis: { type: 'category', data: days.map((d: any) => String(d.date).slice(5)), axisLabel: { color: '#94a3b8' } },
    yAxis: { type: 'value', splitLine: { lineStyle: { color: '#eef2f8' } }, axisLabel: { color: '#94a3b8' } },
    series: [{ name: 'Tokens', type: 'line', smooth: true, data: days.map((d: any) => d.tokens || 0), lineStyle: { color: '#2b6cf6' }, areaStyle: { color: 'rgba(43,108,246,.12)' } }],
  };
});

async function load() {
  loading.value = true;
  try {
    const r: any = await localAiGet('/admin/api/keys');
    rows.value = Array.isArray(r) ? r : r?.keys || [];
  } catch (e: any) {
    ElMessage.error(e?.message || '加载密钥失败');
  } finally {
    loading.value = false;
  }
}

function openCreate() {
  edit.mode = 'create';
  edit.id = '';
  Object.assign(form, { name: '', balance: 10, dailyTokenLimit: 100000, expiresAt: null, scopes: ['chat', 'models', 'usage'] });
  edit.show = true;
}

function openEdit(row: any) {
  edit.mode = 'edit';
  edit.id = row.id;
  Object.assign(form, {
    name: row.name,
    balance: row.balance,
    dailyTokenLimit: row.dailyTokenLimit,
    expiresAt: row.expiresAt || null,
    scopes: Array.isArray(row.scopes) ? [...row.scopes] : [],
  });
  edit.show = true;
}

async function save() {
  if (!form.name.trim()) return ElMessage.warning('请输入名称');
  saving.value = true;
  try {
    if (edit.mode === 'create') {
      const r: any = await localAiPost('/admin/api/keys', {
        name: form.name.trim(),
        balance: Number(form.balance) || 0,
        dailyTokenLimit: Number(form.dailyTokenLimit) || 0,
        expiresAt: form.expiresAt ? Number(form.expiresAt) : null,
        scopes: form.scopes,
      });
      edit.show = false;
      revealed.key = r?.key || '';
      revealed.name = r?.name || form.name;
      revealed.show = true;
      ElMessage.success('密钥已创建');
    } else {
      await localAiPost('/admin/api/keys/' + encodeURIComponent(edit.id) + '/rename', {
        name: form.name.trim(),
        dailyTokenLimit: Number(form.dailyTokenLimit) || 0,
        expiresAt: form.expiresAt ? Number(form.expiresAt) : null,
        scopes: form.scopes,
      });
      edit.show = false;
      ElMessage.success('密钥已更新');
    }
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function toggle(row: any) {
  try {
    await localAiPost('/admin/api/keys/' + encodeURIComponent(row.id) + '/toggle');
    ElMessage.success(row.enabled ? '已停用' : '已启用');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '操作失败');
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm('删除密钥「' + row.name + '」后不可恢复，确认？', '删除密钥', {
      type: 'warning',
      confirmButtonText: '删除',
      cancelButtonText: '取消',
    });
  } catch {
    return;
  }
  try {
    await localAiDelete('/admin/api/keys/' + encodeURIComponent(row.id));
    ElMessage.success('已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '删除失败');
  }
}

function openTopup(row: any) {
  topup.id = row.id;
  topup.name = row.name;
  topup.amount = 10;
  topup.show = true;
}

async function doTopup() {
  const amt = Number(topup.amount);
  if (!amt) return ElMessage.warning('请输入充值金额');
  try {
    await localAiPost('/admin/api/keys/' + encodeURIComponent(topup.id) + '/topup', { amount: amt });
    topup.show = false;
    ElMessage.success('已充值 ' + money(amt));
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '充值失败');
  }
}

async function openDetail(row: any) {
  detail.show = true;
  detail.loading = true;
  detail.data = null;
  try {
    detail.data = await localAiGet('/admin/api/keys/' + encodeURIComponent(row.id) + '/detail');
  } catch (e: any) {
    ElMessage.error(e?.message || '加载明细失败');
    detail.show = false;
  } finally {
    detail.loading = false;
  }
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success('已复制');
  } catch {
    ElMessage.warning('复制失败，请手动选择复制');
  }
}

function todayTokens(row: any) {
  return (row.today?.inTok || 0) + (row.today?.outTok || 0);
}

onMounted(load);
</script>

<template>
  <div class="h-full overflow-y-auto p-4">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <div>
        <div class="text-lg font-semibold">API 密钥</div>
        <div class="text-xs text-gray-400">管理本地 AI 网关的访问密钥、余额与权限</div>
      </div>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="load">刷新</el-button>
        <el-button type="primary" size="small" @click="openCreate">＋ 新建密钥</el-button>
      </div>
    </div>

    <div :class="CARD_CLASS" class="!p-0">
      <el-table :data="rows" v-loading="loading" size="small" empty-text="暂无密钥">
        <el-table-column label="名称" min-width="140">
          <template #default="{ row }">
            <div class="flex items-center gap-1">
              <span class="font-medium">{{ row.name }}</span>
              <el-tag v-if="row.internal" size="small" type="info" effect="plain">内置</el-tag>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="密钥" min-width="220">
          <template #default="{ row }">
            <code class="text-xs">{{ row.plain || row.prefix + '…' }}</code>
            <el-button v-if="row.plain" link size="small" class="ml-1" @click="revealed.key = row.plain; revealed.name = row.name; revealed.show = true">查看</el-button>
          </template>
        </el-table-column>
        <el-table-column label="余额" width="100">
          <template #default="{ row }"><span :class="row.balance < 1 ? 'text-rose-600' : ''">{{ money(row.balance) }}</span></template>
        </el-table-column>
        <el-table-column label="今日用量" width="160">
          <template #default="{ row }">
            <div>{{ fmtNum(todayTokens(row)) }} tokens</div>
            <div class="text-[11px] text-gray-400">{{ row.today?.req || 0 }} 次 · {{ money(row.today?.cost) }}</div>
          </template>
        </el-table-column>
        <el-table-column label="日额度" width="100">
          <template #default="{ row }">{{ row.dailyTokenLimit ? fmtNum(row.dailyTokenLimit) : '不限' }}</template>
        </el-table-column>
        <el-table-column label="权限" min-width="150">
          <template #default="{ row }">
            <el-tag v-for="s in row.scopes || []" :key="s" size="small" class="mr-1" effect="plain">{{ SCOPE_LABELS[s] || s }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="状态" width="80">
          <template #default="{ row }">
            <el-tag :type="row.enabled ? 'success' : 'info'" size="small">{{ row.enabled ? '启用' : '停用' }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="250" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="openDetail(row)">明细</el-button>
            <el-button link type="primary" size="small" @click="openTopup(row)">充值</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">编辑</el-button>
            <el-button link type="warning" size="small" @click="toggle(row)">{{ row.enabled ? '停用' : '启用' }}</el-button>
            <el-button link type="danger" size="small" @click="remove(row)">删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <el-dialog v-model="edit.show" :title="edit.mode === 'create' ? '新建密钥' : '编辑密钥'" width="480px" append-to-body>
      <el-form label-width="90px" size="small">
        <el-form-item label="名称" required>
          <el-input v-model="form.name" maxlength="60" placeholder="例如：测试环境" />
        </el-form-item>
        <el-form-item v-if="edit.mode === 'create'" label="初始余额">
          <el-input-number v-model="form.balance" :min="0" :step="1" :precision="2" controls-position="right" />
        </el-form-item>
        <el-form-item label="日 Token 额度">
          <el-input-number v-model="form.dailyTokenLimit" :min="0" :step="10000" controls-position="right" />
          <span class="ml-2 text-xs text-gray-400">0 表示不限</span>
        </el-form-item>
        <el-form-item label="过期时间">
          <el-date-picker v-model="form.expiresAt" type="datetime" value-format="x" placeholder="不过期" clearable style="width: 100%" />
        </el-form-item>
        <el-form-item label="权限范围">
          <el-checkbox-group v-model="form.scopes">
            <el-checkbox v-for="o in SCOPE_OPTIONS" :key="o.value" :value="o.value">{{ o.label }}</el-checkbox>
          </el-checkbox-group>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button size="small" @click="edit.show = false">取消</el-button>
        <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="revealed.show" title="密钥明文" width="560px" append-to-body>
      <el-alert type="warning" :closable="false" show-icon title="密钥只会保存一份在本地配置中，请妥善保管，不要泄露给他人。" class="mb-3" />
      <div class="rounded bg-gray-50 p-3 font-mono text-sm break-all dark:bg-gray-800">{{ revealed.key }}</div>
      <div class="mt-2 text-xs text-gray-400">{{ revealed.name }}</div>
      <template #footer>
        <el-button size="small" @click="revealed.show = false">关闭</el-button>
        <el-button size="small" type="primary" @click="copy(revealed.key)">复制密钥</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="topup.show" title="充值余额" width="380px" append-to-body>
      <div class="mb-2 text-sm">给密钥「{{ topup.name }}」充值金额</div>
      <el-input-number v-model="topup.amount" :min="0.01" :step="1" :precision="2" controls-position="right" />
      <template #footer>
        <el-button size="small" @click="topup.show = false">取消</el-button>
        <el-button size="small" type="primary" @click="doTopup">确认充值</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="detail.show" :title="'密钥明细 · ' + (detail.data?.name || '')" width="760px" append-to-body>
      <div v-loading="detail.loading" class="min-h-[180px]">
        <template v-if="detail.data">
          <div class="mb-3 grid grid-cols-4 gap-2 text-center text-sm">
            <div class="rounded bg-gray-50 p-2 dark:bg-gray-800"><div class="text-xs text-gray-400">余额</div><div class="font-semibold">{{ money(detail.data.balance) }}</div></div>
            <div class="rounded bg-gray-50 p-2 dark:bg-gray-800"><div class="text-xs text-gray-400">14 天请求</div><div class="font-semibold">{{ fmtNum(detail.data.total?.reqs) }}</div></div>
            <div class="rounded bg-gray-50 p-2 dark:bg-gray-800"><div class="text-xs text-gray-400">14 天 Token</div><div class="font-semibold">{{ fmtNum(detail.data.total?.tokens) }}</div></div>
            <div class="rounded bg-gray-50 p-2 dark:bg-gray-800"><div class="text-xs text-gray-400">14 天费用</div><div class="font-semibold">{{ money(detail.data.total?.cost) }}</div></div>
          </div>
          <ChartBox :option="detailChart" height="180px" />
          <div class="mt-3 grid gap-3 md:grid-cols-2">
            <div>
              <div class="mb-1 text-sm font-medium">按模型</div>
              <el-table :data="detail.data.models || []" size="small" max-height="180" empty-text="暂无数据">
                <el-table-column prop="model" label="模型" min-width="130" show-overflow-tooltip />
                <el-table-column label="请求" width="70"><template #default="{ row }">{{ fmtNum(row.reqs) }}</template></el-table-column>
                <el-table-column label="Token" width="100"><template #default="{ row }">{{ fmtNum(row.tokens) }}</template></el-table-column>
              </el-table>
            </div>
            <div>
              <div class="mb-1 text-sm font-medium">最近请求</div>
              <el-table :data="(detail.data.recent || []).slice(0, 8)" size="small" max-height="180" empty-text="暂无请求">
                <el-table-column label="时间" width="130"><template #default="{ row }">{{ fmtTime(row.t).slice(5, 19) }}</template></el-table-column>
                <el-table-column label="Token" width="100"><template #default="{ row }">{{ fmtNum((row.inTok || 0) + (row.outTok || 0)) }}</template></el-table-column>
                <el-table-column label="耗时" width="80"><template #default="{ row }">{{ row.ms ?? '-' }}ms</template></el-table-column>
                <el-table-column label="结果" width="70"><template #default="{ row }"><el-tag size="small" :type="row.ok === false ? 'danger' : 'success'" effect="plain">{{ row.ok === false ? '失败' : '成功' }}</el-tag></template></el-table-column>
              </el-table>
            </div>
          </div>
        </template>
      </div>
    </el-dialog>
  </div>
</template>
