<script lang="ts" setup>
import type { NotificationItem } from '@vben/layouts';

import { computed, onBeforeMount, onMounted, onUnmounted, ref, watch } from 'vue';
import { useRouter } from 'vue-router';

import { AuthenticationLoginExpiredModal } from '@vben/common-ui';
import { useWatermark } from '@vben/hooks';
import { BasicLayout, LockScreen, Notification, UserDropdown } from '@vben/layouts';
import { preferences } from '@vben/preferences';
import { useAccessStore, useTabbarStore, useUserStore } from '@vben/stores';

import { ElMessage, ElNotification } from 'element-plus';

import { calendarApi } from '#/api/calendar';
import AiAssistant from '#/components/ai-assistant/AiAssistant.vue';
import { $t } from '#/locales';
import { useAuthStore } from '#/store';
import LoginForm from '#/views/_core/authentication/login.vue';

const { setMenuList } = useTabbarStore();
setMenuList([
  'close',
  'affix',
  'maximize',
  'reload',
  'open-in-new-window',
  'close-left',
  'close-right',
  'close-other',
  'close-all',
]);

const notifications = ref<NotificationItem[]>([]);
const router = useRouter();
const userStore = useUserStore();
const authStore = useAuthStore();
const accessStore = useAccessStore();
const { destroyWatermark, updateWatermark } = useWatermark();

const showDot = computed(() => notifications.value.some((item) => !item.isRead));

/* ---------------- 全局提醒 ---------------- */
const POLL_MS = 60_000;
let timer: any = null;
const remindCache = new Set<number>();

function fmtTime(iso?: string | null) {
  if (!iso) return '';
  try {
    const d = new Date(iso);
    return `${d.getMonth() + 1}月${d.getDate()}日 ${String(d.getHours()).padStart(2, '0')}:${String(d.getMinutes()).padStart(2, '0')}`;
  } catch {
    return iso;
  }
}

async function loadReminders() {
  try {
    const [due, upcoming] = await Promise.all([
      calendarApi.dueReminders(),
      calendarApi.upcoming(),
    ]);
    const list: NotificationItem[] = [];

    for (const r of due || []) {
      list.push({
        id: `due-${r.id}`,
        avatar: '',
        date: `提醒 · ${fmtTime(r.remindAt)}`,
        isRead: false,
        message: [r.date, r.startTime, r.desc].filter(Boolean).join(' · '),
        title: r.title,
        link: '/work/calendar',
        query: { date: r.date },
      } as NotificationItem);

      if (!remindCache.has(r.id)) {
        remindCache.add(r.id);
        ElNotification({
          title: `提醒 · ${r.title}`,
          dangerouslyUseHTMLString: true,
          message: `<div style="line-height:1.6">${[
            r.date,
            r.startTime ? `${r.startTime}${r.endTime ? ' - ' + r.endTime : ''}` : '',
            r.desc || '',
          ]
            .filter(Boolean)
            .join(' · ')}</div>
            <div style="margin-top:8px;display:flex;gap:14px;font-size:12px">
              <a href="javascript:;" data-remind-ack="${r.id}" style="color:#2563eb;text-decoration:none">✓ 标记已读</a>
              <a href="javascript:;" data-remind-open="${r.id}" style="color:#6b7280;text-decoration:none">查看日历</a>
            </div>`,
          type: 'warning',
          duration: 0,
          position: 'bottom-right',
          customClass: 'sc-remind-toast',
        });
      }
    }

    for (const r of upcoming || []) {
      list.push({
        id: `up-${r.id}`,
        avatar: '',
        date: `待提醒 · ${fmtTime(r.remindAt)}`,
        isRead: true,
        message: r.date,
        title: r.title,
        link: '/work/calendar',
        query: { date: r.date },
      } as NotificationItem);
    }

    notifications.value = list;
  } catch {
    /* 后端没起来时不打扰 */
  }
}

/** 标记某条提醒已读（后端 remind_done=1，之后不再弹） */
async function ackReminder(eid: number) {
  try {
    await calendarApi.ack(eid);
  } catch {
    /* ignore */
  }
  remindCache.add(eid);
  notifications.value = notifications.value.map((it) =>
    it.id === `due-${eid}` ? { ...it, isRead: true } : it,
  );
  ElMessage.success('已标记已读');
}

