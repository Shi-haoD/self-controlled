# 日常记录附件被整行自动保存覆盖：修复与找回（2026-12-28）

来源请求：用户 m39744「我点了下日常记录  我上传的附件没了」。附件文件一直在服务器磁盘上；丢失的是数据库里的附件数组引用。本次修复了前端整行保存、增加了后端写入校验，并把两条有服务器原文件与上传时间证据的附件恢复到对应日常记录。

## 1. 根因

日常记录的 `attachments` 是一个对象数组（`name/url/size/type/ext`）。编辑页是 Univer 网格，附件列为了紧凑只显示计数文本 `attachCountText(list)`，例如 `📎1 文件1`（`frontend/playground/src/components/crud-page/index.vue:1939` 的 `buildSnapshot`）。

旧代码把所有可编辑列都当成普通数据库单元格：`syncFromSheetInner` 的普通行循环比较 `String(record[f.key])` 和表格新值，数组 `String(attachments)` 是 `[object Object]`，与显示文本永远不相等，于是每次表格同步都把这个附件列算成脏字段，自动向 `PUT /api/v1/biz/daily/{id}` 发送 `{attachments: "📎1 文件1"}`。`saveRowNow`、`flushDirtyCells`、新建行保存等路径也直接读单元格值构造整行 payload，同样把显示文本当存储值。

后端旧的 `_coerce` 对字符串附件原样存库；`_dict` 只会 JSON.parse 以 `[` 开头的字符串。重载后该列变成普通字符串，`openAttach` 不为它生成数组，附件框显示空；网格下一次自动保存又把这个空串写回，`_coerce` 将空串变成 `None`。因此不是上传失败或文件丢失，而是「显示用的计数文本 → 被自动保存覆盖附件数组 → 重载为空后被覆盖为 NULL」。

生产和请求日志与此一致（所有时间为服务器本地时间 UTC+8；nginx 原始日志是 UTC）：

- 12-25 15:12:08 上传第一个 Markdown 文件，15:12:14 新建记录 3175；15:12:37 上传第二个 Markdown 文件，15:12:40 更新 3173。两个文档的内容分别和 3175「数据库迁移后压力测试」、3173「迁移工作-工具经常失败…」吻合。
- 12-28 09:41:20 打开日常记录列表（GET `/api/v1/biz/daily`）；09:41:21.277、09:41:21.303 的 SQL 分别把 3175、3173 的 `attachments` 更新成字符串 `'📎1 文件1'`。
- 09:42:03 再次加载列表，09:42:04.254、09:42:04.279 把 3175、3173 的 `attachments` 更新成 `None`；09:42:14.056 更新 3176 为 `None`。此前全库有效附件数组数量为 0，文件本体未丢。
- 12-28 的容器日志只覆盖到 09:35；12-25 的后端 SQL 日志已轮转。两条恢复目标与文件的对应关系由文件内容、上传和记录创建/更新的相邻时间点交叉确定，**不是**有一条从上传完成到记录绑定的直接审计记录。

## 2. 修复

### 2.1 前端：附件列只由附件弹框写

`frontend/playground/src/components/crud-page/index.vue:118` 新增 `isAttachmentField(field)`（只匹配当前页面配置的 `attachmentField`），并在全部七个整行保存/差异比较/新建路径跳过该列：

- `collectDirtyChanges` L706、`flushDirtyCells` L761、`saveRowNow` L935；
- `syncFromSheetInner` 新建行 L1064 与普通行 L1100；
- `createInsertedRow` L1359、`saveNewRows` L2322。

附件弹框自己的 `saveAttach`（L240 起）是唯一合法写入：显式提交附件对象数组；接着只更新网格里的计数显示。现在显示单元格不再进入任何通用保存 payload，写入数组后重载仍会显示 `📎1 文件1`，不会再被计数文本或空字符串覆盖。

### 2.2 后端：拒绝非数组的附件写入

`backend/app/api/v1/biz.py:214` 新增 `_attachments_error(model, body)`，在通用创建（L539）和更新（L596）校验阶段调用（仅当模型有 `attachments` 列且请求体带该字段）：

- 允许 `None`、空白字符串（清除）、对象数组、JSON 数组字符串；数组内必须都是对象；
- 拒绝 `📎1 文件1`、`[object Object]`、非法 JSON、单个对象等值，返回 `code=4000`，消息包含「附件格式无效」，且不会落库。

这样即使旧浏览器缓存还有旧 JS、或其他调用方按旧格式提交，也不会再破坏附件列。

### 2.3 附件卡角标与选择器对齐真实支持的类型

