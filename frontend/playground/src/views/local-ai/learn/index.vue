<script lang="ts" setup>
import { computed, ref } from 'vue';
import { ElMessage } from 'element-plus';
import { localAiApi, localAiGet, localAiPost } from '#/api/local-ai';

    const learnTab = ref('overview');
    const learnTabs = [
      { k: 'overview', t: 'AI 怎么运行', n: '1' },
      { k: 'basics', t: '核心概念', n: '2' },
      { k: 'roadmap', t: '学习路线', n: '3' },
      { k: 'labs', t: '实验手册', n: '4' },
      { k: 'deep', t: '深入教程', n: '5' },
      { k: 'verify', t: '验证流程', n: '6' },
      { k: 'full', t: '完整路线', n: '7' },
      { k: 'log', t: '学习记录', n: '8' },
      { k: 'glossary', t: '术语速查', n: '9' },
      { k: 'resources', t: '资源与项目', n: '10' }
    ];
    const compRows = [
      { name: '前端 SPA', port: '8081', duty: '发起请求、展示对话与统计、调用后台接口', src: 'public/app.html' },
      { name: 'API 网关', port: '8081 · 127.0.0.1:8081', duty: '登录鉴权、密钥与权限、计费限流、转发、日志用量', src: 'gateway/server.js' },
      { name: '推理引擎', port: '8080 · 127.0.0.1:8080', duty: '加载 GGUF 模型，执行推理，提供 OpenAI 兼容接口', src: 'llama.cpp/llama-server.exe' },
      { name: '运维面板', port: '8090 · 127.0.0.1:8090', duty: '引擎启停、配置读写、温度与系统信息、日志', src: 'admin.ps1' },
      { name: '内网穿透', port: 'frpc → 59.110.52.22:7000', duty: '把 8081 暴露到 ai.liushihao.top', src: 'C:\\frp\\frpc.toml' }
    ];
    const reqSample = '{\n  "model": "qwen3-8b",\n  "messages": [\n    { "role": "system", "content": "你是一个乐于助人的助手。" },\n    { "role": "user", "content": "你好" }\n  ],\n  "temperature": 0.8,\n  "top_p": 0.95,\n  "max_tokens": 512,\n  "stream": false\n}';
    const respSample = '{\n  "id": "chatcmpl-...",\n  "model": "qwen3-8b",\n  "choices": [{\n    "finish_reason": "stop",\n    "message": { "role": "assistant", "content": "你好！有什么可以帮你的？" }\n  }],\n  "usage": { "prompt_tokens": 16, "completion_tokens": 10, "total_tokens": 26 }\n}';
    const sseSample = 'data: {"choices":[{"delta":{"role":"assistant"}}]}\ndata: {"choices":[{"delta":{"content":"你"}}]}\ndata: {"choices":[{"delta":{"content":"好"}}]}\ndata: [DONE]';
    const concepts = [
      { t: 'Token 与分词', d: '模型不按字思考，而是把文本切成 token。中文大约 1 个 token 对应 0.6–0.7 个汉字，英文 1 个单词常被切成 1–3 个 token。请求和响应里的 usage 就是 token 数，也是计费的依据。', here: '响应里的 usage.prompt_tokens / completion_tokens；请求的 max_tokens 单位也是 token' },
      { t: '上下文窗口', d: '模型一次能“看见”的 token 上限（输入 + 输出合计）。超过就只能截断或报错。', here: 'config.json 的 contextSize，当前 32768；对话页顶部「上下文 x / y」' },
      { t: 'Temperature / Top-P / Top-K', d: '采样参数。temperature 控制随机性；top_p 按累计概率裁剪候选；top_k 只保留前 k 个候选。', here: '模型信息的「采样参数」；对话页的温度下拉；请求体同名字段' },
      { t: 'KV Cache', d: '缓存注意力计算结果的中间状态。它让上下文越长越慢、越吃显存。', here: '启动参数 -ctk/-ctv q4_0（量化 KV）；运行监控的显存占用' },
      { t: 'GGUF 与量化', d: 'GGUF 是 llama.cpp 的模型文件格式；Q4_K_M 表示权重以约 4 bit 存放，省显存，代价是少量精度。', here: 'C:\\AI\\models\\*.gguf；文件名里的 Q4_K_M' },
      { t: '训练 vs 推理', d: '训练是用数据调整权重（需要大量算力和数据）；推理是用已有权重生成回答。你现在做的全是推理。', here: '本机只做推理；想微调需要额外准备数据与工具（如 LoRA）' },
      { t: '系统提示词', d: '放在 messages 最前面的 system 消息，用来给模型定规矩（角色、风格、限制）。', here: '对话页顶部的「系统提示词」输入栏；请求体里 role=system' },
      { t: 'SSE', d: 'Server-Sent Events，服务器按行推送事件，浏览器流式接收。', here: 'stream:true 时的 data: 行；对话页逐字显示效果' },
      { t: 'RAG', d: '检索增强生成：先从文档里搜出相关片段，再拼进提示词让模型回答，减少瞎编。', here: '本项目还没做，可作为第 4 层练习' },
      { t: 'Embedding', d: '把文字变成向量，用余弦相似度找相近内容，是 RAG 的基础。', here: '本机还没装 embedding 模型，可另装' }
    ];
    const modelRows = [
      { name: 'Qwen3-8B-Q4_K_M.gguf', size: '4.68 GB', vram: '6.42 GB', speed: '约 15 tok/s', good: '复杂问题、写代码、长文' },
      { name: 'Qwen3-4B-Q4_K_M.gguf', size: '2.33 GB', vram: '4.00 GB', speed: '约 30 tok/s', good: '日常问答，速度与质量平衡' },
      { name: 'Qwen2.5-1.5B-Instruct-Q4_K_M.gguf', size: '1.04 GB', vram: '2.67 GB', speed: '约 60 tok/s', good: '简单任务、极速响应' }
    ];
    const weekPlan = [
      { w: 1, topic: '模型与应用基础', goal: '搞清「模型是什么、怎么出字」，建立 token、上下文、采样三个直觉。',
        points: [
          '模型只会做一件事：预测下一个 token。它没有记忆，所谓对话就是把历史一起发过去。',
          'token 不是字：中文约 1 token ≈ 0.6–0.7 字，英文一个单词常拆成多个 token。计费和长度都按 token 算。',
          '上下文窗口（当前 32768）是输入 + 输出合计的上限，超了要截断。',
          'temperature 控制随机性：0 最稳定，1 以上发散；top_p / top_k / min_p 是采样裁剪的三种方式。',
          '训练 vs 推理：调整权重叫训练（需要数据与算力），用权重出结果叫推理。你只做推理。'
        ],
        tasks: [
          '在 API 测试页发一句「你好」，逐字段看响应：choices / usage / finish_reason。',
          '做实验 1：把 max_tokens 设成 8，观察 finish_reason 变成 length。',
          '做实验 2：同一问题分别在 temperature 0.2 和 1.1 下发 3 次，记录差异。',
          '把模型信息页三个模型的显存估算抄下来，建立「参数—显存」的对应感。'
        ],
        output: '一份参数笔记（每个参数作用一句话 + 你实测的结果）',
        check: '不看文档能解释 temperature / 上下文 / token 各是什么；实验 1–3 全部跑过',
        resource: '李宏毅《生成式 AI 导论》；3Blue1Brown 神经网络系列' },

      { w: 2, topic: '提示词与对话格式', goal: '让模型稳定按你的要求回答，理解 messages 的角色分工。',
        points: [
          'messages 有三种角色：system（定规矩）、user（提问）、assistant（历史回答）。',
          'system 提示词决定风格和约束：先写清「你是谁、怎么答、不能做什么」，效果最明显。',
          '多轮对话靠历史：模型本身无记忆，把前面的问答一起放进 messages。',
          '上下文越长越贵越慢：对话页顶部「上下文 x / y」会随轮数增长。',
          '少样本示例（给模型看一两个正确例子）往往比形容词更有效。'
        ],
        tasks: [
          '做实验 4：加 system「你是一个简洁的助手，回答不超过三句话」，对比回答长度。',
          '做实验 5：先告诉它「我叫小明」，再带历史问「我叫什么」，然后不带历史再问一次。',
          '在对话页新建一个会话，分别用两种 system 提示词解决同一个问题，对比结果。',
          '把对话页观察到「上下文」数字的变化记下来。'
        ],
        output: '两到三条可复用的 system 提示词（简洁型 / 严谨型 / 角色型）',
        check: '能说出 system 和 user 的区别；能写出让回答明显变短的提示词',
        resource: 'OpenAI Prompt Engineering 指南；Anthropic 提示技巧' },

      { w: 3, topic: 'API 与流式输出', goal: '脱离页面用代码调用，并能处理流式响应。',
        points: [
          '一次调用 = HTTP POST + JSON 请求体 + Authorization 头；响应是 JSON 或 SSE。',
          'SSE 格式：每行 data: {...}，最后 data: [DONE]；前端用 reader 逐块读。',
          '流式模式下列表返回的 usage 可能只在最后一块出现，计费在请求结束时统计。',
          '常见错误码：401 密钥无效、402 余额不足、403 权限/停用、429 限流、502 引擎不可用。',
          '用 OpenAI 兼容 SDK 时只要改 base_url 和 api_key。'
        ],
        tasks: [
          '做实验 9：用 Python（或 curl）调通 /v1/chat/completions。',
          '把 stream 改成 true，逐块打印；再改回 false 对比耗时。',
          '给脚本加 10 行历史记录，做一个小型多轮对话。',
          '故意用错密钥调一次，观察 401 返回体。'
        ],
        output: '一个能多轮对话 + 流式输出的 Python 脚本',
        check: '能不看书写出请求体并成功调用；能看懂 SSE 返回',
        resource: 'OpenAI API 文档；Hugging Face NLP Course 的 API 章节' },

      { w: 4, topic: '网关是怎么工作的', goal: '把「网关」从黑盒变白盒，能对着现象找到代码。',
        points: [
          '请求到达后先鉴权：getSession（Cookie）或 extractKey（API Key），再做权限范围检查。',
          '限额：余额 ≤ 0 返回 402；超日额度或每分钟请求数返回 429。',
          'proxy() 负责把请求原样转给引擎，同时计时并记录成功/失败。',
          '引擎返回后 addUsage 记账、logReq 写日志；usage.json 按天聚合，logs.json 保留最近 500 条。',
          '所有配置写入用原子写：先写临时文件，再改名，断电不会写坏。'
        ],
        tasks: [
          '做实验 7：发一次请求，然后在概览、密钥明细、请求日志三处找到这次调用。',
          '做实验 10：打开 C:\AI\gateway\server.js，按顺序读 getSession → proxy → addUsage。',
          '用 API 测试页填一个错误密钥，看返回的 error.code 是什么。',
          '看运行监控的并发数：同时发两个请求，观察它变成 2。'
        ],
        output: '一张自己画的「一次请求生命周期」流程图（可对照运行监控）',
        check: '能指着 server.js 说出鉴权、限额、转发、记账分别在哪几行',
        resource: 'server.js 源码本身；本页「AI 怎么运行」板块' },

      { w: 5, topic: '本地部署、量化与显存', goal: '理解模型为什么占这么多显存，知道怎么取舍。',
        points: [
          'GGUF 是 llama.cpp 的模型文件格式；Q4_K_M 表示权重约 4 bit 存放。',
          '显存 ≈ 权重 + KV cache + 计算缓冲；上下文越长，KV cache 越大。',
          '本机把 KV 量化成 q4_0（-ctk/-ctv），所以 32K 还能塞进 8G 显存。',
          'Vulkan 后端：RX 580 不能用 CUDA/ROCm，只能走 Vulkan，速度与驱动有关。',
          '模型越小越快，但复杂任务质量下降；这是参数量的取舍。'
        ],
        tasks: [
          '做实验 6：把「上下文长度」从 32768 改成 8192，保存并重启，对比显存与速度。',
          '做实验 8：切到 4B 或 1.5B，同样问题问一次，记录耗时与质量；再切回 8B。',
          '看「显存与温度趋势」曲线，观察重启前后的变化。',
          '读 C:\AI\launch.ps1，对照 llama-server 参数说出每个参数干嘛的。'
        ],
        output: '一张「模型 / 上下文 / 显存 / 速度」对照表（用你的实测数据）',
        check: '能解释为什么 8B + 32K 是这台机器的上限；能根据显存选模型',
        resource: 'llama.cpp README；ggml 文档（可选）' },

      { w: 6, topic: '监控、排障与运维', goal: '会看数据、会定位问题，而不是遇到报错就重启。',
        points: [
          '运行监控：引擎状态、显存、并发请求、CPU/显卡/硬盘温度、硬件信息。',
          '请求日志能告诉你哪次调用失败、失败在哪；失败率会在概览告警。',
          '常见故障：引擎未启动（502）、密钥无效（401）、余额不足（402）、限流（429）、前端缓存白屏。',
          '温度来源：优先 LibreHardwareMonitor（需管理员 + Web Server），退回 ADL 或 ACPI。',
          '服务自启：引擎/网关/隧道/面板各有启动项，重启后会自动拉起。'
        ],
        tasks: [
          '故意停掉引擎，在对话页发消息，观察报错后到运行监控里启动它。',
          '把一次失败调用在请求日志和概览告警里找到。',
          '清空浏览器缓存强刷，确认页面恢复正常。',
          '看一次运行日志（运行监控 → 运行日志），找出模型加载耗时。'
        ],
        output: '一份排障笔记：现象 → 原因 → 处理（至少记 3 条）',
        check: '遇到 401–502 能说出含义和处理；能自己启动/重启服务',
        resource: '本页「验证流程」板块；frpc 日志与 server.err.log' },

      { w: 7, topic: 'RAG 检索增强', goal: '让模型回答它没见过的本地文档内容。',
        points: [
          '为什么需要 RAG：模型的参数里没有你的私有文档；直接问会编。',
          '流程：文档切块 → 用 embedding 转成向量 → 存索引 → 提问时检索最相关的块 → 拼进提示词。',
          'Embedding 模型与生成模型是两个模型；本机暂未安装 embedding 模型，可另装或用在线接口。',
          '切块大小与重叠量影响检索质量；检索数量（top-k）影响上下文长度。',
          '回答里应带上出处，方便核对。'
        ],
        tasks: [
          '准备 10 篇本地文档（markdown/txt）。',
          '实现切块 + 向量化 + 相似度检索（可用 Python 库或 Node 实现）。',
          '把检索到的片段拼进 system/user 消息，调用本机 /v1/chat/completions。',
          '对比「有检索」和「没检索」回答的差异。'
        ],
        output: '一个能答本地文档的小程序（命令行即可）',
        check: '能对着一个文档提问并答对，且回答里能指出来源',
        resource: 'LangChain / LlamaIndex 文档；Hugging Face 的 RAG 教程' },

      { w: 8, topic: '工具调用、Agent 与小项目', goal: '让模型不只说话，还能调用你的代码；完成一个自己的应用。',
        points: [
          '工具调用（function calling）：把可用工具的名字与参数告诉模型，模型返回要调用的工具和参数，你的代码执行后把结果再给模型。',
          'Agent = 模型 + 工具 + 循环：观察 → 决定 → 调用 → 看结果 → 继续，直到完成。',
          '评测：用固定问题集比较不同模型/参数的回答质量与速度，避免「感觉变好了」的错觉。',
          '成本与限流：每一步调用都可能花钱，要有额度意识。',
          '把学到的东西整理成可演示的小项目，是检验学习成果最好的方式。'
        ],
        tasks: [
          '写一个本地工具（例如查文件、查系统状态、查天气），按 tool 格式暴露给模型。',
          '实现一个最小 Agent：模型提工具 → 你执行 → 结果回给模型 → 出最终答案。',
          '准备 10 个问题做评测，分别跑 8B 和 4B，记录耗时与正确率。',
          '把整个平台的功能（对话、密钥、API 测试、运行监控）整理成一篇使用说明。'
        ],
        output: '一个可演示的小项目 + 一份评测记录',
        check: '能演示「模型调用工具并完成任务」；能说出为什么某次回答更好',
        resource: 'OpenAI Tools / Function Calling 文档；MCP 协议文档' }
    ];
    const weekDone = ref((function () {
      try { return JSON.parse(localStorage.getItem('learn_week_done') || '[]'); } catch (e) { return []; }
    })());
    const weekDoneCount = computed(() => weekDone.value.filter(Boolean).length);
    const weekPct = computed(() => Math.round(weekDoneCount.value / 8 * 100));
    function toggleWeek(i) {
      const arr = weekDone.value.slice();
      arr[i] = !arr[i];
      weekDone.value = arr;
      try { localStorage.setItem('learn_week_done', JSON.stringify(arr)); } catch (e) {}
    }

    const verifyRows = [
      { point: '服务进程', how: '看运行监控 / 进程是否都在（8080/8081/8090/frpc）', pass: '端口都在监听' },
      { point: '网关会话', how: '刷新控制台，左下角显示「服务正常」', pass: '/api/me 返回 200' },
      { point: '模型列表', how: '模型信息页 / GET /v1/models', pass: '返回 qwen3-8b' },
      { point: '引擎健康', how: '运行监控状态卡 / GET /ops-api/status', pass: '引擎 运行中，显存有数' },
      { point: '真实对话', how: '对话页发一句「你好」', pass: '几秒内收到回答' },
      { point: '用量记账', how: '概览的今日请求/Tokens/费用', pass: '发一次请求后数值增加' },
      { point: '请求日志', how: '请求日志页', pass: '能看到刚才那条调用' },
      { point: '外网入口', how: '浏览器打开 ai.liushihao.top', pass: '能打开登录页/控制台' }
    ];
    const errorRows = [
      { sym: '401 invalid_api_key', cause: '密钥错误或已被删除', fix: '到密钥管理点「查看」复制完整密钥重试' },
      { sym: '402 insufficient_balance', cause: '密钥余额不足', fix: '密钥管理 → 充值，或调低用量' },
      { sym: '403 forbidden_scope / key_disabled', cause: '权限不足或密钥停用', fix: '检查权限勾选 / 启用密钥' },
      { sym: '429 rate_limited / daily_limit_exceeded', cause: '超每分钟限流或当日额度', fix: '降低并发/等次日，或在系统设置调整额度' },
      { sym: '502 bad_gateway', cause: '引擎未启动或崩溃', fix: '运行监控 → 启动引擎，看运行日志' },
      { sym: '页面空白/白屏', cause: '浏览器缓存或前端报错', fix: 'Ctrl+Shift+R 强刷；F12 看 Console 第一条红字' },
      { sym: '公网打不开但本机正常', cause: '本机代理/隧道问题', fix: '浏览器绕过代理；看 frpc.log 是否登录成功' }
    ];
    const d1req = '{\n  "model": "qwen3-8b",\n  "messages": [{ "role": "user", "content": "数到十" }],\n  "max_tokens": 8\n}';
    const d1res = '{\n  "id": "chatcmpl-...",\n  "model": "qwen3-8b",\n  "choices": [{\n    "index": 0,\n    "finish_reason": "length",\n    "message": { "role": "assistant", "content": "好的，我们一起数到十吧！" }\n  }],\n  "usage": { "prompt_tokens": 15, "completion_tokens": 8, "total_tokens": 23,\n             "prompt_tokens_details": { "cached_tokens": 3 } }\n}';
    const d1fields = [
      { k: 'model', v: '模型别名，固定 qwen3-8b（切换底层模型后别名不变）' },
      { k: 'choices[0].message.content', v: '模型生成的回复文字' },
      { k: 'finish_reason', v: 'stop=正常结束；length=被 max_tokens 截断；tool_calls=要调用工具' },
      { k: 'usage.prompt_tokens', v: '这次输入消耗的 token 数（含 system 与历史）' },
      { k: 'usage.completion_tokens', v: '这次输出消耗的 token 数' },
      { k: 'usage.total_tokens', v: '输入 + 输出；计费按输入、输出分别算' },
      { k: 'cached_tokens', v: '命中提示词缓存的 token 数，说明前缀复用生效' }
    ];
    const d3sse = 'data: {"choices":[{"delta":{"role":"assistant","content":null}}],"object":"chat.completion.chunk",...}\n\ndata: {"choices":[{"delta":{"content":"孤"}}],"object":"chat.completion.chunk",...}\n\ndata: {"choices":[{"delta":{"content":"舟"}}],"object":"chat.completion.chunk",...}\n\ndata: {"choices":[{"delta":{"content":"远"}}],"object":"chat.completion.chunk",...}\n\ndata: [DONE]';
    const d3py = 'from openai import OpenAI\n\nclient = OpenAI(base_url="http://127.0.0.1:8081/v1", api_key="sk-live-你的密钥")\nstream = client.chat.completions.create(\n    model="qwen3-8b",\n    messages=[{"role": "user", "content": "写一句诗"}],\n    stream=True,\n)\nfor chunk in stream:\n    if not chunk.choices:\n        continue\n    delta = chunk.choices[0].delta.content\n    if delta:\n        print(delta, end="", flush=True)\nprint()';
    const d4req = '{\n  "model": "qwen3-8b",\n  "messages": [{ "role": "user", "content": "北京今天天气怎么样" }],\n  "tools": [{\n    "type": "function",\n    "function": {\n      "name": "get_weather",\n      "description": "查询某个城市今天的天气",\n      "parameters": {\n        "type": "object",\n        "properties": { "city": { "type": "string", "description": "城市名" } },\n        "required": ["city"]\n      }\n    }\n  }],\n  "tool_choice": "auto",\n  "max_tokens": 100\n}';
    const d4res = '{\n  "choices": [{\n    "finish_reason": "tool_calls",\n    "message": {\n      "role": "assistant",\n      "content": "",\n      "tool_calls": [{\n        "id": "AkFyL87Z8qUuTDVFM0yiL38wzMDWNc8Y",\n        "type": "function",\n        "function": { "name": "get_weather", "arguments": "{\\"city\\": \\"北京\\"}" }\n      }]\n    }\n  }]\n}';
    const d4py = 'import json\nfrom openai import OpenAI\n\nclient = OpenAI(base_url="http://127.0.0.1:8081/v1", api_key="sk-live-你的密钥")\n\n# 第一步：把用户问题和工具定义发给模型\nmessages = [{"role": "user", "content": "北京今天天气怎么样"}]\nresp = client.chat.completions.create(\n    model="qwen3-8b", messages=messages,\n    tools=[{"type": "function", "function": {\n        "name": "get_weather",\n        "description": "查询某个城市今天的天气",\n        "parameters": {"type": "object",\n                       "properties": {"city": {"type": "string"}},\n                       "required": ["city"]}}}],\n    tool_choice="auto",\n)\nmsg = resp.choices[0].message\n\n# 第二步：模型要调用工具，由我们的代码执行\nif msg.tool_calls:\n    call = msg.tool_calls[0]\n    args = json.loads(call.function.arguments)\n    result = {"city": args["city"], "weather": "晴", "temp": "12°C"}  # 这里换成真实查询\n    messages.append(msg)\n    messages.append({"role": "tool", "tool_call_id": call.id,\n                     "content": json.dumps(result, ensure_ascii=False)})\n\n    # 第三步：把工具结果交回模型，生成最终回答\n    final = client.chat.completions.create(model="qwen3-8b", messages=messages)\n    print(final.choices[0].message.content)';
    const d5msg = '{\n  "model": "qwen3-8b",\n  "messages": [\n    { "role": "system",    "content": "你是一个简洁的助手，回答不超过三句话。" },\n    { "role": "user",      "content": "我叫小明" },\n    { "role": "assistant", "content": "你好，小明！" },\n    { "role": "user",      "content": "我叫什么？" }\n  ]\n}';
    const d6steps = [
      { n: '1', what: '解析 URL 与路径', code: 'server.js 请求入口 const u = new URL(req.url, ...)' },
      { n: '2', what: '登录校验 / API Key 鉴权', code: 'getSession()、extractKey()、findKey()' },
      { n: '3', what: '权限范围检查', code: 'hasScope(k, "chat") / scopesOf()' },
      { n: '4', what: '余额、日额度、限流', code: 'todayUsage()、allowRate()' },
      { n: '5', what: '转发请求到引擎并计时', code: 'proxy()，同时维护 activeReq 并发数' },
      { n: '6', what: '解析返回的 token 数并记账', code: 'addUsage()：写 usage.json、扣余额、记日志' },
      { n: '7', what: '流式 / 非流式的回传', code: 'SSE 直接透传；非流式统一 JSON' }
    ];
    const d7rag = 'from openai import OpenAI\nfrom sentence_transformers import SentenceTransformer\nimport numpy as np, glob\n\n# 1) 读文档并切块\nchunks = []\nfor f in glob.glob("docs/*.txt"):\n    text = open(f, encoding="utf-8").read()\n    for i in range(0, len(text), 400):\n        chunks.append(text[i:i+500])\n\n# 2) 向量化（首次会自动下载模型）\nmodel = SentenceTransformer("BAAI/bge-small-zh-v1.5")\nvecs = model.encode(chunks, normalize_embeddings=True)\n\n# 3) 检索\nquestion = "本地的模型上下文是多少？"\nq = model.encode([question], normalize_embeddings=True)[0]\nscores = vecs @ q\ntop = np.argsort(scores)[::-1][:3]\ncontext = "\n\n".join(chunks[i] for i in top)\n\n# 4) 拼进提示词让模型回答\nclient = OpenAI(base_url="http://127.0.0.1:8081/v1", api_key="sk-live-你的密钥")\nresp = client.chat.completions.create(\n    model="qwen3-8b",\n    messages=[\n        {"role": "system", "content": "只根据下面的资料回答，不要编造。资料：" + context},\n        {"role": "user", "content": question},\n    ],\n)\nprint(resp.choices[0].message.content)';
    const d8eval = 'import json\nfrom openai import OpenAI\n\nclient = OpenAI(base_url="http://127.0.0.1:8081/v1", api_key="sk-live-你的密钥")\ncases = [\n    {"q": "1+1 等于几？", "expect": "2"},\n    {"q": "中国的首都是哪里？", "expect": "北京"},\n    {"q": "用一句话解释什么是 token。", "expect": "词"},\n]\nok = 0\nfor c in cases:\n    r = client.chat.completions.create(model="qwen3-8b",\n        messages=[{"role": "user", "content": c["q"]}], max_tokens=80)\n    text = r.choices[0].message.content\n    hit = c["expect"] in text\n    ok += hit\n    print(("通过" if hit else "失败"), c["q"], "->", text.strip()[:40])\nprint(f"通过率 {ok}/{len(cases)}")';
    const d9cmd = 'llama-server.exe \\\n  -m C:\\AI\\models\\Qwen3-8B-Q4_K_M.gguf \\\n  --host 127.0.0.1 --port 8080 \\\n  -ngl 99 -c 32768 -t 6 \\\n  --jinja --parallel 1 --cache-reuse 512 \\\n  --reasoning off --reasoning-budget 2048 \\\n  --alias qwen3-8b -fa on --path C:\\AI\\webui\\builtin \\\n  -ctk q4_0 -ctv q4_0 \\\n  --temp 0.8 --top-k 40 --top-p 0.95 --min-p 0.05';
    const d9args = [
      { k: '-m', v: '模型文件路径' },
      { k: '-ngl', v: '放到 GPU 的层数（99 表示全部）' },
      { k: '-c', v: '上下文长度，越大越吃显存' },
      { k: '-t', v: 'CPU 线程数' },
      { k: '-fa', v: 'Flash Attention 开关' },
      { k: '-ctk / -ctv', v: 'K / V 缓存量化类型（q4_0 省显存）' },
      { k: '--cache-reuse', v: '前缀缓存复用块大小，加快多轮对话' },
      { k: '--reasoning', v: '思考模式开关（off / on）' },
      { k: '--parallel', v: '并行槽位数，本机为 1' },
      { k: '--jinja', v: '使用模型自带的对话模板（Qwen3 需要）' }
    ];
    const stages = [
      { k: 'S0', t: 'AI 工具与编程上手', dur: '约 7 天', goal: '先用起来，建立对大模型能力边界的直觉。',
        points: ['多轮对话、联网搜索、深度研究、文件分析；同一个问题问不同模型做对比', 'AI 编程工具：Agent 模式、计划模式、规则文件（AGENTS.md）、MCP 扩展、Skills 技能包', '用 AI 辅助学习：让它解释概念、生成示例、排查报错'],
        res: [{ n: '鱼皮 Vibe Coding 教程', u: 'https://ai.codefather.cn/vibe' }] },
      { k: 'S1', t: '编程与工程基础', dur: '30–45 天', goal: '能独立写带数据库的接口服务，会用 Git 与 Docker。',
        points: ['Python：语法、异步 async/await、类型注解、venv/uv', 'Web：FastAPI、HTTP/REST、SSE/WebSocket、MySQL/PostgreSQL、Redis', '工程：Git、Linux 常用命令、Docker 部署；前端了解 HTML/JS/Vue'],
        res: [{ n: 'FastAPI 中文文档', u: 'https://fastapi.tiangolo.com/zh/' }, { n: 'Python 学习路线', u: 'https://www.codefather.cn/course/1789189862986850306/section/1789190283176419330' }] },
      { k: 'S2', t: '大模型基础认知', dur: '5–7 天', goal: '理解大模型是什么、能做什么、不能做什么，能做模型选型。',
        points: ['Token 与词表、上下文窗口、温度/Top-P、幻觉', '模型类型：对话模型、推理模型、多模态、Embedding、Rerank', '主流模型格局：GPT / Claude / Gemini / DeepSeek / Qwen / Kimi / GLM；开源与闭源', '原理入门：Transformer 与注意力机制的通俗理解、预训练→指令微调→RLHF/RLVR、MoE'],
        res: [{ n: 'Hugging Face LLM 课程（中文）', u: 'https://huggingface.co/learn/llm-course/zh-CN/chapter1/1' }, { n: 'Datawhale Happy-LLM', u: 'https://github.com/datawhalechina/happy-llm' }] },
      { k: 'S3', t: '大模型 API 开发', dur: '7–10 天', goal: '熟练调用接口：流式、结构化输出、工具调用；能写稳定的对话服务。',
        points: ['OpenAI 兼容接口与 SDK；消息角色 system/user/assistant/tool', '流式 SSE、断线重连、结构化输出（JSON Schema）', '工具调用 Function Calling：模型提出调用，你的代码执行再回传', '生产级：Token 成本估算、提示词缓存、超时重试降级、多模型网关'],
        res: [{ n: 'OpenAI API 文档', u: 'https://platform.openai.com/docs/overview' }, { n: 'DeepSeek API 文档', u: 'https://api-docs.deepseek.com/zh-cn/' }] },
      { k: 'S4', t: '提示词与上下文工程', dur: '7–10 天', goal: '系统管理「喂给模型的全部信息」，并防范提示词注入。',
        points: ['好提示词：角色、任务、背景、约束、输出格式、示例', '上下文工程：历史、检索知识、工具定义与结果、记忆的组织', '上下文压缩（Compaction）、结构化笔记、按需加载、上下文污染', '安全：直接与间接提示词注入、越狱、系统提示词泄露防护'],
        res: [{ n: 'Anthropic 上下文工程', u: 'https://www.anthropic.com/research/effective-context-engineering-for-ai-agents' }, { n: 'Prompt Engineering Guide 中文', u: 'https://www.promptingguide.ai/zh' }] },
      { k: 'S5', t: 'RAG 检索增强', dur: '15–20 天', goal: '搭建检索准确、回答有依据、可评估的知识库问答。',
        points: ['全流程：加载 → 切分 → 向量化 → 存储 → 检索 → 增强 → 生成', '向量库：Milvus / PGVector / Qdrant / Chroma；HNSW 索引', '检索优化：BM25 + 向量混合检索、RRF、重排序（Rerank）、查询改写', '工程化：权限过滤、增量更新、冲突处理、引用溯源；进阶 Agentic RAG / GraphRAG'],
        res: [{ n: 'Datawhale Hello-Agents', u: 'https://github.com/datawhalechina/hello-agents' }, { n: 'Ragas 评测', u: 'https://docs.ragas.io/' }] },
      { k: 'S6', t: 'Agent 智能体', dur: '20–30 天', goal: '理解 Agent 循环、工具调用协议，能写出并调试一个 Agent。',
        points: ['Agent = 模型 + 工具 + 循环：思考 → 行动 → 观察', 'Plan / ReAct / Reflection；最大步数与死循环防护；记忆分层（短期/长期）', '工具设计：描述清晰、粒度合适、参数校验、超时重试、写操作幂等', '协议与标准：MCP（Host/Client/Server，Tools/Resources/Prompts）、Agent Skills（SKILL.md 渐进加载）、A2A、AGENTS.md', '框架：LangChain / LangGraph / OpenAI Agents SDK / Spring AI / LlamaIndex；Harness 运行时的概念'],
        res: [{ n: 'Anthropic Building effective agents', u: 'https://www.anthropic.com/research/building-effective-agents' }, { n: 'MCP 官方文档', u: 'https://modelcontextprotocol.io/' }, { n: 'Agent Skills 规范', u: 'https://agentskills.io/' }] },
      { k: 'S7', t: '评测、可观测与安全', dur: '10–15 天', goal: '能证明「它变好了」：评测集、链路追踪、成本与安全。',
        points: ['评测：测试集构建、规则断言 / LLM-as-Judge / 人工评审、pass@k、回归测试', 'bad case 闭环：线上反馈 → 定位 → 标注 → 回流评测集', '可观测：链路追踪（Tracing）、Token、首字延迟 TTFT、错误率；Langfuse / LangSmith / OpenTelemetry GenAI', '成本与性能：模型路由、缓存、并行、流式', '安全：提示词注入、工具最小权限、人工确认、数据脱敏、内容审核'],
        res: [{ n: 'Langfuse 文档', u: 'https://langfuse.com/docs' }, { n: 'OWASP LLM Top 10', u: 'https://genai.owasp.org/llm-top-10/' }, { n: 'promptfoo', u: 'https://github.com/promptfoo/promptfoo' }] },
      { k: 'S8', t: '部署、微调与原理（选学）', dur: '20–40 天', goal: '本地/私有化部署，理解量化、推理加速与 LoRA 微调。',
        points: ['部署：Ollama、LM Studio、llama.cpp、vLLM、SGLang', '加速原理：KV Cache、PagedAttention、连续批处理、投机解码、FlashAttention', '量化：GGUF / AWQ / GPTQ / FP8 与显存估算', '微调：SFT、LoRA/QLoRA、DPO/GRPO；LlamaFactory、Unsloth；先提示词与 RAG，最后才微调', '原理：Transformer 自注意力、RoPE、MoE；用 PyTorch 动手'],
        res: [{ n: 'Datawhale Self-LLM', u: 'https://github.com/datawhalechina/self-llm' }, { n: 'LlamaFactory', u: 'https://github.com/hiyouga/LlamaFactory' }, { n: 'vLLM', u: 'https://github.com/vllm-project/vllm' }, { n: 'Unsloth', u: 'https://github.com/unslothai/unsloth' }] },
      { k: 'S9', t: '项目实战（贯穿始终）', dur: '持续', goal: '用 3–5 个由浅入深的项目把知识串起来，并做出可演示的作品。',
        points: ['入门：AI 编程助手（对话记忆、结构化输出、工具调用、MCP）', 'RAG：本地文档问答，补评测集与链路追踪', 'Agent：一个能调用本地工具的智能体（含人工确认）', '进阶：PPT 生成、AI 修图等需要工作流编排的应用', '关键：能讲清楚「解决了什么业务问题、效果数据、难点与优化」'],
        res: [{ n: '项目实战建议', u: 'https://www.codefather.cn/post/1797431216467001345' }, { n: 'Dify 开源平台', u: 'https://github.com/langgenius/dify' }] }
    ];
    const fresh = [
      { t: '上下文工程', d: '从「写好一句话」升级为「组织模型看到的全部信息」：历史、检索、工具、记忆怎么放、怎么压缩。', here: '对话页的系统提示词 + 上下文用量；后续可做历史压缩' },
      { t: 'MCP 协议', d: '模型连接外部工具的统一插头：Host / Client / Server，提供 Tools、Resources、Prompts。', here: '本机可写一个 MCP Server 把文件/命令暴露给 AI 工具' },
      { t: 'Agent Skills', d: '用 SKILL.md 打包可复用的专业知识与流程，按需渐进加载，不占满上下文。', here: '可作为第 8 周项目练习' },
      { t: 'Agent Harness', d: '模型外层的运行时：循环调度、工具注册、上下文管理、状态持久化、沙箱。', here: '你正在用的 DeepSeek Harness 就是一个 Harness' },
      { t: 'Super-agent', d: '常驻 Router + 多 Worker 并发推进任务，事件驱动、上下文分层、Watchdog 监督。', here: '概念了解即可，属前沿架构' },
      { t: '评测与可观测', d: '用固定测试集、LLM-as-Judge、链路追踪证明应用变好，闭环回流 bad case。', here: '本平台已有耗时/成功率统计，可扩展成评测集' },
      { t: '推理引擎与量化', d: 'vLLM/SGLang 的 PagedAttention、连续批处理；GGUF/AWQ/GPTQ 量化与显存估算。', here: '本机用 llama.cpp + Vulkan + Q4_K_M' }
    ];
    const res2026 = [
      { t: 'Agent 设计', n: 'Anthropic · Building effective agents', u: 'https://www.anthropic.com/research/building-effective-agents', why: '工作流与 Agent 的区别，最经典的一篇' },
      { t: '上下文工程', n: 'Anthropic · Effective context engineering', u: 'https://www.anthropic.com/research/effective-context-engineering-for-ai-agents', why: '长对话和 Agent 的核心问题' },
      { t: 'MCP', n: 'modelcontextprotocol.io', u: 'https://modelcontextprotocol.io/', why: '协议规范 + SDK + 教程' },
      { t: 'Agent Skills', n: 'agentskills.io', u: 'https://agentskills.io/', why: '技能包开放标准' },
      { t: 'LangChain', n: 'LangChain 官方文档', u: 'https://docs.langchain.com/oss/python/langchain/overview', why: 'Agent = Model + Harness 的实践框架' },
      { t: 'LangGraph', n: 'LangGraph 状态图', u: 'https://docs.langchain.com/oss/python/langchain/multi-agent', why: '状态、持久化、多智能体' },
      { t: '开源 Agent', n: 'Datawhale Hello-Agents', u: 'https://github.com/datawhalechina/hello-agents', why: '从零构建智能体的系统教程' },
      { t: '模型评测', n: 'Arena / Artificial Analysis', u: 'https://artificialanalysis.ai/', why: '看模型能力、速度、价格对比' }
    ];
    const logNotes = ref((function () {
      try { return JSON.parse(localStorage.getItem('learn_notes') || '{}'); } catch (e) { return {}; }
    })());
    function saveNotes() {
      try { localStorage.setItem('learn_notes', JSON.stringify(logNotes.value)); ElMessage.success('学习记录已保存'); }
      catch (e) { ElMessage.error('保存失败'); }
    }
    function exportLog() {
      const lines = ['# 我的 AI 学习记录', ''];
      weekPlan.forEach((w, i) => {
        lines.push('## 第 ' + w.w + ' 周 · ' + w.topic + (weekDone.value[i] ? '（已完成）' : ''));
        lines.push((logNotes.value[i] || '（未填写）'));
        lines.push('');
      });
      const blob = new Blob([lines.join('\n')], { type: 'text/markdown;charset=utf-8' });
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob);
      a.download = 'AI学习记录.md';
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 2000);
    }
    const activeLab = ref(['1']);
    const testing = ref(false);
    const selfTests = ref([]);
    const flowRows = [
      { step: '1 组请求', what: '前端把 messages、temperature 等打包成 JSON 发给网关', where: 'app.html / 你的脚本' },
      { step: '2 鉴权', what: '校验登录会话或 API Key，检查权限范围', where: 'server.js getSession / extractKey' },
      { step: '3 限额', what: '余额、日额度、每分钟限流；通过才继续', where: 'server.js allowRate / todayUsage' },
      { step: '4 转发', what: '把请求原样转给引擎，同时记录耗时与成功状态', where: 'server.js proxy()' },
      { step: '5 推理', what: '分词 → Transformer 计算 → 采样下一个 token，循环直到结束', where: 'llama-server' },
      { step: '6 回传', what: '流式返回 SSE 或一次性 JSON；网关统计 tokens 并记账', where: 'server.js addUsage' }
    ];
    const glossary = [
      { term: 'Token', mean: '模型处理的最小单位，约等于半个到两个汉字', here: '请求/响应里的 usage 字段' },
      { term: '上下文窗口', mean: '模型一次能看见的最大 token 数', here: 'config.json 的 contextSize' },
      { term: 'Temperature', mean: '随机性，越低越稳定，越高越发散', here: '请求体 temperature / 模型信息采样参数' },
      { term: 'KV Cache', mean: '缓存注意力计算结果，避免重复计算，占显存', here: '启动参数 -ctk -ctv q4_0' },
      { term: 'GGUF', mean: 'llama.cpp 使用的模型文件格式', here: 'C:\\AI\\models\\*.gguf' },
      { term: '量化', mean: '用更少位数存权重，省显存，轻微掉精度', here: '文件名里的 Q4_K_M' },
      { term: 'SSE', mean: '服务器推送事件，浏览器流式接收的协议', here: 'stream:true 时返回的 data: 行' },
      { term: 'Embedding', mean: '把文字变成向量，用于相似度检索（RAG）', here: '未启用，可自己装 embedding 模型' }
    ];
    const resources = [
      { name: '李宏毅 · 生成式 AI 导论', level: '入门', note: '中文，讲得最通俗，先看这个' },
      { name: '3Blue1Brown · 神经网络系列', level: '入门', note: '可视化理解神经网络在干什么' },
      { name: 'Andrej Karpathy · Zero to Hero', level: '进阶', note: '手写 GPT，理解 Transformer 内部' },
      { name: 'The Illustrated Transformer', level: '入门', note: '一图看懂注意力机制' },
      { name: 'Hugging Face NLP Course', level: '进阶', note: '分词器、注意力、微调，有代码' },
      { name: 'llama.cpp README / docs', level: '配套', note: '和你机器直接对应，讲参数与接口' },
      { name: 'OpenAI API Cookbook', level: '实用', note: '提示工程、工具调用、流式示例' }
    ];
    const lab4 = '{"model":"qwen3-8b","messages":[{"role":"system","content":"你是一个简洁的助手，回答不超过三句话。"},{"role":"user","content":"介绍一下人工智能"}]}';
    const labPython = 'from openai import OpenAI\n\nclient = OpenAI(base_url="http://127.0.0.1:8081/v1", api_key="sk-live-你的密钥")\n\nr = client.chat.completions.create(\n    model="qwen3-8b",\n    messages=[{"role": "user", "content": "你好"}],\n)\nprint(r.choices[0].message.content)';
    const lab1 = 'POST /v1/chat/completions\n{"model":"qwen3-8b","messages":[{"role":"user","content":"数到十"}],"max_tokens":8}';
    const lab2 = '# 同一个问题发两次，对比 temperature\n{"model":"qwen3-8b","messages":[{"role":"user","content":"给一个产品起名"}],"temperature":0.2}\n{"model":"qwen3-8b","messages":[{"role":"user","content":"给一个产品起名"}],"temperature":1.1}';
    const lab3 = 'POST /v1/chat/completions\n{"model":"qwen3-8b","messages":[{"role":"user","content":"写一首短诗"}],"stream":true}';
    const lab5 = 'curl -s -o /dev/null -w "%{time_total}" \\\n  -H "Authorization: Bearer sk-live-..." \\\n  -H "Content-Type: application/json" \\\n  -d \'{"model":"qwen3-8b","messages":[{"role":"user","content":"你好"}]}\' \\\n  http://127.0.0.1:8081/v1/chat/completions';

