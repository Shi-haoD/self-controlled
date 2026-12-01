# 业务模块数据库设计

数据库：PostgreSQL 16，库 `self_controlled`。
建表方式与 AI 模块一致：后端启动时 `Base.metadata.create_all` 自动补齐（幂等），不影响 `sys_*` 既有表。

## 表一览

| 表 | 对应页面 | 行数量级 |
|---|---|---|
| biz_daily | 日常记录 | 数百~数千 |
| biz_maintain | 维护项目 | 数十 |
| biz_project | 项目列表 | 数十 |
| biz_plan | 年度计划 | 数十/年 |
| biz_issue | 问题 / Bug | 数百 |
| biz_study | 学习记录 | 数百 |
| sys_dict | 项目配置-字典类型 | 十余 |
| sys_dict_item | 项目配置-字典项 | 数十 |

## biz_daily 日常记录

| 字段 | 类型 | 说明 |
|---|---|---|
| id | serial | 主键 |
| user_id | int | 填报人，FK sys_user.id |
| user_name | varchar(50) | 冗余姓名，避免联表 |
| work_date | date | 日期，索引 |
| project | varchar(150) | 项目，索引 |
| content | text | 工作内容 |
| start_time | varchar(20) | 起始时间（HH:MM） |
| difficulty | varchar(20) | 难度 |
| urgency | varchar(20) | 紧急程度 |
| plan_hours | float | 预计工时 |
| work_type | varchar(30) | 工作类型，索引 |
| actual_hours | float | 实际工时 |
| diff_hours | float | 实际-预计，后端计算 |
| file_note | text | 文件备注 |
| blocker_note | text | 干扰因素/解决备注 |
| rest_hours | float | 休息时间 |
| remark | text | 其他备注 |
| create_time / update_time | timestamp | |

## biz_maintain 维护项目

`name`、`local_path`、`online_url`、`svn_url`、`nginx_conf`、`node_version`、`status`、`remark`、`attachment` + 时间戳。

## biz_project 项目

`name`（唯一）、`code`、`owner`、`dept`、`status`、`priority`、`start_date`、`end_date`、`progress`（0-100）、`maintain_id`、`tags`、`description` + 时间戳。

## biz_plan 年度计划

| 字段 | 类型 | 说明 |
|---|---|---|
| year | int | 年份，索引 |
| month | int | 1-12 |
| category | varchar(30) | 学习计划/工作计划/个人计划，索引 |
| title | varchar(200) | 计划内容 |
| node_estimate | varchar(50) | 时间节点估算 |
| has_doc | boolean | 是否产出文档 |
| goal | text | 实现目标 |
| result | varchar(20) | 未开始/进行中/完成/放弃，索引 |
| finish_date | date | 实现日期 |
| actual_hours | float | 实际用时 |
| difficulty | varchar(20) | 难度 |
| doc_url | varchar(255) | 文档地址 |
| remark | text | 备注（资源/风险） |

## biz_issue 问题 / Bug

`title`、`category`、`severity`、`status`、`project`、`reporter`、`assignee`、`found_date`、`fix_date`、`root_cause`、`measure`、`effect`、`target`、`remark` + 时间戳。

`status` 与 `severity` 建了索引，便于看板按状态统计。

## biz_study 学习记录

`user_id`、`study_date`、`title`、`category`、`source`、`hours`、`progress`、`doc_url`、`remark` + 时间戳。

## sys_dict / sys_dict_item 项目配置

`sys_dict`：`name`、`code`（唯一）、`remark`、`status`。

`sys_dict_item`：`dict_code`（索引）、`label`、`value`、`sort`、`status`、`remark`。

## 常用 SQL

```sql
-- 本月每人工时
SELECT user_name, sum(actual_hours)
FROM biz_daily
WHERE work_date >= date_trunc('month', current_date)
GROUP BY user_name ORDER BY 2 DESC;

-- 按项目的预计/实际对比
SELECT project, sum(plan_hours) plan, sum(actual_hours) actual,
       sum(actual_hours) - sum(plan_hours) diff
FROM biz_daily GROUP BY project ORDER BY diff DESC;

-- 进行中的项目
SELECT name, owner, progress FROM biz_project WHERE status = '进行中';

-- 未关闭的问题
SELECT title, project, severity, status FROM biz_issue
WHERE status IN ('待处理','处理中') ORDER BY found_date;

-- 某年的计划完成率
SELECT count(*) total,
       count(*) FILTER (WHERE result='完成') done,
       round(100.0*count(*) FILTER (WHERE result='完成')/nullif(count(*),0),1) rate
FROM biz_plan WHERE year = 2026;

-- 字典里的工作类型
SELECT label, value, sort FROM sys_dict_item
WHERE dict_code = 'work_type' AND status = 1 ORDER BY sort;
```
