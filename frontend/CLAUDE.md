# Frontend 项目指令

## 范围

本目录是 vben-admin 5.5.9 私有 fork 的 pnpm monorepo，包含四套 UI 应用、Nitro mock、共享包、playground、VitePress 文档站和工程工具。

## 包层次

- `apps/web-antd`、`web-ele`、`web-naive`、`web-tdesign`：具体 UI 应用；
- `apps/backend-mock`：开发 mock；
- `packages/@core`：UI 无关核心与 ui-kit；
- `packages/effects`：access、request、layouts、hooks、plugins、common-ui；
- `packages/*`：stores、locales、styles、types、utils 等业务公共包；
- `internal/*`：Vite、TypeScript、lint、Tailwind、Node 工具；
- `playground`：演示和主要 E2E 场景；
- `docs`：VitePress 站点。

## 开发规则

1. 新依赖先加入 `pnpm-workspace.yaml` catalog，子包使用 `catalog:`。
2. 包间只通过公开 exports 引用，不直接导入其他包的私有 `src`。
3. 跨 UI 业务组件优先使用 adapter、`@vben/common-ui` 和 core ui-kit。
4. UI 库特有组件、消息服务、provider、主题和样式保留在对应 app。
5. 新路由 name 必须唯一；backend access mode 还要同步菜单组件路径。
6. API 调用收敛到 app 的 `src/api/`，继续使用现有 RequestClient 与拦截器链。
7. 修改偏好默认值后检查 localStorage namespace 和旧缓存影响。
8. 不把 `frontend/docs` 用作 Claude/PUA 内部报告目录。

## 权限与启动

`AccessModeType` 支持 `frontend | backend | mixed`。应用启动链为 preferences → 动态加载 bootstrap → adapter/form → i18n/store/directives/router/plugins → mount。

## 验证

在本目录按改动范围执行：

```bash
pnpm check:type
pnpm lint
pnpm test:unit
pnpm build
```

只改一个 workspace 时优先使用 `pnpm -F <package> <script>`。修改 adapter 时至少验证目标 UI 应用的表单、弹窗、表格、菜单、权限和暗色主题；修改共享包时检查所有直接依赖它的 app。

## 部署提醒

`docker/frontend/Dockerfile` 当前执行 `pnpm run build:play` 并复制 `playground/dist`，不是 `apps/web-antd/dist`。更改生产目标前先对齐业务意图，不要默默切换产物。
