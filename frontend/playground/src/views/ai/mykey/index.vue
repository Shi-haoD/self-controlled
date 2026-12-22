<script lang="ts" setup>
/**
 * 旧版 API Key 归档（AiApiKey；管理员：公共 Key，个人：我的私有 Key）
 * 仅保留作参考，不参与 AI 路由；运行时服务商由上方 ProviderPanel 管理。
 * 名称 / 备注 / 官网链接 / Key / 请求地址 / 测试连接 / 获取模型 的档案维护能力保持兼容。
 */
import { computed, onMounted, reactive, ref } from 'vue';

import { ElMessage, ElMessageBox } from 'element-plus';

import { requestClient } from '#/api/request';

import ProviderPanel from './provider-panel.vue';

const props = defineProps<{ scope?: 'private' | 'public' }>();
const scope = computed(() => props.scope || 'private');

const rows = ref<any[]>([]);
const audit = ref<any[]>([]);
const loading = ref(false);
const dialog = ref(false);
const saving = ref(false);
const editing = ref<any>(null);
const showAudit = ref(false);

const testing = ref(false);
const fetching = ref(false);
const testResult = ref<{ ok: boolean; message: string } | null>(null);

const modelsOpen = ref(false);
const models = ref<string[]>([]);
const modelsOwner = ref('');

const form = reactive<any>({
  name: '',
  provider: 'openai',
  baseUrl: '',
  siteUrl: '',
  key: '',
  remark: '',
  enabled: 1,
});

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/apikey/keys', { params: { scope: scope.value } });
    rows.value = res || [];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载失败');
  } finally {
    loading.value = false;
  }
}

async function loadAudit() {
  try {
    const res: any = await requestClient.get('/apikey/keys/audit');
    audit.value = res || [];
  } catch {
    audit.value = [];
  }
}

function openCreate() {
  editing.value = null;
  testResult.value = null;
  Object.assign(form, {
    name: '',
    provider: 'openai',
    baseUrl: '',
    siteUrl: '',
    key: '',
    remark: '',
    enabled: 1,
  });
  dialog.value = true;
}

function openEdit(row: any) {
  editing.value = row;
  testResult.value = null;
  Object.assign(form, {
    name: row.name,
    provider: row.provider,
    baseUrl: row.baseUrl || '',
    siteUrl: row.siteUrl || '',
    key: '',
    remark: row.remark || '',
    enabled: row.enabled,
  });
  dialog.value = true;
}

async function save() {
  if (!form.name) return ElMessage.warning('请填写供应商名称');
  if (!editing.value && !form.key) return ElMessage.warning('请填写 API Key');
  saving.value = true;
  try {
    const body: any = {
      name: form.name,
      provider: form.provider,
      baseUrl: form.baseUrl,
      siteUrl: form.siteUrl,
      remark: form.remark,
      scope: scope.value,
      enabled: form.enabled,
    };
    if (form.key) body.key = form.key;
    if (editing.value) {
      await requestClient.put(`/apikey/keys/${editing.value.id}`, body);
    } else {
      await requestClient.post('/apikey/keys', body);
    }
    ElMessage.success('已保存');
    dialog.value = false;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

/** 弹窗里直接测试（不用先保存） */
async function testInDialog() {
  if (!form.key && !editing.value) return ElMessage.warning('先填 API Key');
  testing.value = true;
  testResult.value = null;
  try {
    if (form.key) {
      const res: any = await requestClient.post(
        '/apikey/test-raw',
        { provider: form.provider, baseUrl: form.baseUrl, key: form.key },
        { timeout: 40_000 },
      );
      testResult.value = { ok: !!res?.ok, message: res?.message || '' };
      if (res?.models?.length) models.value = res.models;
    } else if (editing.value) {
      const res: any = await requestClient.post(
        `/apikey/keys/${editing.value.id}/test`,
        {},
        { timeout: 40_000 },
      );
      testResult.value = { ok: !!res?.ok, message: res?.message || '' };
    }
    ElMessage[testResult.value?.ok ? 'success' : 'warning'](testResult.value?.message || '测试完成');
  } catch (e: any) {
    testResult.value = { ok: false, message: e?.response?.data?.message || '测试失败' };
    ElMessage.error(testResult.value.message);
  } finally {
    testing.value = false;
  }
}

/** 弹窗里拉模型列表 */
async function fetchModelsInDialog() {
  fetching.value = true;
  try {
    if (form.key) {
      const res: any = await requestClient.post(
        '/apikey/test-raw',
        { provider: form.provider, baseUrl: form.baseUrl, key: form.key },
        { timeout: 40_000 },
      );
      models.value = res?.models || [];
      if (!res?.ok) ElMessage.warning(res?.message || '拉取失败');
      else ElMessage.success(`拉到 ${models.value.length} 个模型`);
    } else if (editing.value) {
      const res: any = await requestClient.post(
        `/apikey/keys/${editing.value.id}/models`,
        {},
        { timeout: 40_000 },
      );
      models.value = res?.models || [];
      if (!res?.ok) ElMessage.warning(res?.message || '拉取失败');
      else ElMessage.success(`拉到 ${models.value.length} 个模型`);
      await load();
    } else {
      ElMessage.warning('先填 API Key');
    }
    if (models.value.length) {
      modelsOwner.value = form.name || '当前 Key';
      modelsOpen.value = true;
    }
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '拉取失败');
  } finally {
    fetching.value = false;
  }
}

/** 列表里拉模型 */
async function fetchModelsRow(row: any) {
  try {
    const res: any = await requestClient.post(
      `/apikey/keys/${row.id}/models`,
      {},
      { timeout: 40_000 },
    );
    models.value = res?.models || [];
    modelsOwner.value = row.name;
    if (!res?.ok) ElMessage.warning(res?.message || '拉取失败');
    else ElMessage.success(`「${row.name}」${models.value.length} 个模型`);
    if (models.value.length) modelsOpen.value = true;
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '拉取失败');
  }
}

