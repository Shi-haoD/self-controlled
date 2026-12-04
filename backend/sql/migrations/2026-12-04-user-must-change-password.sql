-- ============================================================
-- 2026-12-04 用户：新增「首次登录需修改密码」标记
--
-- 背景：管理员新建用户、管理员重置密码后，下发的都是临时密码，
--       必须强制用户登录后立即改密，避免长期使用弱口令/临时口令。
--
-- 使用方式：
--   1) 应用启动前手工执行本文件，或
--   2) 直接启动后端（models 已在 Base.metadata 中声明该列，
--      create_all 只补缺失表，不会改已存在的表，因此生产环境务必执行本迁移）
--
-- 说明：DEFAULT false，历史用户不会被强制改密；
--       只有「管理员新建的非 admin 用户」与「被重置密码的用户」为 true。
--       如需让存量普通用户也强制改密一次，可手工执行（可选，默认注释掉）：
--       -- UPDATE sys_user SET must_change_password = true WHERE role_id <> 1 AND username <> 'admin';
-- ============================================================

ALTER TABLE sys_user ADD COLUMN IF NOT EXISTS must_change_password boolean DEFAULT false;

COMMENT ON COLUMN sys_user.must_change_password IS '首次登录需改密';
