# STEMROBIN-195 — 七条硬伤：复核与修复

**改动约束（用户指定）**：禁止增加新的检查轮次，禁止加强检查。
全程遵守：没有新增任何模型工作、没有新增任何需要反复跑的闸。
③ 只改文档，⑥ 只加一个码点，④ 是**放宽**——把原先无路可走的一类图打开。

## 结果

| # | 硬伤 | 结论 |
|---|---|---|
| ① | 缺收口页检查 | main 上**已有** `可能没收完`，跑 7a 时打印过 —— 无需改 |
| ② | assemble 把本批次标题串给不相关的卡 | **不复现**：借 `p79-baseline` 的 7a p49–52 用 main 的 assemble 实跑，`alg7-c3-s1-n22/lesson.md` 一字未动，n10 正常抽出 |
| ③ | 改持久目录被静默忽略 | **已修**：SKILL.md cap4 写明只改 `.tmp` 模板，改持久目录不生效且不报错 |
| ④ | `figure-spec@2` 没有函数曲线 | **已修**：新增 `functionGraph` object + `pointOnCurve` 断言（见下） |
| ⑤ | 行数对账出现无解页 | main 上**已修**：3m p0044 实跑给 `印刷行 26 行`；#79 那版 `layout.py` 连 `MARGIN_BAND_RATIO` 都没有 |
| ⑥ | 白名单表达不了填空方框 | **已修**：`soviet-cn.json` 补 `□`（U+25A1） |
| ⑦ | 批次从上一张卡中间开始就卡死 | main 的 `assemble.py:668/674` 已改成不认领 + 警告；②的实跑里也没有造出重复 id |

**七条里五条是 `ae9769c6` 那一版代码的 bug，main 上早已修掉。**
结论：「优化 PR #79 的技能」= 保留 #79 的**形状**（一个上下文、零子代理），
用 main 的**代码**。把代码退回 #79 等于把修好的 bug 请回来。

## ④ 做了什么

- `functionGraph` object：`expression`（x 的受限算术式）+ `domain` + 可选 `samples`。
  曲线的形状由课文里印着的方程决定，所以走表达式，不走 `svgPath` 的屏幕坐标。
- `pointOnCurve` 断言：`point` + `curve`。**校验器真的把表达式算出来**再比对，
  不是作者声明一下就算数。没有它，纯曲线图过不了「数学对象必须有断言」那一关，
  作者就只能去写假断言 —— 正是要避免的那种。
- 表达式白名单（Python 与 JS 两侧同一套）：数字、`x`、`+ - * / ^ ( ) . ,`
  和 `sqrt abs sin cos tan asin acos atan exp log pi`。Python 侧再过一遍 ast
  白名单、不碰 builtins。
- `figure-spec.md` 写明来源规则：曲线的 `source.inventory` 引课文方程，
  **不是、也不得声称是**对扫描像素的逐点读取；图上其余部分（坐标轴、网格、
  标出的点、标签）仍按原来的来源规则走。

## 验证

- 端到端实跑 `y = 8/x` 与 `y = x`：draft 校验 pass → 渲染 pass（两个产品宽度）→ rendered 校验 pass
- `pointOnCurve` 两头都验过：点在曲线上放行；写成 (2,3) 当场被算出来挡回
  —— `'hyperbola' gives y=4 at x=2, not 3`
- 新增 `tests/test_function_graph.py`，12 条，含表达式白名单对注入式输入的拒绝
- 图技能既有 14 个测试套件全过
- 仓库机械防线四项全过：`audit.py` OK、`validate.py` OK（16 PDF / 510 课 / 2056 条图渲染记录）、
  `content-db.test.mjs` pass 4 fail 0、`app` 的 test + build exit 0

## 没做

- 未 push、未开 PR。
- 7a 那 17 条既有装订债照旧只报告不修（不属于本单）。
- `alg7-c1-s3-n10` 这一课还没重跑 —— 现在它有路可走了，但那是生产，不是本单。