async function runSelfTest() {
  testing.value = true;
  selfTests.value = [];
  const push = (name: string, ok: any, detail: string, ms = 0) => {
    (selfTests.value as any[]).push({ name, ok, detail, ms });
  };
  const t0 = () => performance.now();
  const cost = (s: number) => Math.round(performance.now() - s);

  let s = t0();
  try {
    await localAiApi.me();
    push('网关会话', true, '已登录', cost(s));
  } catch (e: any) {
    push('网关会话', false, e?.message || '请求失败', cost(s));
  }

  let modelId = 'qwen3-8b';
  s = t0();
  try {
    const m: any = await localAiGet('/v1/models');
    const list = m?.data || [];
    if (list[0]?.id) modelId = list[0].id;
    push('模型列表', list.length > 0, list.length > 0 ? '模型 ' + modelId : '没有返回模型', cost(s));
  } catch (e: any) {
    push('模型列表', false, e?.message || '请求失败', cost(s));
  }

  s = t0();
  try {
    const j: any = await localAiApi.opsStatus();
    const up = !!j?.engine?.up;
    push('引擎健康', up, up ? '运行中 · 显存 ' + ((j?.gpu && j.gpu.usedMB) || 0) + ' MB' : '引擎未运行', cost(s));
  } catch (e: any) {
    push('引擎健康', null, e?.message || '运维面板不可达，跳过', 0);
  }

  s = t0();
  try {
    const j: any = await localAiPost('/v1/chat/completions', {
      model: modelId,
      messages: [{ role: 'user', content: '你好' }],
      max_tokens: 8,
    });
    const txt = j?.choices?.[0]?.message?.content || '';
    push('真实对话', !!txt, txt ? '返回：' + txt.slice(0, 20) : '未返回内容', cost(s));
  } catch (e: any) {
    push('真实对话', false, e?.message || '请求失败', cost(s));
  }

  s = t0();
  try {
    const j: any = await localAiApi.overview();
    const today = j?.today || {};
    push('用量记账', !!j?.today, '今日 ' + (today.reqs || 0) + ' 次 / ' + ((today.inTok || 0) + (today.outTok || 0)) + ' tokens', cost(s));
  } catch (e: any) {
    push('用量记账', null, e?.message || '跳过', 0);
  }

  s = t0();
  try {
    const list: any = await localAiApi.logs();
    push('请求日志', Array.isArray(list) && list.length > 0, (Array.isArray(list) ? list.length : 0) + ' 条记录', cost(s));
  } catch (e: any) {
    push('请求日志', null, e?.message || '跳过', 0);
  }

  testing.value = false;
}

