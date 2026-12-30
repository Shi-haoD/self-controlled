<script lang="ts" setup>
/**
 * 项目文档收件箱
 * 外部 AI 通过连接密钥投递文档 / 信息变更，项目成员确认后才写入正式资料。
 */
import { computed, onMounted, reactive, ref } from 'vue';
import { useRouter } from 'vue-router';

import { IconifyIcon } from '@vben/icons';

import { ElMessage, ElMessageBox } from 'element-plus';

import {
  downloadIntakeFile,
  intakeErrorMessage,
  projectIntakeApi,
  type IntakeChange,
  type IntakeDocument,
  type IntakeDocumentDetail,
  type IntakeFieldOption,
  type IntakeGaps,
  type IntakeInboxStatus,
  type IntakeItem,
  type IntakeLink,
  type IntakeProject,
  type IntakeRevision,
  type IntakeSettings,
  type IntakeVersion,
  type IntakeWorkspace,
} from '#/api/projectIntake';

const router = useRouter();

const FALLBACK_EXTENSIONS = [
  'md', 'txt', 'pdf', 'docx', 'xlsx', 'pptx', 'csv', 'json',
  'doc', 'xls', 'ppt', 'png', 'jpg', 'jpeg', 'webp', 'zip',
];

const FALLBACK_FIELD_OPTIONS: IntakeFieldOption[] = [
  { key: 'project.description', label: '项目简介' },
  { key: 'info.architecture', label: '项目架构' },
  { key: 'info.online_url', label: '线上地址' },
  { key: 'info.svn_url', label: 'SVN 地址' },
  { key: 'info.local_file', label: '本地路径' },
  { key: 'info.nginx_conf', label: 'Nginx 配置地址' },
  { key: 'info.remark', label: '项目备注' },
];

const INBOX_TABS: Array<{ key: IntakeInboxStatus; label: string }> = [
  { key: 'pending', label: '待确认' },
  { key: 'accepted', label: '已接收' },
  { key: 'rejected', label: '已拒绝' },
];

function formatBytes(value?: null | number): string {
  if (value === null || value === undefined) return '—';
  const n = Number(value);
  if (!Number.isFinite(n) || n < 0) return '—';
  if (n < 1024) return n + ' B';
  if (n < 1024 * 1024) return (n / 1024).toFixed(1).replace(/\.0$/, '') + ' KB';
  return (n / 1024 / 1024).toFixed(2) + ' MB';
}

function formatTime(value?: null | string): string {
  if (!value) return '—';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  const pad = (n: number) => String(n).padStart(2, '0');
  return (
    date.getFullYear() + '-' + pad(date.getMonth() + 1) + '-' + pad(date.getDate()) +
    ' ' + pad(date.getHours()) + ':' + pad(date.getMinutes())
  );
}

function itemStatusLabel(status?: string): string {
  if (status === 'pending') return '待确认';
  if (status === 'accepted') return '已接收';
  if (status === 'rejected') return '已拒绝';
  return status || '未知状态';
}

function itemStatusTagType(status?: string): 'info' | 'success' | 'warning' {
  if (status === 'accepted') return 'success';
  if (status === 'pending') return 'warning';
  return 'info';
}

function revisionStatusLabel(status?: string): string {
  if (status === 'applied') return '已应用';
  if (status === 'rolled_back') return '已回滚';
  return status || '未知状态';
}

function kindLabel(kind?: string): string {
  if (kind === 'document') return '文档投递';
  if (kind === 'info') return '信息变更';
  return kind || '投递';
}

function kindIcon(kind?: string): string {
  return kind === 'info' ? 'lucide:info' : 'lucide:file-text';
}

function infoValueText(value: unknown): string {
  if (value === null || value === undefined) return '';
  if (typeof value === 'string') return value.trim();
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (Array.isArray(value)) {
    const lines: string[] = [];
    for (const item of value) {
      if (item === null || item === undefined) continue;
      if (typeof item === 'object' && !Array.isArray(item)) {
        const record = item as Record<string, unknown>;
        const label = infoValueText(record.label);
        const val = infoValueText(record.value);
        if (label && val) lines.push(label + '：' + val);
        else if (val) lines.push(val);
        else if (label) lines.push(label);
      } else {
        const text = infoValueText(item);
        if (text) lines.push(text);
      }
    }
    return lines.join('\n');
  }
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value, null, 2);
    } catch {
      return '';
    }
  }
  return String(value);
}

function changeText(value: unknown): string {
  if (value === null || value === undefined) return '（空）';
  if (typeof value === 'string') return value.trim() || '（空）';
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  if (typeof value === 'object') {
    const text = infoValueText(value);
    return text || '（空）';
  }
  return String(value);
}

function docDetail(item: IntakeItem): IntakeDocumentDetail {
  return (item.detail ?? {}) as IntakeDocumentDetail;
}

function infoChanges(item: IntakeItem): IntakeChange[] {
  const detail = item.detail as { changes?: unknown } | null | undefined;
  return Array.isArray(detail?.changes) ? (detail.changes as IntakeChange[]) : [];
}

function docVersions(doc: IntakeDocument): IntakeVersion[] {
  if (doc.versions && doc.versions.length > 0) return doc.versions;
  return doc.latestVersion ? [doc.latestVersion] : [];
}

function isCurrentVersion(doc: IntakeDocument, version: IntakeVersion): boolean {
  if (doc.latestVersion?.id !== undefined) return doc.latestVersion.id === version.id;
  return version.versionNo === doc.currentVersion;
}

function scrollToSection(sectionId: string): void {
  const target = document.getElementById(sectionId);
  if (target) target.scrollIntoView({ behavior: 'smooth', block: 'start' });
}

function goProjectInfo(): void {
  void router.push('/project/info');
}

// ---------------------------------------------------------------------------
// 项目列表与选择
// ---------------------------------------------------------------------------
const projects = ref<IntakeProject[]>([]);
const projectsLoading = ref(false);
const projectsError = ref('');
const projectKeyword = ref('');
const selectedProjectId = ref<number | null>(null);

const selectedProject = computed(
  () => projects.value.find((p) => p.id === selectedProjectId.value) ?? null,
);
const filteredProjects = computed(() => {
  const word = projectKeyword.value.trim().toLowerCase();
  if (!word) return projects.value;
  return projects.value.filter((p) =>
    [p.name, p.code, p.status, p.description].some((part) =>
      (part || '').toLowerCase().includes(word),
    ),
  );
});

// ---------------------------------------------------------------------------
// 项目工作区
// ---------------------------------------------------------------------------
const workspace = ref<IntakeWorkspace | null>(null);
const workspaceLoading = ref(false);
const workspaceError = ref('');
let workspaceRequestSeq = 0;
let inboxRequestSeq = 0;

const gaps = computed<IntakeGaps>(() => workspace.value?.gaps ?? {});
const documents = computed<IntakeDocument[]>(() => workspace.value?.documents ?? []);
const revisions = computed<IntakeRevision[]>(() => workspace.value?.revisions ?? []);
const links = computed<IntakeLink[]>(() => workspace.value?.links ?? []);
const settings = computed<IntakeSettings>(() => workspace.value?.settings ?? {});
const currentProject = computed(() => workspace.value?.project ?? null);
const projectName = computed(
  () => currentProject.value?.name || selectedProject.value?.name || '项目',
);
const missingDocTypes = computed<string[]>(() => gaps.value.missingDocTypes ?? []);
const missingInfoFields = computed<IntakeFieldOption[]>(() => gaps.value.missingInfoFields ?? []);
const activeLinkCount = computed(() => links.value.filter((link) => !!link.enabled).length);

const pendingTotal = computed(() => {
  const fromWorkspace = workspace.value?.pendingCount;
  return typeof fromWorkspace === 'number' ? fromWorkspace : inboxCounts.pending;
});

// ---------------------------------------------------------------------------
// 收件箱
// ---------------------------------------------------------------------------
const inboxStatus = ref<IntakeInboxStatus>('pending');
const inboxItems = ref<IntakeItem[]>([]);
const inboxTotal = ref(0);
const inboxLoading = ref(false);
const inboxError = ref('');
const inboxCounts = reactive<Record<IntakeInboxStatus, number>>({
  pending: 0,
  accepted: 0,
  rejected: 0,
});
const inboxEmptyText = computed(() => {
  if (inboxStatus.value === 'pending') {
    return '没有待确认的投递。外部 AI 通过连接密钥提交的文档或信息变更，会出现在这里等你确认。';
  }
  if (inboxStatus.value === 'accepted') return '还没有已接收的投递。';
  return '还没有已拒绝的投递。';
});

const acceptingId = ref<number | null>(null);
const rejectVisible = ref(false);
const rejectTarget = ref<IntakeItem | null>(null);
const rejectNote = ref('');
const rejectSubmitting = ref(false);

// ---------------------------------------------------------------------------
// 预览 / 下载
// ---------------------------------------------------------------------------
const previewVisible = ref(false);
const previewItem = ref<IntakeItem | null>(null);
const previewDetail = computed<IntakeDocumentDetail>(() => {
  const item = previewItem.value;
  return item ? docDetail(item) : {};
});
const downloadingKey = ref('');

const rollingBackId = ref<number | null>(null);

// ---------------------------------------------------------------------------
// 接收规则表单
// ---------------------------------------------------------------------------
const fieldOptions = computed<IntakeFieldOption[]>(() => {
  const list = settings.value.fieldOptions ?? [];
  return list.length > 0 ? list : FALLBACK_FIELD_OPTIONS;
});

const settingsForm = reactive<{
  allowedExtensions: string[];
  requiredDocTypes: string[];
  requiredInfoFields: string[];
  maxFileMb: number | undefined;
}>({
  allowedExtensions: [],
  requiredDocTypes: [],
  requiredInfoFields: [],
  maxFileMb: 8,
});
const settingsSnapshot = ref('');
const settingsSaving = ref(false);
const newDocType = ref('');

function formStateString(): string {
  return JSON.stringify({
    allowedExtensions: [...settingsForm.allowedExtensions].sort(),
    requiredDocTypes: [...settingsForm.requiredDocTypes].sort(),
    requiredInfoFields: [...settingsForm.requiredInfoFields].sort(),
    maxFileMb: settingsForm.maxFileMb,
  });
}

const settingsDirty = computed(
  () => settingsSnapshot.value !== '' && formStateString() !== settingsSnapshot.value,
);

const extensionOptions = computed<string[]>(() => {
  const source = settings.value.availableExtensions?.length
    ? settings.value.availableExtensions
    : FALLBACK_EXTENSIONS;
  const merged = new Set<string>(source);
  for (const ext of settingsForm.allowedExtensions) merged.add(ext);
  return [...merged];
});

const missingDocSuggestions = computed(() =>
  missingDocTypes.value.filter((type) => !settingsForm.requiredDocTypes.includes(type)),
);

const maxFileBytesHint = computed(() => {
  const mb = Number(settingsForm.maxFileMb);
  if (!Number.isFinite(mb)) return '—';
  return Math.round(mb * 1024 * 1024).toLocaleString('en-US');
});

function applySettings(next: IntakeSettings | undefined): void {
  settingsForm.allowedExtensions = [...(next?.allowedExtensions ?? [])];
  settingsForm.requiredDocTypes = [...(next?.requiredDocTypes ?? [])];
  settingsForm.requiredInfoFields = [...(next?.requiredInfoFields ?? [])];
  const bytes = typeof next?.maxFileBytes === 'number' ? next.maxFileBytes : 8 * 1024 * 1024;
  settingsForm.maxFileMb = Math.round((bytes / 1024 / 1024) * 1000) / 1000;
  settingsSnapshot.value = formStateString();
}

function resetSettingsForm(): void {
  settingsForm.allowedExtensions = [];
  settingsForm.requiredDocTypes = [];
  settingsForm.requiredInfoFields = [];
  settingsForm.maxFileMb = 8;
  settingsSnapshot.value = '';
  newDocType.value = '';
}

function fieldLabelFor(key: string): string {
  const found = fieldOptions.value.find((option) => option.key === key);
  return found?.label || key;
}

