# AI 对话整页透明遮罩拦截顶栏导航修复（2026-12-28）

来源请求：用户 m39365「ai对话点击之后还是不行」。本轮只修复有实机证据的阻断点；未改后端、接口或模型调用链。

## 1. 复现与根因

- `/ai/chat` 的页面内容由 `frontend/playground/src/components/ai-assistant/AiAssistant.vue` 里的 `el-dialog` 承载，通过 `modal-class` 加 `sc-ai-assist-modal--page` 变成整页形态；`el-dialog` 的 `modal` 仍取 Element Plus 默认值 `true`。
- 旧样式只把遮罩背景改成透明，没有处理占满视口的 `el-overlay` / `el-overlay-dialog` 的指针命中。实测进入 `/ai/chat` 后，`.sc-ai-assist-modal.sc-ai-assist-modal--page` 的 `display:block`、`position:fixed`、z-index 2020、矩形 `[0,0,1440,900]`。
- 在可见的顶栏 `AI 运行中心`、`日历` 标签中心做 `document.elementFromPoint` 命中的是 `div.el-overlay-dialog`，不是标签；Playwright 点击会等 30 秒后报 `subtree intercepts pointer events`。因此用户看到顶栏导航，但点上去没有反应。对话内部的「返回运行中心」仍能走。
- 对比：从日历顶栏 `AI 对话` 或总览的「开始 AI 对话」进入 `/ai/chat` 本身成功；页面模式输入并 Ctrl+Enter 也能打开发送前预览。因此并非模型/SSE 故障，阻断发生在进入对话后的顶层导航。

## 2. 修改

只改 `frontend/playground/src/components/ai-assistant/AiAssistant.vue` 的样式（+4 行）：

```css
.sc-ai-assist-modal--page {
  /* ...原有透明背景、内边距、溢出设置保持不变... */
  pointer-events: none !important;
}
.sc-ai-assist-modal--page .el-dialog {
  /* ...原有 fixed 定位、铺满设置保持不变... */
  pointer-events: auto !important;
}
```

- 透明遮罩层放行指针，未覆盖的顶栏/页签可以正常接收点击；整页对话自身仍恢复 `pointer-events:auto`，输入、按钮和滚动不受影响。
- 选择仅作用于 `--page` 的样式穿透；浮窗 FAB 的 `sc-ai-assist-modal` 不受影响。保留 Element Plus 原 dialog 结构和焦点陷阱，不改模板或文本选择行为。

## 3. 验证与上线证据

| 项 | 结果 |
|---|---|
| 前端构建 | Vite production 成功，约 2m55s；783 files / 40,606,474 B；入口 `index-index-CjBFP3mC.js`（206,975 B，sha256 `59c2ccc2bcfe5837390086987f962e18f3c605b9e58b790414f4e47382803e09`）；踩到修改的 CSS `basic-CcQgFwTV.css`（53,722 B，sha256 `80c8f3a276b5d4584ae5358d5042df8150f6fcd5a94944ec3fd4a862da8ad396`）。 |
| 构建产物校验 | 产物 CSS 已含 `.sc-ai-assist-modal--page{...pointer-events:none!important}` 和 `.sc-ai-assist-modal--page .el-dialog{...pointer-events:auto!important;position:fixed;top:var(--sc-ai-chat-top,88px)}`。 |
| 部署 | 归档 `.sshtmp/frontend-ai-chat-overlay-fix.tgz` sha256 `91d5c54735a0e391b17a3bc4cbae5e34d9a826b3cc60b228a079db3228b9740f`；服务端 `MANIFEST_MATCH`、nginx syntax/reload、入口与 CSS 在线 hash 一致、`pointer_scroll_fix_served`；备份指针 `/tmp/ai-chat-overlay-fix-front-backup.txt`。日志 `.tmp/deploy_ai_chat_overlay_fix_frontend.log`。 |
| 线上加载 | `?_v=ai-chat-overlay-fix-20261228` 加载新入口 `index-index-CjBFP3mC.js`，不再命中旧 `C3zK4aML` 入口。 |
| 命中验证（1440×900） | `.sc-ai-assist-modal--page` computed `pointer-events:none`；其中 `.el-dialog` computed `pointer-events:auto`；顶栏 AI 运行中心标签中心 `elementFromPoint` 命中标签内部 span，`hitIsTab=true`。 |
| 真实导航（1440×900） | 日历点顶栏 AI 对话 → `/ai/chat`；chat 点顶栏 AI 运行中心 → `/ai/agent?tab=overview`；点日历 → `/work/calendar`；再点 AI 对话 → `/ai/chat`，全部成功，无超时。 |
| 响应式复验 | 1024×768、720×900、1440×900：`rootPE=none`、`dialogPE=auto`、`hitIsTab=true`、`docOverflow=0`；三档均成功从 chat 点顶栏去 AI 运行中心并返回 AI 对话。 |
| 页面模式可交互 | 在 `/ai/chat` 填测试文本后 Ctrl+Enter，发送前预览正常打开（可见）；Esc 关闭后预览不可见；随后清空 textarea，未点确认并发送，无新增对话消息。 |
| 控制台/请求 | 上述导航与预览序列 console errors 0、page errors 0、HTTP≥400 0、requestfailed 0。 |

截图（default-workspace）：`.browser-output/page-2026-12-28T04-38-24-099Z.png`。

## 4. 边界与说明

- 仅前端一处样式改动；后端未改，未重跑 pytest。未改 TS 类型，未新增 vue-tsc 类型错误（本次未重跑全量 vue-tsc，构建通过）。
- 此修复解决的是已复现的全页遮罩吞点击；未将后端 4 小时日志中不存在的用户 chat preview/stream 记录推断为服务故障。管理员此前测试留下的草稿已清空。
- 用户浏览器若还驻留旧入口页，需要刷新一次（新入口 URL 带 `?_v=ai-chat-overlay-fix-20261228`）才能拿到修复后的 JS/CSS。