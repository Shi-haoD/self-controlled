# 报告导出（Word / PDF / PPT）

把「AI 报告」页面生成的 Markdown 直接导出成三个格式，服务端生成，不依赖 LibreOffice / Chromium。

## 接口

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/api/v1/report/export/templates` | 模板与格式列表 |
| POST | `/api/v1/report/export` | 导出文件，返回二进制流 |

请求体：

```json
{
  "format": "docx | pptx | pdf",
  "template": "simple | formal | color",
  "title": "2026年11月述职报告",
  "markdown": "# 工作概述\n..."
}
```

响应头带 `Content-Disposition: attachment; filename*=UTF-8''...`（中文文件名）。

## 三个模板

| key | 名称 | 特点 |
|---|---|---|
| `simple` | 简约 | 无封面，蓝色强调色，适合日常周报 |
| `formal` | 正式 | 独立封面页 + 日期，黑白配色，适合述职/汇报 |
| `color` | 彩色 | 独立封面 + 紫色强调，适合分享 |

## 实现

`backend/app/core/exporter.py`：

- **Word**：`python-docx`，标题层级、项目符号、表格、代码块分别处理；中文设置 `w:eastAsia` 字体
- **PPT**：`python-pptx`，16:9，封面一页 + 每个 `##` 一级标题一页，每页最多 9 条要点
- **PDF**：`reportlab` + `STSong-Light` CID 字体（reportlab 内置，**不需要额外字体文件**），A4 版心 20mm

Markdown 解析：`#/##/###` → 标题，`-`/`*`/`1.` → 列表，`|a|b|` → 表格行，### 代码块 → 等宽段落。

## 验证结果（服务器实测）

```
docx -> 200 37044 bytes  Microsoft OOXML   （含中文标题/正文）
pptx -> 200 31609 bytes  Microsoft OOXML   （4 页：封面 + 3 节）
pdf  -> 200  3497 bytes  PDF 1.4, 3 页    （嵌入 STSong-Light）
```

## 依赖

`backend/requirements.txt` 新增：

```
python-docx>=1.1.0
python-pptx>=0.6.23
reportlab>=4.0.0
```

镜像重建时自动安装（走清华源）。

## 前端

「AI 报告」页左侧，生成按钮下方：

- 模板下拉（简约 / 正式 / 彩色）
- `Word` / `PPT` / `PDF` 三个按钮，生成报告后可用
- 走 `POST /report/export` + fetch blob 下载，文件名从 `Content-Disposition` 解析

原来的「打印 / 导出 PDF」（浏览器打印）保留，作为所见即所得的备用方案。