/** 弹窗里的按钮：已读 / 查看 */
function onToastClick(ev: MouseEvent) {
  const el = ev.target as HTMLElement;
  const ackBtn = el.closest('[data-remind-ack]') as HTMLElement | null;
  if (ackBtn) {
    ev.preventDefault();
    ev.stopPropagation();
    const eid = Number(ackBtn.dataset.remindAck);
    if (eid) ackReminder(eid);
    ackBtn.closest('.el-notification')?.remove();
    return;
  }
  const openBtn = el.closest('[data-remind-open]') as HTMLElement | null;
  if (openBtn) {
    ev.preventDefault();
    ev.stopPropagation();
    const eid = Number(openBtn.dataset.remindOpen);
    router.push({ path: '/work/calendar' });
    if (eid) {
      // 查看后也算已读，避免反复弹
      ackReminder(eid);
    }
    openBtn.closest('.el-notification')?.remove();
  }
}

function handleNoticeClear() {
  notifications.value = [];
}

async function markRead(id: number | string) {
  const item = notifications.value.find((it) => it.id === id);
  if (!item) return;
  item.isRead = true;
  const raw = String(id);
  if (raw.startsWith('due-')) {
    const eid = Number(raw.slice(4));
    try {
      await calendarApi.ack(eid);
    } catch {
      /* ignore */
    }
  }
}

async function remove(id: number | string) {
  const raw = String(id);
  if (raw.startsWith('due-') || raw.startsWith('up-')) {
    const eid = Number(raw.split('-')[1]);
    try {
      await calendarApi.ack(eid);
    } catch {
      /* ignore */
    }
  }
  notifications.value = notifications.value.filter((it) => it.id !== id);
}

async function handleMakeAll() {
  notifications.value.forEach((it) => (it.isRead = true));
  for (const it of notifications.value) {
    const raw = String(it.id);
    if (raw.startsWith('due-')) {
      try {
        await calendarApi.ack(Number(raw.slice(4)));
      } catch {
        /* ignore */
      }
    }
  }
}

const menus = computed(() => [
  {
    handler: () => {
      router.push({ name: 'Profile' });
    },
    icon: 'lucide:user',
    text: $t('page.auth.profile'),
  },
  {
    handler: () => {
      router.push({ name: 'WorkConfig' });
    },
    icon: 'lucide:settings-2',
    text: '配置项',
  },
]);

const avatar = computed(() => {
  return userStore.userInfo?.avatar ?? preferences.app.defaultAvatar;
});

async function handleLogout() {
  await authStore.logout(false);
}

function handleClickLogo() {}

watch(
  () => ({
    enable: preferences.app.watermark,
    content: preferences.app.watermarkContent,
  }),
  async ({ enable, content }) => {
    if (enable) {
      await updateWatermark({
        content:
          content ||
          `${userStore.userInfo?.username} - ${userStore.userInfo?.realName}`,
      });
    } else {
      destroyWatermark();
    }
  },
  {
    immediate: true,
  },
);

onBeforeMount(() => {
  if (preferences.app.watermark) {
    destroyWatermark();
  }
});

onMounted(() => {
  loadReminders();
  timer = setInterval(loadReminders, POLL_MS);
  document.addEventListener('click', onToastClick, true);
});

onUnmounted(() => {
  document.removeEventListener('click', onToastClick, true);
  if (timer) clearInterval(timer);
});
</script>

<template>
  <BasicLayout
    @clear-preferences-and-logout="handleLogout"
    @click-logo="handleClickLogo"
  >
    <template #user-dropdown>
      <UserDropdown
        :avatar
        :menus
        :text="userStore.userInfo?.realName || userStore.userInfo?.username"
        :description="userStore.userInfo?.email || ''"
        trigger="both"
        @logout="handleLogout"
      />
    </template>
    <template #notification>
      <Notification
        :dot="showDot"
        :notifications="notifications"
        @clear="handleNoticeClear"
        @read="(item) => item.id && markRead(item.id)"
        @remove="(item) => item.id && remove(item.id)"
        @make-all="handleMakeAll"
      />
    </template>
    <template #extra>
      <AuthenticationLoginExpiredModal
        v-model:open="accessStore.loginExpired"
        :avatar
      >
        <LoginForm />
      </AuthenticationLoginExpiredModal>
      <AiAssistant />
    </template>
    <template #lock-screen>
      <LockScreen :avatar @to-login="handleLogout" />
    </template>
  </BasicLayout>
</template>
