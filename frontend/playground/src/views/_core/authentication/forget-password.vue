<script lang="ts" setup>
import { useRouter } from 'vue-router';

import { LOGIN_PATH } from '@vben/constants';

defineOptions({ name: 'ForgetPassword' });

const router = useRouter();

function goLogin() {
  router.push(LOGIN_PATH);
}
</script>

<template>
  <div class="w-full">
    <h3 class="mb-2 text-xl font-bold">忘记密码</h3>
    <p class="text-muted-foreground mb-4 text-sm leading-6">
      本系统未接入邮件 / 短信服务，暂不支持自助找回密码。
    </p>

    <div class="mb-6 rounded-md border p-4 text-sm leading-6">
      <p>
        请联系系统管理员，在「系统管理 → 用户管理」中找到你的账号并点击「重置密码」，
        管理员会把<strong>临时密码</strong>告知你。
      </p>
      <p class="mt-2">
        使用临时密码登录后，系统会要求你<strong>立即修改密码</strong>。
      </p>
    </div>

    <el-button class="w-full" type="primary" @click="goLogin">返回登录</el-button>
  </div>
</template>
