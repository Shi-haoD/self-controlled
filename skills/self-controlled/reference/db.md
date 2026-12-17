# 数据模型

> 自动生成。主键统一 `id`（自增）；时间字段多为 `create_time/update_time`。

共 46 张表。

## `ai_provider` — AiProvider

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`name`、`base_url`、`api_key`、`protocol`、`model`、`enabled`、`is_default`、`remark`、`models_json`、`models_preset`、`create_time`、`update_time`

## `ai_config` — AiConfig

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`system_prompt`、`model`、`temperature`、`top_p`、`top_k`、`min_p`、`repeat_penalty`、`repeat_last_n`、`max_tokens`、`stream`、`extra`、`update_time`

## `ai_conversation` — AiConversation

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`title`、`provider_id`、`model`、`message_count`、`create_time`、`update_time`

## `ai_message` — AiMessage

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`conversation_id`、`user_id`、`role`、`content`、`tokens`、`latency_ms`、`create_time`

## `ai_usage` — AiUsage

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`provider_id`、`provider_name`、`model`、`scene`、`prompt_tokens`、`completion_tokens`、`total_tokens`、`latency_ms`、`status`、`error_msg`、`create_time`

## `ai_api_key` — AiApiKey

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`name`、`provider`、`base_url`、`site_url`、`models_json`、`key_encrypted`、`key_mask`、`scope`、`owner_id`、`owner_name`、`enabled`、`last_test_at`、`last_test_ok` …（共 18 列）

## `ai_key_audit` — AiKeyAudit

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`key_id`、`key_name`、`action`、`operator`、`detail`、`create_time`

## `biz_daily` — BizDaily

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`user_id`、`user_name`、`work_date`、`project`、`content`、`start_time`、`difficulty`、`urgency`、`plan_hours`、`work_type`、`actual_hours`、`diff_hours`、`file_note` …（共 21 列）

## `biz_maintain` — BizMaintain

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`local_path`、`online_url`、`svn_url`、`nginx_conf`、`node_version`、`status`、`remark`、`attachment`、`create_time`、`update_time`

## `biz_project` — BizProject

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`code`、`owner`、`dept`、`owner_ids`、`dept_ids`、`sort_order`、`status`、`priority`、`start_date`、`end_date`、`progress`、`maintain_id` …（共 23 列）

## `biz_plan` — BizPlan

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`year`、`month`、`category`、`title`、`node_estimate`、`has_doc`、`goal`、`result`、`finish_date`、`actual_hours`、`difficulty`、`doc_url`、`remark` …（共 16 列）

## `biz_issue` — BizIssue

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`title`、`category`、`severity`、`status`、`project`、`reporter`、`assignee`、`found_date`、`fix_date`、`root_cause`、`measure`、`effect`、`target` …（共 17 列）

## `biz_study` — BizStudy

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`user_id`、`study_date`、`title`、`category`、`source`、`hours`、`progress`、`doc_url`、`remark`、`create_time`、`update_time`

## `sys_dict` — SysDict

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`code`、`remark`、`status`、`create_time`、`update_time`

## `sys_dict_item` — SysDictItem

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`dict_code`、`label`、`value`、`sort`、`status`、`remark`、`bg_color`、`fg_color`、`create_time`、`update_time`

## `biz_learn` — BizLearn

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`category`、`title`、`doc_url`、`level`、`tags`、`summary`、`content`、`is_pinned`、`sort_order`、`create_time`、`update_time`

## `biz_ppt_template` — BizPptTemplate

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`category`、`cover_url`、`file_url`、`slides_json`、`desc`、`is_builtin`、`sort_order`、`create_time`

## `biz_calendar_event` — BizCalendarEvent

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`title`、`event_date`、`start_time`、`end_time`、`color`、`category`、`desc`、`remind_at`、`remind_done`、`remind_advance`、`username`、`create_time`、`update_time`

## `biz_mindmap` — BizMindmap

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`kind`、`data`、`description`、`remind`、`username`、`create_time`、`update_time`

## `biz_bug` — BizBug

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`title`、`project_id`、`project_name`、`module`、`severity`、`priority`、`status`、`reporter`、`assignee`、`verifier`、`found_date`、`fix_date`、`verify_date` …（共 22 列）

## `biz_ppt_doc` — BizPptDoc

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`slides`、`slide_count`、`cover_color`、`template_id`、`source`、`file_url`、`task_id`、`doc_type`、`content`、`username`、`create_time`、`update_time`

## `biz_project_info` — BizProjectInfo

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`project_id`、`project_name`、`local_file`、`online_url`、`svn_url`、`nginx_conf`、`node_version`、`architecture`、`remark`、`attachments`、`create_time`、`update_time`

## `biz_ledger` — BizLedger

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`record_date`、`project`、`title`、`category`、`priority`、`status`、`created_by`、`created_by_name`、`source`、`owner`、`owners`、`owner_names`、`expect_date` …（共 17 列）

## `biz_proj_link` — BizProjLink

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`online_url`、`test_url`、`svn_url`、`remark`、`sort_order`、`create_time`、`update_time`

## `biz_screen` — BizScreen

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`name`、`kind`、`conn_id`、`spec`、`width`、`height`、`status`、`sort_order`、`menu_id`、`remark`、`create_time`、`update_time`