const infoRows = computed<Array<{ key: string; label: string; text: string }>>(() => {
  const source = workspace.value?.currentInfo ?? {};
  const rows: Array<{ key: string; label: string; text: string }> = [];
  const seen = new Set<string>();
  for (const option of fieldOptions.value) {
    if (!option.key || seen.has(option.key)) continue;
    seen.add(option.key);
    rows.push({
      key: option.key,
      label: option.label || option.key,
      text: infoValueText(source[option.key]),
    });
  }
  for (const key of Object.keys(source)) {
    if (seen.has(key)) continue;
    seen.add(key);
    rows.push({ key, label: fieldLabelFor(key), text: infoValueText(source[key]) });
  }
  return rows;
});

function addDocType(raw?: string): void {
  const text = (raw ?? newDocType.value).trim();
  if (!text) return;
  if (text.length > 80) {
    ElMessage.warning('单个文档类型最多 80 个字符');
    return;
  }
  if (settingsForm.requiredDocTypes.includes(text)) {
    ElMessage.info('该文档类型已在列表中');
    return;
  }
  if (settingsForm.requiredDocTypes.length >= 40) {
    ElMessage.warning('必备文档类型最多 40 个');
    return;
  }
  settingsForm.requiredDocTypes.push(text);
  if (raw === undefined) newDocType.value = '';
}

function removeDocType(type: string): void {
  settingsForm.requiredDocTypes = settingsForm.requiredDocTypes.filter((item) => item !== type);
}

function resetSettings(): void {
  if (!settingsDirty.value) return;
  applySettings(settings.value);
  ElMessage.info('已还原为已保存的规则');
}

async function saveSettings(): Promise<void> {
  if (settingsSaving.value) return;
  const projectId = selectedProjectId.value;
  if (projectId === null) return;
  if (settingsForm.allowedExtensions.length === 0) {
    ElMessage.warning('至少保留一种允许的扩展名');
    return;
  }
  const docTypes = [...new Set(settingsForm.requiredDocTypes.map((item) => item.trim()).filter(Boolean))];
  if (docTypes.some((item) => item.length > 80)) {
    ElMessage.warning('单个文档类型最多 80 个字符');
    return;
  }
  if (docTypes.length > 40) {
    ElMessage.warning('必备文档类型最多 40 个');
    return;
  }
  const mb = Number(settingsForm.maxFileMb);
  const bytes = Math.round(mb * 1024 * 1024);
  if (!Number.isFinite(bytes) || bytes < 1024 || bytes > 20 * 1024 * 1024) {
    ElMessage.warning('单个文件大小上限须在 1KB 到 20MB 之间');
    return;
  }
  settingsSaving.value = true;
  try {
    await projectIntakeApi.updateSettings(projectId, {
      allowedExtensions: [...settingsForm.allowedExtensions],
      requiredDocTypes: docTypes,
      requiredInfoFields: [...settingsForm.requiredInfoFields],
      maxFileBytes: bytes,
    });
    settingsSnapshot.value = formStateString();
    ElMessage.success('项目文档接收规则已保存');
    await loadWorkspace();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '保存接收规则失败'));
  } finally {
    settingsSaving.value = false;
  }
}

// ---------------------------------------------------------------------------
// 连接密钥
// ---------------------------------------------------------------------------
const createLinkVisible = ref(false);
const createLinkName = ref('');
const linkCreating = ref(false);
const renameLinkVisible = ref(false);
const renameLinkTarget = ref<IntakeLink | null>(null);
const renameLinkName = ref('');
const linkRenaming = ref(false);
const linkBusy = ref('');

const tokenVisible = ref(false);
const tokenValue = ref('');
const tokenLinkName = ref('');
const tokenCopied = ref(false);

function showToken(result: { link?: IntakeLink; token?: string }, fallbackName: string): void {
  tokenValue.value = result.token ?? '';
  tokenLinkName.value = result.link?.name || fallbackName;
  tokenCopied.value = false;
  tokenVisible.value = true;
}

function clearTokenDialog(): void {
  tokenValue.value = '';
  tokenLinkName.value = '';
  tokenCopied.value = false;
}

function selectTokenText(event: Event): void {
  const target = event.target as HTMLTextAreaElement | null;
  target?.select();
}

function legacyCopy(text: string): boolean {
  try {
    const textarea = document.createElement('textarea');
    textarea.value = text;
    textarea.setAttribute('readonly', '');
    textarea.style.position = 'fixed';
    textarea.style.top = '-1000px';
    textarea.style.opacity = '0';
    document.body.appendChild(textarea);
    textarea.select();
    const ok = document.execCommand('copy');
    textarea.remove();
    return ok;
  } catch {
    return false;
  }
}

async function copyToken(): Promise<void> {
  const token = tokenValue.value;
  if (!token) return;
  let copied = false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(token);
      copied = true;
    }
  } catch {
    copied = false;
  }
  if (!copied) copied = legacyCopy(token);
  if (copied) {
    tokenCopied.value = true;
    ElMessage.success('密钥已复制到剪贴板');
  } else {
    ElMessage.error('自动复制失败，请手动选中密钥文本后复制');
  }
}

function openCreateLink(): void {
  createLinkName.value = '';
  createLinkVisible.value = true;
}

async function submitCreateLink(): Promise<void> {
  if (linkCreating.value) return;
  const name = createLinkName.value.trim();
  if (!name) {
    ElMessage.warning('请输入连接名称');
    return;
  }
  if (name.length > 120) {
    ElMessage.warning('连接名称最多 120 个字符');
    return;
  }
  const projectId = selectedProjectId.value;
  if (projectId === null) return;
  linkCreating.value = true;
  try {
    const result = await projectIntakeApi.createLink(projectId, name);
    if (!result?.token) {
      ElMessage.error('接口没有返回连接密钥，请重试');
      return;
    }
    createLinkVisible.value = false;
    createLinkName.value = '';
    showToken(result, result.link?.name || name);
    await loadWorkspace();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '创建连接失败'));
  } finally {
    linkCreating.value = false;
  }
}

function openRenameLink(link: IntakeLink): void {
  renameLinkTarget.value = link;
  renameLinkName.value = link.name;
  renameLinkVisible.value = true;
}

async function submitRenameLink(): Promise<void> {
  const target = renameLinkTarget.value;
  if (!target || linkRenaming.value) return;
  const name = renameLinkName.value.trim();
  if (!name) {
    ElMessage.warning('请输入连接名称');
    return;
  }
  if (name.length > 120) {
    ElMessage.warning('连接名称最多 120 个字符');
    return;
  }
  if (name === target.name) {
    renameLinkVisible.value = false;
    return;
  }
  linkRenaming.value = true;
  try {
    await projectIntakeApi.updateLink(target.id, { name });
    ElMessage.success('连接名称已更新');
    renameLinkVisible.value = false;
    await loadWorkspace();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '修改连接名称失败'));
  } finally {
    linkRenaming.value = false;
  }
}

async function toggleLink(link: IntakeLink): Promise<void> {
  if (linkBusy.value) return;
  const enabling = !link.enabled;
  if (!enabling) {
    try {
      await ElMessageBox.confirm(
        '停用「' + link.name + '」后，该连接密钥立即失效，外部 AI 无法再用它投递。可随时重新启用。',
        '停用连接',
        { confirmButtonText: '确认停用', cancelButtonText: '取消', type: 'warning' },
      );
    } catch {
      return;
    }
  }
  linkBusy.value = 'toggle-' + link.id;
  try {
    await projectIntakeApi.updateLink(link.id, { enabled: enabling });
    ElMessage.success(enabling ? '连接已启用' : '连接已停用');
    await loadWorkspace();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '更新连接状态失败'));
  } finally {
    linkBusy.value = '';
  }
}

async function rotateLink(link: IntakeLink): Promise<void> {
  if (linkBusy.value) return;
  try {
    await ElMessageBox.confirm(
      '轮换「' + link.name + '」的密钥后，旧密钥会立即失效，正在使用旧密钥的外部 AI 将无法继续连接。是否继续？',
      '轮换连接密钥',
      { confirmButtonText: '确认轮换', cancelButtonText: '取消', type: 'warning' },
    );
  } catch {
    return;
  }
  linkBusy.value = 'rotate-' + link.id;
  try {
    const result = await projectIntakeApi.rotateLink(link.id);
    if (!result?.token) {
      ElMessage.error('密钥已轮换，但接口没有返回新密钥，请再次轮换以获取新密钥');
      return;
    }
    showToken(result, result.link?.name || link.name);
    await loadWorkspace();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '轮换密钥失败'));
  } finally {
    linkBusy.value = '';
  }
}

// ---------------------------------------------------------------------------
// 数据加载
// ---------------------------------------------------------------------------
function resetCounts(): void {
  inboxCounts.pending = 0;
  inboxCounts.accepted = 0;
  inboxCounts.rejected = 0;
}

function clearSelection(): void {
  selectedProjectId.value = null;
  workspace.value = null;
  workspaceError.value = '';
  workspaceLoading.value = false;
  inboxItems.value = [];
  inboxTotal.value = 0;
  inboxError.value = '';
  inboxLoading.value = false;
  inboxStatus.value = 'pending';
  resetCounts();
  resetSettingsForm();
  workspaceRequestSeq += 1;
  inboxRequestSeq += 1;
}

async function selectProject(id: number): Promise<void> {
  if (selectedProjectId.value === id && (workspace.value || workspaceLoading.value)) return;
  selectedProjectId.value = id;
  workspace.value = null;
  workspaceError.value = '';
  workspaceLoading.value = false;
  inboxStatus.value = 'pending';
  inboxItems.value = [];
  inboxTotal.value = 0;
  inboxError.value = '';
  inboxLoading.value = false;
  resetCounts();
  resetSettingsForm();
  workspaceRequestSeq += 1;
  inboxRequestSeq += 1;
  await Promise.all([loadWorkspace(), loadInbox()]);
}

async function chooseProject(id: number): Promise<void> {
  if (id === selectedProjectId.value && workspace.value) return;
  if (settingsDirty.value) {
    try {
      await ElMessageBox.confirm(
        '当前项目的接收规则有未保存的修改，切换项目后将丢失。是否继续切换？',
        '未保存的修改',
        { confirmButtonText: '继续切换', cancelButtonText: '留在当前项目', type: 'warning' },
      );
    } catch {
      return;
    }
  }
  await selectProject(id);
}

async function loadProjectList(options: { selectFallback?: boolean } = {}): Promise<void> {
  projectsLoading.value = true;
  projectsError.value = '';
  try {
    const result = await projectIntakeApi.listProjects();
    const items = result?.projects ?? [];
    projects.value = items;
    if (selectedProjectId.value !== null && !items.some((p) => p.id === selectedProjectId.value)) {
      clearSelection();
    }
    if (selectedProjectId.value === null && options.selectFallback && items.length > 0) {
      const first = items[0];
      if (first) await selectProject(first.id);
    }
  } catch (error) {
    projectsError.value = intakeErrorMessage(error, '加载项目列表失败');
  } finally {
    projectsLoading.value = false;
  }
}

async function loadWorkspace(): Promise<void> {
  const id = selectedProjectId.value;
  if (id === null) return;
  const seq = ++workspaceRequestSeq;
  workspaceLoading.value = true;
  workspaceError.value = '';
  try {
    const data = await projectIntakeApi.getWorkspace(id);
    if (seq !== workspaceRequestSeq || selectedProjectId.value !== id) return;
    workspace.value = data;
    if (!settingsDirty.value) applySettings(data?.settings);
  } catch (error) {
    if (seq !== workspaceRequestSeq) return;
    workspaceError.value = intakeErrorMessage(error, '加载项目收件箱失败');
  } finally {
    if (seq === workspaceRequestSeq) workspaceLoading.value = false;
  }
}

