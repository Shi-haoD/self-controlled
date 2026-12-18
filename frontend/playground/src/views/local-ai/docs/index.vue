<script lang="ts" setup>
import { ref } from 'vue';

const activeId = ref('overview');
const rootRef = ref<HTMLElement | null>(null);
const mainRef = ref<HTMLElement | null>(null);

const groups = [
  { title: '开始使用', items: [
    { id: 'overview', t: '平台概览' }, { id: 'quickstart', t: '快速开始' }, { id: 'auth', t: '认证与密钥' },
  ] },
  { title: '接口参考', items: [
    { id: 'chat', t: '对话补全' }, { id: 'completions', t: '文本补全' }, { id: 'models', t: '模型列表' },
    { id: 'props', t: '引擎参数' }, { id: 'health', t: '健康检查' },
  ] },
  { title: '调用指南', items: [
    { id: 'params', t: '参数说明' }, { id: 'stream', t: '流式输出' }, { id: 'examples', t: '代码示例' },
    { id: 'errors', t: '错误码' },
  ] },
  { title: '平台管理', items: [
    { id: 'modelmgmt', t: '模型管理' }, { id: 'monitor', t: '运行监控' }, { id: 'billing', t: '计费与限流' },
    { id: 'logs', t: '日志与用量' }, { id: 'console', t: '控制台' },
  ] },
  { title: '其他', items: [
    { id: 'security', t: '安全说明' }, { id: 'faq', t: '常见问题' }, { id: 'specs', t: '参数速查' },
  ] },
];

const toc = [
  { id: 'overview', t: '平台概览' }, { id: 'quickstart', t: '快速开始' }, { id: 'auth', t: '认证与密钥' },
  { id: 'chat', t: '对话补全' }, { id: 'params', t: '参数说明' }, { id: 'stream', t: '流式输出' },
  { id: 'errors', t: '错误码' }, { id: 'faq', t: '常见问题' },
];

function scrollToId(id: string) {
  const root = rootRef.value;
  const el = mainRef.value?.querySelector('#' + id);
  if (!root || !el) return;
  const top = el.getBoundingClientRect().top - root.getBoundingClientRect().top + root.scrollTop - 16;
  root.scrollTo({ top, behavior: 'smooth' });
  activeId.value = id;
}

function onScroll() {
  const root = rootRef.value;
  if (!root) return;
  const rootTop = root.getBoundingClientRect().top;
  let cur = 'overview';
  mainRef.value?.querySelectorAll('h2[id]').forEach((h) => {
    if (h.getBoundingClientRect().top - rootTop <= 110) cur = h.id;
  });
  activeId.value = cur;
}

async function onMainClick(e: MouseEvent) {
  const btn = (e.target as HTMLElement).closest('.copy') as HTMLElement | null;
  if (!btn) return;
  const pre = btn.parentElement?.querySelector('pre');
  const text = pre?.textContent || '';
  if (!text) return;
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = document.createElement('textarea');
      ta.value = text;
      ta.style.position = 'fixed';
      ta.style.top = '-1000px';
      document.body.appendChild(ta);
      ta.select();
      document.execCommand('copy');
      document.body.removeChild(ta);
    }
    btn.textContent = '已复制';
    setTimeout(() => { btn.textContent = '复制'; }, 1500);
  } catch {
    btn.textContent = '复制失败';
    setTimeout(() => { btn.textContent = '复制'; }, 1500);
  }
}

</script>

