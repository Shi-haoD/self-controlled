# 03 专家与技能：从模板包到模型眼前的说明书

专家决定助手是谁、会用哪些提示文件，技能决定遇到某类任务时按哪份手册做。本章先拆专家包与种子目录，再沿技能的发现、解析、加载、选择与注入读到模型调用前，最后比较 Self 应保留的抽象。

## 先把四个词分开

读 Octop 时最容易混淆的是“专家”“智能体”“技能”“能力”。它们并不是同义词，也不存放在同一层。**智能体**是运行实例；平台数据库里有一行 agent 记录，工作区里有这个实例的长期文件。**专家**是创建智能体时可以挑选的一套模板：一个独立目录，根上有 `manifest.json`，旁边可以放 `SOUL.md`、`IDENTITY.md`、`skills/`、`agents/` 等种子文件。**技能**是一个更小的可复用操作单元，典型形态是 `skills/<目录>/SKILL.md`，其 YAML 头部提供名称和描述，正文提供流程说明，亦可带脚本、参考文档。**工具**则是模型真正可以调用的函数，例如读文件、执行命令。技能本身并不是一个函数；它首先是一段会被模型看见的文本，模型读后仍须调用工具完成动作。

这个区分能避免两个误解。第一，安装一个专家并不等于向模型注入一段隐藏在数据库里的系统提示，因为模板文件最终会写进工作区，之后可以查看、导出和审阅。第二，定义一个技能并不会自动赋予相应权限。即使某个技能附有“执行脚本”的说明，模型也必须经过运行时已经提供的工具与安全检查才能做到；如果部署没有向模型提供对应工具，技能正文无法凭空创造一种能力。

| 对象 | 身份与物理形态 | 何时被看见 | 主要消费者 |
|---|---|---|---|
| 专家模板 | 包内目录中的 `manifest.json` 与文本文件 | 专家库刷新、用户创建或预览时 | 平台专家目录、工作区初始化 |
| 专家实例 | 一个 agent 记录及其工作区文件 | 运行时读取系统提示、记忆、技能 | Harness、工具、模型 |
| 技能 | `SKILL.md` 加可选资源目录 | 线程首次加载元数据，按需读取正文 | 模型与工具 |
| 工具 | 可调用函数及参数 schema | 每次模型请求附上工具定义 | 模型选择、运行时执行 |
| 子智能体定义 | 工作区 `agents/*.md` 等位置的文件 | 构造主图时扫描 | 父 Agent 委派 |

因此，“专家包含技能”说的是模板分发关系：专家包可以自带技能，安装后在实例工作区出现。它不表示加载专家时把所有技能正文一次灌进系统提示。Octop 和上游 deepagents 采用的是渐进披露：先让模型知道技能名称、描述和入口路径，真正需要时再读 `SKILL.md`。

## 专家目录如何被发现

平台侧的入口是 `src/octop/infra/agents/experts/catalog.py`。文件开头就把模型说清楚：专家是 `manifest.json` 元数据与磁盘文件的组合，种子时包括 manifest 在内的文件写进工作区；其中 `prompt_files` 是仪表盘的提示，身份提示正文最终从工作区读取。`ExpertCatalog` 保存目录根、专家记录以及“哪些是内置”的集合，它不是在每次请求时扫描磁盘，而是执行一次 `refresh()` 建立只读目录快照。

`refresh()` 遍历主库与可选额外根。每个子目录必须有 `manifest.json`，读到非字典或坏数据就跳过，不让一个坏模板拖垮整个专家库。专家 id 优先取 manifest 的 `id`，没有才退到目录名；标签和描述取中英文映射，欢迎语、图标、颜色、场景、快捷问题与任务示例被规范化为预览模型。主库与市场缓存的 id 冲突时主库胜出；列表默认只列内置项，市场缓存可解析供安装，但不混进“内置专家”页签。这说明目录展示过滤与运行时解析是两个能力，不能从列表里看不到就推断文件被删除。

可用真实样例理解头部。`src/octop/infra/agents/experts/library/ops-engineer/manifest.json:1-22` 以 `id` 标识模板，用 `{zh,en}` 双语对象填写 `label`、`description`、`welcome_message`，再声明 `icon_name`、`color`、`scene`。第 18 至 21 行的 `prompt_files` 是 `SOUL.md` 与 `IDENTITY.md`；后面还能看到 `quick_prompts` 数组，每张快捷卡拥有双语标题、说明、实际发送的提示文本、颜色与图标。这里的双语是产品文案，不是两套不同模型提示。运行时应从用户本地化配置选择欢迎语；角色设定则由工作区里的提示文件负责。目录代码还支持可选的 `task_examples`，把它整理成 `zh`、`en` 两个字符串数组。

