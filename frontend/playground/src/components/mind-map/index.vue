<script lang="ts" setup>
/**
 * 轻量思维导图：纯 CSS 树形布局，支持折叠、导出 PNG（通过打印/截图替代）
 * 数据结构：{ name, children?: [...] }
 */
import { computed, reactive } from 'vue';

const props = defineProps<{
  data: any;
  /** 初始展开层级 */
  depth?: number;
}>();

const collapsed = reactive<Record<string, boolean>>({});

const root = computed(() => props.data || { name: '空' });

function keyOf(node: any, path: string) {
  return path;
}

function toggle(path: string) {
  collapsed[path] = !collapsed[path];
}

function isCollapsed(path: string) {
  return !!collapsed[path];
}
</script>

<template>
  <div class="mindmap">
    <ul class="tree-root">
      <li>
        <div class="node node-root">{{ root.name }}</div>
        <ul v-if="root.children?.length">
          <li v-for="(c1, i1) in root.children" :key="i1">
            <div class="node node-l1" @click="toggle(keyOf(c1, `1-${i1}`))">
              <span v-if="c1.children?.length" class="caret">
                {{ isCollapsed(`1-${i1}`) ? '▸' : '▾' }}
              </span>
              {{ c1.name }}
              <span v-if="c1.children?.length" class="badge">{{ c1.children.length }}</span>
            </div>
            <ul v-if="c1.children?.length && !isCollapsed(`1-${i1}`)">
              <li v-for="(c2, i2) in c1.children" :key="i2">
                <div class="node node-l2">{{ c2.name }}</div>
                <ul v-if="c2.children?.length">
                  <li v-for="(c3, i3) in c2.children" :key="i3">
                    <div class="node node-l3">{{ c3.name }}</div>
                  </li>
                </ul>
              </li>
            </ul>
          </li>
        </ul>
      </li>
    </ul>
  </div>
</template>

<style scoped>
.mindmap {
  padding: 8px;
  font-size: 13px;
  overflow: auto;
}
ul {
  list-style: none;
  margin: 0;
  padding-left: 22px;
  position: relative;
}
li {
  position: relative;
  padding: 3px 0;
}
/* 连接线 */
ul ul::before {
  content: '';
  position: absolute;
  left: 8px;
  top: 0;
  bottom: 14px;
  border-left: 1px dashed rgb(148 163 184 / 55%);
}
li::before {
  content: '';
  position: absolute;
  left: -14px;
  top: 16px;
  width: 14px;
  border-top: 1px dashed rgb(148 163 184 / 55%);
}
.tree-root {
  padding-left: 0;
}
.tree-root > li::before {
  display: none;
}
.tree-root > li > ul::before {
  display: none;
}
.node {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  padding: 3px 10px;
  border-radius: 999px;
  cursor: default;
  white-space: nowrap;
  max-width: 460px;
  overflow: hidden;
  text-overflow: ellipsis;
}
.node-root {
  background: linear-gradient(135deg, #2b6cf6, #8b3dff);
  color: #fff;
  font-weight: 600;
  padding: 6px 18px;
}
.node-l1 {
  background: rgb(43 108 246 / 12%);
  color: #2b6cf6;
  font-weight: 500;
  cursor: pointer;
}
.node-l2 {
  background: rgb(148 163 184 / 14%);
}
.node-l3 {
  color: rgb(100 116 139);
  border: 1px solid rgb(148 163 184 / 30%);
}
.caret {
  font-size: 10px;
  opacity: 0.7;
}
.badge {
  font-size: 10px;
  background: rgb(43 108 246 / 18%);
  border-radius: 8px;
  padding: 0 6px;
}
:global(.dark) .node-l2 {
  background: rgb(148 163 184 / 20%);
  color: #e2e8f0;
}
:global(.dark) .node-l3 {
  color: #cbd5e1;
}
</style>
