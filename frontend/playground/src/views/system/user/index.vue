<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { useAccess } from '@vben/access';

import { ElMessage, ElMessageBox } from 'element-plus';

import { bizApi } from '#/api/biz';
import { adminResetPassword } from '#/api/core/auth';
import CrudPage from '#/components/system-table/index.vue';

const optionItems = ref<Record<string, Array<{ label: string; value: any }>>>({});

onMounted(async () => {
  const opts = await bizApi.adminOptions();
  optionItems.value = {
    roles: (opts.roles || []).map((r: any) => ({ label: r.label, value: r.value })),
    depts: (opts.depts || []).map((d: any) => ({ label: d.label, value: d.value })),
  };
});

const { hasAccessByCodes } = useAccess();
/** 重置密码按钮：与后端 system.user.resetPwd 权限码保持一致 */
const canResetPassword = computed(() => hasAccessByCodes(['system.user.resetPwd']));

/** 重置密码弹窗：临时密码只显示这一次 */
const resetDialogVisible = ref(false);
const resetTarget = ref<any>(null);
const tempPassword = ref('');

async function handleResetPassword(row: any) {
  const displayName = row.real_name || row.username || row.id;
  try {
    await ElMessageBox.confirm(
      `确定要重置用户「${displayName}」的密码吗？重置后原密码立即失效。`,
      '重置密码',
      {
        cancelButtonText: '取消',
        confirmButtonText: '确定重置',
        type: 'warning',
      },
    );
  } catch {
    // 用户点了取消
    return;
  }

  try {
    const res = await adminResetPassword(row.id);
    tempPassword.value = res?.password || '';
    resetTarget.value = row;
    resetDialogVisible.value = true;
  } catch (error: any) {
    ElMessage.error(error?.message ?? '重置密码失败');
  }
}

async function copyTempPassword() {
  try {
    await navigator.clipboard.writeText(tempPassword.value);
    ElMessage.success('临时密码已复制');
  } catch {
    ElMessage.warning('复制失败，请手动选中密码复制');
  }
}

const fields = [
  { key: 'username', label: '账号', required: true, width: '110px' },
  {
    key: 'password',
    label: '密码',
    placeholder: '新增不填默认 123456；编辑留空不改',
    showInTable: false,
  },
  { key: 'real_name', label: '姓名', required: true, width: '100px' },
  { key: 'roleName', label: '角色', showInForm: false, width: '110px' },
  { key: 'deptName', label: '部门', showInForm: false, width: '110px' },
  { key: 'role_id', label: '角色', type: 'select', optionsKey: 'roles', showInTable: false },
  { key: 'dept_id', label: '部门', type: 'select', optionsKey: 'depts', showInTable: false },
  { key: 'email', label: '邮箱', width: '180px' },
  { key: 'phone', label: '手机号', width: '120px' },
  { key: 'position', label: '职位', width: '110px' },
  { key: 'status', label: '状态', type: 'number', defaultValue: 1, labelMap: { '1': '启用', '0': '停用' }, width: '70px' },
];
</script>

<template>
  <!-- 单根节点：CrudPage 与重置密码弹窗必须包在同一层，多根会被外层 transition 压窄/白屏 -->
  <div class="h-full">
    <CrudPage
      perm-page="system.user"
      title="用户管理"
      prefix="admin"
      entity="users"
      :fields="fields"
      :option-items="optionItems"
      :page-size="15"
    >
      <!-- 每行操作区追加「重置密码」 -->
      <template #row-extra="{ row }">
        <el-button
          v-if="canResetPassword"
          link
          size="small"
          type="warning"
          @click="handleResetPassword(row)"
        >
          重置密码
        </el-button>
      </template>
    </CrudPage>

    <!-- 临时密码：只展示一次，提供一键复制 -->
    <el-dialog
      v-model="resetDialogVisible"
      title="密码已重置"
      width="440px"
      append-to-body
    >
      <div class="text-sm">
        <p class="mb-1">
          用户「{{ resetTarget?.real_name || resetTarget?.username }}」的临时密码：
        </p>
        <div class="my-3 rounded-md border border-dashed py-4 text-center">
          <span class="select-all font-mono text-2xl font-bold tracking-wider">
            {{ tempPassword }}
          </span>
        </div>
        <el-alert
          :closable="false"
          show-icon
          title="该密码只显示这一次，请立即复制并通过安全渠道告知用户。用户首次登录时系统会强制要求修改密码。"
          type="warning"
        />
      </div>
      <template #footer>
        <el-button type="primary" plain @click="copyTempPassword">
          一键复制
        </el-button>
        <el-button type="primary" @click="resetDialogVisible = false">
          我已保存
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>
