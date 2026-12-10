import { requestClient } from '#/api/request';

export interface McpToolArg {
  name: string;
  type: string;
  required?: boolean;
  desc?: string;
}

export interface McpTool {
  name: string;
  title: string;
  desc: string;
  kind: 'read' | 'gated' | 'disabled' | string;
  args: McpToolArg[];
  example: Record<string, any>;
}

export interface SkillFile {
  path: string;
  name: string;
  size: number;
  updated: string;
}

export const aiToolsApi = {
  /** MCP 工具清单 */
  tools() {
    return requestClient.get('/report/ai-tools/mcp/tools');
  },
  /** 站内调用 MCP 工具 */
  call(name: string, args: Record<string, any>) {
    return requestClient.post('/report/ai-tools/mcp/call', { name, args });
  },
  /** 站内调用审计 */
  calls(limit = 30) {
    return requestClient.get('/report/ai-tools/mcp/calls', { params: { limit } });
  },
  /** Skill 文档清单 */
  skills() {
    return requestClient.get('/report/ai-tools/skills');
  },
  /** Skill 文档内容 */
  skillContent(path: string) {
    return requestClient.get('/report/ai-tools/skills/content', { params: { path } });
  },
  /** Skill 与 MCP 工具一致性校验 */
  skillCheck() {
    return requestClient.get('/report/ai-tools/skills/check');
  },
};