<template>
  <div ref="rootRef" class="local-ai-docs h-[calc(100vh-88px)] overflow-y-auto p-4" @scroll="onScroll">
    <div class="docs-layout">
      <nav class="docs-side">
        <template v-for="g in groups" :key="g.title">
          <div class="grp">{{ g.title }}</div>
          <a
            v-for="it in g.items"
            :key="it.id"
            :href="'#' + it.id"
            :class="{ on: activeId === it.id }"
            @click.prevent="scrollToId(it.id)"
          >{{ it.t }}</a>
        </template>
      </nav>

      <main ref="mainRef" class="docs-main" @click="onMainClick">
  <h1>API 文档</h1>
  <p class="desc">本地 AI 平台提供与 OpenAI 兼容的 HTTP 接口，可在本机或通过公网域名调用 Qwen3-8B 模型。所有推理在本机完成，数据不出机器。</p>
  <div class="meta">接口版本 v1 · 最后更新 2026-11-02 · 适用于 Qwen3-8B / 4B / 1.5B</div>

  <h2 id="overview">平台概览</h2>
  <p>系统由四个进程组成，各自职责如下。</p>
  <table>
    <tr><th style="width:180px">组件</th><th style="width:80px">端口</th><th>说明</th></tr>
    <tr><td>llama.cpp 推理引擎</td><td>8080</td><td>加载 GGUF 模型并执行推理，支持 Vulkan GPU 加速</td></tr>
    <tr><td>API 网关</td><td>8081</td><td>处理登录、密钥校验、计费、限流、日志，并提供 Web 控制台</td></tr>
    <tr><td>运维面板</td><td>8090</td><td>引擎启停、配置读写、系统信息采集、日志读取</td></tr>
    <tr><td>frp 隧道</td><td>—</td><td>将网关 8081 映射到公网域名</td></tr>
  </table>
  <div class="note">调用链路：客户端 → frp → 网关（8081）→ 推理引擎（8080）。鉴权与计费全部在网关完成，引擎只负责推理。</div>

  <h2 id="quickstart">快速开始</h2>
  <table>
    <tr><th style="width:160px">项目</th><th>值</th></tr>
    <tr><td>外网接口</td><td><code>http://ai.liushihao.top/v1</code></td></tr>
    <tr><td>本机接口</td><td><code>http://127.0.0.1:8081/v1</code></td></tr>
    <tr><td>控制台</td><td><code>http://ai.liushihao.top/</code></td></tr>
    <tr><td>原版界面</td><td><code>http://127.0.0.1:8080/</code>（本机）· <code>http://ai.liushihao.top/chat/#/</code>（外网）</td></tr>
    <tr><td>模型名</td><td><code>qwen3-8b</code>（固定别名，切换底层模型后不变）</td></tr>
  </table>
  <p>三步完成第一次调用：</p>
  <ol>
    <li>登录控制台，进入「密钥管理」，点「查看」复制完整密钥</li>
    <li>把密钥放进请求头 <code>Authorization: Bearer …</code></li>
    <li>调用 <code>POST /v1/chat/completions</code></li>
  </ol>

  <h2 id="auth">认证与密钥</h2>
  <h3>密钥格式</h3>
  <p>由固定前缀 <code>sk-live-</code> 加 48 位十六进制字符组成，共 56 字符。</p>
  <h3>传递方式</h3>
  <div class="code"><button class="copy">复制</button><pre>Authorization: Bearer sk-live-xxxxxxxxxxxxxxxx</pre></div>
  <p>也支持请求头 <code>x-api-key</code>，二选一即可。</p>
  <div class="warn">密钥必须放在请求头，不能写进 JSON 请求体。只复制 JSON 出去调用会返回 401。</div>
  <h3>密钥操作</h3>
  <table>
    <tr><th style="width:110px">操作</th><th style="width:180px">位置</th><th>说明</th></tr>
    <tr><td>新建</td><td>密钥管理 → 新建密钥</td><td>设置名称、初始余额、日额度</td></tr>
    <tr><td>查看</td><td>密钥管理 → 查看</td><td>弹窗显示完整密钥并自动复制到剪贴板</td></tr>
    <tr><td>编辑</td><td>密钥管理 → 编辑</td><td>修改名称与日额度</td></tr>
    <tr><td>充值</td><td>密钥管理 → 充值</td><td>增加密钥余额</td></tr>
    <tr><td>停用 / 启用</td><td>密钥管理 → 停用</td><td>停用后立即返回 403</td></tr>
    <tr><td>删除</td><td>密钥管理 → 删除</td><td>永久失效，不可恢复</td></tr>
  </table>

  <h2 id="chat">对话补全</h2>
  <p>根据对话历史生成下一条回复，兼容 OpenAI Chat Completions 格式。</p>
  <table>
    <tr><th style="width:200px">请求方法</th><th>请求地址</th></tr>
    <tr><td><code>POST</code></td><td><code>/v1/chat/completions</code></td></tr>
  </table>
  <h3>请求参数</h3>
  <table>
    <tr><th style="width:170px">参数名</th><th style="width:100px">类型</th><th style="width:80px">必选</th><th>说明</th></tr>
    <tr><td>model</td><td>String</td><td><span class="req">是</span></td><td>模型别名，固定填 <code>qwen3-8b</code></td></tr>
    <tr><td>messages</td><td>Array</td><td><span class="req">是</span></td><td>对话历史，元素包含 role 与 content</td></tr>
    <tr><td>messages[].role</td><td>String</td><td><span class="req">是</span></td><td><code>system</code> / <code>user</code> / <code>assistant</code></td></tr>
    <tr><td>messages[].content</td><td>String</td><td><span class="req">是</span></td><td>消息正文</td></tr>
    <tr><td>temperature</td><td>Float</td><td><span class="opt">否</span></td><td>随机性，默认 0.8，取值 0–2</td></tr>
    <tr><td>top_p</td><td>Float</td><td><span class="opt">否</span></td><td>累计概率裁剪，默认 0.95</td></tr>
    <tr><td>top_k</td><td>Integer</td><td><span class="opt">否</span></td><td>候选数量，默认 40</td></tr>
    <tr><td>min_p</td><td>Float</td><td><span class="opt">否</span></td><td>最低概率阈值，默认 0.05</td></tr>
    <tr><td>repeat_penalty</td><td>Float</td><td><span class="opt">否</span></td><td>重复惩罚，默认 1.1，1.0 表示关闭</td></tr>
    <tr><td>repeat_last_n</td><td>Integer</td><td><span class="opt">否</span></td><td>惩罚回溯窗口，默认 256</td></tr>
    <tr><td>max_tokens</td><td>Integer</td><td><span class="opt">否</span></td><td>最大生成长度，默认 512</td></tr>
    <tr><td>stream</td><td>Boolean</td><td><span class="opt">否</span></td><td>是否流式返回，默认 false</td></tr>
    <tr><td>stop</td><td>Array</td><td><span class="opt">否</span></td><td>命中任一字符串时停止生成</td></tr>
    <tr><td>seed</td><td>Integer</td><td><span class="opt">否</span></td><td>固定后输出可复现</td></tr>
  </table>
  <h3>请求示例</h3>
  <div class="code"><span class="lang">json</span><button class="copy">复制</button><pre>{
  "model": "qwen3-8b",
  "messages": [
    { "role": "system", "content": "你是一个乐于助人的助手。" },
    { "role": "user", "content": "你好" }
  ],
  "temperature": 0.8,
  "top_p": 0.95,
  "max_tokens": 512,
  "stream": false
}</pre></div>
  <h3>响应参数</h3>
  <table>
    <tr><th style="width:190px">参数名</th><th style="width:100px">类型</th><th>说明</th></tr>
    <tr><td>id</td><td>String</td><td>本次请求的唯一标识</td></tr>
    <tr><td>object</td><td>String</td><td>固定为 <code>chat.completion</code></td></tr>
    <tr><td>model</td><td>String</td><td>模型别名</td></tr>
    <tr><td>choices[].message</td><td>Object</td><td>回复内容，含 role 与 content</td></tr>
    <tr><td>choices[].finish_reason</td><td>String</td><td><code>stop</code> 正常结束，<code>length</code> 达到长度上限</td></tr>
    <tr><td>usage.prompt_tokens</td><td>Integer</td><td>输入 token 数</td></tr>
    <tr><td>usage.completion_tokens</td><td>Integer</td><td>输出 token 数</td></tr>
    <tr><td>usage.total_tokens</td><td>Integer</td><td>合计 token 数</td></tr>
  </table>
  <h3>响应示例</h3>
  <div class="code"><span class="lang">json</span><button class="copy">复制</button><pre>{
  "id": "chatcmpl-9x2K...",
  "object": "chat.completion",
  "model": "qwen3-8b",
  "choices": [{
    "index": 0,
    "finish_reason": "stop",
    "message": { "role": "assistant", "content": "你好！有什么可以帮你的？" }
  }],
  "usage": { "prompt_tokens": 16, "completion_tokens": 10, "total_tokens": 26 }
}</pre></div>

  <h2 id="completions">文本补全</h2>
  <p>不带消息结构的续写接口，输入一段文本，返回其后继内容。</p>
  <table><tr><th style="width:200px">请求方法</th><th>请求地址</th></tr>
    <tr><td><code>POST</code></td><td><code>/v1/completions</code></td></tr></table>
  <div class="code"><span class="lang">json</span><button class="copy">复制</button><pre>{ "model": "qwen3-8b", "prompt": "从前有座山，", "max_tokens": 64 }</pre></div>

  <h2 id="models">模型列表</h2>
  <p>返回当前可用模型的别名列表。</p>
  <table><tr><th style="width:200px">请求方法</th><th>请求地址</th></tr>
    <tr><td><code>GET</code></td><td><code>/v1/models</code></td></tr></table>
  <div class="code"><span class="lang">json</span><button class="copy">复制</button><pre>{ "object": "list", "data": [ { "id": "qwen3-8b", "object": "model" } ] }</pre></div>

  <h2 id="props">引擎参数</h2>
  <p>返回引擎当前生效的上下文长度与默认采样参数，可用于诊断配置。</p>
  <table><tr><th style="width:200px">请求方法</th><th>请求地址</th></tr>
    <tr><td><code>GET</code></td><td><code>/props</code></td></tr></table>
  <div class="code"><span class="lang">json</span><button class="copy">复制</button><pre>{
  "n_ctx": 32768,
  "default_generation_settings": {
    "params": { "temperature": 0.8, "top_k": 40, "top_p": 0.95, "min_p": 0.05 }
  }
}</pre></div>

  <h2 id="health">健康检查</h2>
  <table><tr><th style="width:200px">请求方法</th><th>请求地址</th></tr>
    <tr><td><code>GET</code></td><td><code>/health</code></td></tr></table>
  <div class="code"><span class="lang">json</span><button class="copy">复制</button><pre>{ "status": "ok" }</pre></div>

  <h2 id="params">参数说明</h2>
  <h3>温度与采样</h3>
  <table>
    <tr><th style="width:150px">场景</th><th style="width:150px">temperature</th><th style="width:120px">top_p</th><th>建议</th></tr>
    <tr><td>代码 / 结构化输出</td><td>0.2 – 0.4</td><td>0.90</td><td>要求稳定、可复现</td></tr>
    <tr><td>日常问答</td><td>0.7 – 0.8</td><td>0.95</td><td>默认值即可</td></tr>
    <tr><td>创意写作</td><td>0.9 – 1.1</td><td>0.95</td><td>允许发散</td></tr>
  </table>
  <div class="note">温度越高越发散，但超过 1.2 后容易出现语句破碎、重复。降低温度比调高重复惩罚更有效。</div>
  <h3>长度控制</h3>
  <ul>
    <li><code>max_tokens</code> 限制本次生成长度，不包含输入</li>
    <li>总长度（输入 + 输出）受上下文窗口 32768 限制</li>
    <li>输出被截断时 <code>finish_reason</code> 为 <code>length</code></li>
  </ul>

  <h2 id="stream">流式输出</h2>
  <p>请求体设置 <code>"stream": true</code> 后，服务端以 SSE 逐块返回增量内容。</p>
  <div class="code"><button class="copy">复制</button><pre>data: {"choices":[{"delta":{"role":"assistant"}}]}
