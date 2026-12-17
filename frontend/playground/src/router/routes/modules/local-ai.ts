import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'lucide:cpu',
      order: 6,
      title: '本地 AI 模型',
      authority: ['admin'],
    },
    name: 'LocalAi',
    path: '/local-ai',
    redirect: '/local-ai/overview',
    children: [
      {
        name: 'LocalAiOverview',
        path: '/local-ai/overview',
        component: () => import('#/views/local-ai/overview/index.vue'),
        meta: { icon: 'lucide:layout-dashboard', title: '总览' },
      },
      {
        name: 'LocalAiChat',
        path: '/local-ai/chat',
        component: () => import('#/views/local-ai/chat/index.vue'),
        meta: { icon: 'lucide:messages-square', title: '对话' },
      },
      {
        name: 'LocalAiKeys',
        path: '/local-ai/keys',
        component: () => import('#/views/local-ai/keys/index.vue'),
        meta: { icon: 'lucide:key-round', title: '密钥管理' },
      },
      {
        name: 'LocalAiUsage',
        path: '/local-ai/usage',
        component: () => import('#/views/local-ai/usage/index.vue'),
        meta: { icon: 'lucide:bar-chart-3', title: '用量统计' },
      },
      {
        name: 'LocalAiLogs',
        path: '/local-ai/logs',
        component: () => import('#/views/local-ai/logs/index.vue'),
        meta: { icon: 'lucide:scroll-text', title: '请求日志' },
      },
      {
        name: 'LocalAiApi',
        path: '/local-ai/api',
        component: () => import('#/views/local-ai/api/index.vue'),
        meta: { icon: 'lucide:flask-conical', title: 'API 测试' },
      },
      {
        name: 'LocalAiSettings',
        path: '/local-ai/settings',
        component: () => import('#/views/local-ai/settings/index.vue'),
        meta: { icon: 'lucide:settings-2', title: '系统设置' },
      },
      {
        name: 'LocalAiModel',
        path: '/local-ai/model',
        component: () => import('#/views/local-ai/model/index.vue'),
        meta: { icon: 'lucide:box', title: '模型信息' },
      },
      {
        name: 'LocalAiOps',
        path: '/local-ai/ops',
        component: () => import('#/views/local-ai/ops/index.vue'),
        meta: { icon: 'lucide:activity', title: '运行监控' },
      },
      {
        name: 'LocalAiLearn',
        path: '/local-ai/learn',
        component: () => import('#/views/local-ai/learn/index.vue'),
        meta: { icon: 'lucide:graduation-cap', title: 'AI 学习' },
      },
      {
        name: 'LocalAiDocs',
        path: '/local-ai/docs',
        component: () => import('#/views/local-ai/docs/index.vue'),
        meta: { icon: 'lucide:book-open', title: '使用文档' },
      },
    ],
  },
];

export default routes;
