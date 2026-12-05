# 任务：@@BOOK@@ @@TITLE@@

仓库根（所有命令从这里跑，不要 cd 去别处）：
`@@REPO@@`

课 id：`@@CARD@@`
书：`@@BOOK@@`
印刷页 @@PRINTED_RANGE@@ = PDF 物理页 @@PHYSICAL_RANGE@@（偏移 @@OFFSET@@）

---

## 0. 先读这些（都在本目录，不要去翻仓库）

@@REF_TABLE@@

---

## 1. 已经替你做好的，别重做

@@PAGE_TABLE@@

- 范围内标「已验收」的页**一个字都不要改**，它们属于邻课，只是本课的边界页。
- 标「待转写」的页已经 prepare 过，产物在 `@@WORKDIR@@/<页号>/`：
  `page.png`（整页）、`page.grid.png`（100px 网格，读图用这张）、
  `page.regions.png`（候选裁图区）、`layout.json`、`page.template.md`。
- **持久 `page.md` 已经按模板建好了**，`printed_page` 已经填好。
  > `prepare` 会打印「按模板写入持久文件 …/page.md」，但它**不建目录也不写这个文件**。
  > 这是已知缺陷，备料已经替你补了。你只要往里写块就行。

@@FIGURE_FACTS@@

---

## 2. 你要交出什么

1. 上表中「待转写」各页的 `page.md`
2. 本课的插图：原始抽取层 PNG/SVG + 现代版 spec / svg / render / review
3. 装订出的 `lessons/@@CARD@@/`
4. `editions/@@EDITION@@/lessons/@@CARD@@/`
5. 离线显示证据
6. commit + push 到当前分支

**不要 publish 到生产库。** `publish.mjs` 那一步由人另行授权，不在本次范围。
**不要做答案键和交互**（那是 `ld-s10y-answer`，另一个 session）。

---

## 3. 命令（照抄，不要自己拼）

```bash
P=.claude/skills/ld-s10y-lesson/.venv/bin/python
S=.claude/skills/ld-s10y-lesson/tools/p2c.py
```

### cap1 收口（写完 page.md 之后）
```bash
@@FINALIZE_CMDS@@
```
不用传 `--pdf`，工具自己找得到书。**必须全绿**，不绿就回去改 page.md，不许放行。
失败时退出码是 1，`set -e` 拦得住。

### cap2 装订
```bash
$P $S assemble --book @@BOOK@@ --toc @@TOC@@ --lesson @@CARD@@
```
`--toc` 不能省。本书 `exercise_numbering` 是 `@@EXERCISE_NUMBERING@@`。

`--lesson` 也不能省：`assemble` 的参数是**书**，不给交付范围它会把整本书的每一课
都重写一遍。本册别的课要是重算出来跟盘上不一样，你就会在交付自己这一课的同时
顺手改掉它们（STEMROBIN-202）。给了 `--lesson`，范围外的课只报不写，它会打印
一条「本次交付之外有 N 门课…未写入」——**那条是正常的，不用管，更不要去改那些课**。

### cap3 矢量化
```bash
@@VECTORIZE_CMDS@@
$P $S assemble --book @@BOOK@@ --toc @@TOC@@ --lesson @@CARD@@
```
`vectorize` 之后**必须再 assemble 一次**，否则新 SVG 进不了全书图库。

### cap4 现代版
```bash
$P $S adapt-prepare  --book @@BOOK@@ --edition @@EDITION@@ --lesson @@CARD@@
# 只编辑 @@ADAPTDIR@@/@@CARD@@/*.template.json
# 直接改持久目录下的 lesson.json / exercises.json / figures.json 不会生效，也不会报错
$P $S adapt-finalize --book @@BOOK@@ --edition @@EDITION@@ --lesson @@CARD@@
```
`section_breaks` 要先跑
`node .claude/skills/ld-s10y-lesson/tools/prose_flow.mjs <lesson.template.json>`
看它输出的段落边界，照抄 `{before, after}`，**不许自己数整数**。

### 图
```bash
# 取权威文本上下文 —— source.authoritativeText 直接从它的 lessons[] 转，不要自己编
$P .agents/skills/ld-s10y-image/scripts/build_context.py \
   --book @@BOOK@@ --edition @@EDITION@@ --figure <fig-NN>

# 注意两个脚本的参数风格不一样：
$P .agents/skills/ld-s10y-image/scripts/validate_spec.py --stage draft <spec.json>
#                                                        ↑ spec 是位置参数，没有 --spec

node .agents/skills/ld-s10y-image/scripts/render_spec.mjs \
   --spec <spec.json> --svg <out.svg> --png <preview.png> --report <render.json>
#  ↑ 这个才用 --spec

$P .agents/skills/ld-s10y-image/scripts/validate_spec.py --stage rendered <spec.json>
$P .agents/skills/ld-s10y-image/scripts/record_review.py \
   --spec <spec.json> --render <render.json> --output <review.json> \
   --status pass --notes "<逐条对着扫描件核过的内容>"
$P .agents/skills/ld-s10y-image/scripts/validate_spec.py --stage approved <spec.json>
```