data: {"choices":[{"delta":{"content":"你"}}]}
data: {"choices":[{"delta":{"content":"好"}}]}
data: [DONE]</pre></div>
  <h3>前端接收示例</h3>
  <div class="code"><span class="lang">javascript</span><button class="copy">复制</button><pre>const resp = await fetch('/v1/chat/completions', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': 'Bearer ' + key
  },
  body: JSON.stringify({ model: 'qwen3-8b', messages, stream: true })
});

const reader = resp.body.getReader();
const dec = new TextDecoder();
let buf = '';

while (true) {
  const { done, value } = await reader.read();
  if (done) break;
  buf += dec.decode(value, { stream: true });
  const lines = buf.split('\n');
  buf = lines.pop();
  for (const line of lines) {
    if (!line.startsWith('data:')) continue;
    const d = line.slice(5).trim();
    if (d === '[DONE]') return;
    const delta = JSON.parse(d).choices?.[0]?.delta?.content;
    if (delta) process.stdout.write(delta);
  }
}</pre></div>

  <h2 id="examples">代码示例</h2>
  <h3>curl</h3>
  <div class="code"><span class="lang">bash</span><button class="copy">复制</button><pre>curl http://ai.liushihao.top/v1/chat/completions \
  -H "Content-Type: application/json" \
  -H "Authorization: Bearer sk-live-你的密钥" \
  -d '{"model":"qwen3-8b","messages":[{"role":"user","content":"你好"}]}'</pre></div>
  <h3>Python（OpenAI SDK）</h3>
  <div class="code"><span class="lang">python</span><button class="copy">复制</button><pre>from openai import OpenAI

