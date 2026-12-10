<script lang="ts" setup>
/**
 * AI 助手 → MCP 服务
 * MCP（Model Context Protocol）= 给外部 AI 客户端/本系统调用的「工具接口」：
 * 服务状态、接入配置、9 个工具在线调用、调用记录。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { aiToolsApi, type McpTool } from '#/api/ai-tools';

defineOptions({ name: 'AiMcpServer' });

const loading = ref(false);
const tools = ref<McpTool[]>([]);
const activeTool = ref<McpTool | null>(null);
const form = ref<Record<string, any>>({});
const calling = ref(false);
const result = ref<any>(null);
const lastMs = ref<number | null>(null);
const callsOpen = ref(false);
const calls = ref<any[]>([]);
const callsLoading = ref(false);
const showConnect = ref(false);

const vh = ref(window.innerHeight);
function onResize() {
  vh.value = window.innerHeight;
}
const rootStyle = computed(() => ({ height: `${vh.value - 80}px` }));

const KIND: Record<string, { label: string; cls: string; dot: string }> = {
  read: { label: '只读', cls: 'bg-emerald-50 text-emerald-600', dot: 'bg-emerald-500' },
  gated: { label: '默认关闭', cls: 'bg-amber-50 text-amber-700', dot: 'bg-amber-500' },
  disabled: { label: '站内不可用', cls: 'bg-slate-100 text-slate-500', dot: 'bg-slate-400' },
};

/** 按用途分组，便于找 */
const GROUPS: Array<{ title: string; icon: string; names: string[] }> = [
  { title: '数据查询', icon: '🗄', names: ['project_overview', 'list_tables', 'describe_table', 'list_datasets', 'preview_dataset'] },
  { title: '历史与接口', icon: '📜', names: ['report_history', 'api_routes'] },
  { title: '运维', icon: '🛠', names: ['query_readonly', 'tail_logs'] },
];

const grouped = computed(() => {
  const byName = new Map(tools.value.map((t) => [t.name, t]));
  const used = new Set<string>();
  const out: Array<{ title: string; icon: string; items: McpTool[] }> = [];
  for (const g of GROUPS) {
    const items: McpTool[] = [];
    for (const n of g.names) {
      const t = byName.get(n);
      if (t) {
        items.push(t);
        used.add(n);
      }
    }
    if (items.length) {
      out.push({ title: g.title, icon: g.icon, items });
    }
  }
  const rest = tools.value.filter((t) => !used.has(t.name));
  if (rest.length) {
    out.push({ title: '其他', icon: '•', items: rest });
  }
  return out;
});

const resultJson = computed(() => {
  if (result.value === null) {
    return '';
  }
  try {
    return JSON.stringify(result.value, null, 2);
  } catch {
    return String(result.value);
  }
});

const mcpJson = `{
  "mcpServers": {
    "self-controlled": {
      "command": "python",
      "args": ["tools/mcp-self-controlled/server.py"],
      "env": {
        "SC_SSH_HOST": "49.232.185.105",
        "SC_SSH_USER": "ubuntu",
        "SC_SSH_KEY": "C:\\Users\\you\\yuancheng.pem",
        "SC_DOCKER": "sudo docker",
        "SC_ALLOW_QUERY": "0"
      }
    }
  }
}`;

const curlSnippet = computed(
  () =>
    `curl -X POST http://self.liushihao.top/api/report/ai-tools/mcp/call \\\n  -H "Authorization: Bearer <token>" \\\n  -H "Content-Type: application/json" \\\n  -d '{"name": "${activeTool.value?.name ?? 'project_overview'}", "args": ${JSON.stringify(form.value ?? {})}}'`,
);

function selectTool(t: McpTool) {
  activeTool.value = t;
  form.value = {};
  for (const a of t.args) {
    form.value[a.name] = t.example?.[a.name] ?? (a.type === 'number' ? 20 : '');
  }
  result.value = null;
  lastMs.value = null;
}

async function loadTools() {
  loading.value = true;
  try {
    const d = await aiToolsApi.tools();
    tools.value = d?.tools ?? [];
    if (tools.value.length) {
      selectTool(tools.value[0]!);
    }
  } finally {
    loading.value = false;
  }
}

async function loadCalls() {
  callsLoading.value = true;
  try {
    const d = await aiToolsApi.calls(30);
    calls.value = d?.items ?? [];
  } finally {
    callsLoading.value = false;
  }
}

async function openCalls() {
  callsOpen.value = true;
  await loadCalls();
}

async function runTool() {
  const t = activeTool.value;
  if (!t) {
    return;
  }
  calling.value = true;
  result.value = null;
  try {
    const args: Record<string, any> = {};
    for (const a of t.args) {
      const v = form.value[a.name];
      if (v !== '' && v !== null && v !== undefined) {
        args[a.name] = a.type === 'number' ? Number(v) : v;
      }
    }
    const d = await aiToolsApi.call(t.name, args);
    result.value = d?.result ?? null;
    lastMs.value = d?.ms ?? null;
    ElMessage.success(`调用成功 · ${lastMs.value ?? 0}ms`);
  } catch (e: any) {
    result.value = { error: e?.message ?? String(e) };
    ElMessage.error(e?.message ?? '调用失败');
  } finally {
    calling.value = false;
  }
}

