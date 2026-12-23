import type { RouteRecordRaw } from 'vue-router';

const routes: RouteRecordRaw[] = [
  {
    meta: {
      icon: 'lucide:graduation-cap',
      order: 4,
      title: '学习中心',
    },
    name: 'Learn',
    path: '/learn',
    children: [
      {
        path: '/learn/overview',
        name: 'LearnOverview',
        meta: { icon: 'lucide:layers', title: '本项目概览' },
        component: () => import('#/views/learn/overview/index.vue'),
      },
      {
        path: '/learn/docs',
        name: 'LearnDocs',
        // 文章切换只改 query（?doc=…），页面身份仍应是同一个学习资料标签。
        meta: { fullPathKey: false, icon: 'lucide:book-open', title: '学习资料' },
        component: () => import('#/views/learn/docs/index.vue'),
      },
      {
        path: '/learn/ai',
        name: 'LearnAi',
        meta: { fullPathKey: false, icon: 'lucide:brain', title: 'AI 学习' },
        component: () => import('#/views/learn/ai/index.vue'),
      },
    ],
  },
];

export default routes;
