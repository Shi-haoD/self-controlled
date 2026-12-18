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
        component: () => import('#/views/ai/mykey/index.vue'),
        meta: {
          icon: 'lucide:key',
          title: '我的 Key',
        },
      },
      {
        name: 'AiSettings',
        path: '/ai/settings',
        component: () => import('#/views/ai/settings/index.vue'),
        meta: {
          icon: 'lucide:sliders-horizontal',
          title: '配置与测试',
        },
      },
      {
        name: 'AiManage',
        path: '/ai/manage',
        component: () => import('#/views/ai/manage/index.vue'),
        meta: {
          icon: 'lucide:key-round',
          title: 'AI 管理',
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
        component: () => import('#/views/ai/skill/index.vue'),
        meta: {
          icon: 'lucide:book-open',
          title: 'Skill 技能包',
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
