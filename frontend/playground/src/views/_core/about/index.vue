<script lang="ts" setup>
/**
 * 关于 —— 本项目自己的信息页（不引入任何第三方（Vben）品牌信息）
 */
import { computed, onMounted, ref } from 'vue';

import { MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';

import { bizApi } from '#/api/biz';

import { useAppConfig } from '@vben/hooks';

const { version } = useAppConfig(import.meta.env, import.meta.env.PROD);

const stats = computed(() => [
  { label: '前端', value: 'Vue 3 · Vite · Element Plus' },
  { label: '表格', value: 'Univer / vxe-table' },
  { label: '后端', value: 'FastAPI · SQLAlchemy 2' },
  { label: '数据库', value: 'PostgreSQL 16' },
  { label: '部署', value: 'Docker Compose · Nginx' },
  { label: 'AI', value: 'OpenAI / Anthropic 双协议' },
]);

const modules = [
  { icon: '📝', name: '工作记录', desc: '日常记录 / 年度计划 / 问题 Bug / 学习记录 / 配置项 / 工作统计' },
  { icon: '📁', name: '项目管理', desc: '项目列表 / 维护记录 / 里程碑 / 成本' },
  { icon: '📊', name: '汇报中心', desc: '数据看板 / 思维导图 / 思维画板 / PPT 编辑器 / PPT 模板库 / AI 报告' },
  { icon: '📚', name: '学习中心', desc: 'Markdown 文档库，博客式阅读与编辑' },
  { icon: '🤖', name: 'AI 助手', desc: '多供应商接入、模型切换、对话与配置' },
  { icon: '⚙️', name: '系统管理', desc: '用户 / 角色 / 菜单 / 部门，权限细到按钮' },
];

const aboutMd = ref('');
const aboutMeta = ref<{ source?: string; updateTime?: string }>({});

async function loadAbout() {
  try {
    const res: any = await bizApi.siteContent('about');
    aboutMd.value = res?.content || '';
    aboutMeta.value = { source: res?.source, updateTime: res?.updateTime };
  } catch {
    aboutMd.value = '';
  }
}

onMounted(() => {
  loadAbout();
});
</script>

<template>
  <div class="flex h-full w-full flex-col overflow-auto p-4">
    <!-- 头部 -->
    <div
      class="flex flex-wrap items-center gap-4 rounded-xl border bg-white p-5 dark:border-gray-700 dark:bg-gray-900"
    >
      <img src="/logo.svg" alt="logo" class="h-16 w-16 rounded-xl shadow-sm" />
      <div class="min-w-0">
        <h1 class="text-xl font-semibold">Self Controlled</h1>
        <p class="mt-0.5 text-sm text-gray-500">
          个人工作管理与汇报平台 · 版本 {{ version || '1.0.0' }}
        </p>
      </div>
      <div class="ml-auto flex gap-2">
        <el-tag size="small" type="success">运行中</el-tag>
        <el-tag size="small" type="info">自托管</el-tag>
      </div>
    </div>

    <!-- AI 整理的关于（来自 GitHub README，每周五 22:00 自动同步） -->
    <div
      v-if="aboutMd"
      class="mt-3 overflow-hidden rounded-xl border bg-white dark:border-gray-700 dark:bg-gray-900"
    >
      <div class="flex flex-wrap items-center gap-2 border-b px-4 py-2 dark:border-gray-700">
        <span class="text-sm font-medium">项目介绍（GitHub README 整理）</span>
        <el-tag size="small" type="success">自动同步</el-tag>
        <span class="ml-auto text-xs text-gray-400">
          {{ aboutMeta.updateTime ? `更新于 ${aboutMeta.updateTime}` : '' }}
        </span>
      </div>
      <div class="p-4">
        <MdPreview :id="'about-md'" :model-value="aboutMd" />
      </div>
    </div>

    <!-- 技术栈 -->
    <div class="mt-3 grid grid-cols-2 gap-2 md:grid-cols-3">
      <div
        v-for="s in stats"
        :key="s.label"
        class="rounded-lg border bg-white px-3 py-2 dark:border-gray-700 dark:bg-gray-900"
      >
        <div class="text-xs text-gray-400">{{ s.label }}</div>
        <div class="mt-0.5 text-sm font-medium">{{ s.value }}</div>
      </div>
    </div>

    <!-- 功能模块 -->
    <div class="mt-3 rounded-xl border bg-white p-4 dark:border-gray-700 dark:bg-gray-900">
      <div class="mb-2 text-sm font-medium">功能模块</div>
      <div class="grid grid-cols-1 gap-2 md:grid-cols-2 xl:grid-cols-3">
        <div
          v-for="m in modules"
          :key="m.name"
          class="flex items-start gap-2 rounded-lg border border-gray-100 px-3 py-2 dark:border-gray-800"
        >
          <span class="text-lg leading-6">{{ m.icon }}</span>
          <div class="min-w-0">
            <div class="text-sm font-medium">{{ m.name }}</div>
            <div class="text-xs text-gray-400">{{ m.desc }}</div>
          </div>
        </div>
      </div>
    </div>

    <!-- 说明 -->
    <div
      class="mt-3 rounded-xl border bg-white p-4 text-sm leading-6 text-gray-600 dark:border-gray-700 dark:bg-gray-900 dark:text-gray-300"
    >
      <p>
        这是一个自托管的工作记录系统：把每天做了什么、花了多少工时、项目进展、遇到的问题记下来，
        再自动汇总成看板、图表和述职材料。
      </p>
      <p class="mt-1 text-xs text-gray-400">
        数据全部存在自己的服务器上（PostgreSQL），不经过任何第三方服务。
      </p>
    </div>
  </div>
</template>