### cap5 离线显示证据
```bash
$P $S render --book @@BOOK@@ --edition @@EDITION@@ --lesson @@CARD@@
```

### 提交
```bash
git add -- <逐条写清路径>        # 禁止 git add -A
git commit --only -m "Complete @@CARD@@" -- <同样逐条>
git push origin HEAD:<当前分支>
```

---

## 4. 画图：两条非照做不可的规矩

### 4.1 课文里印了方程的曲线，用 `functionGraph`，不是 `svgPath`

`functionGraph` + `pointOnCurve` 是后加的类型，**整个已验收语料里一次都没用过**，
所有旧 spec 的曲线都是 `svgPath`。你照邻居抄就会抄错。

`example/functionGraph-可用例.spec.json` 是一个**真的跑通过**的例子
（抛物线 + 直线 + 两个交点 + 网格 + 坐标轴 + 箭头），三道门禁全过：

```
validate_spec.py --stage draft     → PASS
render_spec.mjs                    → PASS, 0 collisions
validate_spec.py --stage rendered  → PASS
```

渲染结果在 `example/functionGraph-可用例.png`，可以直接看。
曲线和坐标系照它写；`grid` / `axis` / `arrow` 的字段名照 `example/` 里那份真实 spec。
它的 `source` 块是占位的，你得按真实的图自己补齐。

曲线不是函数图象（手绘、扫描描摹）时才用 `svgPath`。

### 4.2 每个 `type: "text"` 都写 `"labelPlacement": {"position": "CENTER"}`

除非语义上必须贴某一边。`refs/figure-spec.md` 里「只在语义要求固定方位时才用
labelPlacement」**那句话是错的**：已验收语料 7693 个 text 对象里 7188 个（93.4%）用 CENTER。
照文档写，渲染器会把标签全撞在一起。

### 还有

- `source.authoritativeText` 的形状是 `[{lesson, exercise, text}]`，
  文本**逐字**来自 `build_context.py` 的输出，不许自己翻译或改写。
- 网格要有 `gridDimensions` 断言；箭头要有 `connects` 断言；
  曲线上标出的点各要一条 `pointOnCurve`（验证器会**真的代入算**）。
- 图内语言固定英文。颜色只用 `ink` / `muted` / `accent` / `accentSoft` / `grid` / `paper`。
- 不许把答案画进图里。

---

## 5. 转写约定（门禁查不出来，但错了就得返工）

### 本书 profile 规定的（`@@PROFILE_PATH@@`，这是权威，不要凭印象）

@@PROFILE_RULES@@

### 实测出来的（门禁不查，错了要返工）

1. 公式外的裸数字就写裸数字，不要包 `$…$`
2. `℃` 照印刷的样子留着，不要改写成 `$^\circ\text{C}$`
3. `$…$` 里面不加空格 —— **但 LaTeX 命令后面的空格要留**：
   写 `$y=25.6\pm 0.2$`，不是 `$25.6\pm0.2$`
4. 全角空格 `　`（U+3000）要原样保留。空格**个数按扫描件数**，不要按感觉加。
   并排的两栏公式之间用 `　` 分开
5. 单位前面写 `\,`
6. 一条印刷出来的公式 = 一个 `$…$`，不要把两条并成一个
7. `notes` 要写：跨页、分栏、扫描脏点、版式异常都记下来
8. 分栏页：行数对账会先把图框挖掉再重新数行带，所以另一栏的行照常写，
   但 `<!-- fig 图 N box x,y,w,h -->` 的框必须写对
9. 跨页的题：本页那半边的块头标 `open`，下一页标 `cont`

---

## 6. 上下文天花板

**在 200K 上下文以内工作。** 你的窗口比这个大，大窗口不会替你省钱 ——
STEMROBIN-191 实测：同样的活，一个 session 跑到 330K 的后半段每轮 \$0.240，
前半段 187K 时每轮 \$0.139，差价全是 session 反复重读自己的历史。

- **第一次调工具之前，先说一句你实际有多大窗口。**
- 每过一个 cap 读一次真实上下文，记下来。
- 接近 200K 就停，把剩下的 cap 交给新 session，不要硬撑。
- 一课一 session，一阶段一 session。

---

## 7. 什么时候停下来问人

- 源页缺失或有歧义 —— 停，拿证据说话，不要猜
- 需要任何付费图像调用（`hybrid` / `generated` mode）—— 停
- 要动 `.intentfold/charter/` 下的任何文件 —— 停，那是人的东西
- 要改技能本身 —— 停，缺陷写进工单，不要就地打补丁

门禁红了**不算**「问人」：回去改。红着就是没做完，不是放行条件。