client = OpenAI(
    base_url="http://ai.liushihao.top/v1",
    api_key="sk-live-你的密钥",
)

resp = client.chat.completions.create(
    model="qwen3-8b",
    messages=[{"role": "user", "content": "你好"}],
    temperature=0.8,
)
print(resp.choices[0].message.content)</pre></div>
  <h3>Python 流式</h3>
  <div class="code"><span class="lang">python</span><button class="copy">复制</button><pre>stream = client.chat.completions.create(
    model="qwen3-8b",
    messages=[{"role": "user", "content": "写一首短诗"}],
    stream=True,
)
for chunk in stream:
    delta = chunk.choices[0].delta.content
    if delta:
        print(delta, end="", flush=True)</pre></div>
  <h3>Node.js</h3>
  <div class="code"><span class="lang">javascript</span><button class="copy">复制</button><pre>const r = await fetch('http://ai.liushihao.top/v1/chat/completions', {
  method: 'POST',
  headers: {
    'Content-Type': 'application/json',
    'Authorization': 'Bearer sk-live-你的密钥'
  },
  body: JSON.stringify({
    model: 'qwen3-8b',
    messages: [{ role: 'user', content: '你好' }]
  })
});
const data = await r.json();
console.log(data.choices[0].message.content);</pre></div>
  <h3>PowerShell</h3>
  <div class="code"><span class="lang">powershell</span><button class="copy">复制</button><pre>$body = '{"model":"qwen3-8b","messages":[{"role":"user","content":"你好"}]}'
