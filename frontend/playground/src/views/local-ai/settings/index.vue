<script lang="ts" setup>
import { onMounted, reactive, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { localAiGet, localAiPost } from '#/api/local-ai';

import { CARD_CLASS } from '../utils';

const loading = ref(false);
const saving = ref(false);
const form = reactive<any>({
  inputPer1K: 0,
  outputPer1K: 0,
  currency: '¥',
  balance: 0,
  dailyTokenLimit: 0,
  rateLimitPerMin: 0,
  upstream: '',
});
const embed = ref<any>({ token: '', url: '', localUrl: '', note: '' });
const pwd = reactive({ oldPassword: '', newPassword: '', confirm: '' });
const changingPwd = ref(false);

async function load() {
  loading.value = true;
  try {
    const s: any = await localAiGet('/admin/api/settings');
    form.inputPer1K = s?.pricing?.inputPer1K ?? 0;
    form.outputPer1K = s?.pricing?.outputPer1K ?? 0;
    form.currency = s?.pricing?.currency || '¥';
    form.balance = s?.defaults?.balance ?? 0;
    form.dailyTokenLimit = s?.defaults?.dailyTokenLimit ?? 0;
    form.rateLimitPerMin = s?.rateLimitPerMin ?? 0;
    form.upstream = s?.upstream || '';
    try {
      const e: any = await localAiGet('/admin/api/embed');
      embed.value = e || embed.value;
    } catch {
      // ignore
    }
  } catch (e: any) {
    ElMessage.error(e?.message || '加载设置失败');
  } finally {
    loading.value = false;
  }
}

async function save() {
  saving.value = true;
  try {
    await localAiPost('/admin/api/settings', {
      pricing: {
        inputPer1K: Number(form.inputPer1K) || 0,
        outputPer1K: Number(form.outputPer1K) || 0,
        currency: form.currency || '¥',
      },
      defaults: {
        balance: Number(form.balance) || 0,
        dailyTokenLimit: Number(form.dailyTokenLimit) || 0,
      },
      rateLimitPerMin: Number(form.rateLimitPerMin) || 0,
    });
    ElMessage.success('设置已保存');
    await load();
  } catch (e: any) {
    ElMessage.error(e?.message || '保存失败');
  } finally {
    saving.value = false;
  }
}

async function changePassword() {
  if (!pwd.oldPassword) return ElMessage.warning('请输入原密码');
  if (pwd.newPassword.length < 6) return ElMessage.warning('新密码至少 6 位');
  if (pwd.newPassword !== pwd.confirm) return ElMessage.warning('两次输入的新密码不一致');
  changingPwd.value = true;
  try {
    await localAiPost('/admin/api/password', { oldPassword: pwd.oldPassword, newPassword: pwd.newPassword });
    ElMessage.success('密码已修改');
    pwd.oldPassword = '';
    pwd.newPassword = '';
    pwd.confirm = '';
  } catch (e: any) {
    ElMessage.error(e?.message || '修改密码失败');
  } finally {
    changingPwd.value = false;
  }
}

function copy(text: string) {
  navigator.clipboard?.writeText(text).then(
    () => ElMessage.success('已复制'),
    () => ElMessage.warning('复制失败'),
  );
}

onMounted(load);
</script>

<template>
  <div class="h-full overflow-y-auto p-4" v-loading="loading">
    <div class="mb-3">
      <div class="text-lg font-semibold">系统设置</div>
      <div class="text-xs text-gray-400">计费、额度、限流与安全问题</div>
    </div>

    <div class="grid gap-3 xl:grid-cols-2">
      <div :class="CARD_CLASS">
        <div class="mb-3 font-medium">计费与默认额度</div>
        <el-form label-width="130px" size="small">
          <el-form-item label="币种符号">
            <el-input v-model="form.currency" style="width: 120px" />
          </el-form-item>
          <el-form-item label="输入单价 / 1K">
            <el-input-number v-model="form.inputPer1K" :min="0" :precision="6" :step="0.001" controls-position="right" />
          </el-form-item>
          <el-form-item label="输出单价 / 1K">
            <el-input-number v-model="form.outputPer1K" :min="0" :precision="6" :step="0.001" controls-position="right" />
          </el-form-item>
          <el-form-item label="新密钥默认余额">
            <el-input-number v-model="form.balance" :min="0" :precision="2" :step="1" controls-position="right" />
          </el-form-item>
          <el-form-item label="新密钥日 Token 额度">
            <el-input-number v-model="form.dailyTokenLimit" :min="0" :step="10000" controls-position="right" />
            <span class="ml-2 text-xs text-gray-400">0 表示不限</span>
          </el-form-item>
          <el-form-item label="每分钟限流">
            <el-input-number v-model="form.rateLimitPerMin" :min="0" :step="1" controls-position="right" />
            <span class="ml-2 text-xs text-gray-400">0 表示不限</span>
          </el-form-item>
          <el-form-item label="上游地址">
            <span class="break-all text-xs text-gray-500">{{ form.upstream || '—' }}</span>
          </el-form-item>
        </el-form>
        <div class="mt-2 text-right">
          <el-button type="primary" size="small" :loading="saving" @click="save">保存设置</el-button>
        </div>
      </div>

      <div class="space-y-3">
        <div :class="CARD_CLASS">
          <div class="mb-2 font-medium">嵌入令牌</div>
          <el-alert type="warning" :closable="false" show-icon class="mb-3" title="该令牌等同管理员权限，仅用于受信任的嵌入场景，切勿泄露或写入前端代码。" />
          <div class="mb-2 text-xs text-gray-400">令牌</div>
          <div class="flex items-center gap-2">
            <code class="min-w-0 flex-1 break-all rounded bg-gray-50 p-2 text-xs dark:bg-gray-800">{{ embed.token || '—' }}</code>
            <el-button size="small" @click="copy(embed.token)">复制</el-button>
          </div>
          <div class="mt-3 mb-1 text-xs text-gray-400">公网嵌入地址</div>
          <div class="flex items-center gap-2">
            <code class="min-w-0 flex-1 break-all rounded bg-gray-50 p-2 text-xs dark:bg-gray-800">{{ embed.url || '—' }}</code>
            <el-button size="small" @click="copy(embed.url)">复制</el-button>
          </div>
          <div class="mt-1 text-[11px] text-gray-400">{{ embed.note }}</div>
        </div>

        <div :class="CARD_CLASS">
          <div class="mb-3 font-medium">修改管理员密码</div>
          <el-form label-width="90px" size="small">
            <el-form-item label="原密码">
              <el-input v-model="pwd.oldPassword" type="password" show-password autocomplete="current-password" />
            </el-form-item>
            <el-form-item label="新密码">
              <el-input v-model="pwd.newPassword" type="password" show-password autocomplete="new-password" />
            </el-form-item>
            <el-form-item label="确认新密码">
              <el-input v-model="pwd.confirm" type="password" show-password autocomplete="new-password" />
            </el-form-item>
          </el-form>
          <div class="text-right">
            <el-button type="primary" size="small" :loading="changingPwd" @click="changePassword">修改密码</el-button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>
