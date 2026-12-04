-- 项目信息 / 项目链接的 svn_url 可能包含多个工作副本（多行、含中文路径），
-- varchar(255) 会被截断甚至写入失败，统一放宽到 800。
-- 已在新旧库都执行过；重复执行安全（TYPE 变更幂等）。

ALTER TABLE biz_project_info ALTER COLUMN svn_url TYPE varchar(800);

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM information_schema.columns
        WHERE table_name = 'biz_proj_link' AND column_name = 'svn_url'
    ) THEN
        ALTER TABLE biz_proj_link ALTER COLUMN svn_url TYPE varchar(800);
    END IF;
END $$;
