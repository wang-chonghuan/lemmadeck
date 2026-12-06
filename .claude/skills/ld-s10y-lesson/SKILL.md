---
name: ld-s10y-lesson
description: 按书名、章、节、连续编号单元、无编号补充习题或页码，把纯扫描的教材 PDF 抽成课程卡片——每张卡片一份完整课文 + 一组独立编号的题；原始图忠实抽取，现代 edition 图委托项目技能 ld-s10y-image 生成。正文图留正文，共享练习图只展示一次。用于无文字层的老教材数字化。
---

# ld-s10y-lesson

**扫描教材 PDF → 按单元成课、按题成件。**

适用判据：`pdffonts book.pdf` 无嵌入字体、`pdftotext` 提取 0 字符 → 该书没有文字层，
所有"抽取文字层"的工具都会输出空白，必须走视觉转写。

开始读源页、图稿或验收截图前，遵守
[图片批次规则](../../../.agents/skills/ld-s10y-image/SKILL.md#image-batches)；
本流程及其子代理共用该规则，完成一批并返回文字结果后再处理新批次。

交付纪律、接续和故障处理由
[逐课交付 SOP](references/production-resume.md) 独占：**一课一 session**，本文件不复述它。

## 用户入口与术语

- **卡片**是最小可发布内容项：有编号 `topics[]` 时父节只作结构；`topics[]` 全部无编号时，
  父节本身是主课卡，子项是随后排列的补充阅读卡。`kind: "exercises"` 的无编号补充习题或
  难题也是卡片。编号单元的 `printedNumber` 在全书连续；无编号卡片的 `number` 合法地为
  `null`，由 TOC 的 `id`、名称和起始页认领
- **章**对应 `contents[]`，**节**对应 `lessons[]`；它们用于辅助定位单元
- 书可用 book id 或书名；先在 `ssot-resources/soviet10year-textbooks/toc/` 找到唯一 TOC
- 支持「5m 第 8 单元」「5m 第 5–7 单元」「5m 第一章第一节第 5 单元」
  「5m 第一章『正数和负数』§1『集合的运算』第 5 单元『分类』」和直接给 PDF 页码
- 编号、层级和标题同时出现时要互相校验；能唯一定位就直接执行，只有冲突或不唯一时才问
- 从目标单元的 `page` 和下一单元的 `page` 推导印刷页范围，再按本书 PDF 偏移换成物理页；
  为闭合跨页正文或习题，可以向前后多取边界页，但只发布已完整的目标单元
- 整章生成时先从 TOC 展开该章的全部可发布卡片，**包括章末 `kind: "exercises"`**；
  章节右边界是下一章或下一同级条目的起始印刷页。为闭合对象临时多取的边界页，如果只含
  下一章内容，不进入本章提交、索引或发布集合

## 备料与逐课交付

用户通常只会给一句话：**「抽 5m 的 math5-c1-s1-n5」**或**「抽 5m 第 21–31 页」**。
这句话同时授权把指定且已完整的单元 upsert 到生产内容库。

**一课就是一课。** 要哪一课就只读这一课自己的页，加上一页和下一页 —— `window` 按教材
目录算出这个清单，`assemble --only` 照它读。整本读是正确性问题，不是性能问题：它把全书
几百页的像素误读、未接上的开放块、别处的题号空洞全都拉进一次只想交付一课的交付里
（STEMROBIN-206；8p 实测整本读 19 条红，窄读同一课零条）。

```bash
set -e
P=.claude/skills/ld-s10y-lesson/.venv/bin/python
S=.claude/skills/ld-s10y-lesson/tools/p2c.py
T=ssot-resources/soviet10year-textbooks/toc/5m/zh.json
L=math5-c1-s1-n5

PAGES=$($P $S window --book 5m --toc $T --only "$L")    # ⓿ 这一课要读哪几页
for n in $PAGES; do $P $S prepare --book 5m --page $n; done   # ① 在 .tmp 备料
#   ② 逐页读 .tmp 中的 page.grid.png/template，把 page.md 写入持久 pages/<page>/
for n in $PAGES; do $P $S finalize --book 5m --page $n; done  # ③ 收口，必须全绿

$P $S assemble  --book 5m --toc $T --only "$L"
$P $S vectorize --book 5m
$P $S assemble  --book 5m --toc $T --only "$L"
```

整本重建索引（很少需要）才省掉 `--only`；那时门禁会把全书还没抽完的地方一并报出来。

下面每次只交付一个已完整单元：

```bash
set -e
P=.claude/skills/ld-s10y-lesson/.venv/bin/python
S=.claude/skills/ld-s10y-lesson/tools/p2c.py
L=math5-c1-s1-n5
$P $S adapt-prepare --book 5m --edition modern-us-neutral \
  --lesson "$L"
# ④ 只编辑 editions/modern-us-neutral 下的模板，改写主题；
#    所有现代图委托 ld-s10y-image，按 deterministic / hybrid / generated 路由
$P $S adapt-finalize --book 5m --edition modern-us-neutral \
  --lesson "$L"
# 按本次授权完成并 finalize 同课答案、交互及选择题
$P $S render --book 5m --edition modern-us-neutral \
  --lesson "$L"
# 取得该完整课程一次适用的桌面/手机显示证据
git add -- <本课及必要依赖的明确路径>
git commit --only -m "Complete $L" -- <本课及必要依赖的明确路径>
git push origin HEAD:<本工人的现有授权分支>
# 正常 push 成功即可；由获准单一写入方在其授权绝对 workdir 执行以下发布
node .claude/skills/ld-s10y-lesson/tools/publish.mjs \
  ssot-resources/soviet10year-textbooks/artifacts/5m \
  --edition modern-us-neutral --lesson "$L"
# ⑤ 按 ld-s10y-answer 的 cap2、cap3 为同一课发布答案键、交互；需要时再发布已保留选择题
```

- `assemble` 的 `--toc` **不能省**：课的 id 是从教材目录认领的，没有它产品里就没有地址
- `--only` 的窗口默认最多 20 页。章末习题集（`*-ex`）和全书总复习本身就有二三十页，
  核对页码无误后加 `--max-pages N` 放行；其余情况下这么宽的窗口意味着目录页码写错了
- `window` 把窗口里还没转写的页打到 stderr。窗口边上缺一页是正常的（书还没抽到那里），
  `assemble --only` 容得下；缺的是本课自己的页就得先补 ①②③
- 窄读写 `book.json` 时只并入本课那一行，并把本次对账记在 `scoped_audit`；整册那份
  `audit` 原样留着 —— 一次交付一课不该把「整册还剩什么没收口」抹掉
- ③ 和 `assemble` 的对账**不通过就是没做完**，回到 ② 修，不允许放行
- `finalize` 必须可重复执行：同一 `page.png` 和同一已收口图框要复用上次审计中的精确
  几何信息，禁止再次把精确框当粗框吸附，造成裁图像素和下游 FigureSpec 哈希漂移
- `vectorize` 后必须再跑一次 `assemble`，把页目录中新生成的 SVG 同步到全书图库
- 原始 `pages/`、`figures/`、`lessons/` 和 `book.json` 是忠实抽取层，生成现代版时不得修改
- `adapt-prepare` 后只编辑 `editions/<edition>/`；改写后的 JSON 和新图必须通过
  `adapt-finalize`，生产发布器不接受原始抽取层
- 现代 edition 的正文由工具按完整语句和单独引出的公式确定性分行，再把连续 2–3 个语句
  组成可独立显示的短段落；完整的数字、拉丁字母或西里尔字母分题序列必须统一成自然顺序，
  且题干前缀和每个分题各自独占一行。`adapt-finalize` 会重写已有 edition，不允许连续
  大段正文、错序或横向分题通过
- 现代 edition 中的中文顿号、逗号、分号、句号、问号、叹号和冒号必须放在 `$...$`
  数学区外；拆开相邻公式只属于 `layout` 变更。数学内容默认保持原式；只有忠实页已登记、
  且页哈希、块引用和原式全部匹配的 `errata` 才能在现代层改为修正式。工具必须始终从
  权威页流和装订身份核验来源绑定：旧 lesson 缺 `source_refs` 时重建，非空引用与权威绑定
  不一致时明确失败；无法唯一确认、绑定错误或原式漂移都不得把本课已登记勘误静默丢弃
- edition lesson 用 `section_breaks` 的 `{before, after}` 相邻段落文本标记真正的概念切换。
  先运行 `node .claude/skills/ld-s10y-lesson/tools/prose_flow.mjs <lesson.template.json>` 查看
  `proseFlow` 的最终段落，再复制工具输出的 boundary 对象；禁止按 prose 块或换行手算整数。
  `adapt-finalize`、离线渲染和发布均调用同一 `htmlfrag.js` 解析
- 现代正文中的公式外 ASCII 数字和拉丁字母由发布器、离线渲染器自动标记；作者只写正文和
  `$...$` 公式，禁止手工包 `<span>`。产品与离线 HTML 都必须让这些字符和行内 KaTeX 使用
  KaTeX Main，并以中文正文的 `1.10em` 显示，避免同一句中的数学字符换字体或显得偏小
- `render` 提供离线显示证据，读取指定 edition，不得回退原书；已有适用的桌面/手机
  产品显示证据时，不为凑步骤再渲染和复查离线版本
- 边界页常会带出下一节开头；它必须完整转写以通过页级对账，但**不得发布未完成的下一节**。
  用可重复的 `--lesson <cardId>` 只发布本次已完成的单元
- **不允许以 `--dry` 作为交付终点**。dry-run 只能用于发布前检查，之后必须真实写库

## 交付的是对象，不是页

页是扫描的产物，不是内容的单位。要交付的两个对象——**单元**和**题**——都不认页
边界：一道题会跨页，一段课文会被插图从中间截断，一张图的引用可能在邻页。

所以整条管线围绕对象组织：cap1 认出对象并标好"是否续到下页"，cap2 按标记拼接。
**页级的东西只剩两样**：像素（裁图要它）和一条行数对账（页级唯一的完整性硬证据）。

## 分工：模型认对象，机器管像素

这是本技能最重要的一条，不要退回去。

纯机械的图/文判据（长横线、连通域高度、尺寸下限）试过并放弃了：每换一种版面就得
加一条规则，补了五轮仍在漏——图题被裁进插图、坐标轴被行带拦腰切断、页码被切成
三截、文字环绕的插图把整段题面烙进图里。

模型一眼就能看出哪块是插图、哪块是半张被撕掉的表、哪一段是第几题，**但给不出准确
像素坐标**。机器恰好相反。于是：

| 谁 | 干什么 |
|---|---|
| 模型（看图） | 认对象：这是插图/表/第几题/哪一节；画个**粗框**；判断是否续到下页 |
| 机器（确定性） | 把粗框**吸附**到连通域上、裁图、矢量化、跨页拼接、全书对账 |

吸附实测：粗框 `[780,1630,510,270]` → `[793,1643,488,244]`，与逐像素检测一致。
框歪十几像素、小一圈都能救回来，读图时照着网格估就够了。

## 对账是对象级的

页级像素对账（每一处墨迹归属某个块）代价大、判据脆。真正有力的是对象级对账，
既便宜又强，而且直接对着交付目标：

1. **题号连续** —— 先按 source manifest 的 `exerciseNumbering` 确认范围：`book` 检查全书，
   `lesson` 逐课检查，`lesson-group` 逐课、逐栏目检查。开始处理一本新书前，必须核对源 PDF、
   TOC 和编号范围；不能根据其它物理教材推断本书也采用全书连续编号。
2. **图号连续** —— `图 1..图 N` 无缺号。
3. **引用双向齐全** —— 正文里提到的每个「图 N」都存在；每张图都至少被引用一次。
4. **TOC 覆盖** —— 目录说这段页码里有几个单元，就该装订出几个单元。
5. **公式 KaTeX** —— 在**拼完整之后**校验：跨页残片在单页上必然配不平，义务推到 cap2。
6. **行数对账**（页级，唯一保留的）—— 挖掉插图后的印刷行数 == 块体行数。

## 目录布局

```
ssot-resources/soviet10year-textbooks/sources/soviet10years/5m ….pdf
ssot-resources/soviet10year-textbooks/artifacts/5m/
├── pages/0015/              ← cap1 持久页级事实
│   ├── page.md              ★ 带类型的块
│   ├── page.json            结构化视图（cap2 的输入）
│   └── audit.json           行数、框和规范化审计
├── figures/fig-07.png|svg   ← 全书图库，按**原书图号**命名，跨页唯一
├── lessons/2-交集/          ← ★ 课程单元
│   ├── lesson.json          课文块 + 元数据
│   ├── lesson.md            完整课文（跨页、跨图都接好）
│   ├── exercises.json       ★ 每题独立：题号、栏目、题干、图号引用；共享图只挂到一题展示
├── editions/modern-us-neutral/
│   ├── figures/             ★ ld-s10y-image 产物 + 每图一份 FigureSpec
│   ├── lessons/<card-id>/   ★ 可发布的现代 lesson/exercises/figures JSON + 审计
│   └── book.json            edition 索引
└── book.json                全书索引 + 审计报告

.tmp/ld-s10y-lesson/5m/
├── pages/0015/
│   ├── page.png / page.grid.png / layout.json / page.template.md
│   └── figures/fig-07.png|svg
└── render/<edition>/<card-id>/{text,exercises}.html
```

**book id = 书名首段**（`5m`、`8a`、`9-10g`）。默认跨
`ssot-resources/soviet10year-textbooks/sources/` 下的书系列查找，撞名用 `--series`。
`.tmp/` 中可重建的页面渲染、模板、页级裁图和离线 HTML 是缓存，不是备份。
不可重建的作者稿、独立审查、首失败回执及唯一的有效显示证据必须先按逐课 SOP 保留到
持久路径并提交、push，不能只留 ignored `tmp/` 或靠 Git 锁保护工作树。
持久 JSON 不得引用 `.tmp/`；本 SOP 不授权删除现有缓存、备份或未提交改动。

工具入口：`.claude/skills/ld-s10y-lesson/.venv/bin/python .claude/skills/ld-s10y-lesson/tools/p2c.py`

生产记账用系统 `python3`，只依赖标准库，不需要 venv：
`tools/checkpoint.py`（定长 checkpoint，字段 200 字符 / 文件 256 KiB 硬上限）、
`tools/meter.py`（读本 session 转写的真实 token 用量，超预算非零退出）。

依赖引导（缺失时）：
```bash
uv venv <skill>/.venv --python 3.13
uv pip install --python <skill>/.venv/bin/python numpy pillow scipy potracer
cd <skill> && npm install katex @resvg/resvg-js
```
`scipy` 吸附连通域，`potracer` 描摹 SVG，`katex` 校验公式，`resvg` 校验 SVG 保真——
都不是可选的。

---

## cap1 — 单页识别

```bash
p2c.py prepare  --book 5m --page 15     # 在 .tmp 渲染整页 + 100px 坐标网格图
#  ↓ 读 .tmp 中的 page.grid.png/template，写 artifacts/5m/pages/0015/page.md
p2c.py finalize --book 5m --page 15     # 吸附裁图 + 规范化 + 页级体检
```

**逐页识别，不要多页一起喂。** 视觉模型的图像 token 预算固定，一次两页就等于把每页
分辨率减半；这批书恰好卡在这上面——西里尔 `а б в` 与拉丁 `a b e` 字形完全相同、
`⩽` 和 `≤` 只差一根横线，都是靠像素分辨的。需要跨页上下文时**传上一页的尾部文字**，
不要传像素。

### 块格式

md 里每块前面一行块头声明它是什么；块体里**一行 = 印刷一行**（行数对账靠这个）。

```markdown
<!-- h1 --> 章    <!-- h2 --> §    <!-- h3 --> 单元标题
<!-- p -->        正文段
<!-- exhead -->   习题栏标题（复习题 / 家庭作业题）
<!-- ex 20 -->    第 20 题，20 是原书题号
<!-- fig 图 7 box 790,1640,490,250 -->   插图/表格，框照网格估
<!-- fig 表 box 790,1640,490,250 owner-ex 20 --> 无编号练习图，明确归第 20 题
<!-- cap 图 7 --> 印刷出来的图题行       <!-- foot --> 页码
```

三个标记：

- `open` —— 这个对象还没完，下面接着（**跨页、也跨插图**）
- `cont` —— 承接上一个同类对象
- `samerow` —— 本块与上一块共享印刷行（正文右侧的图题、并排的两个图题）；
  多行 `cap` 表示每一行都与相邻图题或正文同排，其他块只表示首行同排

一个被插图从中间截断的段落，写成 `p open` … `fig` … `p cont`，cap2 会接成一段。
配对时 `fig`/`cap`/`foot` 是透明的。

### 转写要点

- **图题是文字**，单独成 `cap` 块；装订时跟随对应图的语义归属，不能一律塞进正文
- 一个「图 N」由几幅小图组成时整体一个框（语义上就是一张图）；框之间不许重叠
- 不带图号、题面也无法引用的练习表格或图，必须在 `fig` 块头写
  `owner-ex <稳定题目标识>`；同一课跨栏目重复印刷题号时用栏目限定标识（如 `g2-1`），
  不能只写有歧义的 `1`。这是归属的唯一事实来源，禁止靠页内最近距离猜测
- 半张表、撕掉一角的表：**按印出来的样子截**，缺口照留，写进 `notes`
- 页边缘、书脊或相邻页透出的重复字迹属于扫描串页，不是本页内容；对照相邻页确认后不写入
  块。无法确认时记入 `notes`，不得把可疑残片并进题干
- 一条公式被印刷从中间切开：公式写完整，断点处写 `↵`（行数照样对得上，公式也配得平）
- 大括号连接的多行方程组仍按各条方程的实际印刷行计数；并排方程组的同一横排只计一次。
  若完整转写与像素行带不符，先核对扫描里的独立行，再修计数器并验证多行正例和单行
  分式反例；禁止少写 `↵`、删除方程或改题面来迎合错误的行数。
- frontmatter 填 `printed_page`、`notes`；确认的数学印刷错误另填 `errata`，包含稳定 `id`、
  本页块引用、忠实 `original` 和核验 `reason`。哈希一类字段收口时用事实覆盖，不要手抄
- 印刷行末若本该有一个空格（半角句点后、中英之间），**把空格写在行尾**——
  拼接是直接首尾相接的，行尾不留空格，句子接起来就粘住了

数学与字符由 `profiles/soviet-cn.json` 强制：

- 行内 `$...$`；上下标一律 LaTeX（`x^2`），禁止 `x²`；分式 `\frac`，禁 `\dfrac`
- 数学区内减号用 ASCII `-`，禁 `−`(U+2212)
- **习题小问标号必须是西里尔** `а) б) в)`——与拉丁 `a) b) e)` 字形完全相同，
  只能按码点写对。这是最常见的错误来源
- 苏联教材用法式区间记号 `]a, b[`，**照抄，禁止改成 `(a, b)`**
- 含中文的集合 `{俄语、数学}`、含全角标点的数组 `{52 164，32 415}` 写成普通文本，
  不要塞进 `$...$`——CJK 混进数学区是"公式看着对、渲染歪"的主要来源
- 原书印错、破损、污点：**照抄原样**。不确定的识别问题记进 `notes`；确认的数学印刷错误
  还要登记 `errata`，例如
  `{"id":"p0013-math-1","block":"p0013#7","original":"$原式$","reason":"代入值核验不成立"}`。
  `finalize` 会拒绝不存在的块、找不到的原式和重复 id
- 行数失败时对照原页与遮图后的行带：高分式的分子分母属于同一印刷行，扫描黑边和
  残留表格边线不是文字；嵌套分式的短分子、分母也可能因页边细线干扰而误拆。
  先核对行带和横向归属，再修复实际计行缺陷并补独立预期的正反例，禁止加空行、重复文字
  或伪造 `↵` 凑数。下一页只有同一题的插图时，用 `owner-ex` 绑定，不写空 `ex cont` 块。

---

## cap0b — 册级公共上下文

```bash
p2c.py bookctx --book 8p          # 单册
tools/bookctx.py --book all       # 全部已抽过的册
```

生成 `artifacts/<book>/context.md`：印刷页偏移、章节层级（卡片 id → chapter/section）、
题号约定、这册抽到哪儿了。源头是目录，**不要手改**，改完 commit。

存在的理由是子代理的成本。每个单元都是全新子代理，只有自己那份 brief；brief 只给指针
时它就自己出门找资料——实测 `phy8-c2-s3-n48` 的 `edition` 单元 35 次 Bash 里有
`grep -rl historical_entities` 全仓库、翻兄弟课、翻别册找先例。而每多一次调用，它那份
上下文就被原样重读一遍（那一跑 cacheRead 占 96.4%，output 只占 0.57%）。一册的事实与
读了哪几页无关，所以生成一次、所有 brief 指同一份。

## cap0c — 盘 / 索引 / 库 三方对账

```bash
node ssot-resources/soviet10year-textbooks/ledger.mjs     # 有漂移退出码 1
```

一课要在产品里能点开，三样得同时成立：产物在盘上、`book.json` 认得它、`sr_lessons`
有它的行。这三样谁都不比对谁——`validate.py` 查一册的形状，`reconcile.py` 查印刷目录
有没有被漏抽，都只看盘上。于是「这套书有多少课」会出现几个互不相同的数（实测
2026-12-06 修之前：索引 513 / validate 510 / 盘上 530 / 库里 497）。

四类漂移分开报，因为后果不同：

- **没有地址** —— 产物的 `card_id` 为空。发布器按卡片 id 写行，没有地址就发不出去
- **盘上有、索引没有** —— 索引是别的工具的入口，它看不见这一课
- **索引有、盘上没有** —— 索引指向不存在的产物
- **库里有、盘上没有** —— 产品里有内容，源头没了。这一类最要紧，也最不好修
- **正文没抽全** —— `lesson.json` 看着齐全，正文却只有 1/5。整本抽取时代的遗留：
  `assemble` 把当时凑巧转写了的那几页拼成一课。一课的正文页是「它起的那页到下一张卡
  起的那页之前」；下一张卡起的那页是收口页，两课共用，缺它不算截断

「未入库」只是进度，不算漂移；截断只有**已入库**的才算漂移（产品里摆着截断的课文）。
索引烂了用 `p2c.py reindex --book <书>` 从盘上重建；截断只能把缺的页转写出来再装订。

## cap2 — 跨页装订

```bash
p2c.py assemble --book 5m [--toc <toc.json>]
```

四步纯拼接，不需要再猜（cap1 已经把类型和 open/cont 标好了）：

1. **合流** —— `open` 的块与后面 `cont` 的块接成一个对象
2. **切单元** —— `h3` 开一个单元，`h1`/`h2` 是它的祖先标题。窄读（`--only`）的窗口里
   看不到章标题，`chapter`/`section` 改从**目录的层级**取：浅的那层（编／部分）进
   `chapter`，原书印的「第N章」进 `section`；本身就是那一层的卡片只给 `chapter`。
   层级是书的事实，与读了哪几页无关，所以新课第一次交付也算得出来
   （STEMROBIN-211。以前只回退到「这张卡以前交付过的 lesson.json」，新课那里是空的，
   于是发布器拼出来的 `concept` 空着进库——实测 `sr_lessons` 496 行里 113 行如此）。
   标题末尾的脚注标记（页单元为过白名单写成的 `$^{n}$`）从 `title` 里剥掉，`printed_title`
   留原样：脚注本身已经是独立的 `foot` 块，而目录里用 `printedName` 认领的卡片要求
   标题严格相等，带着标记就认领不上。只剥「整段数学就是一个数字上标」的那种，
   `$y=ax^2$` 这类真数学不动（实测库里 22 个带 `$` 的标题只有 1 个是脚注标记）。
   编号前后的印刷装饰同样要剥掉才认得出编号：选学角标 `*` / `▼`（页单元会写成
   `$^{*}$`，整个编号也可能被包进数学 `$114^{*}$`）、cap1 偶尔连着写进 h3 的
   markdown 加粗 `**`，以及用全角空格代替点的分隔。认不出编号就只能按页认领目录
   卡片，页上不止一张卡时就认领不到，`lid` 退回 `x<i>-<slug>`——课没有地址，
   发布器也发不出去。实测盘上 33 门课受此影响（11 门已经退化成 `x*` 目录）
3. **分流** —— `ex`/`exhead` 进习题，其余进课文（块类型已经说明了一切）
4. **认领图** —— 真正文提到的图留在正文；只被练习引用的图和图题必须移出正文
   图号可为普通数字或 `$...$` 包装数字；装订后核对每道读图题的 `figure_refs`，不能只数全书图。
5. **共享图去重** —— 每道引用题保存 `figure_refs`，但同一张图在练习区只展示一次，
   挂到原书位置最近的引用题；不能因为两题都写了“图 7”就复制显示两遍

每题同时保留四个不同事实：`number` 是 lesson 内部稳定标识，`source_number` 是原书印刷
题号（无编号时显式为 `null`），`group` 是印刷栏目名，`group_id` 是栏目在本课中的稳定
位置标识。`exerciseNumbering: "lesson-group"` 的书按栏目分别检查题号连续性；第一次出现的
印刷号继续使用原有 `number`，后续跨栏目碰撞才限定为 `gN-题号`，无编号题保持 `qN`。

产出 `lessons/<单元>/`：`lesson.md`（完整课文，允许为空）、`exercises.json`
（每题独立编号、图号引用、唯一展示图和来源页）、`lesson.json`。然后跑上面对账。
对账仍基于权威全书结构；输出只原子替换字节有变化的文件，不删除其它课程目录、
答案或附属证据。保留目录不代表已交付，当前 `book.json` 定义活动课程集合。
多课现代版命令在本次调用内共用一次源页读取和来源装订；下一次调用重新读源，
不得用跨调用缓存隐瞒来源或勘误变化。

---

## cap3 — 插图矢量化

```bash
p2c.py vectorize --book 5m [--page N] [--turdsize 2]
```

**位图描摹**（potrace），不是让模型看图重画。页级 PNG/SVG 只存在于 `.tmp/`，`assemble`
把最终版本提升到持久全书图库。描摹是确定性的、逐像素还原轮廓；
模型重画看着漂亮，但那是再创作——会把椭圆画成圆、把格子数画错、把标注挪位，
与"不增删改"直接冲突。图形和文字适用同一条原则。

保真是被验证的：用 **resvg** 把生成的 SVG 回栅格化，与原 PNG 逐像素比对，
不匹配率超 2% 判失败（带 1px 容差——矢量边界落在像素中间，抗锯齿必然有 1px 差）。

两个必须记住的坑：potrace 位图极性要**反相**；even-odd 填充规则只在**单个 `<path>`
元素内部**生效，所有轮廓必须合并进一个 `d`，否则孔洞抵消不掉、整张图被填死。

SVG 用 `fill="currentColor"`，HTML 里可直接用 CSS 换色。

---

## cap4 — 现代主题 edition

```bash
p2c.py adapt-prepare --book 5m --edition modern-us-neutral \
  --lesson math5-c1-s2-n12 --lesson math5-c1-s2-n13
# 编辑 .tmp/ld-s10y-lesson/adapt/5m/modern-us-neutral/lessons/<id>/*.template.json，
#   —— 只改这里。直接改持久目录下的 lesson.json / exercises.json /
#   figures.json 不会生效：adapt-finalize 读的是这些模板，并用它们覆盖持久文件，
#   既不报错也不提示。
# 验收后分别提升为持久目录中的 lesson.json、exercises.json、figures.json，
# 并用 ld-s10y-image 生成图像产物和 *.spec.json
p2c.py adapt-finalize --book 5m --edition modern-us-neutral \
  --lesson math5-c1-s2-n12 --lesson math5-c1-s2-n13
```

这一层是忠实抽取与产品内容之间的唯一转换层：

1. `adapt-prepare` 把原始 lesson/exercises 完整快照和 SHA 写入 `.tmp/` 模板，原始文件
   不动。编辑模板后，只有通过内容验收的结果才分别以 `lesson.json`、`exercises.json`
   和 `figures.json` 写入 `artifacts/<book>/editions/<edition>/lessons/<id>/`；模板本身
   不得进入持久目录。
2. 只改文化语境，不改知识点、题号、分组、未登记公式、图引用和题量。非公式数字确需更新时
   逐项写入 `numeric_changes` 并在 `changes` 中包含 `context-number`；来源页 `errata` 由
   `adapt-prepare` 带进模板，作者只填 `corrected` 并把该块 `changes` 标为 `math-correction`。
   绑定、哈希、原式与修正式由 `tools/edition.py` 强制（勘误、数字改写、块数与题量共 137 条判据），
   失败即不可发布。完整字段见 [edition text contract](references/edition-text-contract.md)
3. 发布文本不含未声明的 profile 禁词或西里尔字母，小问标号改用拉丁字母；虚构人物换成
   常见现代英文姓名，并在题面、图像上下文和答案中保持同一映射。原书用于科学史教学的
   真实人物、地点、国家和机构保留身份，在该正文或题目的 `historical_entities` 中逐项声明
   `term` 与来源绑定的 `reason`。`edition.py` 强制：`仍含西里尔字母`、
   `仍含旧文化词或俄文人名`、`term 不在原文中 / 不在现代版文本中`。
4. 原始层按印刷视觉行忠实保存；现代版正文由 `adapt-finalize` **确定性**分行并组段
   (完整语句与单独引出的公式各成行，连续 2–3 个语句成一短段，小问按自然顺序各占一行，
   两栏公式先按全角对齐分隔符还原列归属）。排版由工具执行，作者不手改原始 `pages/` 或
   原始 lesson JSON。概念切换的横线用 `prose_flow.mjs` 输出的相邻段落 `{before, after}`
   填 `section_breaks`，工具按实际发布流验证两侧内容。
5. 每张产品图委托项目技能 `ld-s10y-image`，并配
   `ld-s10y-image/figure-spec@2`：
   - 数轴、几何、网格、刻度、坐标、变换、图表和数学标签用 JSXGraph 确定性生成
   - 动物、人物、树木和场景等语义素材用 Azure `gpt-image-2`
   - 同时需要自然对象与精确数学关系时，用分层的 GPT artwork + JSXGraph overlay hybrid；
     产品分别保存 PNG 素材层和 SVG 数学层，不生成或发布扁平合成 PNG
   - 输入必须包含完整相关 edition 题面/正文与原始抽取图 PNG；edition 文本是语义真相
   - 新建或复用已有现代图时，都必须重新打开 `source.image` 指向的原 PNG 做保真核对：
     字节一致只证明实现可复现。关系用 `gridDimensions` / `displacement` / `inside` /
     `connects` 断言，不用 `objectCount` 代替。`edition.py` 校验 FigureSpec SHA、
     `source.inventory` 与原书 PNG 时效
   - 声明产品实际显示宽度，所有标签在这些宽度下不得小于 16px
   - 矢量颜色只用 `ink`、`muted`、`accent`、`accentSoft`、`grid`、`paper` 语义角色，
     由产品主题和打印样式通过 CSS 变量决定实际颜色
   - 禁止使用答案键或添加原图没有的解答标注，不能让题图泄露答案
   - 禁止手改渲染器产物、直接发布原书截图，或让 GPT Image 猜精确刻度和标签位置
6. **图内语言固定为英文**：数字、拉丁字母和数学符号可直接使用；禁止中文、日文、
   西里尔文字、装饰性苏联文化符号、旧书纹理和手写体。课程正文仍为中文。来源绑定的
   历史人物须保持可识别身份，但生成肖像必须明确是现代教材插画，不能冒充史料照片。
7. 按 [现代图生成流程](references/figure-generation.md) 完成 FigureSpec、数学断言、
   渲染碰撞与产品宽度字号检测，并写哈希绑定的 `review@1` 目视验收证据。
8. `adapt-finalize` 校验原始快照、数学、FigureSpec、渲染或生成元数据；失败不能发布。

原始层 cap3 的 potrace 只用于保存教材抽取事实；现代 edition 的图必须重新创作，两者用途不同。

### 完整图生成流程

context package、渲染路由、FigureSpec、`n-azure` 和视觉门禁见
[references/figure-generation.md](references/figure-generation.md)。预览批次只写 `.tmp/`；
用户验收后才提升到 edition。

---

## cap5 — 自包含 HTML

```bash
p2c.py render --book 5m --edition modern-us-neutral [--lesson <cardId>]...
```

每个单元两张白底预览：`text.html`（课文，原书无正文时为空）+ `exercises.html`
（每题独立编号，共享练习图只展示一次），只写
`.tmp/ld-s10y-lesson/render/<book>/<edition>/`。
自包含指不依赖网络也不依赖同级文件：KaTeX 服务端渲染成静态 HTML（页面不要 JS）、
CSS 与 20 个 woff2 字体内联成 data URI，插图 SVG 或 PNG 都内联。

> 坑：`katex.min.css` 里 `src` 是 `@font-face` 的**最后一条**声明，以 `}` 结尾而非 `;`。
> 按 `;` 匹配会一个字体都替换不到，页面看着能用（系统字体兜底）但并不自包含。
> 现在内联数为 0 直接抛错，不允许静默降级。

---

## cap6 — 生产入库

```bash
node .claude/skills/ld-s10y-lesson/tools/publish.mjs \
  ssot-resources/soviet10year-textbooks/artifacts/5m \
  --edition modern-us-neutral [--lesson <cardId>]... [--dry]
```

一个单元 = `sr_lessons` 一行，**id 就是 cap2 从 TOC 认领的卡片 id**——这是 app 定的
（见 `app/src/lib/deck-stats.ts`），所以不建新表。`content` 放课文块、`exercises` 放每道题，
两者都是可直接嵌入的 HTML 片段（KaTeX 已渲染、插图为内联图片数据），由产品自己排版；
`html` 列不再写入。幂等 upsert，重复跑不会伤到别的课。

`--lesson` 可重复，但逐课交付每次恰好指定一个：跨页读到下一单元开头时必须指定它，
不把半个单元写进生产。保留、commit、push 与串行写入的纪律见 SOP。

发布器只读取 `editions/<edition>/lessons/`，要求 adaptation audit 为 `pass`，并验证
现代图、FigureSpec 与生成/渲染元数据。写入 DB 时只保留现代正文、现代题目、现代图片、edition 名和原始
SHA；完整原始快照不入库。重发同一 edition 的课文或图片时，必须按题号保留已有的
`answerKey` 和 `interaction`，不得让重发导致答案或数学键盘消失。

`lesson_order` 取完整 TOC 的卡片阅读顺序，不取只含当前已抽取课程的 `book.json`，也不取
`Number(lesson.number)`：前者会在后补较早章节时移动旧序号，后者无法安置 `number=null`
的补充习题。发布器按学科分支分配稳定编号段，并在同一事务中重排同册既有课程，因此章节可以
按任意顺序生成而不会撞 `(subject, stage, lesson_order)` 唯一约束。edition `book.json`
仍按原始索引重建，禁止手工修排序。

发布顺序固定：`ld-s10y-lesson` 基础课程 → `ld-s10y-answer` 答案键 → `ld-s10y-answer`
交互规格 → 本次要求的已保留选择题。

发布器调用 `tools/validate_publish.py` 只读重验当前产物，不复用旧 audit 的 `pass`。
图改动涉及点位、标签或题中数据时，同步核对受影响答案再走答案技能的 finalize/publish。

连接串取仓库根 `.env` 的 `LEMMADECK_DATABASE_URL`（Supabase，schema `lemmadeck-schema`）。
写入只用本技能的 Node `postgres` 发布器；只读核对使用项目 `operations.md` 当前指定的命令，
不要在技能里另造连接串解析规则。

## cap7 — 显示复核与按需功能验收

### 已审查选择题接入

`ld-s10y-choice` 保持离线。使用 `tools/retain_choices.py`，显式指定仓库、书册、课程
及已批准目录，将种子、题稿、审查报告保留到目标现代课程
`choice-set/{seed,draft,review}.json` 后，在调用方授权发布时使用本发布入口：

```bash
node .claude/skills/ld-s10y-lesson/tools/publish.mjs \
  ssot-resources/soviet10year-textbooks/artifacts/6a --edition modern-us-neutral \
  --lesson <cardId> --choices-only
```

该模式重新核验三份快照和所有引用图，只更新已有课程的 `exercises.choiceSet`，
不重发课文、书写题、答案或课程排序。种子实图按原清单读取；
新候选图必须先按图技能保留到本课 `choice-set/figures/`，配同名
`*.spec.json`、`*.render.json`、`*.review.json`，并取得独立图审查。
发布入口核验当前图稿与证据哈希，不得发布 scratch 路径。
保留与提交是该课完成前的步骤，不能等四课或下一次集中入库；新候选图的持久路径应在
最终题稿审查前确定，避免路径交接再造一次语义审查。已批准快照必须按合同绑定实际保留文件。
离线 `intent`、完整题源、作者键及审查文件不作为客户端载荷；应用只投影题面，
单选点击提交，多选明确提交且由服务端按完整集合判分。

生产写入后对本课做一次简短读回，核对 edition、正文/题数及本次要求的组件。新课或变化
内容需要一次适用当前产物的桌面/手机显示复核;已完成的离线或产品复核直接复用。

完整产品功能验收的断言**全部在 `tools/check_product.mjs` 里**，不在本文件复述：它在桌面与
手机逐题检查图引用与媒体非空、按 FigureSpec 的 `display.minTextPx` 用 `getScreenCTM()`
验实际字号、检查每个输入框的数学键盘归属、横向滚动末端可达、页尾答案框不被键盘遮住，
以及匿名判分结果中的公式渲染。仅在交互/渲染变化、有效证据缺失、实际故障或用户明确要求时，
对受影响范围运行：

```bash
node .claude/skills/ld-s10y-lesson/tools/check_product.mjs \
  --book-dir ssot-resources/soviet10year-textbooks/artifacts/6a \
  --edition modern-us-neutral --lesson <cardId> \
  --base-url http://localhost:<ticket-port> \
  --output .tmp/s10y-product-check
```

脚本用 app 已安装的 Playwright，支持重复 `--lesson` 和 `--all`;局部修复不使用 `--all`。
它不证明原图语义完整，必须先完成 `ld-s10y-image` 的源图对照。

自动检查 `.sr-d-scroll` 的末尾可达性时，用瞬时滚动并轮询几何条件；CSS 平滑滚动后立即
读取位置会产生假失败。不要靠给容器留下内联样式来禁用平滑滚动，否则下一次 SPA 导航会
制造 React 水合告警。

只生成文件或只 dry-run 不等于已入库；没有有效显示证据不能宣称显示通过。

## 实测（5m 印刷页 1–11，PDF 10–20）

11 页 → **4 个单元、55 道题（1–55 连续无缺号）、13 张编号插图 + 1 张无编号表格**。
15 张 SVG 全部通过保真自检，不匹配率 0.000%–0.093%（限 2%）。
跨页的第 29、36 题各由三段拼成，图自动跟到题上。

## 已知行为

- 一道题引用「图 6.2」时会保留对图 6 各子图的引用；每个实际 SVG 在练习区仍只展示一次
- `outside_ratio` 只是"文字占墨迹的比例"，不是错误指标
- 不做语义提取：表格一律当图裁，不拆成行列
- 一本书没抽完时，末尾会有若干块标着 `open` 接不上——这是正常的，只报告不失败
