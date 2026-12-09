/**
 * 模型目录缓存（服务商 × 模型列表）—— 单独放一个模块，
 * 因为 <script setup> 里不能 export 函数。
 */
export const MODEL_CACHE_KEY = 'ai-model-catalog-v2';

/** API Key 管理里改了默认模型/模型名后调用，避免 5 分钟内还命中旧列表 */
export function clearModelCatalogCache() {
  try {
    localStorage.removeItem(MODEL_CACHE_KEY);
  } catch {
    /* ignore */
  }
}
