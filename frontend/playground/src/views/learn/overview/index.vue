<script lang="ts" setup>
/**
 * 学习中心 —— 本项目概览
 * 面向「想快速看懂这个项目怎么搭的」读者：结构、技术栈、数据流、数据库、目录约定。
 */
import { onMounted, ref } from 'vue';
import { useRouter } from 'vue-router';

import { MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import { bizApi } from '#/api/biz';

const router = useRouter();

const overviewMd = ref('');
const overviewMeta = ref<{ updateTime?: string }>({});

async function loadOverview() {
  try {
    const res: any = await bizApi.siteContent('learn_overview');
    overviewMd.value = res?.content || '';
    overviewMeta.value = { updateTime: res?.updateTime };
  } catch {
    overviewMd.value = '';
  }
}

onMounted(() => {
  loadOverview();
});

const stats = [
  { k: '47', v: '张数据表', hint: 'PostgreSQL 16' },
  { k: '150+', v: '个接口', hint: 'FastAPI 27 个路由文件' },
  { k: '30+', v: '个页面', hint: 'Vben Admin 5 + Vue 3' },
  { k: '3', v: '个容器', hint: 'nginx / 后端 / 数据库' },
];

const layers = [
  {
    name: '浏览器 · Vue 3 单页应用',
    tech: 'Vue 3.5 · Vben Admin 5 · Tailwind · Element Plus · ECharts · Univer',
    what: '工作台、日历、台账、看板、自定义大屏/报表、AI 报告、学习中心',
    color: 'from-sky-50 to-white border-sky-200 dark:from-sky-950/40 dark:to-gray-900 dark:border-sky-900',
    dot: 'bg-sky-500',
  },
  {
    name: 'nginx · 静态站点 + 反向代理',
    tech: 'self_frontend 容器',
    what: '/ → frontend-dist 静态文件；/api/ → 后端 8000；/uploads/ → 附件与图片',
    color: 'from-emerald-50 to-white border-emerald-200 dark:from-emerald-950/40 dark:to-gray-900 dark:border-emerald-900',
    dot: 'bg-emerald-500',
  },
  {
    name: 'FastAPI · 业务与权限',
    tech: 'FastAPI · SQLAlchemy 2 · psycopg3 · Pydantic · APScheduler · httpx',
    what: '27 个路由文件：鉴权、日常记录、台账、项目、看板、报告、PPT、大屏、自动化',
    color: 'from-violet-50 to-white border-violet-200 dark:from-violet-950/40 dark:to-gray-900 dark:border-violet-900',
    dot: 'bg-violet-500',
  },
  {
    name: 'PostgreSQL 16 · 唯一数据源',
    tech: 'self_postgres 容器 · 每日 03:00 pg_dump',
    what: '系统表 / 业务事实表 / AI 表共 47 张；休息行、项目排序等口径都在这里',
    color: 'from-amber-50 to-white border-amber-200 dark:from-amber-950/40 dark:to-gray-900 dark:border-amber-900',
    dot: 'bg-amber-500',
  },
];

const stackTabs = [
  {
    key: '前端',
    icon: '🎨',
    items: [
      ['Vue 3.5', '组合式 API，页面全是 <script setup>'],
      ['Vben Admin 5.5.9', '后台骨架：布局、登录、路由、权限、主题'],
      ['Vite', '开发服务器 + 生产打包（约 3 分钟）'],
      ['Tailwind CSS', '几乎全部布局与配色'],
      ['Element Plus', '表单、弹窗、表格、日期选择'],
      ['ECharts', '柱/折线/饼/热力图'],
      ['Univer 1.5.2', '类 Excel 表格：日常记录、台账、问题、学习'],
      ['md-editor-v3', 'Markdown 编辑与预览（学习中心）'],
      ['Pinia', 'token、用户、偏好'],
    ],
  },
  {
    key: '后端',
    icon: '⚙️',
    items: [
      ['FastAPI', 'HTTP 框架，自带 /docs'],
      ['SQLAlchemy 2.0', 'ORM，声明式模型 47 张表'],
      ['psycopg 3', 'PostgreSQL 驱动'],
      ['Pydantic', '请求/响应校验'],
      ['APScheduler', '定时任务：休息日自动填报等'],
      ['httpx', '调大模型，超时与重试可控'],
      ['python-pptx', '生成 PPT（含原生图表）'],
      ['pypdf / openpyxl', '解析 PDF / Excel 模板'],
      ['LibreOffice', 'pptx → PDF → 图片，用于预览'],
    ],
  },
  {
    key: '部署',
    icon: '🐳',
    items: [
      ['Docker Compose', '三个容器一把起'],
      ['nginx', '静态站点 + 反代 + 上传目录'],
      ['pg_dump', '每日自动备份到 backup/'],
      ['统一响应', '{code, data, message}，code=0 为成功'],
      ['JWT', 'Authorization: Bearer <token>'],
      ['权限码', 'report.ai.view 这种，配 PERMISSION_TREE'],
    ],
  },
];

const dbGroups = [
  {
    name: '系统表',
    count: 12,
    color: 'text-sky-600 dark:text-sky-400',
    tables: [
      'sys_user', 'sys_role', 'sys_user_role_permission', 'sys_permission_code',
      'sys_menu', 'sys_department', 'sys_dict', 'sys_dict_item', 'sys_message', 'sys_timezone',
    ],
  },
  {
    name: '核心业务',
    count: 8,
    color: 'text-violet-600 dark:text-violet-400',
    tables: [
      'biz_daily（工时）', 'biz_ledger（台账）', 'biz_project（项目）',
      'biz_project_info（项目档案）', 'biz_plan（计划）', 'biz_issue（问题）',
      'biz_bug（Bug 单）', 'biz_learn（学习资料）',
    ],
  },
  {
    name: '日历 / 假期 / 自动化',
    count: 6,
    color: 'text-amber-600 dark:text-amber-400',
    tables: [
      'biz_calendar_event', 'biz_rest_day（法定节假日/补班）',
      'biz_leave_quota（假期额度）', 'biz_auto_job', 'biz_auto_log', 'biz_proj_link',
    ],
  },
  {
    name: '报告 / 展示 / AI',
    count: 14,
    color: 'text-emerald-600 dark:text-emerald-400',
    tables: [
      'biz_ppt_template', 'biz_ppt_doc', 'biz_prompt', 'biz_screen', 'biz_conn',
      'biz_mindmap', 'biz_study', 'biz_maintain',
      'ai_provider', 'ai_api_key', 'ai_config', 'ai_conversation', 'ai_message', 'ai_usage',
    ],
  },
];

const flow = [
  { t: '点击某天记工时', d: 'calendar/index.vue 弹出填写框：项目、工时、工作内容' },
  { t: '前端发请求', d: 'POST /api/v1/biz/dailies，自动带 Bearer token' },
  { t: 'nginx 转发', d: '/api/ 反代到 self_backend:8000（顺带补 v1 前缀）' },
  { t: '后端鉴权 + 落库', d: 'get_current_user → require_perm → SQLAlchemy INSERT biz_daily' },
  { t: '返回并刷新', d: '{code:0,data:…} → 前端重新拉当月数据' },
  { t: '其它页面聚合', d: '分析页 / 看板 / 报表各自 GET 聚合接口，ECharts 渲染' },
];

const tree = `self-controlled/
├── frontend/playground/        前端（Vben monorepo 的应用）
│   └── src/
│       ├── api/                每个后端模块一个文件
│       ├── components/         crud-page、attachment-field
│       ├── router/routes/modules/  路由按业务拆文件
│       └── views/              work / project / report / custom / learn
├── backend/
│   ├── app/
│   │   ├── main.py             注册路由 + 启动调度 + 同步节假日
│   │   ├── core/               配置、数据库、鉴权、权限码
│   │   ├── models/             SQLAlchemy 模型
│   │   └── api/v1/             27 个路由文件
│   └── sql/                    DDL 与初始化脚本
├── docker/                     各容器的 Dockerfile 与 nginx 配置
├── skills/  tools/             给 AI 助手用的技能与 MCP
└── docs/                       项目指南`;

const designs = [
  {
    t: '后端只做「事实入库 + 聚合」',
    d: '透视、占比、图表计算都放前端，换维度不用来回请求；后端只保证口径统一。',
  },
  {
    t: '休息行与工作行严格分开',
    d: 'rest_hours > 0 且 content 为空的记录，项目/类型必须为 NULL；8 小时 = 1 天。',
  },
  {
    t: '所有项目下拉统一排序',
    d: '按 biz_project.sort_order（0/NULL 排最后），避免每个页面顺序都不一样。',
  },
  {
    t: '长任务用「任务 + 步骤」而不是流式',
    d: 'AI 报告/PPT 生成立刻返回 taskId，前端轮询步骤，失败可重试、过程可展开。',
  },
];

const sampleCode = `// 前端：记一条工时
await requestClient.post('/biz/dailies', {
  work_date: '2026-12-09',
  project: '政策法规库',
  actual_hours: 4,
  content: '接口联调',
});

// 后端（简化）
@router.post(
  '/biz/dailies',
  dependencies=[Depends(require_perm('work.daily.create'))],
)
async def create_daily(body: dict,
                       db=Depends(get_db),
                       user=Depends(get_current_user)):
    row = BizDaily(**coerce(body), user_id=user.id)   # 空串→NULL、_ids→JSON
    db.add(row)
    db.commit()
    return success_response(dict_of(row))             # {code:0, data:…}`;

function gotoDocs() {
  router.push('/learn/docs');
}
</script>

<template>
  <div class="mx-auto flex h-full w-full max-w-6xl flex-col gap-4 overflow-auto p-4">
    <!-- Hero -->
    <div
      class="rounded-xl border bg-gradient-to-br from-indigo-50 via-white to-sky-50 p-6 shadow-sm dark:border-gray-700 dark:from-indigo-950/40 dark:via-gray-900 dark:to-sky-950/30"
    >
      <div class="flex flex-wrap items-center gap-3">
        <div class="text-2xl font-semibold tracking-tight">Self Controlled</div>
        <span class="rounded-full bg-indigo-100 px-2 py-0.5 text-xs text-indigo-700 dark:bg-indigo-900/60 dark:text-indigo-300">
          项目概览
        </span>
      </div>
      <p class="mt-2 max-w-3xl text-sm leading-6 text-gray-600 dark:text-gray-300">
        一个人的工作记录系统：每天记下「在哪个项目上花了多久」，系统把它变成看板、报表、
        周报和述职 PPT。技术上是典型的
        <b>Vue 3 单页应用 + FastAPI + PostgreSQL</b>
        三层结构，外加一层 nginx 和可选的大模型。
      </p>
      <div class="mt-4 grid grid-cols-2 gap-3 md:grid-cols-4">
        <div
          v-for="s in stats"
          :key="s.v"
          class="rounded-lg border bg-white/70 p-3 dark:border-gray-700 dark:bg-gray-900/60"
        >
          <div class="text-xl font-semibold text-primary">{{ s.k }}</div>
          <div class="text-sm text-gray-700 dark:text-gray-200">{{ s.v }}</div>
          <div class="text-[11px] text-gray-400">{{ s.hint }}</div>
        </div>
      </div>
      <div class="mt-4 flex flex-wrap gap-2">
        <el-button size="small" type="primary" @click="gotoDocs">看技术文档 →</el-button>
        <el-button size="small" @click="router.push('/learn/docs')">关键代码</el-button>
      </div>
    </div>

    <!-- AI 同步的学习中心概览（每周五 22:00 自动更新） -->
    <div
      v-if="overviewMd"
      class="overflow-hidden rounded-xl border bg-white shadow-sm dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="flex flex-wrap items-center gap-2 border-b px-4 py-2 dark:border-gray-700">
        <span class="text-sm font-medium">学习中心概览（AI 自动维护）</span>
        <el-tag size="small" type="success">每周五 22:00 同步</el-tag>
        <span class="ml-auto text-xs text-gray-400">
          {{ overviewMeta.updateTime ? `更新于 ${overviewMeta.updateTime}` : '' }}
        </span>
      </div>
      <div class="p-4">
        <MdPreview :id="'overview-md'" :model-value="overviewMd" />
      </div>
    </div>

    <!-- 架构 -->
    <section class="rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900">
      <h2 class="mb-1 text-base font-semibold">整体架构</h2>
      <p class="mb-4 text-xs text-gray-400">
        从上到下是一次请求经过的四层；每一层只做自己的事。
      </p>
      <div class="flex flex-col gap-2">
        <div
          v-for="(l, i) in layers"
          :key="l.name"
          class="relative rounded-lg border bg-gradient-to-r p-3"
          :class="l.color"
        >
          <div class="flex flex-wrap items-center gap-2">
            <span class="size-2 rounded-full" :class="l.dot" />
            <span class="text-sm font-medium">{{ l.name }}</span>
          </div>
          <div class="mt-1 text-[11px] text-gray-500 dark:text-gray-400">{{ l.tech }}</div>
          <div class="mt-1 text-xs text-gray-600 dark:text-gray-300">{{ l.what }}</div>
          <div v-if="i < layers.length - 1" class="pointer-events-none absolute -bottom-2 left-6 text-gray-300">
            ↓
          </div>
        </div>
      </div>
    </section>

    <!-- 技术栈 -->
    <section class="rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900">
      <h2 class="mb-3 text-base font-semibold">用了哪些东西</h2>
      <div class="grid gap-4 md:grid-cols-3">
        <div
          v-for="g in stackTabs"
          :key="g.key"
          class="rounded-lg border bg-gray-50/60 p-3 dark:border-gray-700 dark:bg-gray-800/40"
        >
          <div class="mb-2 flex items-center gap-1.5 text-sm font-medium">
            <span>{{ g.icon }}</span><span>{{ g.key }}</span>
            <span class="text-[11px] font-normal text-gray-400">{{ g.items.length }} 项</span>
          </div>
          <ul class="space-y-1.5">
            <li v-for="it in g.items" :key="it[0]" class="text-xs leading-5">
              <span class="rounded bg-white px-1 py-0.5 font-mono text-[11px] text-indigo-700 dark:bg-gray-900 dark:text-indigo-300">
                {{ it[0] }}
              </span>
              <span class="ml-1 text-gray-600 dark:text-gray-300">{{ it[1] }}</span>
            </li>
          </ul>
        </div>
      </div>
    </section>

    <!-- 数据流 -->
    <section class="rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900">
      <h2 class="mb-3 text-base font-semibold">一次「记工时」的旅程</h2>
      <ol class="relative ml-1 space-y-3 border-l border-dashed pl-5 dark:border-gray-700">
        <li v-for="(f, i) in flow" :key="f.t" class="relative">
          <span
            class="absolute -left-[27px] top-0.5 flex size-5 items-center justify-center rounded-full bg-primary/10 text-[11px] font-medium text-primary"
          >
            {{ i + 1 }}
          </span>
          <div class="text-sm font-medium">{{ f.t }}</div>
          <div class="text-xs text-gray-500 dark:text-gray-400">{{ f.d }}</div>
        </li>
      </ol>
      <pre
        class="mt-4 overflow-auto rounded-lg bg-gray-900 p-3 text-[11px] leading-5 text-gray-100"
      ><code>{{ sampleCode }}</code></pre>
    </section>

    <!-- 数据库 -->
    <section class="rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900">
      <div class="mb-1 flex flex-wrap items-center gap-2">
        <h2 class="text-base font-semibold">数据库长什么样</h2>
        <span class="text-xs text-gray-400">PostgreSQL 16 · 47 张表 · 库名 self_controlled</span>
      </div>
      <p class="mb-3 text-xs text-gray-400">
        按用途分四组，记工时这条主线上只有 4 张表是关键。
      </p>
      <div class="grid gap-3 md:grid-cols-2">
        <div
          v-for="g in dbGroups"
          :key="g.name"
          class="rounded-lg border bg-gray-50/60 p-3 dark:border-gray-700 dark:bg-gray-800/40"
        >
          <div class="mb-2 flex items-center justify-between">
            <span class="text-sm font-medium" :class="g.color">{{ g.name }}</span>
            <span class="text-[11px] text-gray-400">约 {{ g.count }} 张</span>
          </div>
          <div class="flex flex-wrap gap-1">
            <span
              v-for="t in g.tables"
              :key="t"
              class="rounded bg-white px-1.5 py-0.5 font-mono text-[11px] text-gray-600 dark:bg-gray-900 dark:text-gray-300"
            >
              {{ t }}
            </span>
          </div>
        </div>
      </div>
      <div class="mt-3 rounded-lg border-l-2 border-amber-400 bg-amber-50/70 p-3 text-xs leading-5 text-amber-800 dark:bg-amber-950/30 dark:text-amber-200">
        <b>口径约定</b>：休息行（<code>rest_hours &gt; 0</code> 且 content 为空）不算项目工时，项目/类型字段必须为 NULL；
        8 小时 = 1 天；项目下拉统一按 <code>biz_project.sort_order</code> 排。
      </div>
    </section>

    <!-- 目录 -->
    <section class="grid gap-4 md:grid-cols-2">
      <div class="rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900">
        <h2 class="mb-3 text-base font-semibold">代码放哪儿</h2>
        <pre class="overflow-auto rounded-lg bg-gray-900 p-3 text-[11px] leading-5 text-gray-100"><code>{{ tree }}</code></pre>
      </div>
      <div class="rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900">
        <h2 class="mb-3 text-base font-semibold">几个关键设计</h2>
        <div class="space-y-3">
          <div
            v-for="d in designs"
            :key="d.t"
            class="rounded-lg border-l-2 border-primary/60 bg-blue-50/40 p-2.5 dark:bg-gray-800/60"
          >
            <div class="text-sm font-medium">{{ d.t }}</div>
            <div class="mt-0.5 text-xs text-gray-600 dark:text-gray-300">{{ d.d }}</div>
          </div>
        </div>
      </div>
    </section>

    <div class="pb-6 text-center text-[11px] text-gray-400">
      想深入某一块？去 <button class="text-primary hover:underline" @click="gotoDocs">学习资料</button>
      看「关键代码」系列
    </div>
  </div>
</template>