`frontend/playground/src/components/attachment-field/index.vue:78` 新增 `fileBadge(a)`：PDF 显示 `PDF`，其它非图片附件显示扩展名（例如 Markdown 显示 `MD`），不再把所有非图片附件都标成 PDF。上传按钮改为「添加附件」（L141），`accept` 扩为后端本来已允许的图片、PDF、Office 文档、`txt/md/csv` 和压缩包（L149）；提示同步更新为 `crud-page/index.vue:2835`。此改动不改变后端上传接口或 20MB 限制。

## 3. 数据找回

服务器 `/app/uploads/daily/` 中原始文件仍在。先快照受影响的 3173–3176 四条 JSON，确认文件可读且大小、内容匹配后，仅通过现有 `PUT /api/v1/biz/daily/{id}` 写回两条对象数组（不直接改数据库）：

| 记录 | work_date / content | 恢复的附件 |
|---|---|---|
| 3175 | 2026-12-25「数据库迁移后压力测试」 | `19_Vastbase性能测试报告_旧NET源码_20261225.md`，17,105 B，`/uploads/daily/20261225151208-303ed0-19_Vastbase性能测试报告_旧NET源码_20261225.md` |
| 3173 | 2026-12-24「迁移工作-工具经常失败…」 | `exBase迁移结果报告_20261224_1_.md`，8,675 B，`/uploads/daily/20261225151237-ce2335-exBase迁移结果报告_20261224_1_.md` |

两个附件 JSON 的 `name` 是安全文件名，`size` 是服务器文件真实字节数，`type: "file"`、`ext: "md"`。响应均 200 / code 0；更新后列表里 3175、3173 的 `update_time` 为 2026-12-28 14:56:55。全量分页检查（741 条）只有这两条为非空附件数组。3174 仍为 `[]`，未被编辑；3176 仍为 `None`，没有找到可与它匹配的上传文件，未编造附件。旧的两个测试 png/pdf 也未关联到这两条。

恢复后的线上验收：加载新前端入口，日常网格第 4 行（3175）和第 7 行（3173）均显示 `📎1 文件1`；真实双击附件单元格，弹框分别显示正确的文件名，MD 角标、新 accept 列表和新提示已生效；点取消后没有任何 `/api/biz/daily` 写请求。刷新页面后两条附件仍是数组、计数仍在，`update_time` 未被再次改动。截图：default-workspace `.browser-output/page-2026-12-28T08-20-31-761Z.png`。

## 4. 验证与上线

| 项 | 结果 |
|---|---|
| 后端回归 | `backend/tests/test_account_security.py:458` 新增 `test_daily_attachments_reject_display_text_and_accept_object_arrays`：对象数组成功、四种坏值均拒绝、新建坏值不建行、JSON 字符串数组仍成功、`None` 可清除。全量 **311 passed**（296.53s）；日志 default-workspace `.tmp/daily_attach_full_pytest.log`。 |
| 前端构建 | repo src 同步到 fe-build 后 hash diff=0（307 files）；Vite production 成功（约 2m45s），**783 files / 40,606,862 B**；生产入口 `index-index-BWXF6w8H.js`，sha256 `0eb26208d685e8c1e30eee5874c346f2bffa6f1722b8a5a8eb7e61a2807880d0`。 |
| 类型检查 | 最终 `vue-tsc --noEmit --skipLibCheck` 仍为既有基线 122 条类型错误；改动文件行没有新增错误，错误均为旧代码位置。 |
| 后端部署 | 备份 `/opt/self-controlled/backups/daily-attachment-guard-backend-20261228144813`；部署脚本 `.sshtmp/deploy_daily_attachment_guard_backend.sh`；`py_compile`、compose build/up、docs=200、接口字段校验探针通过。 |
| 前端部署 | 最终归档 `.sshtmp/frontend-daily-attachment-guard-final.tgz`，sha256 `fd1ec020e1f391e3373a85b97d08cccaad8db447246ad8cd0cf60c2263fe3890`；备份指针 `/tmp/daily-attachment-guard-final-front-backup.txt`；`MANIFEST_MATCH`、nginx reload、入口在线 hash 一致；日志 `.tmp/deploy_daily_attachment_guard_final_frontend.log`。 |
| 线上检查 | 新入口加载后只有 GET 类列表请求；恢复后的两条附件在网格与附件弹框中均出现；两次重载后仍存在；浏览器 console errors / page errors / HTTP≥400 / requestfailed 全 0。 |

## 5. 边界

- 此修复防的是 CrudPage 的附件列在展示计数和持久化 JSON 之间的类型混淆；只恢复有原始文件和时间线证据的两条。若更早还有未留上传原件的损坏记录，不能凭本次材料还原，不应编造。
- 页面若仍驻留旧入口，需刷新一次拿新 JS（`?_v=daily-attachment-guard-final-20261228`）。
- 数据恢复前快照保留在 default-workspace `.tmp/daily_attachment_before_restore_20261228.json`；生产备份均在 `/opt/self-controlled/backups/`。