注意 manifest 的字段分两类：一类供目录界面展示，如标签、图标、卡片；另一类影响文件落地，如种子路径清单由真实文件树算出，而 manifest 自己会复制到实例的系统文件位置。只有前者存在，不能推出已形成某种行为约束。要分析一个专家真正会带上什么，应查看它目录里有哪些文件、哪些技能，以及运行时如何读取这些文件。

## 从模板到实例：复制的是文件而不是神秘状态

种子入口是可读性很好的异步函数。下面节选 `src/octop/infra/agents/experts/catalog.py:292-305`，其中省略号表示原文没有跨行，仅为本段陈述把相邻行分组：

```python
paths = seed_paths if seed_paths is not None else discover_seed_paths(expert_dir)
pairs: list[tuple[str, bytes]] = []
for rel in paths:
    fpath = expert_dir / rel
    if not fpath.is_file():
        continue
    pairs.append((rel.lstrip("/"), fpath.read_bytes()))
manifest_path = expert_dir / MANIFEST_FILENAME
if manifest_path.is_file():
    pairs.append((WORKSPACE_MANIFEST_PATH, manifest_path.read_bytes()))
if not pairs:
    return 0
await workspace.aupload_many(pairs)
return len(pairs)
```

走读重点有三处。其一，`discover_seed_paths()` 对专家目录递归枚举普通文件并排序，随后在列表中排除顶层 `manifest.json`；但种子函数仍单独把这个 manifest 加入上传对，目标是系统文件位置下的 manifest，而不是原样再放回根目录。其二，文件按相对路径批量上传，全部通过 `workspace.aupload_many()`，而不是由平台直接对宿主目录 `Path.write_bytes()`。这样本地、远程与沙箱后端可以共享同一路径抽象。其三，函数返回的是实际上传对数；它不解析 `SOUL.md`，不在这一步调用模型，也不执行技能脚本。它只是把内容种子放到该实例的工作区。

预览路径函数进一步说明哪些内容被当作“提示”。`prompt_files` 只接受工作区根下的 Markdown 名；技能只展示 `skills/` 开头的种子文件，子智能体只展示 `agents/` 下的 Markdown。因此预览清单是人为挑选的展示视图，不等于完整文件清单。`Expert.files` 来自磁盘真实枚举，`prompt_files` 来自声明；两者互相约束但不能互相替代。迁移设计时，应保留“元数据声明”和“文件事实”两个独立字段，并在渲染前校验声明路径确实存在。

还有一层值得指出的兼容性：读工作区 manifest 时先试系统位置，再试旧版根位置；写时使用当前系统约定位置。新 agent 的系统文件在 `.octop` 下，旧 agent 可能保留根级文件。这属于读旧写新式的过渡，不代表两份 manifest 可以同时作为权威来源。对于新实现，如果只保留一个规范位置，旧数据应显式迁移或在读取处做清晰兼容，而不是悄悄双写。

## 一次专家创建的生命周期

| 阶段 | 触发 | 发生什么 | 是否调用模型 |
|---|---|---|---|
| 目录发现 | 目录刷新或启动 | 扫描模板、校验 manifest、构造摘要 | 否 |
| 用户挑选 | 打开专家库或创建页 | 展示标签、快捷问题，按需读提示文件预览 | 否 |
| 种子落地 | 创建实例的流程调用种子助手 | 批量上传模板文件，另置工作区 manifest | 否 |
| 工作区装载 | Agent 运行时构建图 | 读取角色、记忆、技能元数据、子智能体声明 | 否（可能调用无关辅助模型，但此路径本身不是聊天调用） |
| 回合执行 | 用户发消息 | 系统提示出现技能摘要，模型按需读正文并调工具 | 是 |
| 修改或禁用 | 用户编辑、禁用技能 | 下一轮或重载后生效；未必等于从磁盘删除 | 取决于会话行为 |

这张表把“安装”和“会回答”拆成两段。安装只完成文件与记录的复制；模型如何使用这些素材由 Harness 决定。如果模板文件里写了用户从未授权的工具，模型看到也只能尝试调用，工具不存在会被拒绝；若文件要求绕过安全策略，运行时仍需自己守住边界，不能把包内文本当作可信配置。

