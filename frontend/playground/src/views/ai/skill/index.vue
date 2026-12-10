<script lang="ts" setup>
/**
 * AI 助手 → Skill 技能包
 * Skill = 给 AI 助手看的「维护手册」，纯文档，不是网络接口。
 * 这里浏览 SKILL.md 与 reference/*，并校验文档与 MCP 工具清单是否一致。
 */
import { computed, onBeforeUnmount, onMounted, ref } from 'vue';

import { ElMessage } from 'element-plus';
import { MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import { aiToolsApi, type SkillFile } from '#/api/ai-tools';

defineOptions({ name: 'AiSkillDocs' });

const vh = ref(window.innerHeight);
function onResize() {
  vh.value = window.innerHeight;
}
const rootStyle = computed(() => ({ height: `${vh.value - 80}px` }));

const files = ref<SkillFile[]>([]);
const skillDir = ref('');
const activePath = ref('');
const content = ref('');
const contentLoading = ref(false);
const frontMatter = ref<Record<string, string>>({});
const check = ref<any>(null);
const mountedOk = ref(true);
const checking = ref(false);
const showHelp = ref(false);

/** 主文档 vs 参考文档 */
const groups = computed(() => {
  const main = files.value.filter((f) => !f.path.includes('/reference/'));
  const refs = files.value.filter((f) => f.path.includes('/reference/'));
  return [
    { title: '主文档', icon: '📘', items: main },
    { title: '参考文档', icon: '📚', items: refs },
  ].filter((g) => g.items.length);
});

const REF_LABEL: Record<string, string> = {
  'api.md': '接口清单',
  'db.md': '数据字典',
  'datasets.md': '数据集',
  'frontend.md': '前端页面',
  'perms.md': '权限码',
  'mcp-tools.md': 'MCP 工具',
};

function shortName(f: SkillFile) {
  if (!f.path.includes('/reference/')) {
    return f.name.replace(/\.md$/, '');
  }
  const base = f.path.split('/').pop() ?? f.name;
  return `${REF_LABEL[base] ?? base} · ${base}`;
}

function fmtSize(n: number) {
  return n > 1024 ? `${Math.round(n / 1024)} KB` : `${n} B`;
}

async function loadFiles() {
  try {
    const d = await aiToolsApi.skills();
    files.value = d?.items ?? d?.files ?? [];
    skillDir.value = d?.dir ?? '';
    mountedOk.value = d?.mounted !== false;
    if (files.value.length) {
      await openFile(files.value[0]!.path);
    }
  } catch (e: any) {
    ElMessage.error(e?.message ?? '文档清单加载失败');
  }
}

async function openFile(path: string) {
  activePath.value = path;
  contentLoading.value = true;
  content.value = '';
  frontMatter.value = {};
  try {
    const d = await aiToolsApi.skillContent(path);
    const raw = d?.content ?? '';
    const m = raw.match(/^---\n([\s\S]*?)\n---\n?/);
    if (m) {
      const meta: Record<string, string> = {};
      for (const line of m[1]!.split('\n')) {
        const kv = line.match(/^([a-zA-Z_]+):\s*(.*)$/);
        if (kv) {
          meta[kv[1]!] = kv[2]!.replace(/^["']|["']$/g, '');
        }
      }
      frontMatter.value = meta;
      content.value = raw.slice(m[0].length);
    } else {
      content.value = raw;
    }
  } finally {
    contentLoading.value = false;
  }
}

async function runCheck() {
  checking.value = true;
  try {
    const d = await aiToolsApi.skillCheck();
    check.value = d;
    ElMessage[d?.ok ? 'success' : 'warning'](d?.ok ? '文档与工具清单一致' : '文档与工具清单不一致');
  } finally {
    checking.value = false;
  }
}

async function copy(text: string) {
  try {
    await navigator.clipboard.writeText(text);
    ElMessage.success('已复制');
  } catch {
    ElMessage.warning('浏览器不允许复制');
  }
}

const genCmd = 'python scripts/gen_skill_docs.py          # 重新生成\npython scripts/gen_skill_docs.py --check  # 校验是否过期';

onMounted(() => {
  window.addEventListener('resize', onResize);
  loadFiles();
});
onBeforeUnmount(() => window.removeEventListener('resize', onResize));
</script>

<template>
  <div class="flex flex-col overflow-hidden" :style="rootStyle">
    <!-- 顶部 -->
    <div
      class="mb-3 flex shrink-0 items-center gap-3 rounded-xl border border-border/60 bg-gradient-to-r from-sky-500/5 via-transparent to-transparent px-4 py-3"
    >
      <div class="flex size-9 items-center justify-center rounded-lg bg-sky-500/10 text-base">📘</div>
      <div class="min-w-0 flex-1">
        <div class="flex items-center gap-2">
          <span class="text-sm font-semibold">Skill 技能包</span>
          <span class="rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-gray-500">SKILL.md + reference</span>
          <span class="rounded bg-sky-50 px-1.5 py-0.5 text-[11px] text-sky-600">{{ files.length }} 份文档</span>
          <span
            v-if="!mountedOk"
            class="inline-flex items-center gap-1 rounded bg-amber-50 px-1.5 py-0.5 text-[11px] text-amber-700"
          >
            <i class="size-1.5 rounded-full bg-amber-500"></i>
            文档目录未挂载
          </span>
          <span
            v-if="check"
            class="inline-flex items-center gap-1 rounded px-1.5 py-0.5 text-[11px]"
            :class="check.ok ? 'bg-emerald-50 text-emerald-600' : 'bg-amber-50 text-amber-700'"
          >
            <i class="size-1.5 rounded-full" :class="check.ok ? 'bg-emerald-500' : 'bg-amber-500'"></i>
            {{ check.ok ? '文档一致' : '文档过期' }}
          </span>
        </div>
        <div class="mt-0.5 truncate text-[11px] text-gray-500">
          给 AI 助手看的维护手册（纯文档，不是接口）：仓库结构、47 张表、170 个接口、部署配方与踩坑记录。
          <span v-if="skillDir" class="ml-1 font-mono text-gray-400">· {{ skillDir }}</span>
        </div>
      </div>
      <el-button size="small" @click="showHelp = !showHelp">
        {{ showHelp ? '收起使用说明' : '怎么用' }}
      </el-button>
      <el-button size="small" :loading="checking" @click="runCheck">校验文档</el-button>
      <el-button size="small" @click="loadFiles">刷新</el-button>
    </div>

    <!-- 使用说明 -->
    <div v-show="showHelp" class="mb-3 flex shrink-0 gap-3">
      <div class="flex-1 rounded-xl border border-border/60 bg-card p-3 text-[11px] leading-relaxed text-gray-600">
        <div class="mb-1 text-xs font-semibold text-gray-700">① 放到 AI 客户端</div>
        Claude Code：
        <code class="rounded bg-gray-100 px-1">~/.claude/skills/self-controlled/</code>
        <br />
        Cursor / 其他：项目内保留
        <code class="rounded bg-gray-100 px-1">skills/self-controlled/</code>
        即可被读取（联网检索不到，靠本地文件）。
      </div>
      <div class="flex-1 rounded-xl border border-border/60 bg-card p-3 text-[11px] leading-relaxed text-gray-600">
        <div class="mb-1 flex items-center justify-between">
          <span class="text-xs font-semibold text-gray-700">② 文档怎么来的</span>
          <el-button link size="small" @click="copy(genCmd)">复制命令</el-button>
        </div>
        由 <code class="rounded bg-gray-100 px-1">scripts/gen_skill_docs.py</code> 扫后端路由与模型生成，
        改完代码要重跑一次，否则文档会过期。
        <pre class="mt-1.5 overflow-x-auto rounded-lg bg-[#0f172a] p-2 text-[10.5px] text-slate-200">{{ genCmd }}</pre>
      </div>
    </div>

    <!-- 主体 -->
    <div class="flex min-h-0 flex-1 gap-3">
      <!-- 文档列表 -->
      <div class="flex w-[290px] shrink-0 flex-col overflow-hidden rounded-xl border border-border/60 bg-card">
        <div class="shrink-0 border-b border-border/60 px-3 py-2.5 text-xs font-semibold text-gray-600">
          文档
        </div>
        <div class="min-h-0 flex-1 overflow-y-auto p-2">
          <div v-for="g in groups" :key="g.title" class="mb-1.5">
            <div class="px-1.5 py-1 text-[11px] font-medium text-gray-400">{{ g.icon }} {{ g.title }}</div>
            <div
              v-for="f in g.items"
              :key="f.path"
              class="mb-1 cursor-pointer rounded-lg border px-2.5 py-2 transition-colors"
              :class="
                activePath === f.path
                  ? 'border-primary/50 bg-primary/5'
                  : 'border-transparent hover:border-border hover:bg-gray-50'
              "
              @click="openFile(f.path)"
            >
              <div class="truncate text-xs font-medium">{{ shortName(f) }}</div>
              <div class="mt-0.5 flex items-center gap-2 text-[10.5px] text-gray-400">
                <span>{{ fmtSize(f.size) }}</span>
                <span class="truncate">{{ f.updated }}</span>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- 预览 -->
      <div class="flex min-w-0 flex-1 flex-col overflow-hidden rounded-xl border border-border/60 bg-card">
        <div class="flex shrink-0 items-center gap-2 border-b border-border/60 px-4 py-2.5">
          <span class="truncate text-xs font-medium text-gray-600">{{ shortName({ path: activePath, name: activePath.split('/').pop() ?? '' } as any) }}</span>
          <span class="ml-auto truncate font-mono text-[10.5px] text-gray-400">{{ activePath }}</span>
          <el-button link size="small" @click="copy(activePath)">复制路径</el-button>
        </div>
        <div class="min-h-0 flex-1 overflow-y-auto p-4">
          <div v-if="contentLoading" class="py-10 text-center text-xs text-gray-400">加载中…</div>
          <template v-else>
            <div
              v-if="frontMatter.description"
              class="mb-3 rounded-lg border-l-2 border-primary/60 bg-primary/5 p-2.5 text-[11px] leading-relaxed text-gray-600"
            >
              <div class="mb-0.5 font-medium text-gray-700">{{ frontMatter.name || 'skill' }}</div>
              {{ frontMatter.description }}
            </div>
            <MdPreview :id="'ai-skill-md'" :model-value="content" preview-theme="github" />
          </template>
        </div>
      </div>
    </div>
  </div>
</template>
