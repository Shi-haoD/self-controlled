# 数据模型

> 自动生成。主键统一 `id`（自增）；时间字段多为 `create_time/update_time`。

共 116 张表。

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

## `ai_run` — AiRun

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`conversation_id`、`user_id`、`assistant_message_id`、`mode`、`status`、`model`、`engine`、`engine_version`、`trace_id`、`create_time`、`finish_time`、`error`

## `ai_run_step` — AiRunStep

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`run_id`、`name`、`title`、`args`、`result`、`ok`、`error`、`duration_ms`、`seq`、`create_time`

## `ai_run_event` — AiRunEvent

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`run_id`、`seq`、`event_type`、`phase`、`round_no`、`attempt`、`tool_call_id`、`step_id`、`status`、`title`、`detail`、`duration_ms`、`payload` …（共 17 列）

## `ai_skill` — AiSkill

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`code`、`title`、`description`、`instructions`、`allowed_tools`、`version`、`enabled`、`builtin`、`owner_id`、`create_time`、`update_time`

## `ai_skill_version` — AiSkillVersion

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`skill_id`、`version`、`title`、`description`、`instructions`、`allowed_tools`、`created_by`、`create_time`

## `ai_skill_package` — AiSkillPackage

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`code`、`name`、`description`、`version`、`enabled`、`create_time`、`update_time`

## `ai_skill_package_item` — AiSkillPackageItem

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`package_id`、`skill_id`、`sort_order`、`create_time`

## `ai_expert_skill` — AiExpertSkill

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`expert_id`、`skill_id`、`sort_order`、`create_time`

## `ai_expert_skill_package` — AiExpertSkillPackage

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`expert_id`、`package_id`、`sort_order`、`create_time`

## `ai_expert_skill_config` — AiExpertSkillConfig

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`expert_id`、`version`、`updated_by`、`create_time`、`update_time`

## `ai_expert_skill_config_revision` — AiExpertSkillConfigRevision

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`expert_id`、`version`、`snapshot`、`changed_by`、`create_time`

## `ai_run_skill_manifest` — AiRunSkillManifest

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`run_id`、`conversation_id`、`user_id`、`expert_id`、`expert_code`、`binding_version`、`selection_mode`、`bound_skills`、`bound_packages`、`effective_skills`、`ignored_skills`、`ignored_packages`、`allowed_tools` …（共 15 列）

## `ai_knowledge_doc` — AiKnowledgeDoc

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`title`、`source`、`tags`、`visibility`、`owner_id`、`role_id`、`enabled`、`content`、`create_time`、`update_time`

## `ai_eval_case` — AiEvalCase

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`owner_id`、`name`、`prompt`、`expected_contains`、`required_tools`、`model`、`skill_id`、`enabled`、`create_time`、`update_time`

## `ai_eval_attempt` — AiEvalAttempt

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`case_id`、`owner_id`、`run_id`、`conversation_id`、`status`、`passed`、`score`、`output`、`detail`、`latency_ms`、`create_time`

## `ai_approval` — AiApproval

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`run_id`、`step_id`、`user_id`、`conversation_id`、`tool_name`、`args`、`summary`、`risk_level`、`status`、`decided_by`、`decided_at`、`expires_at`、`reason` …（共 17 列）

## `ai_write_action` — AiWriteAction

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`approval_id`、`run_id`、`user_id`、`tool_name`、`target_type`、`target_id`、`before_json`、`after_json`、`undone`、`undone_at`、`create_time`

## `ai_team` — AiTeam

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`name`、`description`、`instructions`、`members`、`builtin`、`enabled`、`owner_id`、`create_time`、`update_time`

## `ai_schedule` — AiSchedule

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`name`、`prompt`、`skill_id`、`model`、`provider_id`、`schedule_type`、`config`、`enabled`、`notify`、`last_run_at`、`next_run_at`、`last_status` …（共 17 列）

## `ai_schedule_run` — AiScheduleRun

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`schedule_id`、`user_id`、`conversation_id`、`run_id`、`status`、`summary`、`error`、`create_time`

## `ai_approval_lease` — AiApprovalLease

- 定义：`backend/app/models/ai.py`
- 字段：`approval_id`、`token`、`create_time`

## `ai_run_lease` — AiRunLease

- 定义：`backend/app/models/ai.py`
- 字段：`user_id`、`token`、`kind`、`create_time`、`expires_at`

