<script lang="ts" setup>
import { computed, onMounted, ref } from 'vue';

import { useRoute, useRouter } from 'vue-router';
import { ElMessage, ElMessageBox } from 'element-plus';
import { MdPreview } from 'md-editor-v3';
import 'md-editor-v3/lib/style.css';
import { usePreferences } from '@vben/preferences';

import LearningAiDialog from '#/components/learning/LearningAiDialog.vue';

import {
  aiLearningApi,
  type AiLearningCourse,
  type AiLearningLessonDetail,
  type AiLearningProgress,
  type AiLearningQuizResult,
  type AiLearningRevision,
  type AiLearningState,
} from '#/api/ai/r9';

defineOptions({ name: 'AiLearningCenter' });

const route = useRoute();
const router = useRouter();
const loading = ref(false);
const error = ref('');
const courses = ref<AiLearningCourse[]>([]);
const courseId = ref('');
const state = ref<AiLearningState | null>(null);
const lessonId = ref('');
const detail = ref<AiLearningLessonDetail | null>(null);
const detailLoading = ref(false);
const detailError = ref('');
const note = ref('');
const noteSaving = ref(false);
const favoriteSaving = ref(false);
const completeSaving = ref(false);
const quizAnswers = ref<Array<number | null>>([]);
const quizResult = ref<AiLearningQuizResult | null>(null);
const quizSubmitting = ref(false);
const { isDark } = usePreferences();
const aiOpen = ref(false);
const aiTitle = ref('');
const historyOpen = ref(false);
const historyLoading = ref(false);
const historyItems = ref<AiLearningRevision[]>([]);
const historyError = ref('');
const rollingVersion = ref<number | null>(null);

const course = computed(() => courses.value.find((c) => c.id === courseId.value) || courses.value[0] || null);
const lessons = computed(() => course.value?.lessons || []);
const allLessons = computed(() => courses.value.flatMap((c) => c.lessons || []));
const completed = computed(() => new Set(state.value?.completedLessonIds || []));
const progress = computed<AiLearningProgress | undefined>(() => state.value?.progress?.[lessonId.value]);
const completedCount = computed(() => state.value?.completedCount || 0);
const totalLessons = computed(() => state.value?.totalLessons || lessons.value.length);
const percent = computed(() => totalLessons.value ? Math.round((completedCount.value * 100) / totalLessons.value) : 0);
const lessonLocked = computed(() => !!detail.value && detail.value.lesson.prerequisites.some((p) => !completed.value.has(p)));
const prereqTitles = computed(() => (detail.value?.lesson.prerequisites || []).map((id) => allLessons.value.find((l) => l.id === id)?.title || id));
const lessonSources = computed(() => detail.value?.lesson.sources || []);

function sourceLabel(value?: string): string {
  if (value === 'ai') return 'AI 更新';
  if (value === 'rollback') return '版本回滚';
  if (value === 'manual') return '人工编辑';
  return '精选资料';
}

function timeText(value?: string | null): string {
  if (!value) return '—';
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? value : date.toLocaleString('zh-CN', { hour12: false });
}

function safeSourceUrl(value?: string): string {
  return value && /^https?:\/\//i.test(value) ? value : '';
}

function err(e: unknown, fallback: string) {
  const any = e as any;
  return any?.response?.data?.message || any?.message || fallback;
}

function pickInitialLesson(): string {
  const q = route.query.lesson;
  if (typeof q === 'string') {
    const found = allLessons.value.find((l) => l.id === q);
    if (found) { courseId.value = found.courseId; return found.id; }
  }
  const cq = route.query.course;
  if (typeof cq === 'string') {
    const selected = courses.value.find((c) => c.id === cq);
    if (selected) { courseId.value = selected.id; return selected.lessons[0]?.id || ''; }
  }
  const last = state.value?.lastViewedLessonId;
  const lastFound = last ? allLessons.value.find((l) => l.id === last) : undefined;
  if (lastFound) { courseId.value = lastFound.courseId; return lastFound.id; }
  courseId.value = course.value?.id || '';
  return lessons.value[0]?.id || '';
}

function switchCourse(id: string) {
  const next = courses.value.find((c) => c.id === id);
  if (!next) return;
  courseId.value = next.id;
  void openLesson(next.lessons[0]?.id || '');
}

async function refreshState() {
  state.value = await aiLearningApi.getState();
}