async function toggle(row: any) {
  try {
    await requestClient.put(`/apikey/keys/${row.id}`, { enabled: row.enabled ? 0 : 1 });
    ElMessage.success(row.enabled ? '已停用' : '已启用');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '操作失败');
  }
}

async function test(row: any) {
  try {
    const res: any = await requestClient.post(`/apikey/keys/${row.id}/test`, {}, { timeout: 40_000 });
    ElMessage[res?.ok ? 'success' : 'warning'](res?.message || '测试完成');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '测试失败');
  }
}

async function remove(row: any) {
  try {
    await ElMessageBox.confirm(`删除 Key「${row.name}」？`, '删除确认', { type: 'warning' });
  } catch {
    return;
  }
  try {
    await requestClient.delete(`/apikey/keys/${row.id}`);
    ElMessage.success('已删除');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '删除失败');
  }
}

async function copyOne(m: string) {
  try {
    await navigator.clipboard.writeText(m);
    ElMessage.success('已复制');
  } catch {
    ElMessage.error('复制失败');
  }
}

async function copyModels() {
  try {
    await navigator.clipboard.writeText(models.value.join('\n'));
    ElMessage.success('已复制模型列表');
  } catch {
    ElMessage.error('复制失败');
  }
}

async function openAudit() {
  showAudit.value = true;
  await loadAudit();
}

onMounted(load);
defineExpose({ reload: load });
</script>

