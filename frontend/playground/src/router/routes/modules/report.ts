import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'lucide:presentation',
      order: 3,
      title: '汇报中心',
    },
    name: 'Report',
    path: '/report',
    children: [
      {
        path: '/report/board',
        name: 'ReportBoard',
        meta: { icon: 'lucide:pie-chart', title: '数据看板' },
        component: () => import('#/views/report/board/index.vue'),
      },
      {
        path: '/report/mindmap',
        name: 'ReportMindmap',
        meta: { icon: 'lucide:git-branch', title: '思维导图' },
        component: () => import('#/views/report/mindmap/index.vue'),
      },
      {
        path: '/report/ppt',
        name: 'ReportPpt',
        meta: { icon: 'lucide:presentation', title: '我的文档' },
        component: () => import('#/views/report/ppt/index.vue'),
      },
      {
        path: '/report/ppt/gen',
        name: 'ReportPptGen',
        meta: { hideInMenu: true, title: '模板生成' },
        component: () => import('#/views/report/ppt/gen/index.vue'),
      },
      {
        path: '/report/ppt/preview',
        name: 'ReportPptPreview',
        meta: { hideInMenu: true, title: '文档预览' },
        component: () => import('#/views/report/ppt/preview/index.vue'),
      },
      {
        path: '/report/ppt/edit',
        name: 'ReportPptEdit',
        meta: { hideInMenu: true, title: 'PPT 编辑' },
        component: () => import('#/views/report/ppt/edit/index.vue'),
      },
      {
        path: '/report/ai',
        name: 'ReportAi',
        meta: { icon: 'lucide:file-text', title: 'AI 报告' },
        component: () => import('#/views/report/ai/index.vue'),
      },
      {
        path: '/report/prompt',
        name: 'ReportPrompt',
        meta: { hideInMenu: true, icon: 'lucide:braces', title: '提示词管理' },
        // 旧链接兼容：提示词管理已迁移到 AI 运行中心 → 提示词。
        redirect: (to) => ({
          path: '/ai/agent',
          query: { ...to.query, tab: 'prompts' },
        }),
      },
    ],
  },
];

export default routes;
