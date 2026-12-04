-- 2026-12-04: ai_provider 增加模型列表缓存（用于「拉模型」后下拉可选）
ALTER TABLE ai_provider ADD COLUMN IF NOT EXISTS models_json TEXT;
COMMENT ON COLUMN ai_provider.models_json IS '最近一次拉取到的可用模型列表 JSON';