async function openLesson(id: string) {
  if (!id) return;
  lessonId.value = id;
  detailError.value = '';
  detailLoading.value = true;
  try {
    detail.value = await aiLearningApi.getLesson(id);
    if (detail.value.lesson.courseId) courseId.value = detail.value.lesson.courseId;
    quizAnswers.value = detail.value.quiz.map(() => null);
    quizResult.value = null;
    note.value = state.value?.progress?.[id]?.note || '';
    void router.replace({ path: route.path, query: { course: courseId.value, lesson: id } });
    await aiLearningApi.updateProgress(id, { viewed: true });
    await refreshState();
  } catch (e: unknown) {
    detailError.value = err(e, '加载小节失败');
  } finally {
    detailLoading.value = false;
  }
}

async function loadAll() {
  loading.value = true;
  error.value = '';
  try {
    const [catalog, st] = await Promise.all([aiLearningApi.getCourses(), aiLearningApi.getState()]);
    courses.value = catalog.courses || [];
    state.value = st;
    await openLesson(pickInitialLesson());
  } catch (e: unknown) {
    error.value = err(e, '加载学习中心失败');
  } finally {
    loading.value = false;
  }
}

async function saveNote() {
  if (!detail.value || noteSaving.value) return;
  noteSaving.value = true;
  try {
    await aiLearningApi.updateProgress(detail.value.lesson.id, { note: note.value });
    await refreshState();
    ElMessage.success('个人笔记已保存到当前账号');
  } catch (e: unknown) {
    ElMessage.error(err(e, '保存笔记失败'));
  } finally {
    noteSaving.value = false;
  }
}

async function toggleFavorite() {
  if (!detail.value || favoriteSaving.value) return;
  favoriteSaving.value = true;
  try {
    const next = !(progress.value?.favorite || false);
    await aiLearningApi.updateProgress(detail.value.lesson.id, { favorite: next });
    await refreshState();
    ElMessage.success(next ? '已收藏本小节' : '已取消收藏');
  } catch (e: unknown) {
    ElMessage.error(err(e, '更新收藏失败'));
  } finally {
    favoriteSaving.value = false;
  }
}

async function markComplete() {
  if (!detail.value || completeSaving.value) return;
  completeSaving.value = true;
  try {
    await aiLearningApi.updateProgress(detail.value.lesson.id, { complete: true });
    await refreshState();
    ElMessage.success('已标记本节完成');
  } catch (e: unknown) {
    ElMessage.error(err(e, '完成状态保存失败'));
  } finally {
    completeSaving.value = false;
  }
}

async function submitQuiz() {
  if (!detail.value || quizSubmitting.value) return;
  if (quizAnswers.value.some((v) => v === null)) {
    ElMessage.warning('请先回答所有小测题目');
    return;
  }
  quizSubmitting.value = true;
  quizResult.value = null;
  try {
    const result = await aiLearningApi.submitQuiz(detail.value.lesson.id, quizAnswers.value as number[]);
    quizResult.value = result;
    await refreshState();
    ElMessage[result.passed ? 'success' : 'warning'](result.passed ? '小测通过' : '再复习一下，还能继续作答');
  } catch (e: unknown) {
    ElMessage.error(err(e, '提交小测失败'));
  } finally {
    quizSubmitting.value = false;
  }
}

function goLab(lesson: AiLearningLessonDetail['lesson']) {
  const lab = lesson.lab || {};
  if (lab.url) void router.push(lab.url);
  else if (lab.tab) void router.push({ path: '/local-ai/lab', query: { tab: lab.tab } });
}

function openAiUpdate() {
  if (!detail.value) return;
  aiTitle.value = detail.value.lesson.title;
  aiOpen.value = true;
}

async function onAiDone(result: any) {
  await openLesson(result?.lessonId || lessonId.value);
}

async function loadHistory() {
  if (!detail.value) return;
  historyLoading.value = true;
  historyError.value = '';
  try {
    const res = await aiLearningApi.getRevisions('lesson', detail.value.lesson.id);
    historyItems.value = res.items || [];
  } catch (e: unknown) {
    historyItems.value = [];
    historyError.value = err(e, '加载内容版本失败');
  } finally {
    historyLoading.value = false;
  }
}

async function openHistory() {
  if (!detail.value) return;
  historyOpen.value = true;
  await loadHistory();
}