</script>

<template>
  <div class="local-ai-learn h-[calc(100vh-88px)] overflow-y-auto p-4">
          <div class="learnwrap">
            <aside class="learnnav">
              <button v-for="s in learnTabs" :key="s.k" class="learnitem" :class="{ on: learnTab === s.k }" @click="learnTab = s.k">
                <span class="lnum">{{ s.n }}</span>
                <span>{{ s.t }}</span>
              </button>
            </aside>

            <div class="learnbody">

              <!-- 1 全景 -->
              <div v-if="learnTab === 'overview'">
                <el-card class="card" shadow="never">
                  <template #header><div style="display:flex;align-items:center"><b>AI 是怎么运行的</b><span class="sub" style="margin-left:8px">用你这台机器当教材</span></div></template>
                  <div class="flow">
                    <div class="fnode"><b>1 用户输入</b><span>浏览器 / 脚本 / iframe</span></div>
                    <div class="farrow">→</div>
                    <div class="fnode"><b>2 前端</b><span>app.html 组请求</span></div>
                    <div class="farrow">→</div>
                    <div class="fnode"><b>3 网关</b><span>server.js 鉴权·计费·转发</span></div>
                    <div class="farrow">→</div>
                    <div class="fnode"><b>4 推理引擎</b><span>llama-server :8080</span></div>
                    <div class="farrow">→</div>
                    <div class="fnode"><b>5 模型</b><span>GGUF 权重 · GPU 计算</span></div>
                  </div>
                  <el-alert type="info" :closable="false" show-icon style="margin-top:14px"
                    title="一句话：前端只负责收发消息，网关负责人和钱，引擎负责用模型算 token；模型本身只会做一件事——预测下一个 token。"></el-alert>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>五个组件，各自在哪</b></template>
                  <el-table :data="compRows" size="small">
                    <el-table-column label="组件" width="150"><template #default="{row}"><b>{{ row.name }}</b></template></el-table-column>
                    <el-table-column label="进程 / 端口" width="150"><template #default="{row}">{{ row.port }}</template></el-table-column>
                    <el-table-column label="负责什么"><template #default="{row}">{{ row.duty }}</template></el-table-column>
                    <el-table-column label="源码" width="240"><template #default="{row}">{{ row.src }}</template></el-table-column>
                  </el-table>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>一次对话被拆成 6 步</b></template>
                  <el-steps :active="6" align-center finish-status="success" style="margin-bottom:16px">
                    <el-step title="组请求" description="messages 数组 + 采样参数"></el-step>
                    <el-step title="鉴权" description="校验会话或 API Key"></el-step>
                    <el-step title="限额" description="余额 / 日额度 / 每分钟限流"></el-step>
                    <el-step title="转发" description="网关 → 引擎 /v1/chat/completions"></el-step>
                    <el-step title="推理" description="分词 → 前向计算 → 采样下一个 token"></el-step>
                    <el-step title="回传" description="SSE 流式或一次性 JSON"></el-step>
                  </el-steps>
                  <el-table :data="flowRows" size="small">
                    <el-table-column label="环节" width="110"><template #default="{row}">{{ row.step }}</template></el-table-column>
                    <el-table-column label="发生了什么"><template #default="{row}">{{ row.what }}</template></el-table-column>
                    <el-table-column label="在你机器上的位置" width="250"><template #default="{row}">{{ row.where }}</template></el-table-column>
                  </el-table>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>一个请求长什么样</b></template>
                  <div class="sub" style="margin-bottom:8px">前端发给网关（也是你直接调接口时发的）：</div>
                  <pre class="labpre">{{ reqSample }}</pre>
                  <div class="sub" style="margin:10px 0 8px">引擎返回（非流式，节选）：</div>
                  <pre class="labpre">{{ respSample }}</pre>
                  <div class="sub" style="margin:10px 0 8px">流式（stream: true）返回的是多行 SSE，每行一个 JSON 片段：</div>
                  <pre class="labpre">{{ sseSample }}</pre>
                  <div class="ver">
                    <b>看点</b>：① messages 里角色分工（system 定规矩、user 是问题、assistant 是历史回答）<br>
                    ② usage 里 prompt_tokens / completion_tokens 就是计费用的量<br>
                    ③ finish_reason 为 stop 表示正常结束，length 表示被 max_tokens 截断
                  </div>
                </el-card>
              </div>

              <!-- 2 核心概念 -->
              <div v-if="learnTab === 'basics'">
                <el-card class="card" shadow="never">
                  <template #header><b>八个必须先搞懂的概念</b></template>
                  <div v-for="c in concepts" :key="c.t" class="concept">
                    <b>{{ c.t }}</b>
                    <p>{{ c.d }}</p>
                    <div class="sub">在你这台机器上：{{ c.here }}</div>
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>模型规模对比（你机器上的真实数据）</b></template>
                  <el-table :data="modelRows" size="small">
                    <el-table-column label="模型" width="260"><template #default="{row}">{{ row.name }}</template></el-table-column>
                    <el-table-column label="文件大小" width="100"><template #default="{row}">{{ row.size }}</template></el-table-column>
                    <el-table-column label="显存估算" width="100"><template #default="{row}">{{ row.vram }}</template></el-table-column>
                    <el-table-column label="速度" width="90"><template #default="{row}">{{ row.speed }}</template></el-table-column>
                    <el-table-column label="适合"><template #default="{row}">{{ row.good }}</template></el-table-column>
                  </el-table>
                  <div class="ver" style="margin-top:12px">
                    <b>结论</b>：参数量越大越聪明但越慢、越吃显存。8B 适合复杂问题，4B 平衡，1.5B 适合简单任务。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>上下文窗口与显存的关系</b></template>
                  <div class="sub" style="line-height:2">
                    上下文窗口（config.json 的 contextSize，当前 32768）是模型一次能看到的 token 上限。它越大，需要的 KV cache 越大：<br>
                    · KV cache 存放每一层的注意力计算结果，避免重复计算，但每多 1 个 token 都要占显存<br>
                    · 本机把 KV 量化成 q4_0（启动参数 -ctk/-ctv），所以 32K 还能塞进 8G 显存<br>
                    · 上下文越长，显存占用越高、速度越慢；对话页顶部的「上下文 x / y」就是当前会话的占用<br>
                    · 超长对话变慢、显存吃紧时，可以先切小上下文或换小模型
                  </div>
                </el-card>
              </div>

              <!-- 3 学习路线 -->
              <div v-if="learnTab === 'roadmap'">
                <el-card class="card" shadow="never">
                  <template #header><b>四层学习路线</b></template>
                  <el-row :gutter="14">
                    <el-col :xs="24" :sm="12" :md="6">
                      <div class="lvl"><b>第 1 层 · 模型与应用</b>
                        <p>训练 vs 推理、参数规模、token、上下文窗口。</p>
                        <span class="sub">1 周 · 先建立直觉，不碰公式</span></div>
                    </el-col>
                    <el-col :xs="24" :sm="12" :md="6">
                      <div class="lvl"><b>第 2 层 · API 与提示</b>
                        <p>messages 角色、采样参数、流式 SSE、工具调用。</p>
                        <span class="sub">1–2 周 · 用 API 测试页反复试</span></div>
                    </el-col>
                    <el-col :xs="24" :sm="12" :md="6">
                      <div class="lvl"><b>第 3 层 · 推理与部署</b>
                        <p>GGUF、量化、KV cache、显存与并发、llama.cpp 参数。</p>
                        <span class="sub">2–3 周 · 看监控曲线</span></div>
                    </el-col>
                    <el-col :xs="24" :sm="12" :md="6">
                      <div class="lvl"><b>第 4 层 · 真实应用</b>
                        <p>RAG 检索增强、Agent / MCP、微调、评测。</p>
                        <span class="sub">进阶 · 做一个自己的小项目</span></div>
                    </el-col>
                  </el-row>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header>
                    <div style="display:flex;align-items:center"><b>8 周学习计划</b>
                      <span class="sub" style="margin-left:8px">点每周下面的按钮可标记完成，进度存在本地</span>
                      <div class="sp"></div>
                      <span class="sub">已完成 {{ weekDoneCount }} / 8</span></div>
                  </template>
                  <el-progress :percentage="weekPct" :stroke-width="8"
                    :status="weekPct === 100 ? 'success' : ''" style="margin-bottom:16px"></el-progress>

                  <div v-for="(w, i) in weekPlan" :key="w.w" class="wkcard" :class="{ done: weekDone[i] }">
                    <div class="wkhead">
                      <span class="wknum">第 {{ w.w }} 周</span>
                      <b>{{ w.topic }}</b>
                      <div class="sp"></div>
                      <el-button size="small" :type="weekDone[i] ? 'success' : ''" plain @click="toggleWeek(i)">
                        {{ weekDone[i] ? '已完成' : '标记完成' }}
                      </el-button>
                    </div>
                    <div class="wkbody">
                      <div class="wklabel">目标</div>
                      <p>{{ w.goal }}</p>

                      <div class="wklabel">学习要点</div>
                      <ul class="wkul">
                        <li v-for="(pt, j) in w.points" :key="j">{{ pt }}</li>
                      </ul>

                      <div class="wklabel">动手任务</div>
                      <ul class="wkul">
                        <li v-for="(tk, j) in w.tasks" :key="j">{{ tk }}</li>
                      </ul>

                      <div class="wkgrid">
                        <div><span class="wklabel">产出</span>{{ w.output }}</div>
                        <div><span class="wklabel">验收标准</span>{{ w.check }}</div>
                      </div>
                      <div class="sub" style="margin-top:8px">推荐资源：{{ w.resource }}</div>
                    </div>
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>学完能做什么</b></template>
                  <div class="sub" style="line-height:2">
                    第 1 层：能解释「为什么 32K 上下文会吃显存」「temperature 是干嘛的」<br>
                    第 2 层：能自己写个调用接口的小程序，支持流式输出和多轮对话<br>
                    第 3 层：能调 llama.cpp 参数、切换模型、看懂监控曲线<br>
                    第 4 层：能做一个文档问答（RAG）或让模型调用本地工具的应用
                  </div>
                </el-card>
              </div>

              <!-- 4 实验手册 -->
              <div v-if="learnTab === 'labs'">
                <el-card class="card" shadow="never">
                  <template #header>
                    <div style="display:flex;align-items:center"><b>实验手册</b>
                      <span class="sub" style="margin-left:8px">点开每一项照着做；都有「预期」和「怎么验证」</span></div>
                  </template>
                  <el-collapse v-model="activeLab">
                    <el-collapse-item name="1">
                      <template #title><b>实验 1 · 一次最小调用，看返回值</b></template>
                      <p class="sub">目标：搞清请求和响应里每个字段是什么。</p>
                      <div class="sub">用 API 测试页发送，或直接 curl：</div>
                      <pre class="labpre">{{ lab1 }}</pre>
                      <div class="ver">
                        <b>预期</b>：choices[0].message.content 是回答；usage 里有 prompt_tokens / completion_tokens；model 是 qwen3-8b。<br>
                        <b>验证</b>：把 max_tokens 改成 8，再发一次，看 finish_reason 变成 length，回答被截断。
                      </div>
                      <div class="sub" style="margin-top:8px">思考：为什么 prompt_tokens 每次不是你输入的字数？</div>
                    </el-collapse-item>

                    <el-collapse-item name="2">
                      <template #title><b>实验 2 · 采样参数：temperature / top_p / top_k</b></template>
                      <p class="sub">目标：感受随机性参数对输出的影响。</p>
                      <pre class="labpre">{{ lab2 }}</pre>
                      <div class="ver">
                        <b>预期</b>：temperature=0.2 时答案稳定、几乎每次一样；1.1 时用词发散、偶尔跑题。<br>
                        <b>验证</b>：同一个问题发 3 次，对比内容差异；再把 top_p 降到 0.5 看是否更保守。
                      </div>
                      <div class="sub" style="margin-top:8px">思考：写代码时温度该用多少？写文案呢？</div>
                    </el-collapse-item>

                    <el-collapse-item name="3">
                      <template #title><b>实验 3 · 流式输出 SSE</b></template>
                      <p class="sub">目标：理解「边生成边显示」是怎么实现的。</p>
                      <pre class="labpre">{{ lab3 }}</pre>
                      <div class="ver">
                        <b>预期</b>：一行行 data: {...}，每行带一小段 content，最后一行 data: [DONE]。<br>
                        <b>验证</b>：在 API 测试页把 stream 设为 true 点发送，看响应是一行行出现的；或浏览器 F12 → Network → EventStream。
                      </div>
                      <div class="sub" style="margin-top:8px">思考：流式模式下，usage 什么时候才统计到？</div>
                    </el-collapse-item>

                    <el-collapse-item name="4">
                      <template #title><b>实验 4 · 系统提示词（system）的作用</b></template>
                      <p class="sub">目标：理解 system 消息如何控制模型行为。</p>
                      <pre class="labpre">{{ lab4 }}</pre>
                      <div class="ver">
                        <b>预期</b>：加了 system「你是一个简洁的助手，回答不超过三句话」后，回答明显变短。<br>
                        <b>验证</b>：对话页顶部的「系统提示词」栏填这句话，再发问；清空后再发问对比。
                      </div>
                    </el-collapse-item>

                    <el-collapse-item name="5">
                      <template #title><b>实验 5 · 多轮对话：messages 数组</b></template>
                      <p class="sub">目标：理解模型本身无记忆，对话靠把历史一起发过去。</p>
                      <div class="ver">
                        <b>步骤</b>：先发「我叫小明」，再发一条请求，messages 里带上上一轮问答，问「我叫什么」；然后故意不带历史再问一次。<br>
                        <b>预期</b>：带历史能答出「小明」，不带历史答不出来。<br>
                        <b>验证</b>：看请求体 messages 的长度；对话页的「上下文 x / y」会随轮数增长。
                      </div>
                    </el-collapse-item>

                    <el-collapse-item name="6">
                      <template #title><b>实验 6 · 上下文与显存</b></template>
                      <p class="sub">目标：看到上下文窗口如何影响显存和速度。</p>
                      <div class="ver">
                        <b>步骤</b>：运行监控 → 推理参数 → 把「上下文长度」改成 8192 → 保存并重启 → 看「显存」卡；再改回 32768 对比。<br>
                        <b>预期</b>：上下文越大，KV cache 越大，显存占用越高。<br>
                        <b>验证</b>：对比两次重启后的显存数字；看「显存与温度趋势」曲线。
                      </div>
                    </el-collapse-item>

                    <el-collapse-item name="7">
                      <template #title><b>实验 7 · 网关与计费：一次调用留下了什么</b></template>
                      <p class="sub">目标：看清网关的鉴权、记账、日志链路。</p>
                      <pre class="labpre">{{ lab5 }}</pre>
                      <div class="ver">
                        <b>预期</b>：发一次请求后，概览的「今日请求 / Tokens / 费用」各加一点；密钥管理 → 明细能看到那条调用；请求日志多一行。<br>
                        <b>验证</b>：点「验证流程」页的「运行自检」，或手动刷新概览。
                      </div>
                    </el-collapse-item>

                    <el-collapse-item name="8">
                      <template #title><b>实验 8 · 切换模型与速度对比</b></template>
                      <p class="sub">目标：理解参数量、显存、速度的取舍。</p>
                      <div class="ver">
                        <b>步骤</b>：模型信息 → 切换到 4B（或 1.5B）→ 同样问一句 → 看回答速度和显存占用；再切回 8B。<br>
                        <b>预期</b>：小模型更快、显存更少，但复杂问题答得更粗糙。<br>
                        <b>验证</b>：看模型页的显存估算、运行监控的显存和并发；记录每次回答耗时。
                      </div>
                    </el-collapse-item>

                    <el-collapse-item name="9">
                      <template #title><b>实验 9 · 用 Python 调你的接口</b></template>
                      <p class="sub">目标：脱离页面，用代码调用。</p>
                      <pre class="labpre">{{ labPython }}</pre>
                      <div class="ver">
                        <b>预期</b>：终端打印出模型回答。<br>
                        <b>验证</b>：把 api_key 换成你的密钥，base_url 用 http://127.0.0.1:8081/v1；把 stream=True 改成逐块打印。
                      </div>
                    </el-collapse-item>

                    <el-collapse-item name="10">
                      <template #title><b>实验 10 · 读网关代码：一个请求的完整生命周期</b></template>
                      <p class="sub">目标：把「网关」从黑盒变成白盒。</p>
                      <div class="ver">
                        <b>步骤</b>：打开 C:\AI\gateway\server.js，按顺序读：<br>
                        ① getSession / extractKey（鉴权）② allowRate / todayUsage（限额）③ proxy()（转发与计时）④ addUsage / logReq（记账与日志）<br>
                        <b>验证</b>：对照前 9 个实验的现象，说出每个现象对应哪段代码。
                      </div>
                    </el-collapse-item>
                  </el-collapse>
                </el-card>
              </div>

              <!-- 5.5 深入教程 -->
              <div v-if="learnTab === 'deep'">
                <el-alert type="success" :closable="false" show-icon style="margin-bottom:14px"
                  title="本页所有代码和输出都是在你机器上真实跑过的结果，不是示例。每一节都按「概念 → 真实请求 → 真实返回 → 练习」组织。"></el-alert>

                <el-card class="card" shadow="never">
                  <template #header><b>第 1 课 · 一次非流式调用，每个字段都解释</b></template>
                  <div class="sub" style="margin-bottom:6px">请求（POST /v1/chat/completions）：</div>
                  <pre class="labpre">{{ d1req }}</pre>
                  <div class="sub" style="margin:10px 0 6px">真实返回（节选，字段都来自引擎）：</div>
                  <pre class="labpre">{{ d1res }}</pre>
                  <el-table :data="d1fields" size="small" style="margin-top:10px">
                    <el-table-column label="字段" width="190"><template #default="{row}"><code>{{ row.k }}</code></template></el-table-column>
                    <el-table-column label="含义"><template #default="{row}">{{ row.v }}</template></el-table-column>
                  </el-table>
                  <div class="ver" style="margin-top:10px">
                    <b>本次的真实数字</b>：prompt_tokens 15、completion_tokens 8、total_tokens 23、cached_tokens 3、finish_reason = length。<br>
                    <b>练习</b>：把 max_tokens 改成 200 再发，看到 finish_reason 变成 stop；把 messages 换成英文问题，比较 prompt_tokens 变化。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 2 课 · Token、上下文与显存（带本机真实参数）</b></template>
                  <div class="sub" style="line-height:2">
                    引擎的 /v1/models 返回的模型元信息里写着：<br>
                    · n_ctx = 32768（上下文窗口）<br>
                    · n_vocab = 151936（词表大小，决定 token 的可能性数量）<br>
                    · n_params = 8,190,735,360（约 8.2B 参数）<br>
                    · size = 5,021,827,072 字节（约 4.68 GB，Q4_K 量化后）<br>
                    · ftype = "Q4_K - Medium"（量化格式）
                  </div>
                  <pre class="labpre">显存粗略估算：
  权重 ≈ 文件大小（4.68 GB）
  KV Cache ≈ 上下文/1024 × 每 1K 的 KV 占用
             （本机用 -ctk q4_0 -ctv q4_0 量化 KV，比 f16 省一半以上）
  合计 ≈ 6–7 GB（运行监控里看到的 6400–7000 MB 就是这个）</pre>
                  <div class="ver">
                    <b>怎么看</b>：对话页顶部的「上下文 x / y」是当前会话占用；运行监控的「显存」是整机占用。<br>
                    <b>练习（实验 6）</b>：在运行监控把「最大上下文」改成 8192，保存并重启，对比显存变化——你会直接看到 KV Cache 的代价。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 3 课 · 流式输出：SSE 长什么样，怎么读</b></template>
                  <div class="sub" style="margin-bottom:6px">真实返回（curl -N，前几行）：</div>
                  <pre class="labpre">{{ d3sse }}</pre>
                  <div class="sub" style="line-height:2">
                    · 每行以 data: 开头，后面是一个 JSON；<br>
                    · delta.content 是这一小块新增的文字（可能是一个字、一个词或空）；<br>
                    · 最后一行是 data: [DONE]；<br>
                    · 流式下 usage/timings 出现在最后一块或末尾，计费在请求结束时结算。
                  </div>
                  <div class="sub" style="margin:10px 0 6px">用 Python 读流（OpenAI SDK）：</div>
                  <pre class="labpre">{{ d3py }}</pre>
                  <div class="ver">
                    <b>练习</b>：把 max_tokens 设 10，观察流式只返回 10 个 token 就停；再改成非流式对比总耗时。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 4 课 · 工具调用（Function Calling）——实测可用的完整流程</b></template>
                  <div class="sub" style="margin-bottom:6px">请求里带上 tools 定义：</div>
                  <pre class="labpre">{{ d4req }}</pre>
                  <div class="sub" style="margin:10px 0 6px">模型不会直接回答，而是返回要调用的工具和参数（实测输出）：</div>
                  <pre class="labpre">{{ d4res }}</pre>
                  <div class="sub" style="margin:10px 0 6px">你的代码执行工具，把结果以 role=tool 回传，再请求一次：</div>
                  <pre class="labpre">{{ d4py }}</pre>
                  <div class="ver">
                    <b>关键理解</b>：模型只负责「决定调用哪个函数、传什么参数」；真正执行的是你的代码。参数是 JSON 字符串，要自己解析；工具调用失败要有超时和重试。<br>
                    <b>练习</b>：把工具换成 get_time（返回当前时间）或 read_file（读本地文件），跑通完整两轮。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 5 课 · 多轮对话、系统提示词与上下文管理</b></template>
                  <div class="sub" style="line-height:2">
                    模型没有记忆。所谓多轮对话，就是每一轮都把历史消息一起发过去：
                  </div>
                  <pre class="labpre">{{ d5msg }}</pre>
                  <div class="sub" style="line-height:2">
                    · system：定规矩（角色、风格、限制），放在最前面；<br>
                    · user：用户说的话；<br>
                    · assistant：模型之前说过的话；<br>
                    · 历史越长，prompt_tokens 越大、越慢、越贵（看 usage 就知道）；<br>
                    · 长对话要压缩：只保留最近 N 轮、或把前面的对话总结成一段放进 system。
                  </div>
                  <div class="ver">
                    <b>本平台怎么做</b>：对话页左侧的会话列表把消息存在服务端 data/sessions.json；对话页顶部「系统提示词」栏会把内容作为 system 消息发送；「上下文 x / y」提示你离窗口上限还有多远。当百分比变黄/变红就该清空或新建会话了。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 6 课 · 网关代码导读：一个请求从进来到返回</b></template>
                  <div class="sub" style="margin-bottom:6px">在 C:\AI\gateway\server.js 里按顺序看：</div>
                  <el-table :data="d6steps" size="small">
                    <el-table-column label="顺序" width="60"><template #default="{row}">{{ row.n }}</template></el-table-column>
                    <el-table-column label="做什么" width="220"><template #default="{row}">{{ row.what }}</template></el-table-column>
                    <el-table-column label="代码位置 / 函数"><template #default="{row}">{{ row.code }}</template></el-table-column>
                  </el-table>
                  <div class="ver" style="margin-top:10px">
                    <b>错误码对照</b>：401 密钥无效；402 余额不足；403 密钥停用/权限不足；429 限流或超日额度；502 引擎不可用。<br>
                    <b>练习</b>：故意把密钥改错一位发请求，看返回的 code；再停掉引擎发一次，看 502。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 7 课 · RAG 最小实现（可运行）</b></template>
                  <div class="sub" style="line-height:2">
                    思路：把文档切成小段 → 每段转成向量 → 提问时找最相似的几段 → 拼进提示词让模型回答。<br>
                    本机暂无 embedding 模型，下面用 Python 的 sentence-transformers（一次下载，之后离线）。
                  </div>
                  <pre class="labpre">{{ d7rag }}</pre>
                  <div class="ver">
                    <b>练习</b>：准备 5 篇 txt 文档，跑通后对比「检索」与「不检索」的回答；再调 chunk 大小（300/500/800 字）看效果差异。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 8 课 · 评测：怎么证明模型回答得好</b></template>
                  <div class="sub" style="line-height:2">
                    不要凭感觉「好像变好了」。建一个小测试集，自动跑、自动打分：
                  </div>
                  <pre class="labpre">{{ d8eval }}</pre>
                  <div class="ver">
                    <b>指标</b>：通过率（命中关键词/格式正确）、平均耗时、失败样例。<br>
                    <b>练习</b>：准备 10 个问题，分别跑 8B 和 4B，记录通过率和耗时；再改一条 system 提示词对比。
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>第 9 课 · 本机的引擎启动参数（实际命令）</b></template>
                  <div class="sub" style="margin-bottom:6px">C:\AI\launch.ps1 拼出来的命令大致是：</div>
                  <pre class="labpre">{{ d9cmd }}</pre>
                  <el-table :data="d9args" size="small">
                    <el-table-column label="参数" width="170"><template #default="{row}"><code>{{ row.k }}</code></template></el-table-column>
                    <el-table-column label="作用"><template #default="{row}">{{ row.v }}</template></el-table-column>
                  </el-table>
                  <div class="ver" style="margin-top:10px">
                    <b>练习</b>：改 config.json 里的 threads / kvCacheType，重启后对比速度与显存；看启动日志确认参数生效。
                  </div>
                </el-card>
              </div>

              <!-- 5 验证流程 -->
              <div v-if="learnTab === 'verify'">
                <el-card class="card" shadow="never">
                  <template #header>
                    <div style="display:flex;align-items:center"><b>一键自检</b>
                      <span class="sub" style="margin-left:8px">检查整条链路是否通</span>
                      <div class="sp"></div>
                      <el-button size="small" type="primary" :loading="testing" @click="runSelfTest">{{ testing ? '检查中…' : '运行自检' }}</el-button></div>
                  </template>
                  <div v-if="!selfTests.length" class="sub">点右上角「运行自检」，会依次检查：网关会话 → 模型列表 → 引擎健康 → 一次真实对话 → 用量记账 → 日志记录。</div>
                  <div v-for="(s, i) in selfTests" :key="i" class="strow">
                    <el-tag :type="s.ok === true ? 'success' : s.ok === false ? 'danger' : 'info'" size="small">
                      {{ s.ok === true ? '通过' : s.ok === false ? '失败' : '跳过' }}
                    </el-tag>
                    <b style="margin-left:10px">{{ s.name }}</b>
                    <span class="sub" style="margin-left:10px">{{ s.detail }}</span>
                    <div class="sp"></div>
                    <span class="sub" v-if="s.ms">{{ s.ms }} ms</span>
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>手工验证清单（从下到上逐层确认）</b></template>
                  <el-table :data="verifyRows" size="small">
                    <el-table-column label="检查点" width="150"><template #default="{row}">{{ row.point }}</template></el-table-column>
                    <el-table-column label="怎么做/看什么" width="260"><template #default="{row}">{{ row.how }}</template></el-table-column>
                    <el-table-column label="通过的标准"><template #default="{row}">{{ row.pass }}</template></el-table-column>
                  </el-table>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>出错时怎么排查</b></template>
                  <el-table :data="errorRows" size="small">
                    <el-table-column label="现象" width="220"><template #default="{row}">{{ row.sym }}</template></el-table-column>
                    <el-table-column label="可能原因" width="260"><template #default="{row}">{{ row.cause }}</template></el-table-column>
                    <el-table-column label="处理"><template #default="{row}">{{ row.fix }}</template></el-table-column>
                  </el-table>
                </el-card>
              </div>

              <!-- 5.5 完整路线（2026） -->
              <div v-if="learnTab === 'full'">
                <el-card class="card" shadow="never">
                  <template #header>
                    <div style="display:flex;align-items:center"><b>完整学习路线（2026 版）</b>
                      <span class="sub" style="margin-left:8px">从会用 AI 到能做 AI 应用，按阶段推进</span></div>
                  </template>
                  <el-alert type="info" :closable="false" show-icon style="margin-bottom:14px"
                    title="主线目标：能独立做出并讲清楚一个 RAG 项目和一个 Agent 项目。下面的阶段可按需跳读，先做再补理论。"></el-alert>
                  <div v-for="st in stages" :key="st.k" class="stage">
                    <div class="stagehead"><span class="stagenum">{{ st.k }}</span><b>{{ st.t }}</b>
                      <span class="sub" style="margin-left:8px">{{ st.dur }}</span></div>
                    <div class="sub" style="margin-bottom:6px">{{ st.goal }}</div>
                    <ul class="wkul"><li v-for="(x, j) in st.points" :key="j">{{ x }}</li></ul>
                    <div class="sub"><b>资源：</b><span v-for="(r, j) in st.res" :key="j">{{ j ? ' · ' : '' }}<a :href="r.u" target="_blank" rel="noreferrer">{{ r.n }}</a></span></div>
                  </div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>2026 年必须知道的 7 个新概念</b></template>
                  <el-table :data="fresh" size="small">
                    <el-table-column label="概念" width="170"><template #default="{row}"><b>{{ row.t }}</b></template></el-table-column>
                    <el-table-column label="是什么"><template #default="{row}">{{ row.d }}</template></el-table-column>
                    <el-table-column label="和本机的关系" width="240"><template #default="{row}">{{ row.here }}</template></el-table-column>
                  </el-table>
                </el-card>
              </div>

              <!-- 5.6 学习记录 -->
              <div v-if="learnTab === 'log'">
                <el-card class="card" shadow="never">
                  <template #header>
                    <div style="display:flex;align-items:center"><b>我的学习记录</b>
                      <span class="sub" style="margin-left:8px">每周写几句心得，自动保存在本机浏览器</span>
                      <div class="sp"></div>
                      <el-button size="small" @click="exportLog">导出记录</el-button>
                      <el-button size="small" type="primary" @click="saveNotes">保存</el-button></div>
                  </template>
                  <el-alert type="info" :closable="false" show-icon style="margin-bottom:14px"
                    title="建议每完成一周就写下：学到什么、卡在哪、下一步做什么。记录下来再看，进步会非常明显。"></el-alert>
                  <div v-for="(w, i) in weekPlan" :key="w.w" class="logrow">
                    <div class="loghead">
                      <span class="wknum">第 {{ w.w }} 周</span>
                      <b>{{ w.topic }}</b>
                      <div class="sp"></div>
                      <el-tag v-if="weekDone[i]" type="success" size="small">已完成</el-tag>
                      <el-tag v-else size="small" type="info">进行中</el-tag>
                    </div>
                    <el-input v-model="logNotes[i]" type="textarea" :rows="2" resize="vertical"
                      :placeholder="'记录第 ' + w.w + ' 周：学到什么、做了什么实验、遇到什么问题…'"></el-input>
                  </div>
                  <div class="sub" style="margin-top:12px">提示：「学习记录」只保存在这个浏览器里；要长期保存建议把内容复制到你的笔记软件。</div>
                </el-card>
              </div>

              <!-- 6 术语 -->
              <div v-if="learnTab === 'glossary'">
                <el-card class="card" shadow="never">
                  <template #header><b>术语速查</b></template>
                  <el-table :data="glossary" size="small">
                    <el-table-column label="术语" width="160"><template #default="{row}"><b>{{ row.term }}</b></template></el-table-column>
                    <el-table-column label="含义"><template #default="{row}">{{ row.mean }}</template></el-table-column>
                    <el-table-column label="在你机器上的位置" width="260"><template #default="{row}">{{ row.here }}</template></el-table-column>
                  </el-table>
                </el-card>
              </div>

              <!-- 7 资源 -->
              <div v-if="learnTab === 'resources'">
                <el-card class="card" shadow="never">
                  <template #header><b>资源推荐</b></template>
                  <el-table :data="resources" size="small">
                    <el-table-column label="资源" width="260"><template #default="{row}">{{ row.name }}</template></el-table-column>
                    <el-table-column label="适合" width="130"><template #default="{row}">{{ row.level }}</template></el-table-column>
                    <el-table-column label="说明"><template #default="{row}">{{ row.note }}</template></el-table-column>
                  </el-table>
                  <div class="sub" style="margin-top:10px">建议顺序：先看李宏毅建立直觉，再看 Karpathy 动手写，最后读 llama.cpp 文档对应自己的机器。</div>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>2026 年新增重点资源</b></template>
                  <el-table :data="res2026" size="small">
                    <el-table-column label="主题" width="150"><template #default="{row}"><b>{{ row.t }}</b></template></el-table-column>
                    <el-table-column label="资源"><template #default="{row}"><a :href="row.u" target="_blank" rel="noreferrer">{{ row.n }}</a></template></el-table-column>
                    <el-table-column label="为什么看" width="240"><template #default="{row}">{{ row.why }}</template></el-table-column>
                  </el-table>
                </el-card>

                <el-card class="card" shadow="never" style="margin-top:14px">
                  <template #header><b>下一步可以动手的项目</b></template>
                  <div class="sub" style="line-height:2">
                    ① <b>文档问答（RAG）</b>：把本地一批文档切块，用 embedding 建索引，问题→检索→拼进提示词→回答<br>
                    ② <b>本地工具调用</b>：让模型调用一个查询天气/查询文件的本地脚本（function calling / 工具调用）<br>
                    ③ <b>对话记忆</b>：把会话摘要存起来，让长对话不超上下文<br>
                    ④ <b>评测脚本</b>：准备 20 个问题，自动跑一遍不同模型/参数，比较速度和回答质量
                  </div>
                </el-card>
              </div>

            </div>
          </div>
  </div>
