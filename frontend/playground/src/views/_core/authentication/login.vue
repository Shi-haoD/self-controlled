<script lang="ts" setup>
import type { VbenFormSchema } from '@vben/common-ui';
import type { Recordable } from '@vben/types';

import { computed, markRaw, reactive, ref, useTemplateRef } from 'vue';
import { useRouter } from 'vue-router';

import { AuthenticationLogin, SliderCaptcha, z } from '@vben/common-ui';
import { $t } from '@vben/locales';
import { preferences } from '@vben/preferences';

import { ElMessage } from 'element-plus';

import { changePassword } from '#/api/core/auth';
import { useAuthStore } from '#/store';

defineOptions({ name: 'Login' });

const authStore = useAuthStore();
const router = useRouter();

const formSchema = computed((): VbenFormSchema[] => {
  return [
    {
      component: 'VbenInput',
      componentProps: {
        placeholder: $t('authentication.usernameTip'),
      },
      fieldName: 'username',
      label: $t('authentication.username'),
      rules: z.string().min(1, { message: $t('authentication.usernameTip') }),
    },
    {
      component: 'VbenInputPassword',
      componentProps: {
        placeholder: $t('authentication.password'),
      },
      fieldName: 'password',
      label: $t('authentication.password'),
      rules: z.string().min(1, { message: $t('authentication.passwordTip') }),
    },
    {
      component: markRaw(SliderCaptcha),
      fieldName: 'captcha',
      rules: z.boolean().refine((value) => value, {
        message: $t('authentication.verifyRequiredTip'),
      }),
    },
  ];
});

const loginRef =
  useTemplateRef<InstanceType<typeof AuthenticationLogin>>('loginRef');

/** 忘记密码：只做说明弹窗，不做假的自助重置 */
const forgetPasswordVisible = ref(false);

/** 首次登录 / 管理员重置密码后：强制修改密码 */
const mustChangeDialogVisible = ref(false);
const changePwdSubmitting = ref(false);
/** 登录时输入的原密码，改密接口需要 old_password，避免让用户重复输入 */
const loginPassword = ref('');
const changePwdForm = reactive({
  confirmPassword: '',
  newPassword: '',
});

async function onSubmit(params: Recordable<any>) {
  try {
    // 传空回调：先不跳转，由本页根据 mustChangePassword 决定弹改密框还是进入首页
    const { mustChangePassword, userInfo } = await authStore.authLogin(
      params,
      async () => {
        // 故意留空，跳转交给下面的逻辑
      },
    );

    if (mustChangePassword) {
      loginPassword.value = String(params?.password ?? '');
      changePwdForm.newPassword = '';
      changePwdForm.confirmPassword = '';
      mustChangeDialogVisible.value = true;
      return;
    }

    await router.push(userInfo?.homePath || preferences.app.defaultHomePath);
  } catch {
    // 登录失败，重置验证码
    const formApi = loginRef.value?.getFormApi();
    formApi
      ?.getFieldComponentRef<InstanceType<typeof SliderCaptcha>>('captcha')
      ?.resume();
  }
}

/** 提交首次登录改密 */
async function handleChangePassword() {
  const newPassword = changePwdForm.newPassword ?? '';
  if (newPassword.length < 8) {
    ElMessage.warning('新密码长度不能少于 8 位');
    return;
  }
  if (newPassword !== changePwdForm.confirmPassword) {
    ElMessage.warning('两次输入的新密码不一致');
    return;
  }
  if (newPassword === loginPassword.value) {
    ElMessage.warning('新密码不能与原密码相同');
    return;
  }

  changePwdSubmitting.value = true;
  try {
    await changePassword({
      new_password: newPassword,
      old_password: loginPassword.value,
    });
    mustChangeDialogVisible.value = false;
    ElMessage.success('密码修改成功，请使用新密码重新登录');
    // 改密成功后旧密码已失效，直接退出登录回到登录页
    await authStore.logout();
  } catch (error: any) {
    ElMessage.error(error?.message ?? '密码修改失败，请稍后重试');
  } finally {
    changePwdSubmitting.value = false;
  }
}

/** 改密弹窗中放弃：退出登录，回到登录页 */
async function handleCancelChangePassword() {
  mustChangeDialogVisible.value = false;
  await authStore.logout();
}
</script>

<template>
  <div class="w-full">
    <AuthenticationLogin
    ref="loginRef"
    :form-schema="formSchema"
    :loading="authStore.loginLoading"
    :show-forget-password="false"
    :show-third-party-login="false"
    page-title="把每天的工作，变成能拿出手的汇报"
    page-description="工作记录 · 项目跟进 · 工时统计 · 一键生成看板与述职材料"
    @submit="onSubmit"
  >
    <!-- 忘记密码入口：本系统没有邮件服务，只能找管理员重置 -->
    <template #form-extra>
      <div class="mb-3 flex justify-end">
        <span
          class="vben-link cursor-pointer text-sm font-normal"
          @click="forgetPasswordVisible = true"
        >
          忘记密码？
        </span>
      </div>
    </template>
  </AuthenticationLogin>

  <!-- 忘记密码说明：不做假的自助重置 -->
  <el-dialog
    v-model="forgetPasswordVisible"
    title="忘记密码"
    width="460px"
    append-to-body
  >
    <div class="text-sm leading-7">
      <p>本系统<strong>未接入邮件 / 短信服务</strong>，无法自助找回或重置密码。</p>
      <p class="mt-2">
        请联系系统管理员，在「系统管理 → 用户管理」中找到你的账号，点击「重置密码」，
        管理员会把<strong>临时密码</strong>告知你。
      </p>
      <p class="mt-2">
        使用临时密码登录后，系统会要求你<strong>立即修改密码</strong>。
      </p>
    </div>
    <template #footer>
      <el-button type="primary" @click="forgetPasswordVisible = false">
        我知道了
      </el-button>
    </template>
  </el-dialog>

  <!-- 首次登录强制改密：不可点遮罩/ESC 关闭，只能改密或退出登录 -->
  <el-dialog
    v-model="mustChangeDialogVisible"
    title="首次登录请修改密码"
    width="440px"
    append-to-body
    :close-on-click-modal="false"
    :close-on-press-escape="false"
    :show-close="false"
  >
    <el-alert
      class="mb-3"
      :closable="false"
      show-icon
      title="当前使用的是初始密码或管理员下发的临时密码，请先设置新密码。"
      type="warning"
    />
    <el-form label-width="90px" @submit.prevent>
      <el-form-item label="新密码" required>
        <el-input
          v-model="changePwdForm.newPassword"
          placeholder="至少 8 位"
          show-password
          type="password"
        />
      </el-form-item>
      <el-form-item label="确认新密码" required>
        <el-input
          v-model="changePwdForm.confirmPassword"
          placeholder="再次输入新密码"
          show-password
          type="password"
          @keyup.enter="handleChangePassword"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="handleCancelChangePassword">退出登录</el-button>
      <el-button
        :loading="changePwdSubmitting"
        type="primary"
        @click="handleChangePassword"
      >
        确认修改
      </el-button>
    </template>
  </el-dialog>
  </div>
</template>
