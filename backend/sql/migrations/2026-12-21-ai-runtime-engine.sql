-- 2026-12-21: Phase B octop-harness runtime metadata on ai_run.
-- Additive + re-entrant. Run BEFORE deploying the backend that reads these columns:
--   psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f backend/sql/migrations/2026-12-21-ai-runtime-engine.sql
--   (or: docker compose exec -T backend sh -c 'psql "$DATABASE_URL" -v ON_ERROR_STOP=1 -f /app/sql/migrations/2026-12-21-ai-runtime-engine.sql')
ALTER TABLE ai_run ADD COLUMN IF NOT EXISTS engine VARCHAR(30);
ALTER TABLE ai_run ADD COLUMN IF NOT EXISTS engine_version VARCHAR(40);
ALTER TABLE ai_run ADD COLUMN IF NOT EXISTS trace_id VARCHAR(64);
UPDATE ai_run SET engine = 'legacy' WHERE engine IS NULL;
COMMENT ON COLUMN ai_run.engine IS 'Agent 内核：legacy | octop-harness';
COMMENT ON COLUMN ai_run.engine_version IS 'Agent 内核版本（octop-harness 为锁定版本号）';
COMMENT ON COLUMN ai_run.trace_id IS '运行 traceId，与 run_start SSE 事件一致';
