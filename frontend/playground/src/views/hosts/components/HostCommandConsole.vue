<script lang="ts" setup>
import { computed, nextTick, ref, watch } from 'vue';

import { ElMessage } from 'element-plus';

import { hostsApi, type HostCommandLog, type ManagedHost } from '#/api/hosts';

interface TextareaHandle {
  focus: () => void;
}

const props = defineProps<{
  host: ManagedHost;
  logs: HostCommandLog[];
}>();

const emit = defineEmits<{
  executed: [];
}>();

const command = ref('');
const executing = ref(false);
const consoleOutput = ref('');
const execInfo = ref('');
const execFailed = ref(false);
const inputRef = ref<TextareaHandle | null>(null);

const dangerVisible = ref(false);
const dangerAck = ref(false);
const pendingCommand = ref('');
const pendingReasons = ref<string[]>([]);

const DANGEROUS_RULES: Array<{ label: string; re: RegExp }> = [
  {
    label: '递归/强制删除文件（rm -rf）',
    re: /\brm\s+(?:-[^\s]*[rf][^\s]*|--recursive|--force)\b/i,
  },
  {
    label: '关机、重启或停止系统',
    re: /\b(?:shutdown|reboot|poweroff|halt)\b|\b(?:init|telinit)\s+[06]\b/i,
  },
  { label: '格式化文件系统（mkfs）', re: /\bmkfs(?:\.\w+)?\b/i },
  { label: '底层磁盘写入（dd of=）', re: /\bdd\b[^\n]*\bof=/i },
  { label: '格式化磁盘/分区（format）', re: /\bformat\s+(?:[a-z]:|\/dev\/)/i },
  {
    label: '删除数据库结构（DROP / TRUNCATE TABLE）',
    re: /\b(?:drop\s+(?:table|database|schema)|truncate\s+table)\b/i,
  },
  {
    label: 'Fork 炸弹（:(){ :|:& };:）',
    re: /:\(\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;\s*:/,
  },
  {
    label: '磁盘分区/擦除操作（fdisk / parted / wipefs）',
    re: /\b(?:wipefs|fdisk|parted|sgdisk)\b/i,
  },
  {
    label: '危险的权限放开（chmod 777 /）',
    re: /\bchmod\s+(?:-R\s+)?777\s+\/(?:\s|$)/i,
  },
  {
    label: '递归强制删除（Windows del / rd / Remove-Item）',
    re: /\b(?:del|rd|rmdir)\s+\/[sqf]|\bRemove-Item\b[^\n]*-(?:Recurse|Force)/i,
  },
];

const dangerReasons = computed(() => {
  const cmd = command.value;
  if (!cmd.trim()) return [];
  return DANGEROUS_RULES.filter((rule) => rule.re.test(cmd)).map((rule) => rule.label);
});

const isDangerous = computed(() => dangerReasons.value.length > 0);
const shellName = computed(() =>
  props.host.osType === 'windows' ? 'Windows 默认 Shell' : 'Linux Shell',
);
const sendTargetText = computed(
  () => props.host.name + ' · ' + props.host.host + ' · SSH',
);

function requestExecute() {
  if (executing.value) return;
  const cmd = command.value.trim();
  if (!cmd) {
    ElMessage.warning('请输入命令');
    return;
  }
  if (isDangerous.value) {
    pendingCommand.value = cmd;
    pendingReasons.value = [...dangerReasons.value];
    dangerAck.value = false;
    dangerVisible.value = true;
    return;
  }
  void executeCommand(cmd);
}

function confirmDanger() {
  if (!dangerAck.value || executing.value) return;
  dangerVisible.value = false;
  void executeCommand(pendingCommand.value);
}

async function executeCommand(cmd: string) {
  const id = props.host.id;
  if (executing.value) return;
  executing.value = true;
  consoleOutput.value = '';
  execInfo.value = '';
  execFailed.value = false;
  try {
    const res = await hostsApi.exec(id, cmd);
    if (props.host.id !== id) return;
    consoleOutput.value = res.output || '(无输出)';
    execInfo.value =
      '退出码 ' +
      res.exitCode +
      ' · 耗时 ' +
      res.durationMs +
      ' ms' +
      (res.truncated ? ' · 输出已截断' : '');
    execFailed.value = res.exitCode !== 0;
    emit('executed');
  } catch (error: any) {
    if (props.host.id !== id) return;
    consoleOutput.value = error?.message || String(error);
    execInfo.value = '执行失败';
    execFailed.value = true;
    emit('executed');
  } finally {
    if (props.host.id === id) executing.value = false;
  }
}

function reuseLog(log: HostCommandLog) {
  command.value = log.command;
  void nextTick(() => inputRef.value?.focus());
}

watch(
  () => props.host.id,
  () => {
    command.value = '';
    consoleOutput.value = '';
    execInfo.value = '';
    execFailed.value = false;
    executing.value = false;
    dangerVisible.value = false;
    dangerAck.value = false;
    pendingCommand.value = '';
    pendingReasons.value = [];
  },
);

defineExpose({ reuseLog });
</script>

<template>
  <section class="command-console" aria-label="远程命令">
    <div class="hc-target" role="note" aria-label="命令执行目标">
      <span class="hc-target-icon" aria-hidden="true">SSH</span>
      <div class="hc-target-body">
        <div class="hc-target-line">
          <span class="hc-target-name">{{ host.name }}</span>
          <span class="hc-dot">·</span>
          <span>{{ host.host }}</span>
          <span class="hc-dot">·</span>
          <span>SSH</span>
          <span class="hc-target-chip">{{ host.osType === 'windows' ? 'Windows' : 'Linux' }}</span>
        </div>
        <div class="hc-target-sub">
          {{ host.username }}@{{ host.host }}:{{ host.port }} · 命令会通过 SSH 在该主机上执行
        </div>
      </div>
    </div>

    <div class="hc-label-row">
      <span class="hc-label">命令内容</span>
      <span class="hc-hint">{{ shellName }} · Ctrl + Enter 执行</span>
    </div>
    <el-input
      ref="inputRef"
      v-model="command"
      type="textarea"
      :rows="4"
      resize="vertical"
      placeholder="输入要执行的命令，例如 df -h 或 systemctl status self_backend"
      aria-label="远程命令内容"
      @keydown.ctrl.enter.prevent="requestExecute"
    />

    <div v-if="isDangerous" class="hc-danger-hint" role="status">
      <span class="hc-danger-tag">风险</span>
      检测到高风险特征：{{ dangerReasons.join('、') }}。发送前将要求二次确认。
    </div>

    <div class="hc-actions">
      <span class="hc-send-target" :title="'执行目标：' + sendTargetText">
        发送目标：{{ sendTargetText }}
      </span>
      <el-button @click="command = ''">清空</el-button>
      <el-button type="primary" :loading="executing" @click="requestExecute">
        执行命令
      </el-button>
    </div>

    <div v-if="consoleOutput || execInfo" class="hc-result">
      <div class="hc-result-head">
        <span class="hc-result-label">执行结果</span>
        <span class="hc-result-meta" :class="{ 'is-failed': execFailed }">{{ execInfo }}</span>
      </div>
      <pre class="hc-output" tabindex="0">{{ consoleOutput }}</pre>
    </div>

    <div v-if="logs.length > 0" class="hc-recent">
      <div class="hc-recent-head">
        <span>最近命令</span>
        <span>点击复用</span>
      </div>
      <button
        v-for="l in logs.slice(0, 8)"
        :key="l.id"
        type="button"
        class="hc-recent-item"
        @click="reuseLog(l)"
      >
        <span class="hc-recent-cmd">{{ l.command }}</span>
        <span class="hc-recent-meta">
          <span :class="l.exitCode === 0 ? 'is-ok' : 'is-fail'">{{ l.exitCode }}</span>
          · {{ l.durationMs }} ms
        </span>
      </button>
    </div>

    <el-dialog
      v-model="dangerVisible"
      title="危险命令二次确认"
      width="580px"
      :close-on-click-modal="false"
    >
      <div class="hc-danger-banner">
        <strong>此命令可能造成数据丢失、服务中断或系统不可用。</strong>
        <span>请再次核对目标主机与命令内容后再执行。</span>
      </div>
      <dl class="hc-danger-facts">
        <div>
          <dt>目标主机</dt>
          <dd>
            {{ host.name }} · {{ host.host }} · SSH（{{ host.username }}@{{ host.host }}:{{
              host.port
            }}）
          </dd>
        </div>
        <div>
          <dt>风险特征</dt>
          <dd>{{ pendingReasons.join('、') }}</dd>
        </div>
      </dl>
      <pre class="hc-danger-command">{{ pendingCommand }}</pre>
      <el-checkbox v-model="dangerAck">
        我已确认目标主机与命令内容，并了解可能造成的后果
      </el-checkbox>
      <template #footer>
        <el-button @click="dangerVisible = false">取消</el-button>
        <el-button
          type="danger"
          :disabled="!dangerAck"
          :loading="executing"
          @click="confirmDanger"
        >
          确认执行
        </el-button>
      </template>
    </el-dialog>
  </section>
</template>

<style scoped>
.command-console {
  --hc-terminal-bg: #11161f;
  --hc-terminal-text: #e6ebf5;
  padding: 18px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 14px;
  background: var(--el-bg-color, #ffffff);
  color: var(--el-text-color-primary, #303133);
}

.hc-target {
  display: flex;
  align-items: center;
  gap: 12px;
  padding: 12px 14px;
  border: 1px solid var(--el-color-primary-light-7, #c6e2ff);
  border-radius: 12px;
  background: var(--el-color-primary-light-9, #ecf5ff);
}

.hc-target-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  flex: 0 0 auto;
  width: 40px;
  height: 40px;
  border: 1px solid var(--el-color-primary-light-5, #a0cfff);
  border-radius: 10px;
  background: var(--el-bg-color, #ffffff);
  color: var(--el-color-primary, #409eff);
  font-size: 11px;
  font-weight: 700;
  letter-spacing: 0.02em;
}

.hc-target-body {
  min-width: 0;
}

.hc-target-line {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 5px;
  color: var(--el-text-color-primary, #303133);
  font-size: 14px;
  font-weight: 600;
  overflow-wrap: anywhere;
}

.hc-target-name {
  font-weight: 700;
}

.hc-dot {
  color: var(--el-text-color-secondary, #909399);
  font-weight: 400;
}

.hc-target-chip {
  padding: 1px 7px;
  border: 1px solid var(--el-border-color-light, #e4e7ed);
  border-radius: 999px;
  background: var(--el-bg-color, #ffffff);
  color: var(--el-text-color-regular, #606266);
  font-size: 11px;
  font-weight: 500;
}

.hc-target-sub {
  margin-top: 3px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12px;
  line-height: 1.5;
  overflow-wrap: anywhere;
}

.hc-label-row {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin: 16px 0 6px;
}

.hc-label {
  color: var(--el-text-color-primary, #303133);
  font-size: 13px;
  font-weight: 600;
}

.hc-hint {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11px;
}

.hc-danger-hint {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 8px;
  margin-top: 8px;
  padding: 8px 10px;
  border: 1px solid var(--el-color-danger-light-7, #fbc4c4);
  border-radius: 8px;
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger, #f56c6c);
  font-size: 12px;
  line-height: 1.5;
}

.hc-danger-tag {
  padding: 0 6px;
  border-radius: 4px;
  background: var(--el-color-danger, #f56c6c);
  color: #ffffff;
  font-size: 11px;
  line-height: 18px;
}

.hc-actions {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: flex-end;
  gap: 8px;
  margin-top: 10px;
}

.hc-send-target {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hc-result {
  margin-top: 14px;
}

.hc-result-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 6px;
  margin-bottom: 6px;
  font-size: 12px;
}

.hc-result-label {
  color: var(--el-text-color-primary, #303133);
  font-weight: 600;
}

.hc-result-meta {
  color: var(--el-color-success, #67c23a);
  font-variant-numeric: tabular-nums;
}

.hc-result-meta.is-failed {
  color: var(--el-color-danger, #f56c6c);
}

.hc-output {
  max-height: 320px;
  margin: 0;
  padding: 12px 14px;
  overflow: auto;
  border-radius: 10px;
  background: var(--hc-terminal-bg);
  color: var(--hc-terminal-text);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  line-height: 1.65;
  white-space: pre-wrap;
  word-break: break-word;
}

.hc-recent {
  margin-top: 16px;
  padding-top: 12px;
  border-top: 1px solid var(--el-border-color-lighter, #ebeef5);
}

.hc-recent-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 6px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
}

.hc-recent-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  width: 100%;
  margin-top: 5px;
  padding: 7px 10px;
  border: 1px solid var(--el-border-color-lighter, #ebeef5);
  border-radius: 8px;
  background: transparent;
  color: inherit;
  font: inherit;
  text-align: left;
  cursor: pointer;
  transition: border-color 0.16s ease, background-color 0.16s ease;
}

.hc-recent-item:hover {
  border-color: var(--el-color-primary-light-5, #a0cfff);
  background: var(--el-color-primary-light-9, #ecf5ff);
}

.hc-recent-cmd {
  min-width: 0;
  flex: 1 1 auto;
  overflow: hidden;
  color: var(--el-text-color-regular, #606266);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12px;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.hc-recent-meta {
  flex: 0 0 auto;
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  font-variant-numeric: tabular-nums;
}

.hc-recent-meta .is-ok {
  color: var(--el-color-success, #67c23a);
}

.hc-recent-meta .is-fail {
  color: var(--el-color-danger, #f56c6c);
}

.hc-danger-banner {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 12px 14px;
  border: 1px solid var(--el-color-danger-light-7, #fbc4c4);
  border-radius: 10px;
  background: var(--el-color-danger-light-9, #fef0f0);
  color: var(--el-color-danger, #f56c6c);
  font-size: 12.5px;
  line-height: 1.6;
}

.hc-danger-facts {
  margin: 14px 0 10px;
}

.hc-danger-facts > div {
  display: flex;
  gap: 10px;
  margin-bottom: 6px;
  font-size: 12.5px;
  line-height: 1.6;
}

.hc-danger-facts dt {
  flex: 0 0 auto;
  color: var(--el-text-color-secondary, #909399);
}

.hc-danger-facts dd {
  min-width: 0;
  margin: 0;
  color: var(--el-text-color-regular, #606266);
  overflow-wrap: anywhere;
}

.hc-danger-command {
  max-height: 160px;
  margin: 0 0 14px;
  padding: 10px 12px;
  overflow: auto;
  border: 1px solid var(--el-border-color, #dcdfe6);
  border-radius: 8px;
  background: var(--el-fill-color-light, #f5f7fa);
  color: var(--el-text-color-primary, #303133);
  font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
  font-size: 12.5px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
}
</style>