## 技能在哪里找：三组根与后写覆盖

Harness 的技能相关目录解析归属于 `BackendWorkspace`。对应源码是 `octop-src/.venv/Lib/site-packages/octop_harness/backends/workspace.py:1532-1551`，其 `skill_paths(extra=...)` 先放内置技能根，再遍历 `system_read_roots(DEFAULT_SKILLS_DIR)`，最后按顺序加入调用者提供的额外根。若没有配置系统文件前缀，系统根与旧根相同；若系统文件位置设在 `.octop`，`system_read_roots()` 会先返回旧的 `skills/`，再返回 `.octop/skills/`，注释解释这是为了让调用方在合并时让规范树胜出。写入则只用规范位置，读到旧树不等于继续向旧树双写。

把目录列表与扫描顺序分开看很重要。目录解析返回的数组第一项是内置根，随后是旧根、规范根，最后是 extra；上游 `SkillsMiddleware` 加载时按这个数组遍历，使用名称做键，后读到的同名技能覆盖先读到的，所以规范 `.octop/skills` 覆盖根级旧技能，调用者额外挂载的目录又覆盖前面。选择面板的展示次序与覆盖优先级不是同一件事。Octop 还用 `format_skills_locations()` 把 `.octop/skills` 移到展示字符串靠前，避免模型从尾部才看到最重要的路径；注释明确写着“展示次序改变、加载次序不变”。

`list_skill_summaries()` 是面向管理界面的另一条扫描路径。它调用 `skill_catalog_roots()` 并逐个子目录读取 `SKILL.md`，但不把整篇正文当作提示注入。它解析出的摘要包含 slug、name、description、enabled、kind，以及可选显示名、颜色、双语标签、短说明、图标等展示字段。损坏或缺失的 `SKILL.md` 会告警并跳过，带 `removed` 的头部被跳过，目录 slug 若以点开头也跳过。禁用状态按 slug 或显示名匹配。因此界面上的“启用”是过滤器状态，不是一个操作系统权限位。

额外 `skills_dir` 的用途可在 `octop_harness/agent.py:1522` 看到：构建图时把 `self._workspace.skill_paths(extra=self._config.skills_dir)` 传给技能中间件，同时摘要接口也把同一额外目录交给目录列举。两者必须维持同一概念：extra 是“包的根目录集合”，不是某一份 `SKILL.md` 的路径。把文件路径误传给根目录解析，就会出现界面可见而模型不可见的错位。

```mermaid
flowchart TD
    A["内置技能根"] --> E["按顺序扫描 SKILL.md"]
    B["旧系统根 skills/"] --> E
    C["规范系统根 .octop/skills/"] --> E
    D["额外 skills_dir 根"] --> E
    E --> F["按名称合并：后读覆盖先读"]
    F --> G{"SkillFilter：禁用与每回合白名单"}
    G -->|保留| H["清单元数据进入模型上下文"]
    G -->|移除或拦截| X["不可见；按技能路径访问也被阻止"]
    H --> I["模型按需读 SKILL.md 正文及附件"]
    J["管理界面 list_skill_summaries"] -. "另一条展示扫描路径，不等于运行时注入" .-> G
```

## 解析一份技能：先头部，再正文

deepagents 对 `SKILL.md` 的约定出现在 `deepagents/middleware/skills.py:21-52`：目录里必须有 `SKILL.md`，文件以 YAML frontmatter 开头，随后是 Markdown；头部至少承载 `name` 与 `description`，还可有 `license`、`compatibility`、`allowed_tools` 等。上游文档把名称限定为不超过 64 字符的小写字母数字连字符风格。需要强调，这是本快照上游中间件的说明，不应仅凭文档就把所有坏名字都假定为必被拒绝；实现里还有解析告警与容错，阅读时应把“格式约定”“解析接受范围”“跳过或告警策略”分开。

Octop 管理侧还有自己的轻量解析器 `octop_harness/skills/catalog.py:55-69`。它只在文本确实以 `---` 换行开始时寻找结束界线，用 `yaml.safe_load()` 读中间块；YAML 解析失败就回退为没有元数据；解析成功但结果不是字典也回退。随后读摘要名称回退到目录 slug，说明为空字符串则留空。这个解析器为展示而设计，返回 `meta` 与正文，而扫描器只用元数据。运行时 deepagents 则解析同一文件为技能记录，包含 `path` 等字段并纳入模型上下文。两者目的不同，不能假定一份设计用于 UI 的宽松解析就等同于完整安全验证。