## `ai_question` — AiQuestion

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`run_id`、`step_id`、`conversation_id`、`user_id`、`questions`、`status`、`answer`、`answered_by`、`answered_at`、`expires_at`、`create_time`、`update_time`

## `ai_expert` — AiExpert

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`code`、`name`、`emoji`、`tagline`、`description`、`welcome`、`instructions`、`quick_prompts`、`default_skill_code`、`version`、`source`、`source_version`、`source_hash` …（共 19 列）

## `ai_expert_version` — AiExpertVersion

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`expert_id`、`version`、`snapshot`、`create_time`

## `ai_run_context` — AiRunContext

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`run_id`、`conversation_id`、`user_id`、`expert_code`、`expert_name`、`expert_version`、`expert_hash`、`skill_id`、`skill_code`、`skill_name`、`skill_version`、`allowed_tools`、`create_time`

## `ai_artifact` — AiArtifact

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`conversation_id`、`run_id`、`title`、`filename`、`format`、`mime_type`、`size_bytes`、`sha256`、`content`、`create_time`

## `ai_document_usage` — AiDocumentUsage

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`conversation_id`、`run_id`、`artifact_id`、`size_bytes`、`create_time`

## `ai_web_setting` — AiWebSetting

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`enabled`、`updated_by`、`update_time`

## `ai_web_provider` — AiWebProvider

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`code`、`enabled`、`api_key`、`options`、`update_time`

## `ai_memory` — AiMemory

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`title`、`content`、`tags`、`source`、`run_id`、`create_time`、`update_time`

## `ai_delegation` — AiDelegation

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`user_id`、`run_id`、`kind`、`target_expert_code`、`prompt`、`response`、`status`、`error`、`model`、`provider_id`、`duration_ms`、`usage`、`create_time`

## `ai_prompt_revision` — AiPromptRevision

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`key`、`version`、`action`、`content`、`content_hash`、`prev_hash`、`actor_id`、`actor_name`、`create_time`

## `ai_prompt_preference` — AiPromptPreference

- 定义：`backend/app/models/ai.py`
- 字段：`user_id`、`confirm_chat`、`system_prompt_extra`、`update_time`

## `ai_prompt_preview` — AiPromptPreview

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`preview_id`、`user_id`、`mode`、`preview_hash`、`snapshot`、`expires_at`、`used_at`、`create_time`

## `ai_report_workflow` — AiReportWorkflow

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`task_id`、`user_id`、`conversation_id`、`run_id`、`preview_id`、`status`、`stage_key`、`stage_title`、`attempts`、`lease_token`、`heartbeat_at`、`started_at`、`finished_at` …（共 25 列）

## `ai_report_stage` — AiReportStage

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`workflow_id`、`task_id`、`stage_key`、`stage_name`、`status`、`attempt`、`started_at`、`finished_at`、`duration_ms`、`provider_name`、`model`、`input_summary`、`input_ref` …（共 21 列）

## `ai_artifact_revision` — AiArtifactRevision

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`artifact_id`、`user_id`、`revision_no`、`parent_id`、`source`、`format`、`title`、`sha256`、`size_bytes`、`content`、`snapshot`、`summary`、`instruction` …（共 17 列）

## `ai_artifact_edit` — AiArtifactEdit

- 定义：`backend/app/models/ai.py`
- 字段：`id`、`artifact_id`、`user_id`、`instruction`、`reply`、`revision_id`、`provider_name`、`model`、`create_time`

## `ai_knowledge_source` — AiKnowledgeSource

- 定义：`backend/app/models/ai_knowledge.py`
- 字段：`id`、`doc_id`、`owner_id`、`kind`、`format`、`title`、`file_name`、`source_url`、`mime`、`fetched_at`、`parse_status`、`parse_error`、`notice`、`content_hash` …（共 22 列）

## `ai_knowledge_chunk` — AiKnowledgeChunk

- 定义：`backend/app/models/ai_knowledge.py`
- 字段：`id`、`source_id`、`doc_id`、`chunk_index`、`page`、`line_start`、`line_end`、`heading`、`text`、`char_count`、`token_estimate`、`created_at`

## `ai_knowledge_retrieval_log` — AiKnowledgeRetrievalLog

- 定义：`backend/app/models/ai_knowledge.py`
- 字段：`id`、`user_id`、`doc_id`、`source_id`、`query`、`hit_count`、`duration_ms`、`created_at`