async function rollbackHistory(item: AiLearningRevision) {
  if (!detail.value) return;
  const title = detail.value.lesson.title;
  try {
    await ElMessageBox.confirm(
      `将《${title}》的正文回滚到版本 v${item.version}？小测、笔记和进度不变，并会生成一条新版本记录。`,
      '回滚课程内容',
      { type: 'warning' },
    );
  } catch {
    return;
  }
  rollingVersion.value = item.version;
  try {
    await aiLearningApi.rollbackRevision('lesson', detail.value.lesson.id, item.version);
    ElMessage.success('已回滚课程正文并生成新版本');
    historyOpen.value = false;
    await openLesson(detail.value.lesson.id);
  } catch (e: unknown) {
    ElMessage.error(err(e, '回滚课程内容失败'));
  } finally {
    rollingVersion.value = null;
  }
}

function lessonStateLabel(id: string) {
  if (completed.value.has(id)) return '已完成';
  if (progress.value?.lessonId === id || state.value?.progress?.[id]) return '学习中';
  return '未开始';
}

function lessonLockedById(id: string) {
  const lesson = allLessons.value.find((l) => l.id === id);
  return !!lesson && lesson.prerequisites.some((p) => !completed.value.has(p));
}

onMounted(() => { void loadAll(); });
</script>