<template>
  <div class="flex h-full w-full min-w-0 flex-col gap-2 p-2">
    <ProviderPanel />
    <div
      class="flex flex-wrap items-center gap-2 rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
    >
      <span class="text-sm font-medium">{{ scope === 'private' ? '我的 Key（旧版归档）' : 'API Key 管理（旧版归档）' }}</span>
      <span class="text-xs text-gray-400">
        {{ scope === 'private' ? '仅自己可见，加密存储' : '公共归档，脱敏展示' }}
      </span>
      <div class="ml-auto flex gap-2">
        <el-button size="small" @click="load">刷新</el-button>
        <el-button size="small" @click="openAudit">审计日志</el-button>
        <el-button size="small" type="primary" @click="openCreate">+ 新增 Key</el-button>
      </div>
    </div>

    <div
      class="rounded-md border border-amber-200 bg-amber-50 px-3 py-2 text-xs leading-5 text-amber-800 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-300"
    >
      本节为旧版 AiApiKey 归档，仅作参考，不参与 AI 路由；停用或删除这里的 Key 不会改变可用模型。实际参与 AI 路由的服务商请在上方「运行时 AI 服务商」中启用、配置。
    </div>

    <div v-loading="loading" class="min-h-0 flex-1 overflow-auto rounded-lg border bg-white dark:border-gray-700 dark:bg-gray-900">
      <table class="w-full text-sm">
        <thead class="bg-gray-50 text-xs text-gray-500 dark:bg-gray-800">
          <tr>
            <th class="border-b px-3 py-2 text-left font-normal">供应商名称</th>
            <th class="w-24 border-b px-2 py-2 text-left font-normal">协议</th>
            <th class="w-40 border-b px-2 py-2 text-left font-normal">Key（脱敏）</th>
            <th class="border-b px-2 py-2 text-left font-normal">请求地址</th>
            <th class="w-16 border-b px-2 py-2 text-center font-normal">模型</th>
            <th class="w-16 border-b px-2 py-2 text-center font-normal">状态</th>
            <th class="w-40 border-b px-2 py-2 text-left font-normal">最近测试</th>
            <th class="w-56 border-b px-2 py-2 text-right font-normal">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="r in rows" :key="r.id" class="hover:bg-gray-50 dark:hover:bg-gray-800">
            <td class="border-b px-3 py-2 dark:border-gray-800">
              <div class="flex items-center gap-1">
                <span>{{ r.name }}</span>
                <a
                  v-if="r.siteUrl"
                  :href="r.siteUrl"
                  target="_blank"
                  rel="noreferrer"
                  class="text-[11px] text-primary"
                  title="打开官网/申请地址"
                >
                  官网 ↗
                </a>
              </div>
              <div v-if="r.remark" class="truncate text-[11px] text-gray-400">{{ r.remark }}</div>
            </td>
            <td class="border-b px-2 py-2 text-xs dark:border-gray-800">{{ r.provider }}</td>
            <td class="border-b px-2 py-2 font-mono text-xs dark:border-gray-800">{{ r.mask }}</td>
            <td class="border-b px-2 py-2 text-xs text-gray-500 dark:border-gray-800">
              <span class="block max-w-[260px] truncate" :title="r.baseUrl">{{ r.baseUrl || '-' }}</span>
            </td>
            <td class="border-b px-2 py-2 text-center text-xs dark:border-gray-800">
              <span v-if="r.modelCount" class="text-emerald-600">{{ r.modelCount }}</span>
              <span v-else class="text-gray-300">-</span>
            </td>
            <td class="border-b px-2 py-2 text-center dark:border-gray-800">
              <el-tag size="small" :type="r.enabled ? 'success' : 'info'">
                {{ r.enabled ? '启用' : '停用' }}
              </el-tag>
            </td>
            <td class="border-b px-2 py-2 text-xs dark:border-gray-800">
              <span v-if="r.lastTestAt">
                <span :class="r.lastTestOk ? 'text-emerald-600' : 'text-rose-500'">
                  {{ r.lastTestOk ? '通' : '失败' }}
                </span>
                · {{ (r.lastTestMsg || '').slice(0, 16) }}
              </span>
              <span v-else class="text-gray-400">未测试</span>
            </td>
            <td class="whitespace-nowrap border-b px-2 py-2 text-right dark:border-gray-800">
              <el-button link size="small" @click="test(r)">测试</el-button>
              <el-button link size="small" @click="fetchModelsRow(r)">模型</el-button>
              <el-button link size="small" @click="toggle(r)">{{ r.enabled ? '停用' : '启用' }}</el-button>
              <el-button link size="small" type="primary" @click="openEdit(r)">编辑</el-button>
              <el-button link size="small" type="danger" @click="remove(r)">删</el-button>
            </td>
          </tr>
          <tr v-if="!rows.length">
            <td colspan="8" class="py-16 text-center text-xs text-gray-400">
              还没有 Key，点右上角「+ 新增 Key」
            </td>
          </tr>
        </tbody>
      </table>
    </div>

    <!-- 新增/编辑 -->
    <el-dialog
      v-model="dialog"
      :title="editing ? '编辑 Key' : '新增 Key'"
      width="680px"
      draggable
      append-to-body
    >
      <div class="grid grid-cols-2 gap-x-4 gap-y-1">
        <div>
          <label class="mb-1 block text-xs text-gray-500">供应商名称 <span class="text-rose-500">*</span></label>
          <el-input v-model="form.name" placeholder="例如：火山 AgentPlan" />
        </div>
        <div>
          <label class="mb-1 block text-xs text-gray-500">备注</label>
          <el-input v-model="form.remark" placeholder="例如：公司专用账号" />
        </div>

        <div class="col-span-2">
          <label class="mb-1 block text-xs text-gray-500">官网链接</label>
          <el-input v-model="form.siteUrl" placeholder="https://…（申请 Key 的页面，可留空）" />
        </div>

        <div>
          <label class="mb-1 block text-xs text-gray-500">协议</label>
          <el-radio-group v-model="form.provider" size="small">
            <el-radio-button value="openai">OpenAI 兼容</el-radio-button>
            <el-radio-button value="anthropic">Anthropic</el-radio-button>
          </el-radio-group>
        </div>
        <div>
          <label class="mb-1 block text-xs text-gray-500">API Key <span v-if="!editing" class="text-rose-500">*</span></label>
          <el-input
            v-model="form.key"
            type="password"
            show-password
            :placeholder="editing ? '留空表示不修改' : '粘贴 Key（保存后加密，只显示前后 4 位）'"
          />
        </div>

        <div class="col-span-2">
          <label class="mb-1 block text-xs text-gray-500">请求地址（Base URL）</label>
          <el-input v-model="form.baseUrl" placeholder="https://ark.cn-beijing.volces.com" />
        </div>

        <div
          class="col-span-2 rounded border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-700 dark:border-amber-700 dark:bg-amber-900/20 dark:text-amber-300"
        >
          💡 填服务根地址即可（不要带 <code>/chat/completions</code>，也不要以斜杠结尾）。
          测试连接会自动在地址后加 <code>/v1/models</code> 验证。
        </div>
      </div>

      <div v-if="testResult" class="mt-2 text-xs" :class="testResult.ok ? 'text-emerald-600' : 'text-rose-500'">
        {{ testResult.ok ? '✅' : '❌' }} {{ testResult.message }}
        <span v-if="models.length" class="ml-2 text-gray-500">（{{ models.length }} 个模型）</span>
      </div>

      <template #footer>
        <div class="flex items-center gap-2">
          <el-button size="small" :loading="testing" @click="testInDialog">测试连接</el-button>
          <el-button size="small" :loading="fetching" @click="fetchModelsInDialog">获取模型</el-button>
          <div class="ml-auto flex gap-2">
            <el-button size="small" @click="dialog = false">取消</el-button>
            <el-button size="small" type="primary" :loading="saving" @click="save">保存</el-button>
          </div>
        </div>
      </template>
    </el-dialog>

    <!-- 模型列表 -->
    <el-dialog v-model="modelsOpen" :title="`可用模型 · ${modelsOwner}`" width="560px" draggable append-to-body>
      <div class="mb-2 flex items-center gap-2 text-xs text-gray-400">
        共 {{ models.length }} 个
        <el-button class="ml-auto" link size="small" type="primary" @click="copyModels">复制全部</el-button>
      </div>
      <div class="max-h-[50vh] overflow-auto">
        <div
          v-for="m in models"
          :key="m"
          class="mb-1 flex items-center gap-2 rounded border px-2 py-1 text-xs dark:border-gray-700"
        >
          <span class="font-mono">{{ m }}</span>
          <el-button
            class="ml-auto"
            link
            size="small"
            type="primary"
            @click="copyOne(m)"
          >
            复制
          </el-button>
        </div>
        <div v-if="!models.length" class="py-10 text-center text-xs text-gray-400">
          没有拉到模型，检查 Key / 请求地址是否正确
        </div>
      </div>
    </el-dialog>

    <!-- 审计 -->
    <el-drawer v-model="showAudit" title="API Key 审计日志" :size="520">
      <div
        v-for="a in audit"
        :key="a.id"
        class="mb-1 rounded border px-2 py-1.5 text-xs dark:border-gray-700"
      >
        <div class="flex items-center gap-2">
          <el-tag size="small" type="info">{{ a.action }}</el-tag>
          <span class="font-medium">{{ a.keyName }}</span>
          <span class="ml-auto text-gray-400">{{ (a.time || '').slice(0, 19).replace('T', ' ') }}</span>
        </div>
        <div class="mt-0.5 text-gray-500">
          {{ a.operator }}<span v-if="a.detail"> · {{ a.detail }}</span>
        </div>
      </div>
      <div v-if="!audit.length" class="py-10 text-center text-xs text-gray-400">暂无日志</div>
    </el-drawer>
  </div>
</template>