Invoke-RestMethod -Uri 'http://ai.liushihao.top/v1/chat/completions' `
  -Method Post -ContentType 'application/json' `
  -Headers @{ Authorization = 'Bearer sk-live-你的密钥' } `
  -Body $body</pre></div>

  <h2 id="errors">错误码</h2>
  <table>
    <tr><th style="width:80px">HTTP</th><th style="width:210px">code</th><th>说明与处理</th></tr>
    <tr><td>401</td><td>invalid_api_key</td><td>密钥无效或不存在，检查 Authorization 头</td></tr>
    <tr><td>401</td><td>key_missing</td><td>会话绑定的密钥已被删除，重新登录</td></tr>
    <tr><td>402</td><td>insufficient_balance</td><td>余额不足，去密钥管理充值</td></tr>
    <tr><td>403</td><td>key_disabled</td><td>密钥被停用，去密钥管理启用</td></tr>
    <tr><td>404</td><td>not_found</td><td>接口路径或密钥不存在</td></tr>
    <tr><td>429</td><td>rate_limited</td><td>超过每分钟请求数，降低并发</td></tr>
    <tr><td>429</td><td>daily_limit_exceeded</td><td>超过当日 token 额度，次日重置</td></tr>
    <tr><td>502</td><td>bad_gateway</td><td>推理引擎未启动，运行监控里启动</td></tr>
  </table>

  <h2 id="modelmgmt">模型管理</h2>
  <p>把 <code>.gguf</code> 文件放入 <code>C:\AI\models</code>，控制台会自动识别。</p>
  <table>
    <tr><th style="width:140px">功能</th><th style="width:190px">位置</th><th>说明</th></tr>
    <tr><td>查看模型</td><td>模型信息</td><td>显示文件名、大小、是否在用</td></tr>
    <tr><td>切换模型</td><td>模型信息 → 切换</td><td>修改配置后重启引擎，约 10 秒</td></tr>
    <tr><td>快速切换</td><td>对话页模型下拉</td><td>同上，当前对话会中断</td></tr>
    <tr><td>采样参数</td><td>模型信息 → 采样参数</td><td>温度 / Top K / Top P / Min P / 重复惩罚</td></tr>
    <tr><td>引擎参数</td><td>运行监控 → 推理参数</td><td>上下文 / GPU 层数 / KV 精度 / 线程 / 端口</td></tr>
  </table>
  <h3>可用模型</h3>
  <table>
    <tr><th style="width:300px">文件</th><th style="width:110px">大小</th><th style="width:110px">显存</th><th>速度</th></tr>
    <tr><td>Qwen3-8B-Q4_K_M.gguf</td><td>4.68 GB</td><td>约 6.8 GB</td><td>约 15 tok/s</td></tr>
    <tr><td>Qwen3-4B-Q4_K_M.gguf</td><td>2.33 GB</td><td>约 3.6 GB</td><td>约 30 tok/s</td></tr>
    <tr><td>Qwen2.5-1.5B-Instruct-Q4_K_M.gguf</td><td>1.04 GB</td><td>约 1.6 GB</td><td>约 60 tok/s</td></tr>
  </table>

  <h2 id="monitor">运行监控</h2>
  <table>
    <tr><th style="width:140px">区域</th><th>内容</th></tr>
    <tr><td>状态卡</td><td>引擎状态、显存占用、上下文长度、运行时长</td></tr>
    <tr><td>温度卡</td><td>CPU 温度、显卡温度、显存温度</td></tr>
    <tr><td>引擎控制</td><td>启动 / 重启（快速）/ 重启（思考）/ 停止 / 重启网关 / 重启隧道</td></tr>
    <tr><td>推理参数</td><td>上下文长度、GPU 层数、KV 精度、Flash Attention、线程、端口</td></tr>
    <tr><td>本地模型</td><td>模型列表与切换入口</td></tr>
    <tr><td>运行环境</td><td>主机名、CPU、内存、显卡、驱动、系统、开机时长、磁盘</td></tr>
    <tr><td>运行日志</td><td>引擎日志实时查看，支持下载</td></tr>
  </table>
  <h3>温度数据来源</h3>
  <table>
    <tr><th style="width:200px">来源</th><th style="width:120px">权限</th><th>覆盖范围</th></tr>
    <tr><td>WMI 热区计数器</td><td>普通用户</td><td>主板 / 机箱温度</td></tr>
    <tr><td>LibreHardwareMonitor</td><td>管理员</td><td>CPU 核心、GPU 核心、显存</td></tr>
    <tr><td>ACPI 热区</td><td>管理员</td><td>兜底方案</td></tr>
  </table>
  <div class="warn">未以管理员身份运行 LibreHardwareMonitor 时，显卡温度显示为「—」属于正常现象。</div>

  <h2 id="billing">计费与限流</h2>
  <table>
    <tr><th style="width:160px">项目</th><th style="width:200px">默认值</th><th>可修改位置</th></tr>
    <tr><td>输入单价</td><td>¥0.002 / 1K tokens</td><td>系统设置</td></tr>
    <tr><td>输出单价</td><td>¥0.006 / 1K tokens</td><td>系统设置</td></tr>
    <tr><td>新密钥余额</td><td>¥10.00</td><td>系统设置</td></tr>
    <tr><td>日额度</td><td>200,000 tokens</td><td>系统设置 / 单密钥编辑</td></tr>
    <tr><td>限流</td><td>60 次 / 分钟</td><td>系统设置</td></tr>
  </table>
  <div class="code"><button class="copy">复制</button><pre>费用 = 输入 tokens / 1000 × 输入单价 + 输出 tokens / 1000 × 输出单价</pre></div>
  <div class="note">控制台内对话归属主密钥用于统计，但不扣该密钥余额；外部带密钥的请求正常扣费。</div>

  <h2 id="logs">日志与用量</h2>
  <ul>
    <li>用量统计默认展示近 7 天，可切换今天 / 7 天 / 14 天 / 30 天</li>
    <li>曲线与明细表同步筛选，按日期倒序，支持导出 CSV</li>
    <li>请求日志保留最近 500 条，落盘于 <code>C:\AI\gateway\data\logs.json</code>，重启不丢</li>
    <li>日志支持按密钥 ID 与日期筛选，字段为时间、密钥、输入 / 输出 tokens</li>
  </ul>

  <h2 id="console">控制台</h2>
  <table>
    <tr><th style="width:130px">页面</th><th>功能</th></tr>
    <tr><td>概览</td><td>今日数据、14 天曲线、快捷入口、周期汇总、运行概况</td></tr>
    <tr><td>对话</td><td>原生流式对话，温度与模型切换，停止与清空</td></tr>
    <tr><td>密钥管理</td><td>新建 / 查看 / 编辑 / 充值 / 停用 / 删除</td></tr>
    <tr><td>用量统计</td><td>日期筛选、曲线、明细、CSV 导出</td></tr>
    <tr><td>请求日志</td><td>密钥与日期筛选</td></tr>
    <tr><td>API 测试</td><td>自动填入密钥、完整参数模板、复制 JSON / 复制 curl、显示耗时</td></tr>
    <tr><td>系统设置</td><td>单价、默认额度、限流、修改密码</td></tr>
    <tr><td>模型信息</td><td>采样参数调整、模型文件列表、推理参数表</td></tr>
    <tr><td>运行监控</td><td>见「运行监控」章节</td></tr>
  </table>

  <h2 id="security">安全说明</h2>
  <ul>
    <li>管理员密码使用 scrypt 加盐哈希存储</li>
    <li>会话使用 HMAC-SHA256 签名的 HttpOnly Cookie</li>
    <li>密钥保存 sha256 哈希与明文副本，便于随时查看</li>
    <li>推理与数据全部在本机完成，不经过第三方服务</li>
  </ul>
  <div class="danger">明文密钥保存在 <code>C:\AI\gateway\config.json</code>。可读取该文件的程序即可获得全部密钥，请勿在多人共用机器上沿用此配置。</div>

  <h2 id="faq">常见问题</h2>
  <h3>复制 JSON 后调用返回 401</h3>
  <p>密钥在请求头而非请求体。使用控制台 API 测试页的「复制 curl」可连同密钥一起复制。</p>
  <h3>为什么密钥显示为 sk-live-3a5143b3…</h3>
  <p>列表中展示的是前缀，用于识别。点「查看」可获取完整密钥。</p>
  <h3>对话未计入用量</h3>
  <p>控制台对话归属主密钥。若日志为空，可能是网关刚重启，发送一次请求即可看到记录。</p>
  <h3>切换模型后请求报错</h3>
  <p>切换会重启引擎，约 10 秒内不可用，等待重启完成后再调用。</p>
  <h3>外网无法访问</h3>
  <p>检查运行监控中隧道是否在线、frpc 进程是否运行，以及 <code>C:\frp\frpc.toml</code> 的域名配置。</p>
  <h3>8080 界面异常</h3>
  <p>该界面为 llama.cpp 自带页面。若浏览器缓存了旧跳转页，使用 <code>Ctrl+Shift+R</code> 强刷，或访问带 <code>?v=2</code> 的地址。</p>
  <h3>显卡温度一直显示横杠</h3>
  <p>需要以管理员身份运行 LibreHardwareMonitor 并开启 Web Server（8085）。</p>
  <h3>响应速度明显变慢</h3>
  <p>查看显存占用是否接近 8 GB，接近上限会退化为内存计算。可切换至 4B 或 1.5B 模型，或降低上下文长度。</p>

  <h2 id="specs">参数速查</h2>
  <h3>引擎启动参数</h3>
  <table>
    <tr><th style="width:180px">参数</th><th style="width:140px">当前值</th><th>说明</th></tr>
    <tr><td>-c</td><td>32768</td><td>上下文窗口</td></tr>
    <tr><td>-ngl</td><td>99</td><td>卸载到 GPU 的层数</td></tr>
    <tr><td>-t</td><td>6</td><td>CPU 线程数</td></tr>
    <tr><td>-ctk / -ctv</td><td>q4_0</td><td>KV 缓存量化精度</td></tr>
    <tr><td>-fa</td><td>on</td><td>Flash Attention</td></tr>
    <tr><td>--cache-reuse</td><td>512</td><td>前缀缓存复用块大小</td></tr>
  </table>
  <h3>硬件规格</h3>
  <table>
    <tr><th style="width:180px">项目</th><th>规格</th></tr>
    <tr><td>CPU</td><td>Intel Core i5-9400F · 6 核 6 线程 · 2.9 GHz</td></tr>
    <tr><td>内存</td><td>24 GB</td></tr>
    <tr><td>显卡</td><td>AMD Radeon RX 580 2048SP · 8 GB</td></tr>
    <tr><td>推理后端</td><td>Vulkan（该卡无 CUDA / ROCm 支持）</td></tr>
  </table>
      </main>

      <nav class="docs-toc">
        <b>本页目录</b>
        <a
          v-for="it in toc"
          :key="it.id"
          :href="'#' + it.id"
          @click.prevent="scrollToId(it.id)"
        >{{ it.t }}</a>
      </nav>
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

.local-ai-docs{color:var(--el-text-color-primary);font-size:14px;line-height:1.8}
.local-ai-docs .docs-layout{display:flex;gap:20px;align-items:flex-start}
.local-ai-docs .docs-side{width:210px;flex:none;position:sticky;top:0;align-self:flex-start;max-height:calc(100vh - 160px);overflow-y:auto;background:var(--el-fill-color-lighter);border:1px solid var(--el-border-color-lighter);border-radius:12px;padding:8px 0}
.local-ai-docs .docs-side .grp{padding:12px 18px 4px;font-size:12px;color:var(--el-text-color-secondary);font-weight:600;letter-spacing:.5px}
.local-ai-docs .docs-side a{display:block;padding:6px 18px;font-size:13px;color:var(--el-text-color-regular);border-left:2px solid transparent;text-decoration:none;cursor:pointer}
.local-ai-docs .docs-side a:hover{background:var(--el-fill-color-light);color:var(--el-color-primary-dark-2)}
.local-ai-docs .docs-side a.on{background:var(--el-color-primary-light-9);color:var(--el-color-primary-dark-2);border-left-color:var(--el-color-primary-dark-2);font-weight:500}
.local-ai-docs .docs-main{flex:1;min-width:0;max-width:900px;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:14px;padding:28px 36px 60px}
.local-ai-docs .docs-main h1{font-size:26px;font-weight:600;margin:0 0 10px;line-height:1.4}
.local-ai-docs .docs-main h2{font-size:19px;font-weight:600;margin:36px 0 14px;scroll-margin-top:16px}
.local-ai-docs .docs-main h3{font-size:15px;font-weight:600;margin:24px 0 10px;scroll-margin-top:16px}
.local-ai-docs .docs-main p,.local-ai-docs .docs-main ul,.local-ai-docs .docs-main ol{color:var(--el-text-color-regular)}
.local-ai-docs .docs-main ul,.local-ai-docs .docs-main ol{padding-left:22px}
.local-ai-docs .docs-main li{margin:5px 0}
.local-ai-docs .desc{color:var(--el-text-color-regular);margin:0 0 20px}
.local-ai-docs .meta{color:var(--el-text-color-secondary);font-size:12.5px;margin-bottom:28px;padding-bottom:16px;border-bottom:1px solid var(--el-border-color-lighter)}
.local-ai-docs code{background:var(--el-fill-color-light);color:var(--el-color-danger-dark-2);padding:1px 6px;border-radius:4px;font-family:Menlo,Consolas,monospace;font-size:12.5px}
.local-ai-docs .code{position:relative;margin:12px 0 20px}
.local-ai-docs .code pre{background:#1e1e1e;color:#d4d4d4;padding:30px 18px 16px;border-radius:8px;overflow:auto;font-family:Menlo,Consolas,monospace;font-size:12.5px;line-height:1.75;margin:0;white-space:pre-wrap;word-break:break-all}
.local-ai-docs .code .lang{position:absolute;top:8px;left:18px;font-size:11px;color:#8a8a8a}
.local-ai-docs .code .copy{position:absolute;top:7px;right:10px;font-size:11px;color:#c9d1d9;background:#2d2d2d;border:none;border-radius:4px;padding:3px 9px;cursor:pointer;z-index:2}
.local-ai-docs .code .copy:hover{background:#3d3d3d}
.local-ai-docs table{width:100%;border-collapse:collapse;margin:12px 0 20px;font-size:13px}
.local-ai-docs th{background:var(--el-fill-color-light);color:var(--el-text-color-primary);font-weight:600;text-align:left;padding:10px 14px;border-bottom:1px solid var(--el-border-color-lighter)}
.local-ai-docs td{padding:10px 14px;border-bottom:1px solid var(--el-fill-color-light);color:var(--el-text-color-regular);vertical-align:top}
.local-ai-docs td:first-child{color:var(--el-text-color-primary);font-weight:500}
.local-ai-docs tr:hover td{background:var(--el-fill-color-lighter)}
.local-ai-docs .req{color:var(--el-color-danger-dark-2);font-size:12px}
.local-ai-docs .opt{color:var(--el-text-color-secondary);font-size:12px}
.local-ai-docs .note{border-left:3px solid var(--el-color-primary-dark-2);background:var(--el-color-primary-light-9);padding:10px 14px;border-radius:0 4px 4px 0;margin:14px 0;color:var(--el-text-color-primary);font-size:13px}
.local-ai-docs .warn{border-left:3px solid var(--el-color-warning);background:var(--el-color-warning-light-9);padding:10px 14px;border-radius:0 4px 4px 0;margin:14px 0;color:var(--el-text-color-primary);font-size:13px}
.local-ai-docs .danger{border-left:3px solid var(--el-color-danger-dark-2);background:var(--el-color-danger-light-9);padding:10px 14px;border-radius:0 4px 4px 0;margin:14px 0;color:var(--el-text-color-primary);font-size:13px}
.local-ai-docs .docs-toc{width:160px;flex:none;position:sticky;top:0;align-self:flex-start;font-size:12.5px;max-height:calc(100vh - 160px);overflow-y:auto;background:var(--el-bg-color);border:1px solid var(--el-border-color-lighter);border-radius:12px;padding:12px 14px}
.local-ai-docs .docs-toc b{display:block;color:var(--el-text-color-secondary);font-size:12px;font-weight:600;margin-bottom:8px}
.local-ai-docs .docs-toc a{display:block;padding:4px 0;color:var(--el-text-color-secondary);text-decoration:none;cursor:pointer}
.local-ai-docs .docs-toc a:hover{color:var(--el-color-primary-dark-2)}
.local-ai-docs a{color:var(--el-color-primary-dark-2);text-decoration:none}
.local-ai-docs a:hover{text-decoration:underline}
.local-ai-docs .docs-main .code pre{color:#d4d4d4}
@media (max-width: 1300px){.local-ai-docs .docs-toc{display:none}}
@media (max-width: 900px){.local-ai-docs .docs-side{display:none}.local-ai-docs .docs-main{padding:20px 16px 48px}}

</style>
