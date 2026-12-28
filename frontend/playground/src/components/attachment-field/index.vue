<script lang="ts" setup>
import { computed, ref } from 'vue';

import { ElMessage } from 'element-plus';

import { bizApi } from '#/api/biz';

export interface Attachment {
  name: string;
  url: string;
  size: number;
  type: 'image' | 'pdf' | string;
}

const props = withDefaults(
  defineProps<{
    modelValue?: Attachment[];
    readonly?: boolean;
    compact?: boolean;
  }>(),
  { modelValue: () => [], readonly: false, compact: false },
);

const emit = defineEmits<{ 'update:modelValue': [Attachment[]] }>();

const uploading = ref(false);
const inputRef = ref<HTMLInputElement>();

const list = computed<Attachment[]>(() => props.modelValue || []);

function pick() {
  if (props.readonly) return;
  inputRef.value?.click();
}

async function onFiles(e: Event) {
  const el = e.target as HTMLInputElement;
  const files = Array.from(el.files || []);
  if (!files.length) return;
  uploading.value = true;
  try {
    const added: Attachment[] = [];
    for (const f of files) {
      if (f.size > 20 * 1024 * 1024) {
        ElMessage.warning(`${f.name} 超过 20MB，已跳过`);
        continue;
      }
      const r = await bizApi.uploadDailyFile(f);
      added.push(r as Attachment);
    }
    if (added.length) {
      emit('update:modelValue', [...list.value, ...added]);
      ElMessage.success(`已上传 ${added.length} 个附件`);
    }
  } catch (err: any) {
    ElMessage.error(err?.message || '上传失败');
  } finally {
    uploading.value = false;
    el.value = '';
  }
}

function remove(i: number) {
  if (props.readonly) return;
  const next = [...list.value];
  next.splice(i, 1);
  emit('update:modelValue', next);
}

function fmtSize(n: number) {
  if (!n) return '';
  if (n < 1024) return `${n}B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(0)}KB`;
  return `${(n / 1024 / 1024).toFixed(1)}MB`;
}

/** 非图片附件用扩展名作角标；后端也接受 Word/Excel/PPT/txt/md/csv 和压缩包。 */
function fileBadge(a: Attachment) {
  if (a.type === 'pdf') return 'PDF';
  const ext = (a.name?.match(/\.([^./\\]+)$/)?.[1] || '').slice(0, 4).toUpperCase();
  return ext || '文件';
}

function open(a: Attachment) {
  window.open(a.url, '_blank');
}
</script>

<template>
  <div class="w-full">
    <div class="flex flex-wrap gap-2">
      <div
        v-for="(a, i) in list"
        :key="a.url"
        class="group relative overflow-hidden rounded border bg-white dark:border-gray-700 dark:bg-gray-900"
        :class="compact ? 'h-16 w-16' : 'h-24 w-24'"
      >
        <img
          v-if="a.type === 'image'"
          :src="a.url"
          :alt="a.name"
          class="h-full w-full cursor-pointer object-cover"
          @click="open(a)"
        />
        <div
          v-else
          class="flex h-full w-full cursor-pointer flex-col items-center justify-center gap-0.5 bg-rose-50 text-rose-500 dark:bg-rose-950/30"
          @click="open(a)"
        >
          <span class="text-lg">{{ fileBadge(a) }}</span>
          <span class="px-1 text-center text-[10px] leading-3 break-all">{{ a.name }}</span>
        </div>
        <span
          v-if="a.type === 'image'"
          class="absolute inset-x-0 bottom-0 truncate bg-black/45 px-1 text-[10px] text-white"
          :title="`${a.name} ${fmtSize(a.size)}`"
        >
          {{ a.name }}
        </span>
        <button
          v-if="!readonly"
          class="absolute top-0 right-0 hidden h-4 w-4 items-center justify-center rounded-bl bg-black/50 text-[10px] text-white group-hover:flex"
          title="删除"
          @click.stop="remove(i)"
        >
          ×
        </button>
      </div>

      <button
        v-if="!readonly"
        type="button"
        class="flex items-center justify-center rounded border border-dashed text-gray-400 hover:border-primary hover:text-primary dark:border-gray-600"
        :class="compact ? 'h-16 w-16 text-[11px]' : 'h-24 w-24 text-xs'"
        :disabled="uploading"
        @click="pick"
      >
        <span v-if="uploading">上传中…</span>
        <span v-else class="flex flex-col items-center gap-0.5">
          <span class="text-base leading-4">＋</span>
          <span>添加附件</span>
        </span>
      </button>
    </div>

    <input
      ref="inputRef"
      type="file"
      accept=".jpg,.jpeg,.png,.gif,.webp,.bmp,.pdf,.doc,.docx,.xls,.xlsx,.ppt,.pptx,.txt,.md,.csv,.zip,.rar,.7z"
      multiple
      class="hidden"
      @change="onFiles"
    />
  </div>
</template>