## `ai_lab_gateway_snapshot` — AiLabGatewaySnapshot

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`online`、`state`、`reason`、`snapshot_json`、`schema_json`、`last_attempt_at`、`last_online_at`、`updated_at`

## `ai_lab_preset` — AiLabPreset

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`name`、`description`、`model`、`system_prompt`、`prompt_template`、`params_json`、`created_at`、`updated_at`

## `ai_lab_run` — AiLabRun

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`mode`、`group_key`、`label`、`preset_id`、`model`、`system_prompt`、`user_prompt`、`params_json`、`request_json`、`status`、`finish_reason`、`answer` …（共 25 列）

## `ai_lab_comparison` — AiLabComparison

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`group_key`、`name`、`model`、`prompt`、`system_prompt`、`status`、`winner_run_id`、`created_at`、`updated_at`

## `ai_lab_dataset` — AiLabDataset

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`name`、`description`、`format`、`latest_version`、`created_at`、`updated_at`

## `ai_lab_dataset_version` — AiLabDatasetVersion

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`dataset_id`、`version`、`status`、`item_count`、`total_chars`、`token_estimate`、`warnings_json`、`stats_json`、`items_json`、`content_hash`、`created_at`

## `ai_lab_training_recipe` — AiLabTrainingRecipe

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`name`、`base_model`、`method`、`dataset_id`、`dataset_version`、`params_json`、`status`、`notes`、`created_at`、`updated_at`

## `ai_lab_training_job` — AiLabTrainingJob

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`recipe_id`、`dataset_id`、`dataset_version`、`status`、`attempts`、`blocked_reason`、`error`、`logs_json`、`metrics_json`、`progress_json`、`checkpoint_path`、`checkpoint_sha256` …（共 20 列）

## `ai_lab_adapter` — AiLabAdapter

- 定义：`backend/app/models/ai_lab.py`
- 字段：`id`、`user_id`、`name`、`training_job_id`、`base_model`、`status`、`checkpoint_path`、`checkpoint_sha256`、`metrics_json`、`is_active`、`created_at`、`published_at`、`rolled_back_at`

## `ai_learning_progress` — AiLearningProgress

- 定义：`backend/app/models/ai_learning.py`
- 字段：`id`、`user_id`、`lesson_id`、`status`、`note`、`favorite`、`quiz_best`、`quiz_attempts`、`last_viewed_at`、`completed_at`、`created_at`、`updated_at`

## `ai_learning_quiz_attempt` — AiLearningQuizAttempt

- 定义：`backend/app/models/ai_learning.py`
- 字段：`id`、`user_id`、`lesson_id`、`answers_json`、`result_json`、`score`、`total`、`passed`、`created_at`

## `ai_learning_revision` — AiLearningRevision

- 定义：`backend/app/models/ai_learning.py`
- 字段：`id`、`target_type`、`target_id`、`version`、`title`、`summary`、`content`、`tags`、`category`、`sources_json`、`change_summary`、`generated_by`、`provider_name`、`model` …（共 17 列）

## `ai_model_board_check` — AiModelBoardCheck

- 定义：`backend/app/models/ai_learning.py`
- 字段：`id`、`checked_at`、`requested_by`、`provider_code`、`query`、`ok`、`result_count`、`note`、`results_json`

## `ai_mcp_integration_token` — AiMcpIntegrationToken

- 定义：`backend/app/models/ai_octop.py`
- 字段：`id`、`name`、`token_hash`、`token_hint`、`token_cipher`、`user_id`、`scopes`、`enabled`、`last_used_at`、`revoked_at`、`created_by`、`create_time`、`update_time`

## `ai_octop_link` — AiOctopLink

- 定义：`backend/app/models/ai_octop.py`
- 字段：`id`、`kind`、`local_key`、`remote_id`、`remote_name`、`local_hash`、`status`、`error`、`details`、`last_synced_at`、`create_time`、`update_time`

## `ai_octop_sync_state` — AiOctopSyncState

- 定义：`backend/app/models/ai_octop.py`
- 字段：`id`、`status`、`message`、`last_attempt_at`、`last_success_at`、`summary`、`connector_verification`、`update_time`

## `ai_view_preference` — AiViewPreference