async function loadInbox(): Promise<void> {
  const id = selectedProjectId.value;
  if (id === null) return;
  const seq = ++inboxRequestSeq;
  inboxLoading.value = true;
  inboxError.value = '';
  try {
    const [current, pending, accepted, rejected] = await Promise.all([
      projectIntakeApi.getInbox({ projectId: id, status: inboxStatus.value, limit: 200 }),
      projectIntakeApi.getInbox({ projectId: id, status: 'pending', limit: 1 }),
      projectIntakeApi.getInbox({ projectId: id, status: 'accepted', limit: 1 }),
      projectIntakeApi.getInbox({ projectId: id, status: 'rejected', limit: 1 }),
    ]);
    if (seq !== inboxRequestSeq || selectedProjectId.value !== id) return;
    inboxItems.value = current.items ?? [];
    inboxTotal.value = current.total ?? inboxItems.value.length;
    inboxCounts.pending = pending.total ?? 0;
    inboxCounts.accepted = accepted.total ?? 0;
    inboxCounts.rejected = rejected.total ?? 0;
  } catch (error) {
    if (seq !== inboxRequestSeq) return;
    inboxError.value = intakeErrorMessage(error, '加载收件箱失败');
  } finally {
    if (seq === inboxRequestSeq) inboxLoading.value = false;
  }
}

function switchInboxStatus(status: IntakeInboxStatus): void {
  if (status === inboxStatus.value) return;
  inboxStatus.value = status;
  inboxItems.value = [];
  inboxTotal.value = 0;
  inboxError.value = '';
  void loadInbox();
}

async function refreshAfterDecision(): Promise<void> {
  await Promise.all([loadWorkspace(), loadInbox(), loadProjectList()]);
}

async function refreshAll(): Promise<void> {
  if (refreshing.value) return;
  refreshing.value = true;
  try {
    await loadProjectList({ selectFallback: true });
    if (selectedProjectId.value !== null && workspace.value !== null) {
      await Promise.all([loadWorkspace(), loadInbox()]);
    }
  } finally {
    refreshing.value = false;
  }
}

const refreshing = ref(false);

async function initPage(): Promise<void> {
  await loadProjectList({ selectFallback: true });
}

onMounted(() => {
  void initPage();
});

// ---------------------------------------------------------------------------
// 收件箱操作
// ---------------------------------------------------------------------------
function openPreview(item: IntakeItem): void {
  previewItem.value = item;
  previewVisible.value = true;
}

async function acceptItem(item: IntakeItem): Promise<void> {
  if (item.status !== 'pending' || acceptingId.value !== null) return;
  const suffix = item.kind === 'info'
    ? '确认后会立即写入项目信息，并生成可回滚的修订记录。'
    : '确认后会在「正式项目文档」中归档为新的版本。';
  try {
    await ElMessageBox.confirm(
      '确认接收「' + (item.title || '未命名投递') + '」？' + suffix,
      '确认接收',
      { confirmButtonText: '确认接收', cancelButtonText: '取消', type: 'warning' },
    );
  } catch {
    return;
  }
  acceptingId.value = item.id;
  try {
    const result = await projectIntakeApi.acceptIntake(item.id);
    if (item.kind === 'document') {
      ElMessage.success(
        result?.version
          ? '已确认接收，已生成 v' + result.version.versionNo + ' 版本'
          : '已确认接收，文档已归档',
      );
    } else if (item.kind === 'info') {
      ElMessage.success('已确认接收，项目信息已更新并记录修订');
    } else {
      ElMessage.success('已确认接收');
    }
    await refreshAfterDecision();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '确认接收失败'));
    await refreshAfterDecision();
  } finally {
    acceptingId.value = null;
  }
}

function openReject(item: IntakeItem): void {
  rejectTarget.value = item;
  rejectNote.value = '';
  rejectVisible.value = true;
}

async function submitReject(): Promise<void> {
  const target = rejectTarget.value;
  if (!target || rejectSubmitting.value) return;
  const note = rejectNote.value.trim();
  if (note.length > 1000) {
    ElMessage.warning('拒绝说明不能超过 1000 个字符');
    return;
  }
  rejectSubmitting.value = true;
  try {
    await projectIntakeApi.rejectIntake(target.id, note);
    ElMessage.success('已拒绝该投递，暂存文件已清理');
    rejectVisible.value = false;
    await refreshAfterDecision();
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '拒绝投递失败'));
  } finally {
    rejectSubmitting.value = false;
  }
}

async function downloadStaged(item: IntakeItem): Promise<void> {
  if (item.status !== 'pending') {
    ElMessage.warning('该投递已处理，暂存文件已清理');
    return;
  }
  const detail = docDetail(item);
  if (!detail.fileUrl) {
    ElMessage.warning('该投递没有可下载的文件');
    return;
  }
  if (downloadingKey.value) return;
  const key = 'inbox-' + item.id;
  downloadingKey.value = key;
  try {
    await downloadIntakeFile(detail.fileUrl, detail.filename || item.title || '文档');
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '下载原文件失败'));
  } finally {
    if (downloadingKey.value === key) downloadingKey.value = '';
  }
}

async function downloadVersion(version: IntakeVersion): Promise<void> {
  if (!version.downloadUrl) {
    ElMessage.error('该版本没有可用的下载地址');
    return;
  }
  if (downloadingKey.value) return;
  const key = 'doc-' + version.id;
  downloadingKey.value = key;
  try {
    await downloadIntakeFile(version.downloadUrl, version.filename || '文档');
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '下载正式文档失败'));
  } finally {
    if (downloadingKey.value === key) downloadingKey.value = '';
  }
}

async function rollbackRevision(revision: IntakeRevision): Promise<void> {
  if (revision.status !== 'applied' || rollingBackId.value !== null) return;
  try {
    await ElMessageBox.confirm(
      '回滚后，本次修订涉及的字段会恢复到修改前的值。如果之后已有新的修改，回滚会被拒绝。是否继续？',
      '回滚修订',
      { confirmButtonText: '确认回滚', cancelButtonText: '取消', type: 'warning' },
    );
  } catch {
    return;
  }
  rollingBackId.value = revision.id;
  try {
    await projectIntakeApi.rollbackRevision(revision.id);
    ElMessage.success('修订已回滚，项目信息已恢复');
    await Promise.all([loadWorkspace(), loadInbox()]);
  } catch (error) {
    ElMessage.error(intakeErrorMessage(error, '回滚修订失败'));
    await loadWorkspace();
  } finally {
    rollingBackId.value = null;
  }
}
</script>

