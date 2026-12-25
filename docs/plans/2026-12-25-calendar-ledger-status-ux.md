# 日历工作台账状态可视化（2026-12-25）

来源请求：用户 m39043。改动文件：`frontend/playground/src/api/calendar.ts`、`frontend/playground/src/views/work/calendar/index.vue`。后端未改；上月及本月已由 calendar API 返回 `done` 等状态字段。

## 1. 问题与目标

原日历仅在日期格显示一个紫色的「📋 数量」徽标。用户无法从日历上判断台账是已解决还是未解决，只有点开日期才能逐条查状态。本次把状态做成日历层级的直接视觉信息，并让日明细优先展示未解决事项。

## 2. 实现

### 2.1 顶部台账总览与状态筛选

- 新增 `.ledger-board`：显示本月台账总数、未解决/已解决数量、已解决进度（当前 33 / 4 / 29 / 88%），并用红色=未解决、绿色=已解决提示含义。
- 三个 `.ledger-filter` 按钮（全部 / 未解决 / 已解决）仅筛日历格上的台账标记；日期和工时不变。`aria-pressed` 标明当前筛选，按钮随状态切换红/绿配色。
- 选中未解决时只显示红色未解决 pill 及其首条预览；选中已解决时只显示绿色已解决 pill；回到全部恢复两者。
- `calendar.ts` 补上真实 API 的 `CalLedger.done`、`CalDay.ledgers/ledgerCount/ledgerOpen`、`summary.ledgerCount/ledgerOpen` 类型。

### 2.2 日历格：红绿 pill + 未解决首条预览

- 去掉旧的紫色数字徽标，每个有台账的日期格显示 `.ledger-cell-pill.is-open`（● 未解决 N）和/或 `.ledger-cell-pill.is-done`（✓ 已解决 N）。
- 有未解决事项的日期格额外显示 `.ledger-open-preview`，用红色浅底展示第一条未解决标题；多条时带 `+N`，整个预览有完整 title。全部已解决的格子不出现预览。
- 新增台账状态分组统计 helper：`ledgerOpenOf` / `ledgerDoneOf` / `ledgerOpenItems` / `ledgerOpenTitle`。

### 2.3 按日期打开的明细抽屉：未解决优先

- 头部显示「工作台账 ●未解决 N / ✓已解决 M」。明细通过 `ledgerGroups` 分成未解决组和已解决组，未解决永远在上。
- 未解决组红色标题并标注「优先处理」，每条有 4px 红色左边条及「● 待处理」状态；已解决组用绿色、以按钮折叠，默认收起，点击「展开查看 ▼ / 收起 ▲」显示绿色已完成事项。
- 打开有未解决事项的日期时已解决组默认收起；当天全部已解决时自动展开，直接看见所有记录（实测 12-02 打开显示 18 条）。若在抽屉里把当天最后一条未解决给完成/删除，也会自动展开已解决组。

### 2.4 高度与滚动收口

- 第一版新增台账总览后，1440×900 的文档高度变成 1082px：`h-full` 工作区处于自动高度父链中，被内容撑高，整页出现大滚动条。
- 最终给工作区加 `.calendar-page { height: calc(100dvh - 88px); min-height: 0; overflow: hidden; }`，让日历自身占用视口高度，页面不滚动。
- 短视口下六周的行高不足以容纳新增 badge，给 `.calendar-grid-wrap` 加内部滚动 fallback：

```css
@media (max-height: 850px) {
  .calendar-page { overflow-y: auto; }
  .calendar-grid-wrap { flex: 0 0 auto; }
  .calendar-grid-wrap > div {
    grid-template-rows: repeat(6, minmax(104px, auto));
    height: auto;
  }
}
```

  这样 1024×768 时只有 `.calendar-page` 内部滚动（日历工作区），行高随内容增到 104–140px，所有状态文字都不被裁掉；1440×900 与 720×900 仍能一屏显示。

## 3. 验证

