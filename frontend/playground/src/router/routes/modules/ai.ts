import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'lucide:sparkles',
      order: 5,
      title: 'AI 助手',
    },
    name: 'Ai',
    path: '/ai',
    children: [
      {
        name: 'AiChat',
        path: '/ai/chat',
        component: () => import('#/views/ai/chat/index.vue'),
        meta: {
          icon: 'lucide:messages-square',
          title: 'AI 对话',
        },
      },
      {
        name: 'AiWorkspace',
        path: '/ai/workspace',
        component: () => import('#/views/ai/workspace/index.vue'),
        meta: {
          icon: 'lucide:folder-open',
          title: 'AI 工作区',
        },
      },
      {
        name: 'AiAgentCenter',
        path: '/ai/agent',
        component: () => import('#/views/ai/agent/index.vue'),
        meta: {
          fullPathKey: false,
          icon: 'lucide:activity',
          title: 'AI 运行中心',
        },
      },
      {
        name: 'AiMyKey',
        path: '/ai/mykey',
        // 旧 API Key 归档页退出导航：运行时服务商 Key 统一在 AI 设置 → 服务商与用量维护。
        redirect: { path: '/ai/settings', query: { tab: 'providers' } },
        meta: {
          hideInMenu: true,
          title: '我的 Key',
        },
      },
      {
        name: 'AiSettings',
        path: '/ai/settings',
        component: () => import('#/views/ai/settings/index.vue'),
        meta: {
          icon: 'lucide:sliders-horizontal',
          title: 'AI 设置',
        },
      },
      {
        name: 'AiManage',
        path: '/ai/manage',
        redirect: { path: '/ai/settings', query: { tab: 'providers' } },
        meta: {
          hideInMenu: true,
          icon: 'lucide:key-round',
          title: '服务商与用量',
        },
      },
      {
        name: 'AiConsole',
        path: '/ai/console',
        component: () => import('#/views/ai/console/index.vue'),
        meta: {
          icon: 'lucide:layout-template',
          title: 'AI 控制台',
        },
      },
      {
        name: 'AiMcpServer',
        path: '/ai/mcp',
        component: () => import('#/views/ai/mcp/index.vue'),
        meta: {
          icon: 'lucide:plug',
          title: 'MCP 服务',
        },
      },
      {
        name: 'AiSkillDocs',
        path: '/ai/skill',
        // 技能包已并入「技能」页（同一页面内按顺序展示单技能与技能包）。
        redirect: { path: '/ai/agent', query: { tab: 'skills', view: 'packages' } },
        meta: {
          hideInMenu: true,
          icon: 'lucide:book-open',
          title: '技能包',
        },
      },
      {
        name: 'AiAutomation',
        path: '/ai/automation',
        component: () => import('#/views/ai/automation/index.vue'),
        meta: {
          icon: 'lucide:workflow',
          title: '自动化',
        },
      },
    ],
  },
];

export default routes;