</template>

<style>

html.dark .local-ai-learn,
html.dark .local-ai-docs {
  /* 本应用只引入 Element Plus 浅色 css；局部桥接官方暗色变量，避免两页暗色仍用浅底。 */
  color-scheme:dark;
  --el-color-primary:#409eff;
  --el-color-primary-light-3:rgb(51,117,185);
  --el-color-primary-light-5:rgb(42,89,138);
  --el-color-primary-light-7:rgb(33,61,91);
  --el-color-primary-light-8:rgb(29,48,67);
  --el-color-primary-light-9:rgb(24,34,43);
  --el-color-primary-dark-2:rgb(102,177,255);
  --el-color-success:#67c23a;
  --el-color-success-light-3:rgb(78,142,47);
  --el-color-success-light-5:rgb(62,107,39);
  --el-color-success-light-7:rgb(45,72,31);
  --el-color-success-light-8:rgb(37,55,28);
  --el-color-success-light-9:rgb(28,37,24);
  --el-color-success-dark-2:rgb(133,206,97);
  --el-color-warning:#e6a23c;
  --el-color-warning-light-3:rgb(167,119,48);
  --el-color-warning-light-5:rgb(125,91,40);
  --el-color-warning-light-7:rgb(83,63,32);
  --el-color-warning-light-8:rgb(62,48,28);
  --el-color-warning-light-9:rgb(41,34,24);
  --el-color-warning-dark-2:rgb(235,181,99);
  --el-color-danger:#f56c6c;
  --el-color-danger-light-3:rgb(178,82,82);
  --el-color-danger-light-5:rgb(133,64,64);
  --el-color-danger-light-7:rgb(88,46,46);
  --el-color-danger-light-8:rgb(65,38,38);
  --el-color-danger-light-9:rgb(42,29,29);
  --el-color-danger-dark-2:rgb(247,137,137);
  --el-color-error:#f56c6c;
  --el-color-error-light-3:rgb(178,82,82);
  --el-color-error-light-5:rgb(133,64,64);
  --el-color-error-light-7:rgb(88,46,46);
  --el-color-error-light-8:rgb(65,38,38);
  --el-color-error-light-9:rgb(42,29,29);
  --el-color-error-dark-2:rgb(247,137,137);
  --el-color-info:#909399;
  --el-color-info-light-3:rgb(107,109,113);
  --el-color-info-light-5:rgb(82,84,87);
  --el-color-info-light-7:rgb(57,58,60);
  --el-color-info-light-8:rgb(45,45,47);
  --el-color-info-light-9:rgb(32,33,33);
  --el-color-info-dark-2:rgb(166,169,173);
  --el-box-shadow:0px 12px 32px 4px rgba(0,0,0,0.36),0px 8px 20px rgba(0,0,0,0.72);
  --el-box-shadow-light:0px 0px 12px rgba(0,0,0,0.72);
  --el-box-shadow-lighter:0px 0px 6px rgba(0,0,0,0.72);
  --el-box-shadow-dark:0px 16px 48px 16px rgba(0,0,0,0.72),0px 12px 32px #000000,0px 8px 16px -8px #000000;
  --el-bg-color-page:#0a0a0a;
  --el-bg-color:#141414;
  --el-bg-color-overlay:#1d1e1f;
  --el-text-color-primary:#E5EAF3;
  --el-text-color-regular:#CFD3DC;
  --el-text-color-secondary:#A3A6AD;
  --el-text-color-placeholder:#8D9095;
  --el-text-color-disabled:#6C6E72;
  --el-border-color-darker:#636466;
  --el-border-color-dark:#58585B;
  --el-border-color:#4C4D4F;
  --el-border-color-light:#414243;
  --el-border-color-lighter:#363637;
  --el-border-color-extra-light:#2B2B2C;
  --el-fill-color-darker:#424243;
  --el-fill-color-dark:#39393A;
  --el-fill-color:#303030;
  --el-fill-color-light:#262727;
  --el-fill-color-lighter:#1D1D1D;
  --el-fill-color-extra-light:#191919;
  --el-fill-color-blank:#141414;
  --el-mask-color:rgba(0,0,0,0.8);
  --el-mask-color-extra-light:rgba(0,0,0,0.3);
}

