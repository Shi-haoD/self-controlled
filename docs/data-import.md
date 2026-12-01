# 数据导入说明

把桌面上的 `工作记录.xlsx` 导入系统，覆盖 8 个页面里除「工作统计/项目配置」外的全部业务表。

## 一、导入结果

| 表 | 来源 sheet | 导入条数 | 说明 |
|---|---|---|---|
| `biz_daily` | 日常记录 | **523** | 原表 703 行，去掉 177 行空占位行（只有日期没内容） |
| `biz_maintain` | 维护项目 | **36** | 原表 40 行，去掉空行 |
| `biz_plan` | 2026计划执行 / 2027计划 / 2026个人计划 | **81** | 29 + 24 + 28 |
| `biz_issue` | 工作问题 + 需求记录 | **11** | 9 条复盘 + 2 条需求 |
| `biz_study` | Solidtime学习明细 | **1** | 原表除表头外基本是空的，只有 1 行有内容 |

补充数据：

- 日常记录时间跨度 **2025-12-15 ~ 2026-11-16**
- 累计实际工时 **1691 h**
- 年度计划：2026 学习 29 / 2026 个人 28 / 2027 学习 24

## 二、字段映射

### 日常记录 → biz_daily

| Excel 列 | 库字段 | 处理 |
|---|---|---|
| 日期 | work_date | 转 date |
| 项目 | project | |
| 工作内容 | content | 截断到 2000 字 |
| 起始时间 | start_time | 转 HH:MM |
| 难易程度 | difficulty | |
| 紧急程度 | urgency | |
| 预计 | plan_hours | 数字，空则 NULL |
| 工作类型 | work_type | |
| 实际 | actual_hours | |
| 实际vs预计 | diff_hours | 缺值时用 实际-预计 计算 |
| 文件备注 | file_note | |
| 干扰因素、解决备注 | blocker_note | |
| 休息时间 | rest_hours | |

**填报人**统一记为 `系统管理员`（user_id=1），因为原表没有人员列。
**跳过规则**：项目和工作内容同时为空的整行丢弃（原表里有 177 行是只填了日期的占位行）。

### 维护项目 → biz_maintain

`维护项目名称 / 本地文件名称 / 线上地址 / svn地址 / 测试服务器nginx文件地址 / 备注 / 附件 / node版本` 一一对应，`status` 统一给「维护中」。

### 三张计划表 → biz_plan

三张表结构一致，用 `year + category` 区分：

| sheet | year | category |
|---|---|---|
| 2026计划执行更改-实际执行 | 2026 | 学习计划 |
| 2027计划 | 2027 | 学习计划 |
| 2026个人计划 | 2026 | 个人计划 |

列映射：月份→month、计划→title、时间节点→node_estimate、文档→has_doc、实现目标→goal、实现结果→result、实现日期→finish_date、实际用时→actual_hours、难度→difficulty、文档地址→doc_url、备注→remark。

> 表头是**两行**（第 2 行有「月份」「备注」，第 3 行有其余列），导入脚本按两行合并识别；「月份」是合并单元格，采用向下填充。

### 工作问题 + 需求记录 → biz_issue

- 工作问题：类别维度→category、核心问题→title、根本原因→root_cause、整改措施→measure、整改效果→effect、量化目标→target
- `status` 由「整改效果」文本推断：含"已解决"→已解决；含"部分/未解决"→处理中；其它→待处理
- 需求记录：项目2→project、需求→title、开始/结束时间→found_date/fix_date，`category='需求'`

### Solidtime学习明细 → biz_study

计划→title、月份→study_date（当月 1 号）、实现结果→progress（完成 100 / 进行中 50 / 其它 0），`category='Solidtime'`，时间节点、难度、目标拼进 remark。

## 三、未导入的 sheet

| sheet | 原因 |
|---|---|
| 职业规划 | 是阶段性规划文本，没有对应的结构化页面，需要的话可以加一张 `biz_career` 表 |
| Solidtime结构 | 是技术栈说明文档（层级/技术/作用/说明），属于知识积累，不是业务数据 |

## 四、怎么重跑

脚本在 `scripts/import_worklog.py`：

```bash
# 1. 用 openpyxl 能读的副本（原文件带 dataValidation id 会报错）
python xlsx_clean.py

# 2. 生成 SQL
python scripts/import_worklog.py

# 3. 上传并执行
scp out/import_worklog.sql ubuntu@<server>:/tmp/
ssh ubuntu@<server> "docker exec -i self_postgres psql -U admin -d self_controlled < /tmp/import_worklog.sql"
```

脚本生成的 SQL 是 **DELETE + INSERT**（会清空对应表再灌），重复执行不会产生重复数据。

## 五、踩到的两个坑

1. **openpyxl 读不了原文件**：`工作记录.xlsx` 的 `dataValidation` 带 `id` 属性，openpyxl 3.1.5 会抛 `TypeError`。解决：解 zip 后用正则去掉这些 `id`，另存副本再读（`xlsx_clean.py`）。
2. **列长度不够**：`biz_issue.title` 原来是 `VARCHAR(200)`，需求描述超长导致整批回滚。已 `ALTER ... TYPE TEXT`，并把导入时的标题截断到 480 字。

## 六、导入后注意

- 日常记录里 **505 条没有「预计工时」**（原表从第二个月起就没填这一列），所以看板的「工时达成率」改成只在填了预计的 18 条上计算，当前是 **105.4%**
- 学习记录只有 1 条，可以在页面上补录
- 项目列表（`biz_project`）没有从 Excel 导入，因为原表只有项目名称，没有负责人/起止时间/进度；目前的项目是之前手工建的 2 条。可以从日常记录里汇总补齐