function useExample() {
  const t = activeTool.value;
  if (t) {
    form.value = { ...t.example };
  }
}

async function copy(text: string, tip = '已复制') {
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success(tip);
  } catch {
    ElMessage.warning('浏览器不允许复制，请手动选中');
  }
}

onMounted(() => {
  window.addEventListener('resize', onResize);
  loadTools();
});
onBeforeUnmount(() => window.removeEventListener('resize', onResize));
</script>

<template>
  <div class="flex flex-col overflow-hidden" :style="rootStyle">
    <!-- 顶部：服务状态 -->
    <div
      class="mb-3 flex shrink-0 items-center gap-3 rounded-xl border border-border/60 bg-gradient-to-r from-primary/5 via-transparent to-transparent px-4 py-3"
    >
      <div class="flex size-9 items-center justify-center rounded-lg bg-primary/10 text-base">🔌</div>
      <div class="min-w-0 flex-1">
        <div class="flex items-center gap-2">
          <span class="text-sm font-semibold">MCP 服务</span>
          <span class="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-gray-500">MCP 2.0.0 · JSONL</span>
          <span class="inline-flex items-center gap-1 rounded bg-emerald-50 px-1.5 py-0.5 text-[11px] text-emerald-600">
            <i class="size-1.5 rounded-full bg-emerald-500"></i>在线
          </span>
          <span class="rounded bg-primary/10 px-1.5 py-0.5 text-[11px] text-primary">{{ tools.length }} 个工具</span>
        </div>
        <div class="mt-0.5 truncate text-[11px] text-gray-500">
          给外部 AI 客户端（Claude Code / Cursor）或本系统调用的工具接口：查询库表、数据集、报告历史、接口清单；SQL 与日志默认关闭。
        </div>
      </div>
      <el-button size="small" @click="showConnect = !showConnect">
        {{ showConnect ? '收起接入方式' : '接入方式' }}
      </el-button>
      <el-button size="small" @click="openCalls">调用记录</el-button>
      <el-button size="small" :loading="loading" @click="loadTools">刷新</el-button>
    </div>

    <!-- 接入方式（折叠） -->
    <div v-show="showConnect" class="mb-3 flex shrink-0 gap-3">
      <div class="flex-1 rounded-xl border border-border/60 bg-card p-3">
        <div class="mb-1.5 flex items-center justify-between">
          <span class="text-xs font-semibold">① 站外客户端接入（.mcp.json · 远程 SSH 模式）</span>
          <el-button link size="small" @click="copy(mcpJson)">复制</el-button>
        </div>
        <pre class="max-h-40 overflow-auto rounded-lg bg-[#0f172a] p-2 text-[11px] leading-relaxed text-slate-200">{{ mcpJson }}</pre>
        <div class="mt-1.5 text-[10.5px] text-gray-400">
          也支持本机模式（<code>SC_PG_MODE=docker</code> 走本机 docker/psql）；<code>SC_ALLOW_QUERY=1</code> 才开只读 SQL。
        </div>
      </div>
      <div class="flex-1 rounded-xl border border-border/60 bg-card p-3">
        <div class="mb-1.5 flex items-center justify-between">
          <span class="text-xs font-semibold">② 站内/浏览器直接调（HTTP）</span>
          <el-button link size="small" @click="copy(curlSnippet)">复制</el-button>
        </div>
        <pre class="max-h-40 overflow-auto rounded-lg bg-[#0f172a] p-2 text-[11px] leading-relaxed text-slate-200">{{ curlSnippet }}</pre>
      </div>
    </div>

    <!-- 主体 -->
    <div class="flex min-h-0 flex-1 gap-3">
      <!-- 工具列表 -->
      <div class="flex w-[300px] shrink-0 flex-col overflow-hidden rounded-xl border border-border/60 bg-card">
        <div class="shrink-0 border-b border-border/60 px-3 py-2.5 text-xs font-semibold text-gray-600">
          工具清单
        </div>
        <div class="min-h-0 flex-1 overflow-y-auto p-2">
          <div v-for="g in grouped" :key="g.title" class="mb-1.5">
            <div class="px-1.5 py-1 text-[11px] font-medium text-gray-400">{{ g.icon }} {{ g.title }}</div>
            <div
              v-for="t in g.items"
              :key="t.name"
              class="mb-1 cursor-pointer rounded-lg border px-2.5 py-2 transition-colors"
              :class="
                activeTool?.name === t.name
                  ? 'border-primary/50 bg-primary/5'
                  : 'border-transparent hover:border-border hover:bg-gray-50'
              "
              @click="selectTool(t)"
            >
              <div class="flex items-center gap-1.5">
                <span class="truncate text-xs font-medium">{{ t.title }}</span>
                <span
                  class="ml-auto shrink-0 rounded px-1 py-0.5 text-[10px]"
                  :class="KIND[t.kind]?.cls ?? KIND.read!.cls"
                >
                  {{ KIND[t.kind]?.label ?? t.kind }}
                </span>
              </div>
              <div class="truncate font-mono text-[11px] text-gray-400">{{ t.name }}</div>
            </div>
          </div>
        </div>
      </div>

      <!-- 工具详情 -->
      <div class="flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-border/60 bg-card">
        <template v-if="activeTool">
          <div class="flex shrink-0 items-start gap-2 border-b border-border/60 px-4 py-3">
            <div class="min-w-0 flex-1">
              <div class="flex items-center gap-2">
                <span class="text-sm font-semibold">{{ activeTool.title }}</span>
                <span class="font-mono text-[11px] text-gray-400">{{ activeTool.name }}</span>
                <span class="rounded px-1.5 py-0.5 text-[10px]" :class="KIND[activeTool.kind]?.cls">
                  {{ KIND[activeTool.kind]?.label }}
                </span>
              </div>
              <div class="mt-1 text-[11px] text-gray-500">{{ activeTool.desc }}</div>
            </div>
            <el-button v-if="activeTool.args.length" size="small" text @click="useExample">填充示例</el-button>
          </div>

          <div class="min-h-0 flex-1 overflow-y-auto p-4">
            <div v-if="activeTool.args.length" class="mb-3 grid grid-cols-2 gap-2">
              <div v-for="a in activeTool.args" :key="a.name">
                <div class="mb-1 text-[11px] text-gray-500">
                  <span class="font-mono">{{ a.name }}</span>
                  <span v-if="a.required" class="ml-0.5 text-red-500">*</span>
                  <span class="ml-1 text-gray-400">{{ a.desc }}</span>
                </div>
                <el-input
                  v-if="a.type === 'number'"
                  v-model.number="form[a.name]"
                  size="small"
                  type="number"
                />
                <el-input v-else v-model="form[a.name]" size="small" :placeholder="a.desc || a.name" />
              </div>
            </div>
            <div v-else class="mb-3 text-[11px] text-gray-400">该工具不需要参数</div>

            <div class="mb-2 flex items-center gap-2">
              <el-button type="primary" size="small" :loading="calling" @click="runTool">调用</el-button>
              <span v-if="lastMs !== null" class="text-[11px] text-gray-400">耗时 {{ lastMs }}ms</span>
              <el-button v-if="resultJson" link size="small" class="ml-auto" @click="copy(resultJson, '结果已复制')">
                复制结果
              </el-button>
            </div>

            <div v-if="resultJson" class="rounded-lg border border-border/60 bg-gray-50/60 p-3">
              <pre class="max-h-[46vh] overflow-auto font-mono text-[11px] leading-relaxed text-gray-700">{{ resultJson }}</pre>
            </div>
            <div
              v-else
              class="flex h-40 flex-col items-center justify-center rounded-lg border border-dashed border-border text-[11px] text-gray-400"
            >
              <span class="mb-1 text-lg">🧪</span>
              点「调用」看真实返回；这些工具就是 MCP 客户端会拿到的 {{ tools.length }} 个
            </div>
          </div>
        </template>
        <div v-else class="flex flex-1 items-center justify-center text-xs text-gray-400">左侧选择一个工具</div>
      </div>
    </div>

    <!-- 调用记录抽屉 -->
    <el-drawer v-model="callsOpen" title="MCP 调用记录" size="620px">
      <div class="mb-2 text-[11px] text-gray-500">
        存在 <code>biz_ai_task</code>（mode=mcp），保留最近 50 条
      </div>
      <el-table v-loading="callsLoading" :data="calls" size="small" height="70vh">
        <el-table-column label="时间" width="160">
          <template #default="{ row }">
            <span class="text-[11px]">{{ row.createdAt }}</span>
          </template>
        </el-table-column>
        <el-table-column label="工具" prop="tool" min-width="150">
          <template #default="{ row }">
            <code class="text-[11px]">{{ row.tool }}</code>
          </template>
        </el-table-column>
        <el-table-column label="结果" width="90">
          <template #default="{ row }">
            <span
              class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px]"
              :class="row.status === 'done' ? 'bg-emerald-50 text-emerald-600' : 'bg-red-50 text-red-500'"
            >
              <i class="size-1.5 rounded-full" :class="row.status === 'done' ? 'bg-emerald-500' : 'bg-red-500'"></i>
              {{ row.status === 'done' ? '成功' : '失败' }}
            </span>
          </template>
        </el-table-column>
        <el-table-column label="说明" prop="detail" min-width="260" show-overflow-tooltip />
      </el-table>
    </el-drawer>
  </div>
</template>
