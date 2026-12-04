-- ============================================================
-- 2026-12-04 工作台账：新增「创建人」字段（用于越权判断）
--
-- 背景：biz_ledger 之前是共享实体，任何有权限的人都能改任意记录。
--       新增 created_by 后，非管理员只能操作自己创建的记录；
--       created_by 为 NULL 的历史数据仍按「共享」放行（见 biz._can_operate）。
--
-- ⚠️ 下面的 UPDATE 会把历史记录统一回填为 admin（id=1）。
--    这样非管理员将无法再编辑历史台账，只保留 admin 可改。
--    如果希望历史数据继续对所有人可编辑，请跳过 UPDATE 语句。
-- ============================================================

ALTER TABLE biz_ledger ADD COLUMN IF NOT EXISTS created_by integer;
ALTER TABLE biz_ledger ADD COLUMN IF NOT EXISTS created_by_name varchar(50);

UPDATE biz_ledger SET created_by = 1, created_by_name = '系统管理员' WHERE created_by IS NULL;

COMMENT ON COLUMN biz_ledger.created_by IS '创建人ID';
COMMENT ON COLUMN biz_ledger.created_by_name IS '创建人';
