<script lang="ts" setup>
import { computed, reactive, watch } from 'vue';

import { ElMessage } from 'element-plus';

import type { HostSavePayload, ManagedHost } from '#/api/hosts';

const props = defineProps<{
  modelValue: boolean;
  editingHost: ManagedHost | null;
  saving: boolean;
}>();

const emit = defineEmits<{
  'update:modelValue': [value: boolean];
  submit: [payload: HostSavePayload];
}>();

const form = reactive({
  name: '',
  host: '',
  port: 22 as number,
  username: 'root',
  osType: 'linux',
  authType: 'password',
  password: '',
  privateKey: '',
  remark: '',
  enabled: true,
});

const visible = computed({
  get: () => props.modelValue,
  set: (value: boolean) => emit('update:modelValue', value),
});

function resetForm() {
  form.name = '';
  form.host = '';
  form.port = 22;
  form.username = 'root';
  form.osType = 'linux';
  form.authType = 'password';
  form.password = '';
  form.privateKey = '';
  form.remark = '';
  form.enabled = true;
}

function fillForm(h: ManagedHost) {
  form.name = h.name;
  form.host = h.host;
  form.port = h.port;
  form.username = h.username;
  form.osType = h.osType;
  form.authType = h.authType;
  form.password = '';
  form.privateKey = '';
  form.remark = h.remark || '';
  form.enabled = h.enabled;
}

function submit() {
  if (!form.name.trim() || !form.host.trim() || !form.username.trim()) {
    ElMessage.warning('名称、地址、用户名必填');
    return;
  }
  if (!form.port || form.port < 1 || form.port > 65535) {
    ElMessage.warning('端口需在 1-65535 之间');
    return;
  }
  // 新增时必须提供凭证；编辑时留空表示沿用已保存的凭证。
  if (!props.editingHost) {
    if (form.authType === 'password' && !form.password) {
      ElMessage.warning('请填写密码');
      return;
    }
    if (form.authType === 'key' && !form.privateKey.trim()) {
      ElMessage.warning('请填写私钥');
      return;
    }
  }
  const payload: HostSavePayload = {
    name: form.name.trim(),
    host: form.host.trim(),
    port: Number(form.port),
    username: form.username.trim(),
    osType: form.osType,
    authType: form.authType,
    password: form.password || undefined,
    privateKey: form.privateKey || undefined,
    remark: form.remark,
    enabled: form.enabled,
  };
  emit('submit', payload);
}

watch(
  () => props.modelValue,
  (open) => {
    if (!open) return;
    if (props.editingHost) fillForm(props.editingHost);
    else resetForm();
  },
);

resetForm();
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="editingHost ? '编辑主机' : '新增主机'"
    width="620px"
    :close-on-click-modal="false"
  >
    <p class="host-form-lead">通过 SSH 接入主机，保存后可测试连接并查看远程指标。</p>
    <el-form label-width="90px" @submit.prevent>
      <el-form-item label="名称" required>
        <el-input v-model="form.name" placeholder="如：腾讯云服务器 / 我的 Windows 电脑" />
      </el-form-item>
      <el-form-item label="地址" required>
        <div class="host-form-address">
          <el-input v-model="form.host" placeholder="IP 或域名" />
          <el-input-number
            v-model="form.port"
            class="host-form-port"
            :min="1"
            :max="65535"
            :controls="false"
            placeholder="22"
            aria-label="SSH 端口"
          />
        </div>
      </el-form-item>
      <el-form-item label="用户名" required>
        <el-input v-model="form.username" placeholder="ubuntu / root / Administrator" />
      </el-form-item>
      <el-form-item label="系统类型">
        <el-select v-model="form.osType" class="host-form-os">
          <el-option label="Linux / macOS" value="linux" />
          <el-option label="Windows" value="windows" />
        </el-select>
      </el-form-item>
      <el-form-item label="认证方式">
        <el-radio-group v-model="form.authType">
          <el-radio value="password">密码</el-radio>
          <el-radio value="key">私钥</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item v-if="form.authType === 'password'" label="密码">
        <div class="host-form-credential">
          <el-input
            v-model="form.password"
            type="password"
            show-password
            :placeholder="editingHost ? '留空则保持不变' : 'SSH 登录密码'"
          />
          <span v-if="editingHost?.hasPassword" class="host-form-hint">
            已保存密码，留空表示保持不变
          </span>
        </div>
      </el-form-item>
      <el-form-item v-else label="私钥">
        <div class="host-form-credential">
          <el-input
            v-model="form.privateKey"
            type="textarea"
            :rows="6"
            :placeholder="
              editingHost ? '留空则保持不变' : '-----BEGIN OPENSSH PRIVATE KEY----- ...'
            "
          />
          <span v-if="editingHost?.hasKey" class="host-form-hint">
            已保存私钥，留空表示保持不变
          </span>
        </div>
      </el-form-item>
      <el-form-item label="备注">
        <el-input v-model="form.remark" placeholder="用途、位置等" />
      </el-form-item>
      <el-form-item label="启用">
        <el-switch v-model="form.enabled" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="submit">保存</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.host-form-lead {
  margin: -4px 0 16px;
  color: var(--el-text-color-secondary, #909399);
  font-size: 12.5px;
  line-height: 1.6;
}

.host-form-address {
  display: flex;
  width: 100%;
  gap: 8px;
}

.host-form-address > :first-child {
  flex: 1 1 auto;
  min-width: 0;
}

.host-form-port {
  width: 120px;
  flex: 0 0 auto;
}

.host-form-os {
  width: 200px;
  max-width: 100%;
}

.host-form-credential {
  display: flex;
  flex-direction: column;
  width: 100%;
  gap: 4px;
}

.host-form-hint {
  color: var(--el-text-color-secondary, #909399);
  font-size: 11.5px;
  line-height: 1.5;
}

@media (max-width: 520px) {
  .host-form-address {
    flex-wrap: wrap;
  }

  .host-form-port {
    width: 100%;
  }

  .host-form-os {
    width: 100%;
  }
}
</style>