- 定义：`backend/app/models/ai_view.py`
- 字段：`id`、`user_id`、`page`、`prefs`、`history`、`update_time`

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

## `biz_screen_revision` — BizScreenRevision

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`screen_id`、`version`、`name`、`kind`、`conn_id`、`spec`、`width`、`height`、`status`、`sort_order`、`remark`、`source`、`summary` …（共 16 列）

## `ai_screen_draft` — AiScreenDraft

- 定义：`backend/app/models/biz.py`
- 字段：`id`、`draft_id`、`screen_id`、`user_id`、`base_version`、`instruction`、`summary`、`provider_id`、`provider_name`、`model`、`preview_id`、`preview_hash`、`base_spec_hash`、`candidate_spec` …（共 26 列）

## `sys_department` — Department

- 定义：`backend/app/models/department.py`
- 字段：`id`、`dept_name`、`dept_code`、`parent_id`、`dept_level`、`dept_desc`、`manager_id`、`sort_order`、`status`、`create_time`、`update_time`

## `sys_host` — ManagedHost

- 定义：`backend/app/models/host.py`
- 字段：`id`、`name`、`host`、`port`、`username`、`os_type`、`auth_type`、`password_enc`、`key_enc`、`remark`、`enabled`、`last_status`、`last_check_at`、`last_message` …（共 16 列）

## `sys_host_command_log` — HostCommandLog

- 定义：`backend/app/models/host.py`
- 字段：`id`、`host_id`、`username`、`command`、`output`、`exit_code`、`duration_ms`、`created_at`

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

## `plan_ai_draft` — PlanAiDraft

- 定义：`backend/app/models/plan_ai.py`
- 字段：`id`、`user_id`、`kind`、`year`、`source_year`、`provider_id`、`provider_name`、`model`、`status`、`items_json`、`before_json`、`applied_json`、`digest_json`、`warnings_json` …（共 20 列）

## `project_info` — ProjectInfo

- 定义：`backend/app/models/project.py`
- 字段：`id`、`project_name`、`project_code`、`description`、`local_path`、`online_url`、`svn_url`、`git_url`、`node_version`、`python_version`、`java_version`、`database_type`、`leader_id`、`team_members` …（共 22 列）

## `project_statistic` — ProjectStatistic

- 定义：`backend/app/models/project.py`
- 字段：`id`、`project_id`、`leader_name`、`total_hours`、`develop_cycle`、`bug_count`、`feature_count`、`requirement_count`、`project_status`、`delivery_quality`、`satisfaction_score`、`risk_level`、`last_update_date`、`create_time` …（共 15 列）

## `project_doc_setting` — ProjectDocSetting

- 定义：`backend/app/models/project_intake.py`
- 字段：`id`、`project_id`、`allowed_extensions`、`required_doc_types`、`required_info_fields`、`max_file_bytes`、`updated_by`、`create_time`、`update_time`

## `project_delivery_link` — ProjectDeliveryLink

- 定义：`backend/app/models/project_intake.py`
- 字段：`id`、`project_id`、`name`、`token_hash`、`token_hint`、`enabled`、`created_by`、`created_by_name`、`last_used_at`、`revoked_at`、`create_time`、`update_time`

## `project_intake` — ProjectIntake

- 定义：`backend/app/models/project_intake.py`
- 字段：`id`、`project_id`、`link_id`、`kind`、`status`、`title`、`summary`、`client_request_id`、`payload`、`decision_note`、`decided_by`、`decided_at`、`result_document_id`、`result_version_id` …（共 17 列）

## `project_document` — ProjectDocument

- 定义：`backend/app/models/project_intake.py`
- 字段：`id`、`project_id`、`title`、`doc_type`、`current_version`、`created_by`、`updated_by`、`create_time`、`update_time`

## `project_document_version` — ProjectDocumentVersion

- 定义：`backend/app/models/project_intake.py`
- 字段：`id`、`document_id`、`version_no`、`filename`、`stored_name`、`size_bytes`、`sha256`、`mime`、`content_text`、`change_note`、`source_link_id`、`intake_id`、`created_by`、`create_time`

## `project_info_revision` — ProjectInfoRevision

- 定义：`backend/app/models/project_intake.py`
- 字段：`id`、`project_id`、`intake_id`、`changes`、`before`、`after`、`before_effective`、`after_effective`、`status`、`created_by`、`create_time`、`rolled_back_by`、`rolled_back_at`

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