<template>
  <div class="lc-page" aria-label="AI 学习中心">
    <div class="lc-inner">
      <header class="lc-hero">
        <div>
          <div class="lc-eyebrow">SELF-CONTROLLED · AI LEARNING</div>
          <h1>AI 学习中心</h1>
          <p>版本化短课、真实先修小测和按账号保存的笔记；正文支持 Markdown、来源记录和按需 AI 更新，每个练习都指向可验证的 AI Lab 或工具目录。</p>
          <div class="lc-hero-links"><a href="#/learn/docs">学习资料长文 →</a><a href="#/learn/models">AI 模型对比 →</a></div>
        </div>
        <div class="lc-progress-box">
          <div class="lc-progress-top"><span>学习进度</span><strong>{{ completedCount }} / {{ totalLessons }} · {{ percent }}%</strong></div>
          <div class="lc-progress-track"><div class="lc-progress-fill" :style="{ width: percent + '%' }" /></div>
          <div class="lc-version">课程 v{{ state?.version || course?.version || '—' }}</div>
        </div>
      </header>

      <div v-if="error" class="lc-error" role="alert"><span>{{ error }}</span><button @click="loadAll">重试</button></div>
      <div v-else-if="loading" class="lc-empty">正在加载课程与你的学习进度…</div>

      <div v-else class="lc-layout">
        <aside class="lc-sidebar" aria-label="课程目录">
          <div class="lc-course-switch">
            <label for="lc-course-select">选择课程</label>
            <select id="lc-course-select" :value="courseId" @change="switchCourse(($event.target as HTMLSelectElement).value)">
              <option v-for="c in courses" :key="c.id" :value="c.id">{{ c.title }}（{{ c.lessonCount }} 节 · {{ c.durationMinutes }} 分钟）</option>
            </select>
          </div>
          <div class="lc-side-title">{{ course?.title || '课程目录' }}</div>
          <div class="lc-side-desc">{{ course?.description }}</div>
          <div class="lc-side-meta">{{ course?.lessonCount || 0 }} 节 · 共 {{ course?.durationMinutes || 0 }} 分钟</div>
          <div class="lc-lesson-list">
            <button
              v-for="lesson in lessons"
              :key="lesson.id"
              class="lc-lesson-btn"
              :class="{ 'is-active': lesson.id === lessonId, 'is-done': completed.has(lesson.id) }"
              :aria-current="lesson.id === lessonId ? 'page' : undefined"
              @click="openLesson(lesson.id)"
            >
              <span class="lc-lesson-no">{{ lesson.order }}</span>
              <span class="lc-lesson-copy">
                <span class="lc-lesson-name">{{ lesson.title }}</span>
                <span class="lc-lesson-sub">{{ lesson.durationMinutes }} 分钟 · {{ lessonStateLabel(lesson.id) }}<template v-if="lessonLockedById(lesson.id)"> · 先修未完成</template></span>
              </span>
            </button>
          </div>
          <div class="lc-side-note">笔记、进度、收藏和小测结果仅当前账号可见并保存在 Self 服务端。</div>
          <div class="lc-side-note"><a href="#/learn/docs?category=AI">学习资料 · 零基础长文与术语表 →</a></div>
          <div class="lc-side-note"><a href="#/learn/models">AI 模型对比 · 原始分榜与来源 →</a></div>
        </aside>

        <main class="lc-main">
          <div v-if="detailError" class="lc-error" role="alert"><span>{{ detailError }}</span><button @click="openLesson(lessonId)">重试</button></div>
          <div v-else-if="detailLoading && !detail" class="lc-empty">正在加载小节内容…</div>
          <template v-else-if="detail">
            <div class="lc-lesson-head">
              <div class="lc-lesson-kicker">第 {{ detail.lesson.order }} 节 · {{ detail.lesson.durationMinutes }} 分钟</div>
              <h2>{{ detail.lesson.title }}</h2>
              <p>{{ detail.lesson.summary }}</p>
              <div class="lc-tags">
                <span class="lc-badge" :class="completed.has(detail.lesson.id) ? 'is-ok' : ''">{{ completed.has(detail.lesson.id) ? '已完成' : '学习中' }}</span>
                <span v-if="detail.lesson.prerequisites.length" class="lc-prereq">先修：{{ prereqTitles.join('、') }}</span>
              </div>
              <div class="lc-provenance">
                <span>内容 v{{ detail.lesson.contentVersion || 1 }} · {{ sourceLabel(detail.lesson.contentOrigin) }}</span>
                <span v-if="detail.lesson.contentUpdatedAt">{{ timeText(detail.lesson.contentUpdatedAt) }}</span>
                <span v-if="detail.lesson.providerName">{{ detail.lesson.providerName }} / {{ detail.lesson.model }}</span>
                <span v-if="detail.lesson.sourceCount">目录来源 {{ detail.lesson.sourceCount }} 条</span>
                <span class="lc-provenance-actions">
                  <button type="button" @click="openHistory">版本与来源</button>
                  <button type="button" class="lc-ai-btn" @click="openAiUpdate">AI 补充更新本节</button>
                </span>
              </div>
              <div v-if="detail.lesson.changeSummary" class="lc-change-note">最近变更：{{ detail.lesson.changeSummary }}</div>
            </div>

            <div class="lc-content">
              <MdPreview
                id="learn-ai-preview"
                :model-value="detail.lesson.content || ''"
                :theme="isDark ? 'dark' : 'light'"
                preview-theme="github"
                code-theme="github"
                show-code-row-number
              />
            </div>

            <details v-if="detail.lesson.hasRevision && lessonSources.length" class="lc-sources">
              <summary>本版内容来源（{{ lessonSources.length }} 条）· 更新版本 v{{ detail.lesson.contentVersion }}</summary>
              <ul>
                <li v-for="source in lessonSources" :key="source.url">
                  <a v-if="safeSourceUrl(source.url)" :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }}</a>
                  <span v-else>{{ source.title }}</span>
                  <small>{{ source.publisher || '' }}{{ source.publisher && source.accessedAt ? ' · ' : '' }}{{ source.accessedAt ? '访问于 ' + source.accessedAt : '' }}</small>
                </li>
              </ul>
            </details>
            <div v-else-if="detail.lesson.hasRevision" class="lc-source-note">本次 AI 更新没有联网检索来源，内容属于模型通用知识；请按标注版本核对官方资料。</div>

            <section class="lc-example">
              <div class="lc-sec-title">例子</div>
              <pre>{{ detail.lesson.example || '—' }}</pre>
            </section>

            <section v-if="detail.lesson.lab?.label" class="lc-lab">
              <div><strong>动手练习</strong><span>用可验证的工具真正看一眼：{{ detail.lesson.lab.label }}</span></div>
              <button type="button" @click="goLab(detail.lesson)">{{ detail.lesson.lab.label }} →</button>
            </section>

            <section class="lc-quiz" aria-label="本节小测">
              <div class="lc-sec-title">即时小测（{{ detail.quiz.length }} 题，60 分通过）</div>
              <div v-for="q in detail.quiz" :key="q.index" class="lc-question">
                <div class="lc-question-title">{{ q.index + 1 }}. {{ q.question }}</div>
                <el-radio-group v-model="quizAnswers[q.index]" class="lc-options">
                  <el-radio v-for="(opt, oi) in q.options" :key="oi" :value="oi" :label="oi">{{ opt }}</el-radio>
                </el-radio-group>
                <div v-if="quizResult" class="lc-answer" :class="quizResult.results[q.index]?.correct ? 'is-right' : 'is-wrong'">
                  {{ quizResult.results[q.index]?.correct ? '回答正确' : '回答错误' }} · 正确答案：{{ q.options[quizResult.results[q.index]?.correctAnswer ?? 0] }} · {{ quizResult.results[q.index]?.explanation }}
                </div>
              </div>
              <div class="lc-quiz-actions">
                <button class="lc-primary" :disabled="quizSubmitting" @click="submitQuiz">{{ quizSubmitting ? '正在判分…' : '提交小测' }}</button>
                <span v-if="quizResult" class="lc-score" :class="quizResult.passed ? 'is-ok' : 'is-bad'">{{ quizResult.score }} 分 · {{ quizResult.passed ? '通过' : '未通过' }}</span>
                <span v-if="quizResult && lessonLocked" class="lc-lock-hint">小测已作答；需先完成先修小节才会标记完成。</span>
              </div>
            </section>

            <section class="lc-personal">
              <div class="lc-personal-head">
                <div><div class="lc-sec-title">我的笔记</div><div class="lc-help">仅当前账号可见，最多 8000 字；保存到服务端，刷新或换设备仍可读取。</div></div>
                <button @click="toggleFavorite" :disabled="favoriteSaving">{{ progress?.favorite ? '★ 已收藏' : '☆ 收藏本节' }}</button>
              </div>
              <textarea v-model="note" class="lc-note" maxlength="8000" placeholder="写下自己的理解、例子或待验证的问题…" />
              <div class="lc-note-actions">
                <button class="lc-primary" :disabled="noteSaving" @click="saveNote">{{ noteSaving ? '保存中…' : '保存个人笔记' }}</button>
                <button :disabled="completeSaving || lessonLocked || completed.has(detail.lesson.id)" @click="markComplete">{{ completed.has(detail.lesson.id) ? '已完成本节' : '标记本节完成' }}</button>
                <span v-if="lessonLocked" class="lc-lock-hint">先完成先修：{{ prereqTitles.join('、') }}</span>
                <span v-if="progress?.quizBest" class="lc-help">小测最佳 {{ progress.quizBest }} 分 · {{ progress.quizAttempts }} 次</span>
              </div>
            </section>
          </template>
          <div v-else class="lc-empty">请从左侧选择一节课程。</div>
        </main>
      </div>
    </div>
    <LearningAiDialog
      v-model="aiOpen"
      target-type="lesson"
      :target-id="detail?.lesson.id"
      :title="aiTitle"
      @done="onAiDone"
    />
    <el-drawer v-model="historyOpen" title="课程内容版本与来源" size="min(560px, 100vw)" append-to-body>
      <div v-if="detail" class="lc-history">
        <div class="lc-history-lead">《{{ detail.lesson.title }}》 · 每次 AI 更新或回滚都会保存为新版本。小测、笔记和进度不变。</div>
        <div v-if="historyLoading" class="lc-history-empty">正在读取版本记录…</div>
        <div v-else-if="historyError" class="lc-history-error"><span>{{ historyError }}</span><button type="button" @click="loadHistory">重试</button></div>
        <div v-else-if="!historyItems.length" class="lc-history-empty">这一节目前使用精选初始内容，还没有 AI 更新版本。可通过“AI 补充更新本节”生成第一条版本记录。</div>
        <div v-for="item in historyItems" :key="item.id" class="lc-history-item">
          <div class="lc-history-head">
            <b>v{{ item.version }}</b>
            <span v-if="item.version === historyItems[0]?.version" class="lc-history-current">当前内容</span>
            <span class="lc-history-origin">{{ sourceLabel(item.generatedBy) }}</span>
            <span class="lc-history-time">{{ timeText(item.createdAt) }}</span>
          </div>
          <div class="lc-history-change">{{ item.changeSummary || item.title }}</div>
          <div v-if="item.providerName" class="lc-history-model">{{ item.providerName }} / {{ item.model }} · {{ item.contentLength }} 字符</div>
          <div v-if="item.sources?.length" class="lc-history-source">
            来源：<template v-for="(source, index) in item.sources" :key="source.url"><span v-if="index">；</span><a v-if="safeSourceUrl(source.url)" :href="source.url" target="_blank" rel="noopener noreferrer">{{ source.title }}</a><span v-else>{{ source.title }}</span><span v-if="source.accessedAt">（{{ source.accessedAt }}）</span></template>
          </div>
          <div v-else class="lc-history-model">此版本无名录来源</div>
          <div class="lc-history-actions">
            <button v-if="item.version !== historyItems[0]?.version" type="button" :disabled="rollingVersion === item.version" @click="rollbackHistory(item)">{{ rollingVersion === item.version ? '回滚中…' : '回滚到此版本' }}</button>
          </div>
        </div>
      </div>
    </el-drawer>
  </div>