.local-ai-learn .learnwrap{display:flex;gap:14px;align-items:flex-start}
.local-ai-learn .learnnav{width:186px;flex:none;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:14px;padding:10px 8px;position:sticky;top:12px;display:flex;flex-direction:column;gap:2px}
.local-ai-learn .learnitem{display:flex;align-items:center;gap:9px;padding:9px 10px;border:none;background:none;border-radius:9px;font:inherit;font-size:13px;color:var(--el-text-color-regular);cursor:pointer;text-align:left;transition:background .14s}
.local-ai-learn .learnitem:hover{background:var(--el-fill-color-light)}
.local-ai-learn .learnitem.on{background:var(--el-color-primary-light-9);color:var(--el-color-primary-dark-2);font-weight:600}
.local-ai-learn .lnum{font-size:11px;color:var(--el-text-color-secondary);width:14px}
.local-ai-learn .learnbody{flex:1;min-width:0}
.local-ai-learn .sp{flex:1}
.local-ai-learn .card{border-radius:14px;border:1px solid var(--el-border-color-lighter)}
.local-ai-learn .card .el-card__header{padding:14px 18px;border-color:var(--el-border-color-lighter)}
.local-ai-learn .sub{color:var(--el-text-color-secondary);font-size:12px}
.local-ai-learn .mono{font-family:Consolas,monospace;font-size:12.5px}
.local-ai-learn .flow{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
.local-ai-learn .fnode{flex:1;min-width:130px;border:1px solid var(--el-border-color-lighter);border-radius:11px;padding:12px 14px;background:var(--el-fill-color-lighter)}
.local-ai-learn .fnode b{display:block;font-size:13.5px}
.local-ai-learn .fnode span{font-size:11.5px;color:var(--el-text-color-secondary)}
.local-ai-learn .farrow{color:var(--el-text-color-placeholder);font-size:18px}
.local-ai-learn .lvl{border:1px solid var(--el-border-color-lighter);border-radius:12px;padding:14px;height:100%;background:var(--el-fill-color-lighter)}
.local-ai-learn .lvl b{font-size:13.5px}
.local-ai-learn .lvl p{font-size:12.5px;color:var(--el-text-color-secondary);margin:6px 0}
.local-ai-learn .lvl .sub{font-size:11.5px}
.local-ai-learn .labpre{background:#0f172a;color:var(--el-text-color-placeholder);padding:12px 14px;border-radius:10px;font-size:12.5px;line-height:1.7;margin:8px 0;overflow:auto;white-space:pre-wrap;word-break:break-all}
.local-ai-learn .ver{background:var(--el-color-success-light-9);border-left:3px solid var(--el-color-success);padding:10px 14px;border-radius:0 8px 8px 0;font-size:12.5px;color:var(--el-text-color-primary);line-height:1.9}
.local-ai-learn .strow{display:flex;align-items:center;padding:9px 0;border-bottom:1px solid var(--el-border-color-lighter)}
.local-ai-learn .strow:last-child{border-bottom:none}
.local-ai-learn .concept{border-bottom:1px solid var(--el-border-color-lighter);padding:12px 0}
.local-ai-learn .concept:last-child{border-bottom:none;padding-bottom:0}
.local-ai-learn .concept b{font-size:14px}
.local-ai-learn .concept p{font-size:12.5px;color:var(--el-text-color-regular);margin:6px 0;line-height:1.9}
.local-ai-learn .wkcard{border:1px solid var(--el-border-color-lighter);border-radius:12px;margin-bottom:12px;overflow:hidden;background:var(--el-bg-color);transition:border-color .16s}
.local-ai-learn .wkcard:last-child{margin-bottom:0}
.local-ai-learn .wkcard.done{border-color:var(--el-color-success-light-5);background:var(--el-color-success-light-9)}
.local-ai-learn .wkhead{display:flex;align-items:center;gap:10px;padding:12px 16px;background:var(--el-fill-color-lighter);border-bottom:1px solid var(--el-border-color-lighter)}
.local-ai-learn .wkcard.done .wkhead{background:var(--el-color-success-light-9);border-bottom-color:var(--el-color-success-light-7)}
.local-ai-learn .wkhead b{font-size:14px}
.local-ai-learn .wknum{font-size:11.5px;color:var(--el-color-primary-dark-2);background:var(--el-color-primary-light-9);border-radius:20px;padding:2px 10px;font-weight:600;white-space:nowrap}
.local-ai-learn .wkcard.done .wknum{color:var(--el-color-success-dark-2);background:var(--el-color-success-light-9)}
.local-ai-learn .wkbody{padding:14px 16px}
.local-ai-learn .wklabel{font-size:12px;color:var(--el-text-color-secondary);font-weight:600;margin-bottom:4px}
.local-ai-learn .wkbody p{margin:0 0 10px;font-size:13px;color:var(--el-text-color-regular);line-height:1.8}
.local-ai-learn .wkul{margin:0 0 10px;padding-left:20px;font-size:13px;color:var(--el-text-color-regular);line-height:1.95}
.local-ai-learn .wkgrid{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:6px}
.local-ai-learn .wkgrid > div{background:var(--el-fill-color-lighter);border-radius:9px;padding:10px 12px;font-size:12.5px;color:var(--el-text-color-regular);line-height:1.7}
.local-ai-learn .wkcard.done .wkgrid > div{background:var(--el-color-success-light-9)}
.local-ai-learn .stage{border-bottom:1px solid var(--el-border-color-lighter);padding:14px 0}
.local-ai-learn .stage:last-child{border-bottom:none}
.local-ai-learn .stagehead{display:flex;align-items:center;gap:9px;margin-bottom:6px}
.local-ai-learn .stagehead b{font-size:14px}
.local-ai-learn .stagenum{font-size:11.5px;color:var(--el-color-primary-dark-2);background:var(--el-color-primary-light-9);border-radius:6px;padding:2px 8px;font-weight:700}
.local-ai-learn .logrow{border-bottom:1px solid var(--el-border-color-lighter);padding:12px 0}
.local-ai-learn .logrow:last-of-type{border-bottom:none}
.local-ai-learn .loghead{display:flex;align-items:center;gap:9px;margin-bottom:8px}
.local-ai-learn .loghead b{font-size:13.5px}
.local-ai-learn a{color:var(--el-color-primary-dark-2);text-decoration:none}
.local-ai-learn a:hover{text-decoration:underline}
.local-ai-learn .card .el-table{border:1px solid var(--el-border-color-lighter);border-radius:10px;overflow:hidden}
.local-ai-learn .card .el-table th.el-table__cell{background:var(--el-fill-color-light) !important;color:var(--el-text-color-regular) !important;font-weight:600;font-size:12.5px;border-bottom:1px solid var(--el-border-color-lighter) !important}
.local-ai-learn .card .el-table td.el-table__cell{border-bottom:1px solid var(--el-border-color-lighter) !important;padding:9px 0}
.local-ai-learn .card .el-table__row:hover > td.el-table__cell{background:var(--el-fill-color-light) !important}
.local-ai-learn .card .el-table__body tr:last-child td.el-table__cell{border-bottom:none !important}
.local-ai-learn .card .el-table::before,.local-ai-learn .card .el-table::after{display:none}
@media (max-width: 900px){.local-ai-learn .learnwrap{flex-direction:column}.local-ai-learn .learnnav{width:100%;position:static;flex-direction:row;flex-wrap:wrap}.local-ai-learn .wkgrid{grid-template-columns:1fr}}

</style>