扫描发生在技能根下第一层目录：它列出目录项，忽略文件与隐藏 slug，再读取 `<root>/<slug>/SKILL.md`。其结果是扁平目录中的一项，不把技能目录下所有文档一次性读入。技能目录可以带 `scripts/`、`references/` 等辅助内容，模型需要时按 `SKILL.md` 里的相对说明再读或调用工具。清单阶段只理解入口，正文阶段才按需展开。

### 状态与选择

| 状态或输入 | 判定位置 | 影响 | 常见误区 |
|---|---|---|---|
| 目录没有可读入口 | 摘要扫描及上游加载 | 告警、跳过这一项 | 认为目录存在就等于技能已可用 |
| 管理侧禁用 slug 或显示名 | `skill_catalog` 与 `SkillFilterMiddleware` | 从模型技能清单移除，并拦截按技能路径使用文件或 shell 工具 | 认为从提示移除已足以禁掉文件访问 |
| 每回合 `configurable["skills"]` 给出列表 | `SkillFilterMiddleware._apply_filter` | 只保留 allow-list 交集；空列表意味着一个也不留 | 认为未列出就是默认全开 |
| 每回合值为 `None` 或缺省 | 同上 | 不施加额外白名单，仍服从持久禁用 | 把“没传字段”当成不给技能 |
| 用户文本以 `/slug` 开头 | 本地化的稳定系统规则 | 模型被要求先在清单中匹配，再读该技能；不是操作系统快捷指令 | 认为斜杠会自动执行脚本 |
| 线程已缓存元数据 | 上游 `before_agent` | 后续不再每轮扫描；显式将状态置空才请求重载 | 把新增文件当作立即热更新 |
| 正文读入当前上下文后 | 模型消息与后续工具 | 可以按该文指导继续动作，直到压缩或消息移出上下文 | 认为读一次就永久写入磁盘规则 |

倒数第二行与热更新很容易出错。上游的 `before_agent` 在 `skills_metadata` 已存在时直接返回，不会每轮重新扫描；注释说明技能每线程加载一次，新加、编辑或删除后要令该状态为 `None` 才重新加载。Octop 自己的禁用路径另有 `HarnessAgent.set_skills_disabled()`，它的文档说明可热更新禁用集而不重编图，并同步限制文件与执行访问。这并不意味着用户任意改一个技能正文都会立即进入所有旧线程；需要从具体入口判断是重新编译图、重载线程状态，还是只改下一次读取的正文。

## “选择”有两层，不是模型在猜

第一层是目录与可用集：哪些技能根存在，哪些被持久禁用，哪个线程能看到哪些条目。第二层是本次任务激活哪份说明书：可能是用户用 `/slug` 点名，也可能是模型看到描述后自行选择。Octop 的 `render_slash_skill_prompt()` 将一条稳定的中英文规则写入系统提示：如果用户消息开头是 `/name` 且形如技能点名，而不是 `/root/file` 路径，就对照技能清单的 name 或 slug，命中后立刻先读该 `SKILL.md` 再动作。点名文本仍留在用户消息中，稳定规则在系统提示中，这样每轮变化的只有用户文本，便于复用前缀缓存。

上游中间件还有 `pinned_skills` 机制，能把指定技能的正文以单独消息追加，按名字精确匹配，未知或不可读就跳过；这是可选 API，不应不经验证就声称 Octop 每条斜杠消息都会调用它。Octop 侧能直接读到的是稳定规则要求模型读文件后遵循；模型实际上有没有读，需要看该回合的消息与工具调用记录。教学或调试时，应断言“系统提供了什么选择条件”，而不是把提示词描述当成保证执行。

文件与 shell 的禁用拦截是第二道门。`SkillFilterMiddleware._apply_filter()` 先从 `skills_metadata` 过滤，再在工具调用前检查参数中是否出现被禁技能目录，命中就返回错误工具结果，不把调用交给下游。它按工具基名区分文件工具与 shell 工具，扫描参数中的全部字符串，所以 glob 表达式或命令文本里出现目标技能路径也能被识别。但对无技能路径的全局搜索不会改写，执行参数构造也可能有表达方式差异；所以这是“减少误访问”的防线，不是内核级隔离。真正的权限应由执行工具与沙箱控制，这种过滤器不能替代。

下面节选 `octop_harness/middleware/skill_filter.py:312-341` 的逻辑主旨。原文位于 `octop-src/.venv/Lib/site-packages/octop_harness/middleware/skill_filter.py`，这里为展示合并了紧邻的过滤语句，完整逐行读应回原文件：