<template>
  <div class="ik-page">
    <div class="ik-inner">
      <header class="ik-head">
        <div class="ik-head-main">
          <span class="ik-head-icon"><IconifyIcon icon="lucide:inbox" /></span>
          <div class="ik-head-text">
            <h1>项目文档收件箱</h1>
            <p>外部 AI 投递文档 → 你确认接收 → 沉淀为正式项目资料</p>
          </div>
        </div>
        <div class="ik-head-actions">
          <el-button size="small" @click="goProjectInfo">项目信息</el-button>
          <el-button size="small" :loading="refreshing" @click="refreshAll()">刷新</el-button>
        </div>
      </header>

      <div class="ik-body">
        <aside class="ik-side">
          <div class="ik-side-head">
            <div class="ik-side-title">
              <span>项目</span>
              <span class="ik-side-count">{{ projects.length }} 个</span>
            </div>
            <el-input
              v-model="projectKeyword"
              size="small"
              clearable
              placeholder="搜索项目名称 / 编号"
              class="ik-side-search"
            />
          </div>

          <div class="ik-side-list">
            <div v-if="projectsLoading && projects.length === 0" class="ik-side-state">
              <IconifyIcon icon="lucide:refresh-cw" class="ik-spin" />
              <span>正在加载项目…</span>
            </div>
            <div v-else-if="projectsError && projects.length === 0" class="ik-side-state is-error">
              <span>{{ projectsError }}</span>
              <el-button size="small" @click="initPage()">重新加载</el-button>
            </div>
            <div v-else-if="projects.length === 0" class="ik-side-state">
              <span>暂无可管理的项目</span>
            </div>
            <template v-else>
              <button
                v-for="p in filteredProjects"
                :key="p.id"
                type="button"
                class="ik-project"
                :class="{ 'is-active': p.id === selectedProjectId }"
                @click="chooseProject(p.id)"
              >
                <span class="ik-project-top">
                  <span class="ik-project-name">{{ p.name || '未命名项目' }}</span>
                  <span v-if="p.pendingCount" class="ik-project-badge" :title="'待确认 ' + p.pendingCount + ' 条'">{{ p.pendingCount }}</span>
                </span>
                <span v-if="p.code || p.status" class="ik-project-sub">
                  <span v-if="p.code">{{ p.code }}</span>
                  <span v-if="p.status">{{ p.status }}</span>
                </span>
                <span class="ik-project-meta">
                  <span>文档 {{ p.documentCount ?? 0 }}</span>
                  <span>连接 {{ p.activeLinkCount ?? 0 }}</span>
                  <span :class="{ 'is-warn': (p.gapCount ?? 0) > 0 }">资料缺项 {{ p.gapCount ?? 0 }}</span>
                </span>
              </button>
              <div v-if="filteredProjects.length === 0" class="ik-side-state">
                <span>没有匹配的项目</span>
              </div>
            </template>
          </div>

          <div v-if="projectsError && projects.length > 0" class="ik-side-inline-error">
            <span>{{ projectsError }}</span>
            <el-button text size="small" @click="initPage()">重试</el-button>
          </div>
          <div class="ik-side-foot">选择项目后，管理它的外部投递、正式文档、连接密钥与接收规则。</div>
        </aside>

        <main class="ik-main">
          <div v-if="selectedProjectId === null" class="ik-main-state">
            <span class="ik-state-ico"><IconifyIcon icon="lucide:inbox" /></span>
            <div class="ik-state-title">请选择左侧的项目</div>
            <div class="ik-state-desc">选择项目后，可以查看它的待确认投递、资料缺项、正式文档与连接密钥。</div>
            <el-button v-if="projectsError" size="small" @click="initPage()">重新加载项目</el-button>
          </div>

          <div v-else-if="workspaceLoading && !workspace" class="ik-main-state">
            <span class="ik-state-ico"><IconifyIcon icon="lucide:refresh-cw" class="ik-spin" /></span>
            <div class="ik-state-title">正在加载项目收件箱…</div>
            <div class="ik-state-desc">{{ selectedProject?.name || '' }}</div>
          </div>

          <div v-else-if="workspaceError && !workspace" class="ik-main-state ik-state-error">
            <span class="ik-state-ico"><IconifyIcon icon="lucide:triangle-alert" /></span>
            <div class="ik-state-title">项目收件箱加载失败</div>
            <div class="ik-state-desc">{{ workspaceError }}</div>
            <div class="ik-state-actions">
              <el-button size="small" type="primary" @click="loadWorkspace()">重试</el-button>
              <el-button size="small" @click="refreshAll()">刷新</el-button>
            </div>
          </div>

          <template v-else-if="workspace">
            <div v-if="workspaceError" class="ik-inline-alert">
              <span>{{ workspaceError }}</span>
              <el-button text size="small" @click="loadWorkspace()">重试</el-button>
            </div>
            <div v-if="workspaceLoading" class="ik-reloading">
              <IconifyIcon icon="lucide:refresh-cw" class="ik-spin" /> 正在刷新项目数据…
            </div>

            <section class="ik-hero">
              <div class="ik-hero-main">
                <div class="ik-hero-title">
                  <h2>{{ projectName }}</h2>
                  <span v-if="currentProject?.code" class="ik-code">{{ currentProject.code }}</span>
                  <el-tag v-if="currentProject?.status" size="small" type="info" effect="plain">{{ currentProject.status }}</el-tag>
                </div>
                <p class="ik-hero-desc">{{ currentProject?.description || '暂无项目简介' }}</p>
              </div>

              <div class="ik-gap" :class="{ 'is-complete': gaps.complete }">
                <div class="ik-gap-head">
                  <div class="ik-gap-status">
                    <IconifyIcon :icon="gaps.complete ? 'lucide:check' : 'lucide:triangle-alert'" class="ik-gap-ico" />
                    <strong>{{ gaps.complete ? '项目资料已齐备' : '项目资料待补齐' }}</strong>
                  </div>
                  <div class="ik-gap-progress">
                    <span>必备文档 <b>{{ gaps.docTypeProgress?.done ?? 0 }}</b>/{{ gaps.docTypeProgress?.total ?? gaps.expectedDocTypes?.length ?? 0 }}</span>
                    <span>必需信息 <b>{{ gaps.infoFieldProgress?.done ?? 0 }}</b>/{{ gaps.infoFieldProgress?.total ?? gaps.expectedInfoFields?.length ?? 0 }}</span>
                  </div>
                </div>
                <div v-if="!gaps.complete" class="ik-gap-body">
                  <div v-if="missingDocTypes.length" class="ik-gap-row">
                    <span class="ik-gap-k">缺文档类型</span>
                    <div class="ik-gap-tags">
                      <el-tag v-for="type in missingDocTypes" :key="type" size="small" type="warning" effect="light">{{ type }}</el-tag>
                    </div>
                  </div>
                  <div v-if="missingInfoFields.length" class="ik-gap-row">
                    <span class="ik-gap-k">缺信息字段</span>
                    <div class="ik-gap-tags">
                      <el-tag v-for="field in missingInfoFields" :key="field.key" size="small" type="warning" effect="light">{{ field.label || field.key }}</el-tag>
                    </div>
                  </div>
                  <div v-if="missingDocTypes.length === 0 && missingInfoFields.length === 0" class="ik-gap-ok">暂无具体缺项，接收规则可能还未完整生效。</div>
                </div>
                <div v-else class="ik-gap-complete-note">必备文档类型与必需信息字段均已具备。</div>
              </div>

              <div class="ik-stat-grid">
                <div class="ik-stat" :class="{ 'is-warn': pendingTotal > 0 }">
                  <span>待确认投递</span>
                  <strong>{{ pendingTotal }}</strong>
                  <small>需要你处理</small>
                </div>
                <div class="ik-stat">
                  <span>正式文档</span>
                  <strong>{{ documents.length }}</strong>
                  <small>已确认归档</small>
                </div>
                <div class="ik-stat">
                  <span>启用连接</span>
                  <strong>{{ activeLinkCount }}</strong>
                  <small>共 {{ links.length }} 个连接</small>
                </div>
                <div class="ik-stat">
                  <span>信息修订</span>
                  <strong>{{ revisions.length }}</strong>
                  <small>最近 50 条</small>
                </div>
              </div>
            </section>

            <nav class="ik-nav" aria-label="页面分区导航">
              <button type="button" class="ik-nav-btn" @click="scrollToSection('ik-inbox')">收件箱 <span>{{ pendingTotal }}</span></button>
              <button type="button" class="ik-nav-btn" @click="scrollToSection('ik-info')">当前信息</button>
              <button type="button" class="ik-nav-btn" @click="scrollToSection('ik-docs')">正式文档 <span>{{ documents.length }}</span></button>
              <button type="button" class="ik-nav-btn" @click="scrollToSection('ik-revisions')">修订记录 <span>{{ revisions.length }}</span></button>
              <button type="button" class="ik-nav-btn" @click="scrollToSection('ik-links')">连接密钥 <span>{{ links.length }}</span></button>
              <button type="button" class="ik-nav-btn" @click="scrollToSection('ik-settings')">接收规则</button>
            </nav>

            <!-- 收件箱 -->
            <section id="ik-inbox" class="ik-section">
              <header class="ik-sec-head">
                <div class="ik-sec-title">
                  <span class="ik-sec-ico"><IconifyIcon icon="lucide:inbox" /></span>
                  <div>
                    <h2>收件箱 <span class="ik-count-pill">{{ pendingTotal }} 待确认</span></h2>
                    <p>外部 AI 提交的文档与信息变更先进入这里；只有确认接收后才会写入正式资料，拒绝后暂存文件会被清理。</p>
                  </div>
                </div>
                <el-button size="small" :loading="inboxLoading" @click="loadInbox()">刷新收件箱</el-button>
              </header>

              <div class="ik-tabs-row">
                <div class="ik-tabs" role="tablist" aria-label="收件箱状态筛选">
                  <button
                    v-for="tab in INBOX_TABS"
                    :key="tab.key"
                    type="button"
                    class="ik-tab"
                    :class="{ 'is-active': inboxStatus === tab.key }"
                    role="tab"
                    :aria-selected="inboxStatus === tab.key"
                    @click="switchInboxStatus(tab.key)"
                  >
                    {{ tab.label }}
                    <span class="ik-tab-count">{{ inboxCounts[tab.key] }}</span>
                  </button>
                </div>
                <span class="ik-inbox-total">当前显示 {{ inboxTotal }} 条（单次最多 200 条）</span>
              </div>

              <div v-if="inboxError && inboxItems.length > 0" class="ik-inline-alert">
                <span>{{ inboxError }}</span>
                <el-button text size="small" @click="loadInbox()">重试</el-button>
              </div>

              <div v-loading="inboxLoading" class="ik-inbox-list">
                <div v-if="inboxLoading && inboxItems.length === 0" class="ik-loading-line">正在加载收件箱…</div>
                <div v-else-if="inboxError && inboxItems.length === 0" class="ik-empty is-error">
                  <div>{{ inboxError }}</div>
                  <div class="ik-empty-actions"><el-button size="small" @click="loadInbox()">重新加载</el-button></div>
                </div>
                <div v-else-if="inboxItems.length === 0" class="ik-empty">{{ inboxEmptyText }}</div>
                <template v-else>
                  <article
                    v-for="item in inboxItems"
                    :key="item.id"
                    class="ik-intake"
                    :class="{ 'is-pending': item.status === 'pending' }"
                  >
                    <header class="ik-intake-head">
                      <div class="ik-intake-title-wrap">
                        <span class="ik-kind" :class="item.kind === 'info' ? 'is-info' : 'is-doc'">
                          <IconifyIcon :icon="kindIcon(item.kind)" class="ik-mini-ico" />
                          {{ kindLabel(item.kind) }}
                        </span>
                        <h3>{{ item.title || '未命名投递' }}</h3>
                      </div>
                      <div class="ik-intake-meta">
                        <el-tag size="small" effect="light" :type="itemStatusTagType(item.status)">{{ itemStatusLabel(item.status) }}</el-tag>
                        <span class="ik-time"><IconifyIcon icon="lucide:clock" class="ik-mini-ico" />{{ formatTime(item.createdAt) }}</span>
                      </div>
                    </header>

                    <p v-if="item.summary || docDetail(item).summary" class="ik-intake-summary">{{ item.summary || docDetail(item).summary }}</p>
                    <div class="ik-source-line">
                      <span>来源连接：{{ item.linkName || item.linkId || '—' }}</span>
                      <span v-if="item.decidedAt">处理时间：{{ formatTime(item.decidedAt) }}</span>
                    </div>

                    <template v-if="item.kind === 'document'">
                      <div class="ik-doc-facts">
                        <span><b>文档类型</b>{{ docDetail(item).docType || '未分类' }}</span>
                        <span><b>文件名</b>{{ docDetail(item).filename || '—' }}</span>
                        <span><b>大小</b>{{ formatBytes(docDetail(item).sizeBytes) }}</span>
                        <span v-if="docDetail(item).ext"><b>格式</b>.{{ docDetail(item).ext }}</span>
                        <span v-if="docDetail(item).mime"><b>MIME</b>{{ docDetail(item).mime }}</span>
                      </div>
                      <div class="ik-sha-row">
                        <span>SHA-256</span>
                        <code>{{ docDetail(item).sha256 || '—' }}</code>
                      </div>
                      <div v-if="docDetail(item).changeNote" class="ik-note">变更说明：{{ docDetail(item).changeNote }}</div>
                      <div class="ik-preview-box">
                        <div class="ik-preview-head">
                          <span>文本预览</span>
                          <button type="button" class="ik-link-btn" @click="openPreview(item)">
                            <IconifyIcon icon="lucide:eye" class="ik-mini-ico" />放大查看
                          </button>
                        </div>
                        <pre class="ik-preview-snippet">{{ docDetail(item).previewText || '该文件暂无文本预览，可下载原文件查看。' }}</pre>
                      </div>
                    </template>

                    <template v-else-if="item.kind === 'info'">
                      <div class="ik-changes">
                        <div v-if="infoChanges(item).length === 0" class="ik-muted">该信息变更没有可展示的字段变化。</div>
                        <div v-for="(change, ci) in infoChanges(item)" :key="ci" class="ik-change">
                          <div class="ik-change-head">
                            <span class="ik-change-label">{{ change.label || fieldLabelFor(change.field || '') }}</span>
                            <span v-if="change.reason" class="ik-change-reason">原因：{{ change.reason }}</span>
                          </div>
                          <div class="ik-change-diff">
                            <div class="ik-change-old"><span>原值</span><div>{{ changeText(change.oldValue) }}</div></div>
                            <span class="ik-change-arrow" aria-hidden="true"><IconifyIcon icon="lucide:chevron-right" /></span>
                            <div class="ik-change-new"><span>新值</span><div>{{ changeText(change.newValue) }}</div></div>
                          </div>
                        </div>
                      </div>
                    </template>

                    <template v-else>
                      <div class="ik-muted">未知的投递类型：{{ item.kind || '—' }}，请在处理前核实内容。</div>
                    </template>

                    <div v-if="item.status !== 'pending'" class="ik-decision">
                      <span v-if="item.decisionNote">处理备注：{{ item.decisionNote }}</span>
                      <span v-if="item.resultDocumentId">已生成正式文档 #{{ item.resultDocumentId }}</span>
                      <span v-if="item.resultVersionId">版本 #{{ item.resultVersionId }}</span>
                      <span v-if="item.resultRevisionId">修订 #{{ item.resultRevisionId }}</span>
                    </div>

                    <div v-if="item.status === 'pending'" class="ik-intake-actions">
                      <el-button
                        v-if="item.kind === 'document' && docDetail(item).fileUrl"
                        size="small"
                        :loading="downloadingKey === 'inbox-' + item.id"
                        :disabled="downloadingKey !== '' && downloadingKey !== 'inbox-' + item.id"
                        @click="downloadStaged(item)"
                      >
                        <IconifyIcon icon="lucide:download" class="ik-btn-ico" /> 下载原文件
                      </el-button>
                      <span class="ik-action-gap"></span>
                      <el-button
                        size="small"
                        :disabled="acceptingId !== null || rejectSubmitting"
                        @click="openReject(item)"
                      >拒绝</el-button>
                      <el-button
                        size="small"
                        type="primary"
                        :loading="acceptingId === item.id"
                        :disabled="(acceptingId !== null && acceptingId !== item.id) || rejectSubmitting"
                        @click="acceptItem(item)"
                      >确认接收</el-button>
                    </div>
                  </article>
                </template>
              </div>
            </section>

            <!-- 当前项目信息 -->
            <section id="ik-info" class="ik-section">
              <header class="ik-sec-head">
                <div class="ik-sec-title">
                  <span class="ik-sec-ico is-teal"><IconifyIcon icon="lucide:folder-open" /></span>
                  <div>
                    <h2>当前项目信息</h2>
                    <p>确认信息变更建议后，这里的字段会直接更新；每次生效都会在「修订记录」中留下可回滚的版本。</p>
                  </div>
                </div>
              </header>
              <div class="ik-info-grid">
                <div v-for="row in infoRows" :key="row.key" class="ik-info-cell">
                  <div class="ik-info-label">{{ row.label }}<span class="ik-info-key">{{ row.key }}</span></div>
                  <div class="ik-info-value" :class="{ 'is-empty': !row.text }">{{ row.text || '未填写' }}</div>
                </div>
              </div>
            </section>

            <!-- 正式项目文档 -->
            <section id="ik-docs" class="ik-section">
              <header class="ik-sec-head">
                <div class="ik-sec-title">
                  <span class="ik-sec-ico is-green"><IconifyIcon icon="lucide:file-text" /></span>
                  <div>
                    <h2>正式项目文档 <span class="ik-count-pill">{{ documents.length }}</span></h2>
                    <p>只有确认接收后的文件才会进入这里；同名同类型的投递会生成新版本，历史版本全部保留。</p>
                  </div>
                </div>
              </header>

              <div v-if="documents.length === 0" class="ik-empty">尚无正式项目文档。在收件箱确认文档投递后，会在这里生成可下载的版本。</div>
              <div v-else class="ik-doc-list">
                <article v-for="doc in documents" :key="doc.id" class="ik-doc">
                  <div class="ik-doc-head">
                    <div class="ik-doc-title">
                      <h3>{{ doc.title || '未命名文档' }}</h3>
                      <el-tag size="small" effect="light">{{ doc.docType || '未分类' }}</el-tag>
                      <span class="ik-ver-badge">当前 v{{ doc.latestVersion?.versionNo ?? doc.currentVersion ?? '—' }}</span>
                    </div>
                    <div class="ik-doc-info">共 {{ docVersions(doc).length }} 个版本 · 更新于 {{ formatTime(doc.updatedAt) }}</div>
                  </div>
                  <div class="ik-versions">
                    <div
                      v-for="v in docVersions(doc)"
                      :key="v.id"
                      class="ik-version"
                      :class="{ 'is-current': isCurrentVersion(doc, v) }"
                    >
                      <div class="ik-version-main">
                        <span class="ik-ver-no">v{{ v.versionNo }}</span>
                        <span class="ik-version-file">{{ v.filename || '未命名文件' }}</span>
                        <span class="ik-ver-size">{{ formatBytes(v.sizeBytes) }}</span>
                        <span class="ik-ver-time">{{ formatTime(v.createdAt) }}</span>
                        <span v-if="isCurrentVersion(doc, v)" class="ik-current-chip">当前</span>
                      </div>
                      <div class="ik-version-actions">
                        <el-button
                          size="small"
                          type="primary"
                          plain
                          :loading="downloadingKey === 'doc-' + v.id"
                          :disabled="!v.downloadUrl || (downloadingKey !== '' && downloadingKey !== 'doc-' + v.id)"
                          @click="downloadVersion(v)"
                        >
                          <IconifyIcon icon="lucide:download" class="ik-btn-ico" /> 下载
                        </el-button>
                      </div>
                      <div class="ik-version-sub">
                        <span v-if="v.changeNote">说明：{{ v.changeNote }}</span>
                        <span v-if="v.sha256" class="ik-sha-inline">SHA-256 {{ v.sha256 }}</span>
                      </div>
                    </div>
                  </div>
                </article>
              </div>
            </section>

            <!-- 修订记录 -->
            <section id="ik-revisions" class="ik-section">
              <header class="ik-sec-head">
                <div class="ik-sec-title">
                  <span class="ik-sec-ico is-purple"><IconifyIcon icon="lucide:history" /></span>
                  <div>
                    <h2>信息修订记录 <span class="ik-count-pill">{{ revisions.length }}</span></h2>
                    <p>确认信息变更建议后生成修订。状态为「已应用」的修订可以回滚；若之后已有新修改，后端会返回冲突并拒绝回滚。</p>
                  </div>
                </div>
              </header>

              <div v-if="revisions.length === 0" class="ik-empty">尚无项目信息修订记录。在收件箱确认信息变更建议后，会在这里留下可回滚的记录。</div>
              <div v-else class="ik-rev-list">
                <article
                  v-for="revision in revisions"
                  :key="revision.id"
                  class="ik-rev"
                  :class="{ 'is-rolled': revision.status === 'rolled_back' }"
                >
                  <div class="ik-rev-head">
                    <div class="ik-rev-status">
                      <el-tag
                        size="small"
                        effect="light"
                        :type="revision.status === 'applied' ? 'success' : 'info'"
                      >{{ revisionStatusLabel(revision.status) }}</el-tag>
                      <span class="ik-rev-time">{{ formatTime(revision.createdAt) }}</span>
                      <span v-if="revision.rolledBackAt" class="ik-muted">回滚于 {{ formatTime(revision.rolledBackAt) }}</span>
                    </div>
                    <el-button
                      v-if="revision.status === 'applied'"
                      size="small"
                      :loading="rollingBackId === revision.id"
                      :disabled="rollingBackId !== null && rollingBackId !== revision.id"
                      @click="rollbackRevision(revision)"
                    >回滚</el-button>
                  </div>
                  <div class="ik-changes">
                    <div v-if="(revision.changes ?? []).length === 0" class="ik-muted">该修订没有字段变化记录。</div>
                    <div v-for="(change, ci) in revision.changes ?? []" :key="ci" class="ik-change">
                      <div class="ik-change-head">
                        <span class="ik-change-label">{{ change.label || fieldLabelFor(change.field || '') }}</span>
                        <span v-if="change.reason" class="ik-change-reason">原因：{{ change.reason }}</span>
                      </div>
                      <div class="ik-change-diff">
                        <div class="ik-change-old"><span>原值</span><div>{{ changeText(change.oldValue) }}</div></div>
                        <span class="ik-change-arrow" aria-hidden="true"><IconifyIcon icon="lucide:chevron-right" /></span>
                        <div class="ik-change-new"><span>新值</span><div>{{ changeText(change.newValue) }}</div></div>
                      </div>
                    </div>
                  </div>
                </article>
              </div>
            </section>

            <!-- 连接密钥 -->
            <section id="ik-links" class="ik-section">
              <header class="ik-sec-head">
                <div class="ik-sec-title">
                  <span class="ik-sec-ico is-amber"><IconifyIcon icon="lucide:link-2" /></span>
                  <div>
                    <h2>连接密钥 <span class="ik-count-pill">{{ links.length }}</span></h2>
                    <p>外部 AI 使用连接密钥访问 MCP 接口投递资料。密钥只在创建或轮换时明文展示一次，之后只保留脱敏指纹。</p>
                  </div>
                </div>
                <el-button size="small" type="primary" @click="openCreateLink">
                  <IconifyIcon icon="lucide:plus" class="ik-btn-ico" /> 新建连接
                </el-button>
              </header>

              <div v-if="links.length === 0" class="ik-empty">还没有连接密钥。新建连接并把一次性密钥交给外部 AI，即可开始接收投递。</div>
              <div v-else class="ik-link-list">
                <article
                  v-for="link in links"
                  :key="link.id"
                  class="ik-link"
                  :class="{ 'is-disabled': !link.enabled }"
                >
                  <div class="ik-link-main">
                    <div class="ik-link-title">
                      <span class="ik-link-name">{{ link.name }}</span>
                      <el-tag size="small" effect="light" :type="link.enabled ? 'success' : 'info'">{{ link.enabled ? '已启用' : '已停用' }}</el-tag>
                    </div>
                    <div class="ik-link-hint">
                      <span>密钥指纹</span>
                      <code>{{ link.tokenHint || '—' }}</code>
                    </div>
                    <div class="ik-link-meta">
                      <span>创建 {{ formatTime(link.createdAt) }}</span>
                      <span>最近使用 {{ link.lastUsedAt ? formatTime(link.lastUsedAt) : '从未使用' }}</span>
                      <span v-if="link.revokedAt">停用/吊销于 {{ formatTime(link.revokedAt) }}</span>
                      <span v-if="link.createdByName">创建人 {{ link.createdByName }}</span>
                    </div>
                  </div>
                  <div class="ik-link-actions">
                    <el-button size="small" @click="openRenameLink(link)">改名</el-button>
                    <el-button
                      size="small"
                      :loading="linkBusy === 'toggle-' + link.id"
                      :disabled="linkBusy !== '' && linkBusy !== 'toggle-' + link.id"
                      @click="toggleLink(link)"
                    >{{ link.enabled ? '停用' : '启用' }}</el-button>
                    <el-button
                      size="small"
                      type="primary"
                      plain
                      :loading="linkBusy === 'rotate-' + link.id"
                      :disabled="linkBusy !== '' && linkBusy !== 'rotate-' + link.id"
                      @click="rotateLink(link)"
                    >轮换密钥</el-button>
                  </div>
                </article>
              </div>

              <div class="ik-link-tip">
                <IconifyIcon icon="lucide:info" class="ik-tip-ico" />
                <span>MCP 端点：<code>POST /api/v1/project-intake/mcp</code>，请求头 <code>Authorization: Bearer &lt;连接密钥&gt;</code>。停用或轮换后旧密钥立即失效。</span>
              </div>
            </section>

            <!-- 接收规则 -->
            <section id="ik-settings" class="ik-section">
              <header class="ik-sec-head">
                <div class="ik-sec-title">
                  <span class="ik-sec-ico is-slate"><IconifyIcon icon="lucide:settings-2" /></span>
                  <div>
                    <h2>接收规则</h2>
                    <p>控制外部 AI 可以投递哪些文件与信息字段，以及缺少哪些资料会被计为缺项。</p>
                  </div>
                </div>
                <div class="ik-sec-actions">
                  <span v-if="settingsDirty" class="ik-dirty">有未保存的修改</span>
                  <el-button size="small" :disabled="!settingsDirty || settingsSaving" @click="resetSettings()">撤销修改</el-button>
                  <el-button size="small" type="primary" :loading="settingsSaving" @click="saveSettings()">保存规则</el-button>
                </div>
              </header>

              <div class="ik-field">
                <div class="ik-field-label">允许的文档扩展名</div>
                <div class="ik-field-hint">点击勾选或取消，至少保留一种。不在列表中的扩展名会被拒绝；图片、Office、PDF、压缩包等均按后端白名单提供。</div>
                <el-checkbox-group v-model="settingsForm.allowedExtensions" class="ik-ext-group">
                  <el-checkbox v-for="ext in extensionOptions" :key="ext" :value="ext" class="ik-ext-check">.{{ ext }}</el-checkbox>
                </el-checkbox-group>
              </div>

              <div class="ik-field">
                <div class="ik-field-label">必备文档类型</div>
                <div class="ik-field-hint">这些文档类型缺失时会在项目标题上方提示缺项（最多 40 个）。留空表示不要求必备文档。</div>
                <div class="ik-tagbox">
                  <div class="ik-tag-list">
                    <el-tag
                      v-for="type in settingsForm.requiredDocTypes"
                      :key="type"
                      size="small"
                      effect="light"
                      closable
                      @close="removeDocType(type)"
                    >{{ type }}</el-tag>
                    <span v-if="settingsForm.requiredDocTypes.length === 0" class="ik-muted">未设置必备文档类型</span>
                  </div>
                  <div class="ik-tag-add">
                    <el-input
                      v-model="newDocType"
                      size="small"
                      maxlength="80"
                      placeholder="输入文档类型后回车，例如：接口说明"
                      @keyup.enter="addDocType()"
                    />
                    <el-button size="small" @click="addDocType()">添加</el-button>
                  </div>
                  <div v-if="missingDocSuggestions.length > 0" class="ik-suggest">
                    <span class="ik-muted">缺项快捷添加：</span>
                    <button
                      v-for="type in missingDocSuggestions"
                      :key="type"
                      type="button"
                      class="ik-chip-btn"
                      @click="addDocType(type)"
                    >+ {{ type }}</button>
                  </div>
                </div>
              </div>

              <div class="ik-field">
                <div class="ik-field-label">必需信息字段</div>
                <div class="ik-field-hint">这些项目信息字段缺失时会在上方缺项中提示。只可选择后端提供的项目信息字段。</div>
                <el-select
                  v-model="settingsForm.requiredInfoFields"
                  multiple
                  filterable
                  collapse-tags
                  collapse-tags-tooltip
                  placeholder="选择必需的项目信息字段"
                  class="ik-select-full"
                >
                  <el-option
                    v-for="field in fieldOptions"
                    :key="field.key"
                    :label="field.label || field.key"
                    :value="field.key"
                  >
                    <span>{{ field.label || field.key }}</span>
                    <span class="ik-option-key">{{ field.key }}</span>
                  </el-option>
                </el-select>
              </div>

              <div class="ik-field">
                <div class="ik-field-label">单个文件大小上限</div>
                <div class="ik-field-hint">后端字段 maxFileBytes 的取值范围是 1 KB 到 20 MB；下面以 MB 输入，保存时会换算为整数字节。</div>
                <div class="ik-size-row">
                  <el-input-number
                    v-model="settingsForm.maxFileMb"
                    :min="0.001"
                    :max="20"
                    :step="1"
                    :precision="3"
                    controls-position="right"
                    class="ik-size-input"
                  />
                  <span class="ik-muted">MB</span>
                  <span class="ik-size-eq">= maxFileBytes <b>{{ maxFileBytesHint }}</b> 字节</span>
                </div>
                <div class="ik-size-presets">
                  <button
                    v-for="mb in [2, 5, 8, 10, 20]"
                    :key="mb"
                    type="button"
                    class="ik-chip-btn"
                    :class="{ 'is-active': Number(settingsForm.maxFileMb) === mb }"
                    @click="settingsForm.maxFileMb = mb"
                  >{{ mb }} MB</button>
                </div>
              </div>

              <div v-if="settings.updatedAt" class="ik-settings-foot">最近保存：{{ formatTime(settings.updatedAt) }}</div>
            </section>
          </template>

          <div v-else class="ik-main-state">
            <span class="ik-state-ico"><IconifyIcon icon="lucide:inbox" /></span>
            <div class="ik-state-title">尚未加载到项目数据</div>
            <div class="ik-state-desc">请选择左侧项目或点击下方按钮重新加载。</div>
            <el-button size="small" type="primary" @click="refreshAll()">重新加载</el-button>
          </div>
        </main>
      </div>
    </div>

    <!-- 文档预览 -->
    <el-dialog
      v-model="previewVisible"
      title="文档预览"
      width="min(860px, calc(100vw - 24px))"
      class="ik-dialog"
      align-center
      append-to-body
      destroy-on-close
    >
      <div v-if="previewItem" class="ik-preview-dialog">
        <div class="ik-preview-title-block">
          <h3>{{ previewItem.title || '未命名文档' }}</h3>
          <div class="ik-preview-tags">
            <el-tag size="small" effect="light">{{ previewDetail.docType || '未分类' }}</el-tag>
            <el-tag size="small" type="info" effect="plain">{{ itemStatusLabel(previewItem.status) }}</el-tag>
          </div>
        </div>
        <div class="ik-preview-meta">
          <div><span>文件名</span><b>{{ previewDetail.filename || '—' }}</b></div>
          <div><span>大小</span><b>{{ formatBytes(previewDetail.sizeBytes) }}</b></div>
          <div><span>MIME</span><b>{{ previewDetail.mime || '—' }}</b></div>
          <div><span>扩展名</span><b>{{ previewDetail.ext ? '.' + previewDetail.ext : '—' }}</b></div>
          <div class="ik-preview-meta-wide"><span>SHA-256</span><b class="ik-break">{{ previewDetail.sha256 || '—' }}</b></div>
          <div v-if="previewDetail.changeNote" class="ik-preview-meta-wide"><span>变更说明</span><b>{{ previewDetail.changeNote }}</b></div>
        </div>
        <div class="ik-preview-body">
          <div class="ik-preview-body-head">文本预览 <span>（内容来自后端解析结果，最终以原文件为准）</span></div>
          <pre class="ik-preview-full">{{ previewDetail.previewText || '该文件暂无文本预览。' }}</pre>
        </div>
        <div v-if="previewItem.status !== 'pending'" class="ik-preview-note">
          该投递已经处理，暂存文件已清理，不能再次下载。已接收的文档请到「正式项目文档」中下载。
        </div>
      </div>
      <template #footer>
        <div class="ik-dialog-foot">
          <el-button size="small" @click="previewVisible = false">关闭</el-button>
          <el-button
            v-if="previewItem && previewItem.status === 'pending' && previewDetail.fileUrl"
            size="small"
            type="primary"
            :loading="downloadingKey === 'inbox-' + previewItem.id"
            @click="downloadStaged(previewItem)"
          >
            <IconifyIcon icon="lucide:download" class="ik-btn-ico" /> 下载原文件
          </el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 拒绝投递 -->
    <el-dialog
      v-model="rejectVisible"
      title="拒绝投递"
      width="min(520px, calc(100vw - 24px))"
      class="ik-dialog"
      align-center
      append-to-body
      :close-on-click-modal="false"
    >
      <div v-if="rejectTarget" class="ik-reject-dialog">
        <div class="ik-reject-title">{{ rejectTarget.title || '未命名投递' }}</div>
        <p class="ik-muted">拒绝后此投递不会写入项目资料，暂存文件会被清理，且状态不可恢复。</p>
        <el-input
          v-model="rejectNote"
          type="textarea"
          :rows="4"
          maxlength="1000"
          show-word-limit
          placeholder="可选：填写拒绝说明，方便投递方了解原因（最多 1000 字）"
        />
      </div>
      <template #footer>
        <div class="ik-dialog-foot">
          <el-button size="small" :disabled="rejectSubmitting" @click="rejectVisible = false">取消</el-button>
          <el-button size="small" type="danger" :loading="rejectSubmitting" @click="submitReject()">确认拒绝</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 新建连接 -->
    <el-dialog
      v-model="createLinkVisible"
      title="新建连接"
      width="min(480px, calc(100vw - 24px))"
      class="ik-dialog"
      align-center
      append-to-body
      :close-on-click-modal="false"
    >
      <div class="ik-form-dialog">
        <div class="ik-field-label">连接名称</div>
        <el-input
          v-model="createLinkName"
          maxlength="120"
          show-word-limit
          placeholder="例如：产品文档助手"
          @keyup.enter="submitCreateLink()"
        />
        <p class="ik-field-hint">名称用于区分不同外部 AI 或投递来源；创建后系统会生成只显示一次的项目连接密钥。</p>
      </div>
      <template #footer>
        <div class="ik-dialog-foot">
          <el-button size="small" :disabled="linkCreating" @click="createLinkVisible = false">取消</el-button>
          <el-button size="small" type="primary" :loading="linkCreating" @click="submitCreateLink()">创建连接</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 修改连接名称 -->
    <el-dialog
      v-model="renameLinkVisible"
      title="修改连接名称"
      width="min(480px, calc(100vw - 24px))"
      class="ik-dialog"
      align-center
      append-to-body
      :close-on-click-modal="false"
    >
      <div class="ik-form-dialog">
        <div class="ik-field-label">连接名称</div>
        <el-input
          v-model="renameLinkName"
          maxlength="120"
          show-word-limit
          placeholder="输入新的连接名称"
          @keyup.enter="submitRenameLink()"
        />
        <p class="ik-field-hint">仅修改展示名称，不会改变或泄露连接密钥。</p>
      </div>
      <template #footer>
        <div class="ik-dialog-foot">
          <el-button size="small" :disabled="linkRenaming" @click="renameLinkVisible = false">取消</el-button>
          <el-button size="small" type="primary" :loading="linkRenaming" @click="submitRenameLink()">保存名称</el-button>
        </div>
      </template>
    </el-dialog>

    <!-- 一次性明文密钥 -->
    <el-dialog
      v-model="tokenVisible"
      title="连接密钥（仅显示一次）"
      width="min(620px, calc(100vw - 24px))"
      class="ik-dialog"
      align-center
      append-to-body
      :close-on-click-modal="false"
      @closed="clearTokenDialog"
    >
      <div class="ik-token-dialog">
        <div class="ik-token-warn">
          <IconifyIcon icon="lucide:triangle-alert" class="ik-warn-ico" />
          <div>
            <b>密钥只显示这一次。</b>关闭弹窗后将无法再次查看，只能通过「轮换密钥」生成新密钥。请立即复制并安全保存，不要写入代码仓库或公共文档。
          </div>
        </div>
        <div v-if="tokenLinkName" class="ik-token-linkname">连接：{{ tokenLinkName }}</div>
        <el-input
          :model-value="tokenValue"
          type="textarea"
          :rows="3"
          readonly
          class="ik-token-value"
          @focus="selectTokenText"
        />
        <p class="ik-field-hint">
          请通过 MCP 端点 <code>POST /api/v1/project-intake/mcp</code>，以 <code>Authorization: Bearer</code> 请求头使用此密钥。
        </p>
      </div>
      <template #footer>
        <div class="ik-dialog-foot">
          <el-button size="small" @click="tokenVisible = false">我已保存，关闭</el-button>
          <el-button size="small" type="primary" :disabled="!tokenValue" @click="copyToken()">
            <IconifyIcon :icon="tokenCopied ? 'lucide:check' : 'lucide:copy'" class="ik-btn-ico" />
            {{ tokenCopied ? '已复制' : '复制密钥' }}
          </el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.ik-page {
  --ik-border: #e4e7ed;
  --ik-line: #f0f2f5;
  --ik-soft: #f8fafc;
  --ik-text: #303133;
  --ik-sub: #606266;
  --ik-muted: #909399;
  --ik-blue: #2563eb;
  --ik-blue-soft: #eff6ff;
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  height: calc(100vh - 88px);
  height: calc(100dvh - 88px);
  min-width: 0;
  padding: 12px;
  overflow: hidden;
  color: var(--ik-text);
  font-size: 13px;
  line-height: 1.5;
}
.ik-inner { display: flex; flex: 1 1 auto; flex-direction: column; gap: 10px; width: 100%; max-width: 1680px; min-height: 0; margin: 0 auto; }
.ik-head { display: flex; flex: none; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 8px 12px; }
.ik-head-main { display: flex; align-items: center; gap: 10px; min-width: 0; }
.ik-head-icon { display: grid; flex: none; place-items: center; width: 38px; height: 38px; border-radius: 10px; background: linear-gradient(135deg, #2563eb, #3b82f6); color: #fff; font-size: 20px; box-shadow: 0 4px 12px rgba(37, 99, 235, 0.22); }
.ik-head-text h1 { margin: 0; font-size: 20px; font-weight: 700; line-height: 1.25; }
.ik-head-text p { margin: 2px 0 0; font-size: 12px; color: var(--ik-muted); }
.ik-head-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }

.ik-body { display: grid; flex: 1 1 auto; grid-template-columns: 236px minmax(0, 1fr); gap: 12px; min-height: 0; }
.ik-side { display: flex; flex-direction: column; min-width: 0; min-height: 0; overflow: hidden; border: 1px solid var(--ik-border); border-radius: 12px; background: #fff; }
.ik-side-head { display: flex; flex: none; flex-direction: column; gap: 8px; padding: 12px 12px 8px; border-bottom: 1px solid var(--ik-line); }
.ik-side-title { display: flex; align-items: center; justify-content: space-between; font-size: 13px; font-weight: 600; color: var(--ik-sub); }
.ik-side-count { font-size: 11px; font-weight: 400; color: var(--ik-muted); }
.ik-side-search { width: 100%; }
.ik-side-list { display: flex; flex: 1 1 auto; flex-direction: column; gap: 6px; min-height: 0; overflow-y: auto; padding: 8px; overscroll-behavior: contain; }
.ik-project { display: flex; flex-direction: column; gap: 4px; width: 100%; padding: 9px 10px; border: 1px solid transparent; border-radius: 9px; background: #fff; color: var(--ik-text); font-family: inherit; font-size: 13px; text-align: left; cursor: pointer; transition: background 0.15s, border-color 0.15s; }
.ik-project:hover { background: var(--ik-soft); border-color: var(--ik-border); }
.ik-project.is-active { background: var(--ik-blue-soft); border-color: #bfdbfe; box-shadow: inset 3px 0 0 var(--ik-blue); }
.ik-project-top { display: flex; align-items: center; gap: 6px; width: 100%; }
.ik-project-name { flex: 1 1 auto; min-width: 0; overflow: hidden; font-size: 13px; font-weight: 600; text-overflow: ellipsis; white-space: nowrap; }
.ik-project.is-active .ik-project-name { color: var(--ik-blue); }
.ik-project-badge { display: inline-grid; flex: none; place-items: center; min-width: 18px; height: 18px; padding: 0 5px; border-radius: 999px; background: #f97316; color: #fff; font-size: 11px; font-weight: 700; line-height: 1; }
.ik-project-sub { display: flex; flex-wrap: wrap; gap: 4px 6px; font-size: 11px; color: var(--ik-muted); }
.ik-project-sub span { padding: 1px 5px; border-radius: 4px; background: var(--ik-soft); }
.ik-project-meta { display: flex; flex-wrap: wrap; gap: 4px 8px; font-size: 11px; color: var(--ik-muted); }
.ik-project-meta .is-warn { color: #b45309; }
.ik-side-state { display: flex; flex-direction: column; align-items: center; gap: 8px; padding: 28px 10px; color: var(--ik-muted); font-size: 12px; text-align: center; }
.ik-side-state.is-error { color: #b91c1c; }
.ik-side-inline-error { display: flex; flex: none; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px 8px; margin: 0 8px 4px; padding: 6px 8px; border: 1px solid #fecaca; border-radius: 8px; background: #fef2f2; color: #b91c1c; font-size: 11px; }
.ik-side-foot { flex: none; padding: 8px 12px; border-top: 1px solid var(--ik-line); color: var(--ik-muted); font-size: 11px; line-height: 1.5; }

.ik-main { display: flex; flex-direction: column; gap: 10px; min-width: 0; min-height: 0; overflow-y: auto; overscroll-behavior: contain; padding-right: 2px; }
.ik-main-state { display: flex; flex: 1 1 auto; flex-direction: column; align-items: center; justify-content: center; gap: 8px; min-height: 260px; padding: 24px; border: 1px solid var(--ik-border); border-radius: 12px; background: #fff; text-align: center; }
.ik-state-ico { display: grid; place-items: center; width: 44px; height: 44px; border-radius: 50%; background: var(--ik-soft); color: var(--ik-muted); font-size: 22px; }
.ik-state-title { font-size: 14px; font-weight: 600; }
.ik-state-desc { max-width: 420px; color: var(--ik-muted); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.ik-state-actions { display: flex; gap: 6px; flex-wrap: wrap; justify-content: center; }
.ik-state-error .ik-state-ico { background: #fef2f2; color: #dc2626; }
.ik-reloading { display: flex; align-items: center; gap: 6px; flex: none; padding: 2px 4px; color: var(--ik-muted); font-size: 11px; }
.ik-inline-alert { display: flex; flex: none; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 10px; padding: 8px 10px; border: 1px solid #fecaca; border-radius: 8px; background: #fef2f2; color: #b91c1c; font-size: 12px; }
.ik-loading-line { padding: 24px 0; color: var(--ik-muted); font-size: 12px; text-align: center; }
.ik-empty { padding: 22px 12px; border: 1px dashed #dcdfe6; border-radius: 9px; background: var(--ik-soft); color: var(--ik-muted); font-size: 12px; line-height: 1.6; text-align: center; }
.ik-empty.is-error { border-color: #fecaca; background: #fef2f2; color: #b91c1c; }
.ik-empty-actions { display: flex; justify-content: center; margin-top: 8px; }
.ik-muted { color: var(--ik-muted); font-size: 12px; }
.ik-break { overflow-wrap: anywhere; word-break: break-word; }

.ik-hero { display: flex; flex: none; flex-direction: column; gap: 12px; padding: 14px 16px; border: 1px solid var(--ik-border); border-radius: 12px; background: linear-gradient(120deg, #f8fbff 0%, #fff 55%); }
.ik-hero-title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 8px; }
.ik-hero-title h2 { margin: 0; font-size: 19px; font-weight: 700; line-height: 1.3; overflow-wrap: anywhere; }
.ik-code { padding: 1px 6px; border: 1px solid var(--ik-border); border-radius: 5px; background: #fff; color: var(--ik-sub); font-size: 11px; font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; }
.ik-hero-desc { margin: 5px 0 0; color: var(--ik-sub); font-size: 12px; line-height: 1.6; overflow-wrap: anywhere; }
.ik-gap { padding: 9px 12px; border: 1px solid #fde68a; border-radius: 10px; background: #fffbeb; }
.ik-gap.is-complete { border-color: #bbf7d0; background: #f0fdf4; }
.ik-gap-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px 10px; }
.ik-gap-status { display: flex; align-items: center; gap: 6px; font-size: 12px; }
.ik-gap-status strong { font-size: 13px; }
.ik-gap-ico { font-size: 16px; }
.ik-gap.is-complete .ik-gap-ico { color: #16a34a; }
.ik-gap:not(.is-complete) .ik-gap-ico { color: #d97706; }
.ik-gap-progress { display: flex; flex-wrap: wrap; gap: 2px 14px; color: var(--ik-sub); font-size: 11px; }
.ik-gap-progress b { font-weight: 700; color: var(--ik-text); }
.ik-gap-body { display: flex; flex-direction: column; gap: 6px; margin-top: 8px; }
.ik-gap-row { display: flex; align-items: flex-start; gap: 8px; font-size: 12px; }
.ik-gap-k { flex: none; width: 74px; color: #92400e; font-size: 11px; }
.ik-gap-tags { display: flex; flex-wrap: wrap; gap: 4px; min-width: 0; }
.ik-gap-ok { color: var(--ik-muted); font-size: 11px; }
.ik-gap-complete-note { margin-top: 4px; color: #15803d; font-size: 11px; }
.ik-stat-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(110px, 1fr)); gap: 8px; }
.ik-stat { display: flex; flex-direction: column; gap: 1px; min-width: 0; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 9px; background: #fff; }
.ik-stat span { color: var(--ik-muted); font-size: 11px; }
.ik-stat strong { font-size: 21px; font-weight: 700; line-height: 1.2; }
.ik-stat small { color: var(--ik-muted); font-size: 11px; }
.ik-stat.is-warn strong { color: #d97706; }

.ik-nav { display: flex; flex: none; flex-wrap: wrap; gap: 6px; }
.ik-nav-btn { display: inline-flex; align-items: center; gap: 4px; padding: 4px 10px; border: 1px solid var(--ik-border); border-radius: 999px; background: #fff; color: var(--ik-sub); font-family: inherit; font-size: 12px; cursor: pointer; }
.ik-nav-btn:hover { border-color: #bfdbfe; background: var(--ik-blue-soft); color: var(--ik-blue); }
.ik-nav-btn span { color: var(--ik-muted); font-size: 11px; }

.ik-section { display: flex; flex: none; flex-direction: column; gap: 12px; padding: 14px 16px; border: 1px solid var(--ik-border); border-radius: 12px; background: #fff; scroll-margin-top: 8px; }
.ik-sec-head { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 8px 12px; }
.ik-sec-title { display: flex; align-items: flex-start; gap: 9px; min-width: 0; }
.ik-sec-ico { display: grid; flex: none; place-items: center; width: 30px; height: 30px; border-radius: 8px; background: var(--ik-blue-soft); color: var(--ik-blue); font-size: 16px; }
.ik-sec-ico.is-green { background: #f0fdf4; color: #16a34a; }
.ik-sec-ico.is-purple { background: #f5f3ff; color: #7c3aed; }
.ik-sec-ico.is-amber { background: #fffbeb; color: #d97706; }
.ik-sec-ico.is-teal { background: #ecfeff; color: #0e7490; }
.ik-sec-ico.is-slate { background: #f1f5f9; color: #475569; }
.ik-sec-title h2 { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; margin: 0; font-size: 15px; font-weight: 700; line-height: 1.3; }
.ik-sec-title p { margin: 2px 0 0; color: var(--ik-muted); font-size: 11px; line-height: 1.5; }
.ik-sec-actions { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.ik-count-pill { padding: 1px 7px; border-radius: 999px; background: var(--ik-soft); color: var(--ik-sub); font-size: 11px; font-weight: 500; }

.ik-tabs-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 12px; }
.ik-tabs { display: flex; flex-wrap: wrap; align-items: center; gap: 4px; width: fit-content; max-width: 100%; padding: 3px; border: 1px solid var(--ik-line); border-radius: 9px; background: var(--ik-soft); }
.ik-tab { display: inline-flex; align-items: center; gap: 5px; padding: 5px 10px; border: none; border-radius: 6px; background: transparent; color: var(--ik-sub); font-family: inherit; font-size: 12px; cursor: pointer; }
.ik-tab.is-active { background: #fff; color: var(--ik-blue); box-shadow: 0 1px 3px rgba(0, 0, 0, 0.08); font-weight: 600; }
.ik-tab-count { padding: 0 5px; border-radius: 999px; background: #fff; color: var(--ik-muted); font-size: 11px; font-weight: 500; line-height: 16px; }
.ik-tab.is-active .ik-tab-count { background: var(--ik-blue-soft); color: var(--ik-blue); }
.ik-inbox-total { margin-left: auto; color: var(--ik-muted); font-size: 11px; }
.ik-inbox-list { display: flex; flex-direction: column; gap: 10px; min-height: 40px; }
.ik-intake { display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; border: 1px solid var(--ik-border); border-radius: 10px; background: #fff; }
.ik-intake.is-pending { border-color: #fcd34d; box-shadow: inset 3px 0 0 #f59e0b; padding-left: 16px; }
.ik-intake-head { display: flex; flex-wrap: wrap; align-items: flex-start; justify-content: space-between; gap: 6px 10px; }
.ik-intake-title-wrap { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.ik-intake-title-wrap h3 { margin: 0; font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.ik-kind { display: inline-flex; align-items: center; gap: 4px; padding: 2px 6px; border-radius: 5px; background: var(--ik-blue-soft); color: var(--ik-blue); font-size: 11px; white-space: nowrap; }
.ik-kind.is-info { background: #f5f3ff; color: #7c3aed; }
.ik-intake-meta { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.ik-time { display: inline-flex; align-items: center; gap: 3px; color: var(--ik-muted); font-size: 11px; }
.ik-mini-ico { font-size: 12px; }
.ik-btn-ico { margin-right: 4px; font-size: 14px; vertical-align: -2px; }
.ik-intake-summary { margin: 0; color: var(--ik-sub); font-size: 12px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.ik-source-line { display: flex; flex-wrap: wrap; gap: 2px 14px; color: var(--ik-muted); font-size: 11px; }
.ik-doc-facts { display: flex; flex-wrap: wrap; gap: 3px 16px; color: var(--ik-sub); font-size: 12px; }
.ik-doc-facts b { margin-right: 4px; color: var(--ik-muted); font-weight: 500; }
.ik-sha-row { display: flex; align-items: flex-start; gap: 6px; color: var(--ik-muted); font-size: 11px; }
.ik-sha-row code { min-width: 0; color: var(--ik-sub); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; overflow-wrap: anywhere; word-break: break-all; }
.ik-note { color: var(--ik-sub); font-size: 12px; white-space: pre-wrap; overflow-wrap: anywhere; }
.ik-preview-box { display: flex; flex-direction: column; gap: 4px; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 8px; background: var(--ik-soft); }
.ik-preview-head { display: flex; align-items: center; justify-content: space-between; gap: 8px; color: var(--ik-muted); font-size: 11px; }
.ik-link-btn { display: inline-flex; align-items: center; gap: 3px; padding: 0; border: none; background: transparent; color: var(--ik-blue); font-family: inherit; font-size: 11px; cursor: pointer; }
.ik-link-btn:hover { text-decoration: underline; }
.ik-preview-snippet { max-height: 120px; margin: 0; overflow-y: auto; color: var(--ik-sub); font-family: inherit; font-size: 12px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.ik-decision { display: flex; flex-wrap: wrap; gap: 2px 12px; padding-top: 7px; border-top: 1px dashed var(--ik-line); color: var(--ik-muted); font-size: 11px; }
.ik-intake-actions { display: flex; flex-wrap: wrap; align-items: center; justify-content: flex-end; gap: 6px; padding-top: 8px; border-top: 1px dashed var(--ik-line); }
.ik-action-gap { flex: 1 1 auto; }
.ik-intake-actions :deep(.el-button + .el-button) { margin-left: 0; }
.ik-intake-actions :deep(.el-button) { margin-left: 0; }

.ik-changes { display: flex; flex-direction: column; gap: 8px; }
.ik-change { display: flex; flex-direction: column; gap: 6px; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 8px; background: #fff; }
.ik-change-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 2px 10px; }
.ik-change-label { color: var(--ik-text); font-size: 12px; font-weight: 600; }
.ik-change-reason { color: var(--ik-muted); font-size: 11px; overflow-wrap: anywhere; }
.ik-change-diff { display: grid; grid-template-columns: minmax(0, 1fr) 20px minmax(0, 1fr); gap: 6px; align-items: stretch; }
.ik-change-old, .ik-change-new { min-width: 0; padding: 6px 8px; border-radius: 6px; font-size: 12px; line-height: 1.5; white-space: pre-wrap; overflow-wrap: anywhere; }
.ik-change-old { border: 1px solid #fee2e2; background: #fef2f2; }
.ik-change-new { border: 1px solid #dcfce7; background: #f0fdf4; }
.ik-change-old > span, .ik-change-new > span { display: block; margin-bottom: 2px; color: var(--ik-muted); font-size: 10px; }
.ik-change-arrow { display: grid; place-items: center; color: #c0c4cc; font-size: 16px; }

.ik-info-grid { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; }
.ik-info-cell { min-width: 0; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 8px; background: var(--ik-soft); }
.ik-info-label { display: flex; flex-wrap: wrap; align-items: center; gap: 3px 6px; color: var(--ik-sub); font-size: 12px; font-weight: 600; }
.ik-info-key { color: var(--ik-muted); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 10px; font-weight: 400; }
.ik-info-value { margin-top: 3px; color: var(--ik-text); font-size: 12px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.ik-info-value.is-empty { color: var(--ik-muted); }

.ik-doc-list { display: flex; flex-direction: column; gap: 10px; }
.ik-doc { display: flex; flex-direction: column; gap: 8px; padding: 12px 14px; border: 1px solid var(--ik-border); border-radius: 10px; background: #fff; }
.ik-doc-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 4px 10px; }
.ik-doc-title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; min-width: 0; }
.ik-doc-title h3 { margin: 0; font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.ik-ver-badge { padding: 1px 6px; border: 1px solid #bfdbfe; border-radius: 999px; background: var(--ik-blue-soft); color: var(--ik-blue); font-size: 11px; }
.ik-doc-info { color: var(--ik-muted); font-size: 11px; }
.ik-versions { display: flex; flex-direction: column; gap: 6px; }
.ik-version { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 10px; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 8px; background: #fcfdff; }
.ik-version.is-current { border-color: #bfdbfe; background: #f8fbff; }
.ik-version-main { display: flex; flex: 1 1 260px; flex-wrap: wrap; align-items: center; gap: 4px 8px; min-width: 0; }
.ik-ver-no { padding: 1px 5px; border-radius: 5px; background: var(--ik-blue-soft); color: var(--ik-blue); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; font-weight: 700; }
.ik-version-file { min-width: 0; font-size: 12px; font-weight: 500; overflow-wrap: anywhere; }
.ik-ver-size, .ik-ver-time { color: var(--ik-muted); font-size: 11px; }
.ik-current-chip { padding: 1px 5px; border-radius: 4px; background: #dcfce7; color: #15803d; font-size: 10px; }
.ik-version-actions { display: flex; flex: none; gap: 6px; }
.ik-version-sub { display: flex; flex: 1 1 100%; flex-wrap: wrap; gap: 2px 12px; color: var(--ik-muted); font-size: 11px; }
.ik-sha-inline { overflow-wrap: anywhere; word-break: break-all; }

.ik-rev-list { display: flex; flex-direction: column; gap: 10px; }
.ik-rev { display: flex; flex-direction: column; gap: 8px; padding: 10px 12px; border: 1px solid var(--ik-border); border-radius: 10px; background: #fff; }
.ik-rev.is-rolled { background: #fafafa; }
.ik-rev-head { display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 6px 10px; }
.ik-rev-status { display: flex; flex-wrap: wrap; align-items: center; gap: 4px 8px; color: var(--ik-muted); font-size: 11px; }

.ik-link-list { display: flex; flex-direction: column; gap: 8px; }
.ik-link { display: flex; flex-wrap: wrap; align-items: center; gap: 8px 12px; padding: 10px 12px; border: 1px solid var(--ik-border); border-radius: 10px; background: #fff; }
.ik-link.is-disabled { background: #fafafa; }
.ik-link-main { display: flex; flex: 1 1 320px; flex-direction: column; gap: 4px; min-width: 0; }
.ik-link-title { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.ik-link-name { font-size: 13px; font-weight: 600; overflow-wrap: anywhere; }
.ik-link.is-disabled .ik-link-name { color: var(--ik-muted); }
.ik-link-hint { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; color: var(--ik-muted); font-size: 11px; }
.ik-link-hint code { padding: 1px 5px; border: 1px solid var(--ik-line); border-radius: 4px; background: var(--ik-soft); color: var(--ik-sub); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; overflow-wrap: anywhere; }
.ik-link-meta { display: flex; flex-wrap: wrap; gap: 2px 12px; color: var(--ik-muted); font-size: 11px; }
.ik-link-actions { display: flex; flex: none; flex-wrap: wrap; align-items: center; gap: 6px; }
.ik-link-actions :deep(.el-button + .el-button) { margin-left: 0; }
.ik-link-tip { display: flex; align-items: flex-start; gap: 6px; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 8px; background: var(--ik-soft); color: var(--ik-muted); font-size: 11px; line-height: 1.6; overflow-wrap: anywhere; }
.ik-link-tip code { color: var(--ik-sub); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }
.ik-tip-ico { flex: none; margin-top: 2px; font-size: 14px; }

.ik-field { display: flex; flex-direction: column; gap: 5px; min-width: 0; }
.ik-field + .ik-field { margin-top: 2px; padding-top: 12px; border-top: 1px solid var(--ik-line); }
.ik-field-label { color: var(--ik-text); font-size: 12px; font-weight: 600; }
.ik-field-hint { color: var(--ik-muted); font-size: 11px; line-height: 1.5; }
.ik-field-hint code { color: var(--ik-sub); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 11px; }
.ik-ext-group { display: flex; flex-wrap: wrap; gap: 2px 14px; padding: 6px 8px; border: 1px solid var(--ik-line); border-radius: 8px; background: var(--ik-soft); }
.ik-ext-group :deep(.el-checkbox) { height: 24px; margin-right: 0; }
.ik-tagbox { display: flex; flex-direction: column; gap: 6px; }
.ik-tag-list { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; min-height: 24px; }
.ik-tag-add { display: flex; align-items: center; gap: 6px; max-width: 480px; }
.ik-tag-add .el-input { flex: 1 1 auto; min-width: 0; }
.ik-suggest { display: flex; flex-wrap: wrap; align-items: center; gap: 5px; }
.ik-chip-btn { padding: 2px 8px; border: 1px dashed #d1d5db; border-radius: 999px; background: #fff; color: var(--ik-sub); font-family: inherit; font-size: 11px; line-height: 1.5; cursor: pointer; }
.ik-chip-btn:hover { border-color: #bfdbfe; background: var(--ik-blue-soft); color: var(--ik-blue); }
.ik-chip-btn.is-active { border-color: #bfdbfe; background: var(--ik-blue-soft); color: var(--ik-blue); }
.ik-size-row { display: flex; flex-wrap: wrap; align-items: center; gap: 6px; }
.ik-size-input { width: 160px; }
.ik-size-eq { color: var(--ik-muted); font-size: 11px; }
.ik-size-eq b { color: var(--ik-sub); font-weight: 600; }
.ik-size-presets { display: flex; flex-wrap: wrap; gap: 5px; }
.ik-select-full { width: 100%; }
.ik-option-key { margin-left: 8px; color: var(--ik-muted); font-size: 11px; }
.ik-dirty { padding: 2px 8px; border: 1px solid #fde68a; border-radius: 999px; background: #fffbeb; color: #b45309; font-size: 11px; }
.ik-settings-foot { padding-top: 8px; border-top: 1px solid var(--ik-line); color: var(--ik-muted); font-size: 11px; }

.ik-dialog-foot { display: flex; flex-wrap: wrap; justify-content: flex-end; gap: 6px; }
.ik-dialog-foot :deep(.el-button + .el-button) { margin-left: 0; }
.ik-preview-dialog { display: flex; flex-direction: column; gap: 12px; }
.ik-preview-title-block { display: flex; flex-wrap: wrap; align-items: center; gap: 6px 10px; }
.ik-preview-title-block h3 { margin: 0; font-size: 16px; font-weight: 700; overflow-wrap: anywhere; }
.ik-preview-tags { display: flex; flex-wrap: wrap; gap: 5px; }
.ik-preview-meta { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 6px 14px; padding: 8px 10px; border: 1px solid var(--ik-line); border-radius: 8px; background: var(--ik-soft); }
.ik-preview-meta > div { display: flex; align-items: flex-start; gap: 6px; min-width: 0; font-size: 12px; }
.ik-preview-meta span { flex: none; width: 56px; color: var(--ik-muted); font-size: 11px; }
.ik-preview-meta b { min-width: 0; color: var(--ik-sub); font-weight: 500; overflow-wrap: anywhere; }
.ik-preview-meta .ik-preview-meta-wide { grid-column: 1 / -1; }
.ik-preview-body { display: flex; flex-direction: column; gap: 5px; }
.ik-preview-body-head { font-size: 12px; font-weight: 600; }
.ik-preview-body-head span { color: var(--ik-muted); font-size: 11px; font-weight: 400; }
.ik-preview-full { max-height: 42dvh; margin: 0; padding: 10px 12px; overflow-y: auto; border: 1px solid var(--ik-line); border-radius: 8px; background: var(--ik-soft); color: var(--ik-text); font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; line-height: 1.6; white-space: pre-wrap; overflow-wrap: anywhere; }
.ik-preview-note { padding: 6px 8px; border: 1px solid #fde68a; border-radius: 8px; background: #fffbeb; color: #b45309; font-size: 11px; line-height: 1.6; }
.ik-reject-dialog { display: flex; flex-direction: column; gap: 8px; }
.ik-reject-title { font-size: 14px; font-weight: 600; overflow-wrap: anywhere; }
.ik-form-dialog { display: flex; flex-direction: column; gap: 8px; }
.ik-token-dialog { display: flex; flex-direction: column; gap: 10px; }
.ik-token-warn { display: flex; align-items: flex-start; gap: 8px; padding: 9px 10px; border: 1px solid #fde68a; border-radius: 8px; background: #fffbeb; color: #92400e; font-size: 12px; line-height: 1.6; }
.ik-warn-ico { flex: none; margin-top: 2px; font-size: 16px; color: #d97706; }
.ik-token-linkname { font-size: 12px; font-weight: 600; overflow-wrap: anywhere; }
.ik-token-value :deep(.el-textarea__inner) { font-family: ui-monospace, SFMono-Regular, Menlo, Consolas, monospace; font-size: 12px; word-break: break-all; }

:global(.el-dialog.ik-dialog) { display: flex; flex-direction: column; max-height: calc(100dvh - 32px); overflow: hidden; }
:global(.el-dialog.ik-dialog .el-dialog__header),
:global(.el-dialog.ik-dialog .el-dialog__footer) { flex: none; }
:global(.el-dialog.ik-dialog .el-dialog__body) { flex: 1 1 auto; min-height: 0; overflow-y: auto; overscroll-behavior: contain; }

.ik-spin { display: inline-block; animation: ik-spin 1s linear infinite; }
@keyframes ik-spin { to { transform: rotate(360deg); } }

@media (max-width: 900px) {
  .ik-page { padding: 8px; }
  .ik-body { display: flex; flex-direction: column; gap: 8px; overflow-x: hidden; overflow-y: auto; }
  .ik-side { flex: none; overflow: visible; }
  .ik-side-head { flex-direction: row; flex-wrap: wrap; align-items: center; gap: 6px 8px; padding: 8px 10px; }
  .ik-side-title { flex: none; gap: 6px; }
  .ik-side-search { flex: 1 1 160px; width: auto; min-width: 120px; }
  .ik-side-list { flex: none; flex-direction: row; gap: 8px; overflow-x: auto; overflow-y: hidden; padding: 6px 8px 10px; }
  .ik-project { flex: 0 0 210px; width: 210px; }
  .ik-side-state { flex: 1 1 auto; padding: 12px 8px; }
  .ik-side-foot { display: none; }
  .ik-main { flex: none; overflow: visible; padding-right: 0; }
  .ik-hero { padding: 12px; }
  .ik-section { padding: 12px; }
  .ik-info-grid { grid-template-columns: minmax(0, 1fr); }
}
@media (max-width: 620px) {
  .ik-head-text h1 { font-size: 18px; }
  .ik-head-text p { display: none; }
  .ik-head-actions { width: 100%; justify-content: flex-end; }
  .ik-change-diff { grid-template-columns: minmax(0, 1fr); }
  .ik-change-arrow { transform: rotate(90deg); }
  .ik-preview-meta { grid-template-columns: minmax(0, 1fr); }
  .ik-inbox-total { margin-left: 0; }
  .ik-doc { padding: 10px; }
  .ik-intake { padding: 10px 12px; }
  .ik-intake.is-pending { padding-left: 13px; }
  .ik-version-actions { width: 100%; }
  .ik-version-actions .el-button { width: 100%; }
  .ik-link-actions { width: 100%; }
  .ik-tag-add { max-width: 100%; }
}
@media (prefers-reduced-motion: reduce) {
  .ik-spin { animation: none; }
}
</style>