| 项 | 结果 |
|---|---|
| 类型检查 | `vue-tsc --noEmit --skipLibCheck`：122 条既有错误，与改动前一致（calendar 原有 annual_days、kindMeta 可选、restTypes/restSource 类型问题）；本改动未新增错误。 |
| 前端构建 | Vite production 成功，约 4m13s；783 files / 40,606,414 B；入口 `index-index-C3zK4aML.js` sha256 `7c19bd40000c81e28a7de3a3992db8eb50a723cea924bac5c6fcabba7159212d`；calendar chunk `index-Wl9XN1wx.js` sha256 `47967ed02ff6370f9bfbd9296d07558eccda39d1ad71442f22ed0ded85ce401a`；calendar CSS `index-xL-P8FBH.css` sha256 `6d35f740c2024679367f3515a421641dec5d25a808aefcc06dd521a16be9ed08`。 |
| 部署 | 归档 `.sshtmp/frontend-calendar-ledger-ux-final.tgz` sha256 `cd18ff72f1277a4191696874926ce8f43792fd96811e6bbf1d7ae957f417d0a7`；服务端 `MANIFEST_MATCH`、nginx syntax/reload、入口/chunk/CSS 线上 hash 一致、`responsive_rule_ok`；备份路径记录 `/tmp/calendar-ledger-ux-final-front-backup.txt`。 |
| 线上加载 | `?_v=calendar-ledger-ux-final#/work/calendar` 载入新入口 `index-index-C3zK4aML.js`；浏览器 console 0 errors / 0 warnings。 |

### 3.1 响应式实测

- 1440×900：doc 1440×900；工作区 812px、月网格 638px、日期格 103px，0 个格子内容溢出。顶部显示本月台账 33 / 未解决 4 / 已解决 29 / 88%。
- 1440×860：doc 1440×860；grid 598px、cell 96px，0 溢出，仍在阈值以上不出现内部滚动。
- 1024×768：doc 1024×768；工作区 `clientHeight 680 / scrollHeight 958` 自身滚动；grid 722px，行为 104–140px，0 溢出；滚到底 `scrollTop 278`，最后一天 31 日完整可见。
- 720×900：doc 720×900；工作区 812px、grid 558px、日期格 90px，0 溢出，控制台错误 0。
- 补充：600×900 时页面本身无溢出，仍走模板原有 `<640px` 按天列表；本轮没有重做窄屏列表。

### 3.2 交互实测

- 默认：`open pill 3 天 / done pill 10 天 / 未解决预览 3 个 / 日期格 31`；未解决总数是 4 条（25 日格内 N=2）。
- 点「未解决」：open pill 3、done pill 0、preview 3、日期格仍 31；提示「只显示未解决的台账标记」。
- 点「已解决」：open pill 0、done pill 10、preview 0；提示「只显示已解决的台账标记」。点「全部」恢复。
- 点 12-04：抽屉头部「工作台账 ●未解决1 ✓已解决2」；未解决组默认只显示 1 条「需要重新部署」，已解决组 `aria-expanded=false`「展开查看 ▼」；点开共 3 条（1 open 2 done），按钮变为「收起 ▲」，颜色/class 正确；Esc 可关。
- 点 12-02：只有已解决 18 条，抽屉自动展开该组并显示 18 条；不需要手动展开。
- 截图（default-workspace `.browser-output/`）：1440 全页 `page-2026-12-25T12-51-09-796Z.png`；1024 底部 `page-2026-12-25T12-54-24-533Z.png`；720 抽屉展开 `page-2026-12-25T13-00-58-146Z.png`。

## 4. 边界

- 本次纯前端改动，未重跑后端 pytest（后端没有改动）；状态字段的 API 返回未改。
- 不改变台账的增删改语义，也不做自动解决。已解决组在打开抽屉时会按状态默认折叠，只是展示分组。
- 1024×768 这类短视口改为工作区内滚动；用户仍可通过滚轮/滚动条访问下方周。窄于 640px 的既有按天列表可用，但有未改动的布局负担（移动列表和桌面网格容器同时占 flex 空间）。
- 只对当前管理员账户的 2026-12 数据做实机验证；未做多用户/多月份逐项测试。