## `biz_prompt` — BizPrompt

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`key`、`name`、`content`、`create_time`、`update_time`

## `biz_leave_quota` — BizLeaveQuota

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`username`、`year`、`annual_hours`、`welfare_hours`、`comp_hours`、`remark`、`create_time`、`update_time`

## `biz_ai_task` — BizAiTask

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`task_id`、`user_id`、`username`、`mode`、`kind`、`format`、`status`、`period`、`title`、`content`、`thinking`、`steps`、`brief` …（共 27 列）

## `biz_site_content` — BizSiteContent

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`key`、`title`、`content`、`source`、`update_time`

## `sys_department` — Department

- 定义：`backend/app/models/department.py`
- 字段：`id`、`dept_name`、`dept_code`、`parent_id`、`dept_level`、`dept_desc`、`manager_id`、`sort_order`、`status`、`create_time`、`update_time`

## `sys_message` — SysMessage

- 定义：`backend/app/models/notification.py`
- 字段：`id`、`sender_id`、`receiver_id`、`title`、`content`、`msg_type`、`priority`、`is_read`、`read_time`、`related_id`、`related_type`、`create_time`

## `work_task` — WorkTask

- 定义：`backend/app/models/notification.py`
- 字段：`id`、`publisher_id`、`receiver_id`、`task_content`、`task_type`、`priority`、`deadline`、`estimated_hours`、`actual_hours`、`status`、`completion_description`、`attachment_urls`、`create_time`、`update_time` …（共 15 列）

## `annual_plan` — AnnualPlan

- 定义：`backend/app/models/plan.py`
- 字段：`id`、`user_id`、`year`、`month`、`plan_content`、`target`、`result`、`completion_status`、`difficulty`、`document_url`、`risk_remark`、`start_date`、`end_date`、`actual_completion_date` …（共 16 列）

## `work_problem` — WorkProblem

- 定义：`backend/app/models/plan.py`
- 字段：`id`、`user_id`、`year`、`category`、`core_problem`、`root_cause`、`rectify_measure`、`effect_assessment`、`quantified_target`、`actual_effect`、`improvement_status`、`follow_up_person`、`resolution_date`、`remark` …（共 16 列）

## `project_info` — ProjectInfo

- 定义：`backend/app/models/project.py`
- 字段：`id`、`project_name`、`project_code`、`description`、`local_path`、`online_url`、`svn_url`、`git_url`、`node_version`、`python_version`、`java_version`、`database_type`、`leader_id`、`team_members` …（共 22 列）

## `project_statistic` — ProjectStatistic

- 定义：`backend/app/models/project.py`
- 字段：`id`、`project_id`、`leader_name`、`total_hours`、`develop_cycle`、`bug_count`、`feature_count`、`requirement_count`、`project_status`、`delivery_quality`、`satisfaction_score`、`risk_level`、`last_update_date`、`create_time` …（共 15 列）

## `report_template` — ReportTemplate

- 定义：`backend/app/models/report.py`
- 字段：`id`、`template_name`、`dept`、`role`、`template_type`、`content`、`file_path`、`preview_image`、`is_default`、`status`、`create_time`、`update_time`

## `sys_permission_code` — PermissionCode

- 定义：`backend/app/models/system.py`
- 字段：`id`、`code`、`name`、`description`、`resource_type`、`status`、`create_time`、`update_time`

## `sys_menu` — Menu

- 定义：`backend/app/models/system.py`
- 字段：`id`、`pid`、`name`、`path`、`component`、`redirect`、`meta`、`icon`、`type`、`status`、`sort_order`、`auth_code`、`create_time`、`update_time`

## `sys_user_role_permission` — UserRolePermission

- 定义：`backend/app/models/system.py`
- 字段：`id`、`user_id`、`role_code`、`permission_codes`、`create_time`、`update_time`

## `sys_monitor_sample` — SystemMonitorSample

- 定义：`backend/app/models/system.py`
- 字段：`id`、`ts`、`cpu`、`mem_used`、`mem_total`、`swap_used`、`swap_total`、`load1`、`load5`、`load15`、`net_up`、`net_down`、`disk_read`、`disk_write` …（共 17 列）

## `sys_monitor_setting` — SystemMonitorSetting

- 定义：`backend/app/models/system.py`
- 字段：`key`、`value`

## `sys_timezone` — TimeZone

- 定义：`backend/app/models/system.py`
- 字段：`id`、`timezone`、`offset`、`display_name`、`country_code`、`status`、`create_time`、`update_time`

## `sys_user` — User

- 定义：`backend/app/models/user.py`
- 字段：`id`、`username`、`password`、`real_name`、`email`、`phone`、`dept_id`、`position`、`role_id`、`status`、`must_change_password`、`last_login`、`create_time`、`update_time`

## `sys_role` — Role

- 定义：`backend/app/models/user.py`
- 字段：`id`、`role_name`、`role_code`、`role_desc`、`permissions`、`data_scope`、`status`、`create_time`、`update_time`

## `work_daily` — WorkDaily

- 定义：`backend/app/models/worklog.py`
- 字段：`id`、`user_id`、`work_date`、`project_id`、`project_name`、`work_content`、`difficulty`、`urgency`、`work_type`、`planned_hours`、`actual_hours`、`interference`、`remark`、`status` …（共 16 列）
