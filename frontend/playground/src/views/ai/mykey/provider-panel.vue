<script lang="ts" setup>
/**
 * 运行时 AI 服务商（AiProvider）管理面板
 * 这里维护的是实际参与 AI 路由的服务商：选模型、拉模型、设默认、启停、测试连通性。
 * 「我的 Key」页下方的 AiApiKey 是旧版归档数据，仅作参考，不参与这里的路由。
 */
import { onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { requestClient } from '#/api/request';
import { invalidateAvailableModels } from '#/components/model-picker/use-available-models';

const props = withDefaults(defineProps<{ readonly?: boolean }>(), { readonly: false });

const rows = ref<any[]>([]);
const loading = ref(false);
const busy = ref<Record<number, string>>({});

async function load() {
  loading.value = true;
  try {
    const res: any = await requestClient.get('/apikey/providers');
    rows.value = Array.isArray(res) ? res : [];
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '加载公用服务失败');
  } finally {
    loading.value = false;
  }
}

function defaultModel(p: any) {
  return p.models?.length ? p.models : [p.model].filter(Boolean);
}

async function save(p: any, patch: Record<string, any>, tip = '已保存') {
  busy.value[p.id] = 'save';
  try {
    const res: any = await requestClient.put(`/apikey/providers/${p.id}`, patch);
    if (res) Object.assign(p, res);
    // 启停 / 默认模型 / 模型清单变了，通知已挂载的模型选择器重新拉取服务端可用目录
    invalidateAvailableModels();
    ElMessage.success(tip);
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '保存失败');
  } finally {
    busy.value[p.id] = '';
  }
}

async function pullModels(p: any) {
  busy.value[p.id] = 'models';
  try {
    const res: any = await requestClient.post(`/apikey/providers/${p.id}/models`, {});
    const list = res?.models || [];
    if (list.length) {
      ElMessage.success(`拉到 ${list.length} 个模型`);
    } else {
      ElMessage.warning(res?.message || '没拉到模型');
    }
    invalidateAvailableModels();
    await load();
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '拉取失败');
  } finally {
    busy.value[p.id] = '';
  }
}

async function testConn(p: any) {
  busy.value[p.id] = 'test';
  try {
    const res: any = await requestClient.post(`/apikey/providers/${p.id}/test`, {});
    if (res?.ok) ElMessage.success(res.message || '连接成功');
    else ElMessage.error(res?.message || '连接失败');
  } catch (e: any) {
    ElMessage.error(e?.response?.data?.message || '测试失败');
  } finally {
    busy.value[p.id] = '';
  }
}

onMounted(load);
</script>

<template>
  <div class="rounded-lg border bg-white p-3 dark:border-gray-700 dark:bg-gray-900">
    <div class="mb-2 flex items-center gap-2">
      <span class="font-medium">运行时 AI 服务商（AiProvider）</span>
      <span class="text-xs text-gray-400">
        实际参与 AI 路由的服务商；启停、默认或模型变更后立即刷新可用模型目录
      </span>
      <el-button class="ml-auto" size="small" :loading="loading" @click="load">刷新</el-button>
    </div>

    <el-table :data="rows" size="small" border v-loading="loading">
      <el-table-column label="名称" min-width="150">
        <template #default="{ row }">
          <div class="flex items-center gap-1">
            <span>{{ row.name }}</span>
            <el-tag v-if="row.isDefault" size="small" type="success">默认</el-tag>
            <el-tag v-else-if="!row.enabled" size="small" type="info">停用</el-tag>
          </div>
          <div class="text-xs text-gray-400">{{ row.keyMask || '未设置 key' }}</div>
        </template>
      </el-table-column>

      <el-table-column label="地址 / 协议" min-width="220">
        <template #default="{ row }">
          <div class="truncate text-xs" :title="row.baseUrl">{{ row.baseUrl }}</div>
          <div class="text-xs text-gray-400">{{ row.protocol }}</div>
        </template>
      </el-table-column>

      <el-table-column label="模型" min-width="240">
        <template #default="{ row }">
          <el-select
            :model-value="row.model"
            :disabled="props.readonly"
            filterable
            allow-create
            default-first-option
            size="small"
            class="w-full"
            @change="(v: string) => save(row, { model: v }, '模型已保存')"
          >
            <el-option v-for="m in defaultModel(row)" :key="m" :label="m" :value="m" />
          </el-select>
          <div class="mt-1 text-xs text-gray-400">共 {{ row.models?.length || 0 }} 个候选模型</div>
          <el-select
            v-if="!props.readonly"
            :model-value="row.modelsPreset || []"
            multiple
            filterable
            collapse-tags
            collapse-tags-tooltip
            size="small"
            class="mt-1 w-full"
            :placeholder="row.models?.length ? '常用模型（勾选的才会出现在可用模型目录里）' : '先点「拉模型」'"
            @change="(v: string[]) => save(row, { modelsPreset: v }, '常用模型已保存')"
          >
            <el-option v-for="m in defaultModel(row)" :key="m" :label="m" :value="m" />
          </el-select>
        </template>
      </el-table-column>

      <el-table-column label="默认" width="80" align="center">
        <template #default="{ row }">
          <el-radio
            :model-value="row.isDefault === 1"
            :value="true"
            :disabled="props.readonly"
            @change="save(row, { isDefault: true }, '已设为默认')"
          >
            <span />
          </el-radio>
        </template>
      </el-table-column>

      <el-table-column label="启用" width="80" align="center">
        <template #default="{ row }">
          <el-switch
            :model-value="row.enabled === 1"
            :disabled="props.readonly"
            size="small"
            @change="(v: boolean) => save(row, { enabled: v ? 1 : 0 }, v ? '已启用' : '已停用')"
          />
        </template>
      </el-table-column>

      <el-table-column label="操作" width="170" align="right">
        <template #default="{ row }">
          <el-button
            size="small"
            :loading="busy[row.id] === 'models'"
            :disabled="props.readonly"
            @click="pullModels(row)"
          >
            拉模型
          </el-button>
          <el-button
            size="small"
            :loading="busy[row.id] === 'test'"
            @click="testConn(row)"
          >
            测试
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </div>
</template>
