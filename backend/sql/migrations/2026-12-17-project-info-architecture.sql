-- 2026-12-17: 项目信息知识库新增「项目架构」自定义字段（JSON 数组：[{label,value}]）
ALTER TABLE biz_project_info ADD COLUMN IF NOT EXISTS architecture TEXT;
COMMENT ON COLUMN biz_project_info.architecture IS '项目架构 JSON 数组：[{label,value}]';