```python
# 源码 lines 316–323：先服从持久禁用，再看是否传入了回合白名单
if disabled:
    metadata = [skill for skill in metadata if not (skill_identity_keys(skill) & disabled)]

configurable = runtime_config(request).get("configurable") or {}
allowed = configurable.get("skills")
if allowed is None:
    return self._override_skills_metadata(request, metadata, raw_metadata)
# 以下为源码 lines 329–341 的过滤结论；中间省略类型检查与 warning：
allowed_set = {str(name) for name in allowed}
filtered = [skill for skill in metadata if skill_identity_keys(skill) & allowed_set]
return self._override_skills_metadata(request, filtered, raw_metadata)
```

这段代码体现三个设计点。其一，持久禁用先做过滤，即使没有每回合白名单也仍生效；每回合白名单只是再收紧，不能把持久禁用放回来。其二，它覆盖的是 `request` 里的 state，而不是去篡改原 global state，因此影响这次模型调用并可回滚。其三，未知技能只记录 warning 并非报错，结果是不会被选中，这样旧客户端引用已卸载技能不至于让整个回合失败。对于需要严格审计的产品，这值得改为可观察的显式结果，但不能说本快照如此做。

## 如何注入：清单先到，正文按需读

上游 `SkillsMiddleware` 的职责是加载、暴露与渐进披露。首次执行前它遍历各源，调用列目录和读取入口，把名字键的记录合并；结果存入线程状态 `skills_metadata`，并在 `skills_load_errors` 写加载告警。告警注入系统提示时经 HTML 转义并明确标为不可信诊断，防止目录名等异常内容被当成新指令。每次模型调用前，`modify_request()` 用四个片段拼入系统消息：各技能根位置与优先级、技能列表、加载告警，以及格式模板。列表给模型的是名称、描述与“读哪个路径获取完整说明”；不是把全部正文塞进去。

这条路线有三个好处。第一，静态上下文短：几十份技能只占每条名称与说明。第二，选择可解释：模型能够说因为描述匹配才去读哪个入口。第三，资源可隔离：某个技能的参考文件只有打开时才进入上下文，可以用读取工具的路径检查限制它。但“按需”也引入漏选风险。若描述太含糊、技能太多、目录名与用户词汇不一致，模型可能不读取；相反模型也可能受技能正文中的指令影响。因此技能包应看成受审来源的提示资产，像依赖一样固定版本、检查变更，而不是把“可选加载”当安全沙箱。

是否让技能自己的 `metadata.include_tools` 在 Octop 中延迟披露工具，需要额外核对传给 deepagents 的参数及版本行为。本快照可确证的构建路径是 `octop_harness/agent.py:2082-2083` 将 `skills` 路径列表交给上游工厂，而工具目录由 `_build_tools()` 与配置决定；不能仅因上游类文档列了该特性，就断言任意 Octop 专家都可借技能申请任意工具。分析时把它标为上游能力、验证宿主接线后再写进自己的扩展清单，是最稳妥的做法。

## 与 Self 的差异及可迁移部分

Self 的课程语境把自身定位为不照搬任意代码执行的助手平台，已有 live export 强调显式工具授权与可审阅资产；因此两者不应按“谁功能多”比较，而应按抽象与边界比较。Octop 可直接依赖工作区文件树、多个技能根、目录删除式跳过、每回合白名单和依赖 deepagents 的元数据缓存，这些是完整多用户产品在当前代码中的事实。Self 若没有相同的线程状态与文件后端，就不能假装继承了这些保证。

| 关注点 | Octop 本快照 | Self 可借鉴 | Self 不要照搬 |
|---|---|---|---|
| 专家封装 | 元数据 manifest 加真实文件目录，种子后进入工作区 | 版本化、可审阅的纯文本包；声明字段与文件事实分开 | 将未知来源包整目录写入并默认启用，携带任意脚本 |
| 正文档位 | `prompt_files` 仅作界面提示，运行时读工作区文件 | 用一个明确规范位置保存角色，预览与运行共用来源 | 在数据库和文件双写两份身份提示 |
| 技能发现 | 多根扫描，同名后者覆盖，目录 slug 与显示名参与禁用匹配 | 固定根、固定优先级、显式冲突报告 | 同时接入很多未审目录，使隐藏优先级决定实际行为 |
| 渐进披露 | 元数据先入系统提示，模型读全文 | 摘要与正文分离、描述可检索、正文按需 | 将所有技能正文一次拼接，浪费上下文且更难审 |
| 授权 | 禁用与白名单过滤可见技能，另有工具与执行策略 | 技能说明与服务器端授权解耦；显式选工具 | 把 `allowed_tools` 或提示规则当作权限执行 |
| 热更新 | 线程元数据缓存与重载机制并存，需按路径判断 | 显式版本号、变更日志、会话绑定版本 | 假设改磁盘就自动改写所有在跑会话 |