</template>

<style scoped>
.lc-page {
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: calc(100vh - 88px);
  height: calc(100dvh - 88px);
  min-height: 0;
  overflow: hidden;
  padding: 16px 20px 20px;
  background: var(--background, #f5f7fb);
}
.lc-inner { display: flex; flex-direction: column; width: 100%; max-width: 1560px; min-height: 0; flex: 1 1 auto; margin: 0 auto; gap: 12px; }
.lc-hero { flex: 0 0 auto; display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; padding: 18px 22px; border: 1px solid var(--border, #e3e8f0); border-radius: 12px; background: var(--card, #fff); flex-wrap: wrap; }
.lc-eyebrow { font-size: 11px; font-weight: 600; letter-spacing: .08em; color: var(--primary, #1677ff); }
.lc-hero h1 { margin: 4px 0 4px; font-size: 23px; font-weight: 650; }
.lc-hero p { margin: 0; font-size: 13px; color: var(--muted-foreground, #68778f); }
.lc-progress-box { min-width: 220px; flex: 0 1 340px; }
.lc-progress-top { display: flex; justify-content: space-between; gap: 8px; font-size: 12px; color: var(--muted-foreground, #68778f); }
.lc-progress-track { height: 8px; margin-top: 6px; border-radius: 999px; background: var(--secondary, #eef2f7); overflow: hidden; }
.lc-progress-fill { height: 100%; border-radius: inherit; background: var(--primary, #1677ff); }
.lc-version { margin-top: 5px; font-size: 11px; color: var(--muted-foreground, #68778f); }
.lc-layout { display: flex; gap: 14px; flex: 1 1 auto; min-height: 0; }
.lc-sidebar { flex: 0 0 300px; min-height: 0; overflow-y: auto; padding: 16px; border: 1px solid var(--border, #e3e8f0); border-radius: 12px; background: var(--card, #fff); }
.lc-side-title { font-size: 16px; font-weight: 650; }
.lc-course-switch { margin-bottom: 12px; padding-bottom: 12px; border-bottom: 1px solid var(--border, #e3e8f0); }
.lc-course-switch label { display: block; margin-bottom: 5px; font-size: 11px; font-weight: 600; color: var(--muted-foreground, #68778f); }
.lc-course-switch select { box-sizing: border-box; width: 100%; padding: 7px 8px; border: 1px solid var(--border, #d7deea); border-radius: 7px; background: var(--background, #fff); color: inherit; font-size: 12px; }
.lc-side-desc { margin-top: 6px; font-size: 12px; line-height: 1.65; color: var(--muted-foreground, #68778f); }
.lc-side-meta { margin-top: 8px; font-size: 12px; color: var(--muted-foreground, #68778f); }
.lc-lesson-list { display: flex; flex-direction: column; gap: 6px; margin-top: 12px; }
.lc-lesson-btn { display: flex; gap: 8px; width: 100%; padding: 9px 10px; text-align: left; border: 1px solid transparent; border-radius: 8px; background: transparent; color: inherit; cursor: pointer; }
.lc-lesson-btn:hover { background: var(--accent, #f2f6fd); }
.lc-lesson-btn.is-active { border-color: var(--primary, #1677ff); background: var(--primary-light-9, #eef5ff); }
.lc-lesson-btn.is-done .lc-lesson-no { background: #16a34a; color: #fff; }
.lc-lesson-no { flex: 0 0 24px; display: inline-flex; align-items: center; justify-content: center; height: 24px; border-radius: 999px; background: var(--secondary, #eef2f7); font-size: 12px; font-weight: 650; }
.lc-lesson-copy { display: flex; flex-direction: column; gap: 3px; min-width: 0; }
.lc-lesson-name { font-size: 13px; line-height: 1.45; }
.lc-lesson-sub { font-size: 11px; color: var(--muted-foreground, #68778f); }
.lc-side-note { margin-top: 12px; padding-top: 10px; border-top: 1px solid var(--border, #e3e8f0); font-size: 11px; line-height: 1.6; color: var(--muted-foreground, #68778f); }
.lc-main { flex: 1 1 auto; min-width: 0; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding: 18px 22px 26px; border: 1px solid var(--border, #e3e8f0); border-radius: 12px; background: var(--card, #fff); }
.lc-lesson-kicker { font-size: 12px; color: var(--primary, #1677ff); font-weight: 600; }
.lc-lesson-head h2 { margin: 4px 0 6px; font-size: 22px; line-height: 1.35; }
.lc-lesson-head p { margin: 0; font-size: 13px; color: var(--muted-foreground, #68778f); }
.lc-tags { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; margin-top: 10px; font-size: 12px; }
.lc-badge { display: inline-block; padding: 1px 8px; border-radius: 999px; background: var(--secondary, #eef2f7); }
.lc-badge.is-ok { background: #e9f8ef; color: #14783e; }
.lc-prereq { color: var(--muted-foreground, #68778f); }
.lc-content { margin-top: 18px; font-size: 14px; line-height: 1.85; }
.lc-content :deep(.md-editor-previewOnly) { background: transparent; }
.lc-content :deep(.md-editor-preview-wrapper) { padding: 0; }
.lc-content :deep(.md-editor-preview) { padding: 0; font-size: 14px; line-height: 1.85; color: inherit; }
.lc-content :deep(.md-editor-preview h1) { margin: 20px 0 8px; font-size: 20px; }
.lc-content :deep(.md-editor-preview h2) { margin: 20px 0 8px; padding: 0; border: 0; font-size: 17px; }
.lc-content :deep(.md-editor-preview h3) { margin: 16px 0 6px; font-size: 15px; }
.lc-content :deep(.md-editor-preview pre) { border-radius: 8px; }
.lc-content :deep(.md-editor-preview table) { display: block; max-width: 100%; overflow-x: auto; }
.lc-hero-links { display: flex; flex-wrap: wrap; gap: 12px; margin-top: 7px; font-size: 12px; }
.lc-hero-links a, .lc-side-note a { color: var(--primary, #1677ff); text-decoration: none; }
.lc-hero-links a:hover, .lc-side-note a:hover { text-decoration: underline; }
.lc-provenance { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; margin-top: 10px; font-size: 11px; color: var(--muted-foreground, #68778f); }
.lc-provenance-actions { display: flex; flex-wrap: wrap; gap: 6px; }
.lc-provenance-actions button { padding: 4px 8px; border: 1px solid var(--border, #d7deea); border-radius: 6px; background: var(--card, #fff); color: inherit; font-size: 11px; cursor: pointer; }
.lc-provenance-actions .lc-ai-btn { border-color: var(--primary, #1677ff); color: var(--primary, #1677ff); }
.lc-change-note { margin-top: 7px; padding: 6px 9px; border-radius: 6px; background: var(--secondary, #f1f5fa); color: var(--muted-foreground, #68778f); font-size: 11px; line-height: 1.6; }
.lc-sources { margin-top: 12px; padding: 9px 12px; border: 1px solid var(--border, #e3e8f0); border-radius: 8px; background: var(--card, #fff); font-size: 12px; }
.lc-sources summary { cursor: pointer; font-weight: 600; }
.lc-sources ul { margin: 8px 0 0; padding-left: 18px; }
.lc-sources li { margin: 5px 0; line-height: 1.6; }
.lc-sources a { color: var(--primary, #1677ff); }
.lc-sources small { display: block; color: var(--muted-foreground, #68778f); }
.lc-source-note { margin-top: 12px; padding: 8px 10px; border-radius: 8px; background: var(--secondary, #f1f5fa); color: var(--muted-foreground, #68778f); font-size: 12px; line-height: 1.6; }
.lc-history { display: flex; flex-direction: column; gap: 10px; font-size: 13px; }
.lc-history-lead { font-size: 12px; line-height: 1.6; color: var(--muted-foreground, #68778f); }
.lc-history-empty { padding: 32px 10px; text-align: center; font-size: 12px; line-height: 1.8; color: var(--muted-foreground, #68778f); }
.lc-history-error { display: flex; justify-content: space-between; gap: 8px; padding: 10px; border: 1px solid #fecaca; border-radius: 8px; background: #fef2f2; color: #991b1b; font-size: 12px; }
.lc-history-item { display: flex; flex-direction: column; gap: 5px; padding: 12px; border: 1px solid var(--border, #e3e8f0); border-radius: 8px; }
.lc-history-head { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.lc-history-current, .lc-history-origin { padding: 2px 6px; border-radius: 4px; background: var(--secondary, #eef2f7); font-size: 11px; }
.lc-history-current { color: var(--primary, #1677ff); }
.lc-history-time { margin-left: auto; font-size: 11px; color: var(--muted-foreground, #68778f); }
.lc-history-change { font-size: 12px; line-height: 1.65; }
.lc-history-model, .lc-history-source { font-size: 11px; line-height: 1.7; color: var(--muted-foreground, #68778f); }
.lc-history-source a { color: var(--primary, #1677ff); }
.lc-history-actions { display: flex; justify-content: flex-end; }
.lc-history-actions button { padding: 4px 9px; border: 1px solid var(--border, #d7deea); border-radius: 6px; background: var(--card, #fff); color: inherit; font-size: 12px; cursor: pointer; }
.lc-history-actions button:disabled { cursor: wait; opacity: .65; }
.lc-sec-title { margin-bottom: 8px; font-size: 14px; font-weight: 650; }
.lc-example { margin-top: 18px; padding: 12px 14px; border: 1px solid var(--border, #e3e8f0); border-radius: 8px; background: var(--background, #f7f9fc); }
.lc-example pre { margin: 0; white-space: pre-wrap; word-break: break-word; font: 12px/1.7 ui-monospace, SFMono-Regular, Consolas, monospace; }
.lc-lab { display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap; margin-top: 14px; padding: 12px 14px; border: 1px solid #bfdbfe; border-radius: 8px; background: #eff6ff; font-size: 13px; }
.lc-lab div { display: flex; flex-direction: column; gap: 3px; }
.lc-lab span { font-size: 12px; color: #475569; }
.lc-lab button, .lc-personal button, .lc-error button { padding: 7px 12px; border: 1px solid #cbd5e1; border-radius: 7px; background: #fff; color: #1e3a8a; cursor: pointer; font-size: 12px; }
.lc-lab button:hover { border-color: var(--primary, #1677ff); }
.lc-quiz { margin-top: 22px; padding-top: 16px; border-top: 1px solid var(--border, #e3e8f0); }
.lc-question { padding: 12px 14px; margin-bottom: 10px; border: 1px solid var(--border, #e3e8f0); border-radius: 8px; }
.lc-question-title { font-size: 13px; font-weight: 600; line-height: 1.6; }
.lc-options { display: flex; flex-direction: column; align-items: stretch; gap: 0; margin-top: 6px; }
.lc-answer { margin-top: 6px; padding: 8px 10px; border-radius: 6px; font-size: 12px; line-height: 1.65; }
.lc-answer.is-right { background: #e9f8ef; color: #166534; }
.lc-answer.is-wrong { background: #fff3f3; color: #9f2d2d; }
.lc-quiz-actions, .lc-note-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 10px; margin-top: 12px; }
.lc-primary { background: var(--primary, #1677ff) !important; color: #fff !important; border-color: var(--primary, #1677ff) !important; }
.lc-primary:disabled, .lc-personal button:disabled { opacity: .55; cursor: not-allowed; }
.lc-score { font-weight: 650; }
.lc-score.is-ok { color: #15803d; }
.lc-score.is-bad { color: #b91c1c; }
.lc-lock-hint { font-size: 12px; color: #b45309; }
.lc-help { font-size: 12px; color: var(--muted-foreground, #68778f); }
.lc-personal { margin-top: 22px; padding-top: 16px; border-top: 1px solid var(--border, #e3e8f0); }
.lc-personal-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 10px; }
.lc-note { box-sizing: border-box; display: block; width: 100%; min-height: 92px; margin-top: 8px; padding: 10px; border: 1px solid var(--border, #d7deea); border-radius: 8px; background: var(--background, #fff); color: inherit; font-size: 13px; line-height: 1.6; resize: vertical; }
.lc-empty { padding: 30px; color: var(--muted-foreground, #68778f); font-size: 13px; }
.lc-error { display: flex; justify-content: space-between; align-items: center; gap: 10px; padding: 10px 14px; border: 1px solid #fecaca; border-radius: 8px; background: #fef2f2; color: #991b1b; font-size: 13px; }
@media (max-width: 900px) {
  .lc-page { padding: 10px 12px 14px; }
  .lc-sidebar { flex-basis: 240px; }
  .lc-main { padding: 14px 16px 20px; }
}
@media (max-width: 760px) {
  .lc-page { height: calc(100vh - 88px); height: calc(100dvh - 88px); padding: 8px 10px 10px; }
  .lc-hero { padding: 12px 14px; }
  .lc-hero h1 { font-size: 19px; }
  .lc-layout { flex-direction: column; }
  .lc-sidebar { flex: 0 0 auto; max-height: 36%; padding: 10px 12px; }
  .lc-side-note, .lc-side-desc { display: none; }
  .lc-lesson-list { margin-top: 8px; }
  .lc-lesson-btn { padding: 6px 8px; }
  .lc-main { flex: 1 1 auto; }
}
</style>
