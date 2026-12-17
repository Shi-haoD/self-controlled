<script lang="ts" setup>
import { ref } from 'vue';

import { CARD_CLASS } from '../utils';

const sections = [
  {
    key: 'basics',
    title: '一、本地大模型是什么',
    points: [
      '本地大模型是运行在你自己的显卡或 CPU 上的权重文件（常见格式 .gguf），推理过程不依赖外部云服务。',
      '本系统通过 llama.cpp 兼容的推理引擎加载模型，再由本地 AI 网关统一提供 OpenAI 兼容接口（/v1/chat/completions、/v1/models）。',
      '模型文件越大、量化精度越高，通常效果越好，但占用显存也越多。4GB 显存建议使用 3B～4B 的 Q4 量化模型，8GB 以上可尝试 7B～8B。',
      '上下文长度（context）决定一次能"记住"多少 token。上下文越大占用显存越多，需要在效果和显存之间权衡。',
    ],
  },
  {
    key: 'prompt',
    title: '二、提示词（Prompt）基础',
    points: [
      '明确角色：告诉模型它是谁，例如"你是一名资深后端工程师"。',
      '说清任务与约束：输入是什么、输出格式是什么、有哪些限制（长度、语言、禁止事项）。',
      '提供示例：对于格式要求严格的场景，给 1～2 个输入输出示例能显著提升稳定性。',
      '分步骤思考：复杂问题可要求模型"先列要点，再给结论"，或使用思考模式（think）让模型先推理再回答。',
      '多轮对话会携带历史消息，历史越长消耗的 token 越多；无关话题建议新建会话。',
    ],
  },
  {
    key: 'params',
    title: '三、常用推理参数',
    points: [
      'temperature（温度）：越低越稳定、保守，适合代码/事实问答；越高越发散，适合创意写作。常用 0.2～0.8。',
      'top_p：核采样阈值，和温度配合使用，常用 0.9～0.95。',
      'max_tokens：单次回复的最大长度，过小会导致回答被截断（finish_reason=length）。',
      'repeat_penalty：重复惩罚，偏高可减少重复啰嗦，过高会让语言不自然。',
      '这些参数可在"模型信息"页保存，保存后需重启引擎生效。',
    ],
  },
  {
    key: 'context',
    title: '四、上下文与 Token',
    points: [
      'Token 是模型处理文本的基本单位，中文大致 1 个字 ≈ 1～2 个 token，英文 1 个单词 ≈ 1.3 个 token。',
      '一次请求的 token = 系统提示词 + 历史消息 + 本次输入 + 模型输出，全部受上下文长度限制。',
      '对话页顶部的上下文进度条是估算值；接近上限时模型会遗忘早期内容，应清空或新建会话。',
      'RAG（检索增强生成）：把文档切片、向量化后在提问时检索相关片段拼进提示词，让模型基于你的资料回答。',
    ],
  },
  {
    key: 'agent',
    title: '五、从对话到智能体（Agent）',
    points: [
      '工具调用：模型输出结构化调用意图，由程序执行（查数据库、调接口、读写文件）再把结果回填给模型。',
      'ReAct 循环：思考 → 行动 → 观察 → 再思考，直到得出最终答案。需要设置最大轮数防止死循环。',
      '工作流 vs 智能体：流程固定的任务优先用工作流（可靠、可控），开放探索型任务再用智能体。',
      '安全边界：工具执行要做权限校验、参数校验和超时控制，危险操作（删除、支付、发布）需要人工确认。',
    ],
  },
  {
    key: 'security',
    title: '六、安全与隐私',
    points: [
      '本地推理的数据默认不离开本机，但对话会被网关保存在本地会话文件中，敏感信息请谨慎输入。',
      'API 密钥具备余额与权限范围（chat / models / usage / ops），按最小权限原则分配，不要写进前端代码。',
      '嵌入令牌等同管理员权限，只应保存在服务端，不得泄露给第三方页面。',
      '公网暴露网关时建议配合 HTTPS 与访问限流，并定期检查请求日志中的异常调用。',
    ],
  },
  {
    key: 'faq',
    title: '七、常见问题',
    points: [
      '回答总是截断：调大 max_tokens，或检查上下文是否已满。',
      '回答很慢：确认模型是否在 GPU 上运行（GPU 层数），关闭不必要的长上下文，减少输出长度。',
      '模型答非所问：降低 temperature，精简提示词，把关键要求放在问题后面重复一次。',
      '切换模型后接口报错：切换模型需要重启引擎，等待约 10 秒后再试。',
      '显存不足：换更小的量化模型，降低上下文长度或 GPU 层数。',
    ],
  },
];

const open = ref<string[]>(['basics']);
</script>

<template>
  <div class="h-full overflow-y-auto p-4">
    <div class="mb-3">
      <div class="text-lg font-semibold">AI 学习与使用</div>
      <div class="text-xs text-gray-400">本地大模型、提示词、参数与智能体的入门知识</div>
    </div>

    <div :class="CARD_CLASS" class="mb-3">
      <div class="flex flex-wrap gap-2">
        <el-button v-for="s in sections" :key="s.key" size="small" @click="open = [s.key]">{{ s.title }}</el-button>
      </div>
    </div>

    <el-collapse v-model="open">
      <el-collapse-item v-for="(s, i) in sections" :key="s.key" :name="s.key">
        <template #title>
          <span class="font-medium">{{ s.title }}</span>
        </template>
        <ul class="space-y-2 pl-4 text-sm leading-relaxed">
          <li v-for="(p, j) in s.points" :key="j" class="list-disc text-gray-700 dark:text-gray-300">{{ p }}</li>
        </ul>
      </el-collapse-item>
    </el-collapse>
  </div>
</template>