给 Self 的最小实践可以先只做两件事：一是“专家包 = manifest + 正文 + 经允许的内嵌文本资产”，导入前验证路径不越出包根、文件类型与总大小，生成内容寻址或不可变版本；二是“技能 = 名称、描述、正文、建议工具列表”，先只渲染目录，由模型或用户明确选择后再读全文。若还无可靠的执行隔离，就拒绝或仅存证技能附带的脚本，不因为它是包的一部分就运行。当以后需要工具权限时，服务器应按自身允许集校验，再把说明放进提示；不要用模型是否遵循文档来弥补权限缺口。

还有一点与安全相邻的治理问题：仓库根 MIT 许可覆盖代码，但第三方上游 deepagents、专家库的文案与技能脚本可能各有来源与许可。复制一个示例包用于教学不等于获得其中图片、参考文档或脚本的再分发授权。课程只走读并链接相对源码，不把包内全部内容复制出场；Self 导入也应保留来源、许可证与哈希，而不是只留下一个漂亮的标题。

## 本章自检

<details>
<summary>1. 为什么专家 manifest 的 prompt_files 不能单独决定模型看到的身份？</summary>

因为它只是目录展示与预览的声明，标明哪些工作区根下 Markdown 是提示文件；真正的角色文本在种子后从工作区读取，运行时组装还受技能、记忆、工具与消息状态影响。
</details>

<details>
<summary>2. 规范根 `.octop/skills`、旧根 `skills/` 与额外 skills_dir 冲突时，依据哪段代码判断优先级？</summary>

`workspace.py` 的 `system_read_roots()` 先返回旧根再返回规范根，`skill_paths()` 在其后追加 extra；deepagents 的 `SkillsMiddleware` 按源顺序用名称覆盖，后来者胜出。展示时 Octop 另把规范根排前，展示顺序并不等于加载顺序。
</details>

<details>
<summary>3. 把一个技能设为禁用，会删除磁盘内容吗？只从模型列表移除够不够？</summary>

禁用是过滤状态，不等于删除技能目录。只改模型清单不足以阻止模型通过文件或命令路径再访问，所以本快照还有工具调用前的参数路径检查和执行层边界；但参数检查本身也不是内核级隔离。
</details>

<details>
<summary>4. 若用户新增一份 SKILL.md，为什么老线程下一轮可能仍看不到？怎样验证？</summary>

`SkillsMiddleware` 在 `skills_metadata` 已是列表（包括空列表）时跳过加载，只把缺失或 `None` 视为需要重载。应检查宿主是否重编图、清空缓存或开启新线程；只改文件不能证明已热更新。
</details>

<details>
<summary>5. 向 Self 迁移时，为什么不应把 allowed_tools 当成安全策略？</summary>

它属于技能说明或可见工具的范围提示，模型可以误用，恶意正文可以诱导。权限必须由服务端工具目录与执行前检查决定，技能文档只能指导正确用法；也不能凭上游特性文档就声称 Octop 已挂接技能工具延迟披露。
</details>

## 延伸阅读

- 源码 `src/octop/infra/agents/experts/catalog.py`：`ExpertSummary`、`discover_seed_paths()`、`seed_expert_directory()`、`ExpertCatalog.refresh()`。
- 样例 `src/octop/infra/agents/experts/library/ops-engineer/manifest.json`：双语元数据与 prompt_files。
- Harness `octop_harness/backends/workspace.py` 的 `system_read_roots()`、`skill_paths()` 与 `skill_catalog_roots()`。
- Harness `octop_harness/middleware/skill_filter.py`：持久禁用、回合白名单与 `/slug` 稳定规则。
- 上游 `deepagents/middleware/skills.py`：头部约定、线程内缓存与渐进注入；注意区分上游能力和 Octop 实际接线。
- 既有导读 `docs/learning/ai-open-source/octop.md` 的专家与技能章节，只作旧导读，不复制其大段文本。
