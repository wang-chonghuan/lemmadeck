"""cap2 装订：页 → 小节 + 独立编号的题。

页是扫描的产物，小节和题才是要交付的对象，两者都不认页边界。cap1 已经把每一块
标了类型、标了 cont/open，所以这里是**纯拼接**，不需要再猜：

  1. 合流   —— open 的块和下一页 cont 的块接成一个对象（跨页的段、跨页的题）
  2. 切小节 —— h3 开一节，h1/h2 是它的祖先标题
  3. 分流   —— ex/exhead 进习题，其余先进入课文候选
  4. 认领图 —— 正文图留在课文；练习图从课文移出，并按原书位置只展示一次

对账全部是**对象级**的，比页级像素对账便宜也强得多：题号按书目声明的范围连续、
图号连续、图与引用双向齐全、TOC 小节覆盖、拼完整之后的公式再过一遍 KaTeX。
一页漏抽、一题读错号、一张图没裁，都会在这里露出来。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import blocks as B
import mathcheck
import normalize as nz
from artifact_io import write_if_changed

FIGREF = re.compile(r"图\s*\$?\s*(\d+)(?!\d)")
# 全角空格也算编号与标题之间的分隔：原书有些选学条目印的是空格而不是点
# （实测 10c `78$^{*}$　弦长与弦所对的弧长的比的极限`）。
SEC_NUM = re.compile(r"^\s*(\d+)\s*[.．、\u3000]\s*(.+)$")
# 印刷标题上的装饰，都不是标题的一部分：原书给选学条目印的角标 `*`／`▼`（页单元
# 为过字符白名单会写成 `$^{*}$`，整个编号也可能被包进数学里 `$114^{*}$`），以及
# cap1 偶尔连着写进 h3 的 markdown 加粗 `**`。`reconcile.py` 的 ORDINAL 早就认
# `*▼`，装订这边没跟上——于是这些条目认领不到目录卡片，`lid` 退回 `x<i>-<slug>`，
# 课就没有地址，发布器也发不出去。实测盘上 12 门课是这么丢的（8p 7、10c 4、3m 1）。
EMPHASIS = re.compile(r"^\s*\*\*(.+?)\*\*\s*$", re.S)
OPTIONAL_MARK = re.compile(r"\$\^\{\*\}\$|\$\^\*\$|\^\{\*\}|(?<=\d)[*\u25bc]")
MATH_WRAPPED_NUMBER = re.compile(r"^\s*\$(\d+)\$")
# 原书的小节标题末尾常印一个脚注标记（圈码①之类）。页单元为过字符白名单把它写成
# LaTeX 上标，于是上标跟着课题进了 book.json 和生产库——实测 `sr_lessons` 里有
# `48. 行星的运动$^1$`。脚注本身已经是独立的 `foot` 块，标记不该再留在课题里；而且
# 目录里用 printedName 认领的卡片要求标题**严格相等**，带着标记就认领不上，课就没地址。
# 只剥「整段数学就是一个数字上标」的那种，`$y=ax^2$`、`$10^3$` 这类真数学不动。
FOOTNOTE_MARK = re.compile(r"(?:\s*\$\^\{?\d+\}?\$)+\s*$")
BLOCKREF = re.compile(r"^p(\d+)#(\d+)$")
OPTIONAL_EXERCISE_IDENTITY_FIELDS = ("source_number", "group_id")

# 交付一课只读这一课自己的页，加上一页和下一页。目录给页码，索引给已有的课，
# 两样都在盘上，所以不缺东西。上限只当绊线：真要读这么多页，说明页码或目录对
# 不上，报错比静悄悄去读整本强。
PAGE_WINDOW_MAX = 20


def _slug(text: str) -> str:
    return re.sub(r"[^\w一-鿿]+", "-", text.strip()).strip("-")[:40]


def load_stream(book: Path, pages: list[tuple[Path, dict]] | None = None) -> list[dict]:
    """所有页的块按页序连成一条流，每块记住自己来自哪一页。"""
    stream = []
    if pages is None:
        pages = [
            (pj, json.loads(pj.read_text(encoding="utf-8")))
            for pj in sorted(book.glob("pages/*/page.json"))
        ]
    for _, doc in pages:
        page = doc["meta"]["page"]
        for i, b in enumerate(doc["blocks"]):
            stream.append({**b, "lines": list(b["lines"]), "page": page,
                           "printed_page": doc["meta"].get("printed_page"),
                           "ref": f"p{page:04d}#{i+1}"})
    return stream


def merge_across_pages(stream: list[dict]) -> tuple[list[dict], list[str]]:
    """open 的块与下一页 cont 的块接成一个对象。文本一个字不改，只是接上。"""
    # 页码、插图、图题都可能夹在一个对象的两半之间（文字环绕的插图、页脚），
    # 配对时要当它们不存在——否则一段被插图打断的正文就永远接不上。
    TRANSPARENT = ("foot", "fig", "cap")
    out, warn = [], []
    for b in stream:
        prev = next((x for x in reversed(out) if x["kind"] not in TRANSPARENT), None)
        if b["kind"] in TRANSPARENT:
            out.append(dict(b))
            continue
        if b.get("cont"):
            if prev is None or not prev.get("open"):
                warn.append(f"{b['ref']}: 标了 cont，但上一块没标 open")
            elif prev["kind"] != b["kind"] or (
                    b["kind"] == "ex" and prev.get("label") not in (None, b.get("label"))):
                warn.append(f"{b['ref']}: cont 接不上——上块是 {prev['kind']}"
                            f"{prev.get('label') or ''}，本块是 {b['kind']}{b.get('label') or ''}")
            else:
                prev["lines"] += b["lines"]
                prev["open"] = b.get("open", False)
                prev.setdefault("spans", [prev["ref"]]).append(b["ref"])
                continue
        elif prev is not None and prev.get("open") and prev["page"] != b["page"]:
            warn.append(f"{prev['ref']}: 标了 open，但下一页首块没标 cont")
        out.append(dict(b))
    return out, warn


def strip_emphasis(text: str) -> str:
    """剥掉整行的 markdown 加粗。星号是 cap1 的书写噪声，不是印刷事实。"""
    m = EMPHASIS.match(text)
    return m.group(1).strip() if m else text


def heading_ordinal_text(text: str) -> str:
    """把印刷标题上的装饰剥掉，只留「编号 + 标题」交给 `SEC_NUM` 认编号。"""
    text = strip_emphasis(text)
    text = OPTIONAL_MARK.sub("", text)
    return MATH_WRAPPED_NUMBER.sub(r"\1", text).strip()


def strip_footnote_mark(title: str) -> str:
    """剥掉课题末尾的脚注标记上标。`printed_title` 留原样，印刷事实不丢。"""
    return FOOTNOTE_MARK.sub("", title).strip() or title


def cut_lessons(
    stream: list[dict],
    binding_errors: list[dict] | None = None,
) -> list[dict]:
    """h3 开一节。h1/h2 记作祖先标题，跟着下一节走。"""
    lessons, pending = [], {"h1": None, "h2": None}
    cur = None
    for b in stream:
        if b["kind"] in ("h1", "h2"):
            pending[b["kind"]] = B.text_of(b)
            if b["kind"] == "h1":
                pending["h2"] = None
            continue
        if b["kind"] == "h3":
            printed = strip_emphasis(B.text_of(b))
            title = heading_ordinal_text(printed)
            m = SEC_NUM.match(title)
            cur = {"chapter": pending["h1"], "section": pending["h2"],
                   "number": m.group(1) if m else None,
                   "title": strip_footnote_mark(m.group(2).strip() if m else title),
                   "printed_title": printed, "blocks": [],
                   "start_page": b["page"], "start_printed": b.get("printed_page")}
            lessons.append(cur)
            continue
        if b["kind"] == "foot":
            if b.get("label") != "note":
                continue
            if b.get("owner_exercise"):
                matches = [
                    candidate
                    for lesson in lessons
                    for candidate in lesson["blocks"]
                    if candidate["kind"] == "ex"
                    and B.owner_ref(candidate.get("label")) == B.owner_ref(b["owner_exercise"])
                ]
                if len(matches) != 1:
                    error = "教学脚注 owner-ex 无法唯一绑定已出现的原题"
                    if binding_errors is None:
                        raise ValueError(error)
                    binding_errors.append({
                        "page": b["page"], "ref": b["ref"], "error": error,
                        "affected_refs": [
                            ref for target in matches
                            for ref in target.get("spans") or [target["ref"]]
                        ],
                    })
                    continue
                target = matches[0]
                target["lines"] = target["lines"] + ["\n".join(b["lines"])]
                target.setdefault("spans", [target["ref"]]).append(b["ref"])
                continue
            b = {**b, "kind": "p"}
        if cur is None:                     # 小节标题之前的内容（承前页的残段）
            cur = {"chapter": pending["h1"], "section": pending["h2"], "number": None,
                   "title": "（承上页）", "printed_title": None, "blocks": [],
                   "start_page": b["page"], "start_printed": b.get("printed_page")}
            lessons.append(cur)
        cur["blocks"].append(b)
    return lessons


def split_lesson(
    lesson: dict,
    exercise_numbering: str = "book",
) -> tuple[list[dict], list[dict]]:
    """先分题和课文候选；图的最终归属要等所有引用都看见后再决定。"""
    prose, exercises, group = [], [], None
    group_index = 0
    unnumbered = 0
    first_group_by_source: dict[str, str] = {}
    for b in lesson["blocks"]:
        if b["kind"] == "exhead":
            group = B.text_of(b)
            group_index += 1
        elif b["kind"] == "ex":
            source_number = b.get("label")
            if source_number is None:
                unnumbered += 1
                number = f"q{unnumbered}"
            else:
                source_key = str(source_number)
                group_id = f"g{group_index}"
                first_group = first_group_by_source.setdefault(source_key, group_id)
                number = (
                    f"{group_id}-{_slug(source_key)}"
                    if exercise_numbering == "lesson-group" and first_group != group_id
                    else source_key
                )
            exercises.append({"number": number,
                              "source_number": source_number, "group": group,
                              "group_id": f"g{group_index}",
                              "text": B.text_of(b, join=""),
                              "lines": b["lines"], "pages": b.get("spans") or [b["ref"]],
                              "figure_refs": [], "figures": []})
        else:
            prose.append(b)
    return prose, exercises


def can_reuse_exercises(existing: dict, rebuilt: dict) -> bool:
    """Allow an old source file to omit identity fields added by newer assemblers."""
    if not isinstance(existing, dict) or not isinstance(rebuilt, dict):
        return False
    old_items = existing.get("exercises")
    new_items = rebuilt.get("exercises")
    if not isinstance(old_items, list) or not isinstance(new_items, list):
        return False
    old_document = {key: value for key, value in existing.items() if key != "exercises"}
    new_document = {key: value for key, value in rebuilt.items() if key != "exercises"}
    if old_document != new_document or len(old_items) != len(new_items):
        return False
    for old_item, new_item in zip(old_items, new_items):
        if not isinstance(old_item, dict) or not isinstance(new_item, dict):
            return False
        for field in OPTIONAL_EXERCISE_IDENTITY_FIELDS:
            if field in old_item and old_item[field] != new_item.get(field):
                return False
        old_core = {
            key: value
            for key, value in old_item.items()
            if key not in OPTIONAL_EXERCISE_IDENTITY_FIELDS
        }
        new_core = {
            key: value
            for key, value in new_item.items()
            if key not in OPTIONAL_EXERCISE_IDENTITY_FIELDS
        }
        if old_core != new_core:
            return False
    return True


def _block_position(ref: str) -> int | None:
    match = BLOCKREF.match(ref)
    if not match:
        return None
    return int(match.group(1)) * 10_000 + int(match.group(2))


def _page_segments(pages: list[int] | set[int]) -> list[tuple[int, int]]:
    """Collapse extracted pages into contiguous ranges.

    A book may be produced chapter by chapter, so a gap between extracted page
    ranges is not evidence of missing exercises or figures.
    """
    ordered = sorted(set(pages))
    if not ordered:
        return []
    segments = []
    start = end = ordered[0]
    for page in ordered[1:]:
        if page == end + 1:
            end = page
            continue
        segments.append((start, end))
        start = end = page
    segments.append((start, end))
    return segments


def _figure_owner(figure: dict, exercises: list[dict]) -> dict:
    """把共享练习图交给离原书图块最近的一题，只展示一次。"""
    figure_position = _block_position(figure["ref"])

    def distance(exercise: dict) -> tuple[int, int]:
        positions = [
            position
            for ref in exercise.get("pages", [])
            if (position := _block_position(ref)) is not None
        ]
        if figure_position is None or not positions:
            return (sys.maxsize, exercises.index(exercise))
        return (min(abs(figure_position - position) for position in positions),
                exercises.index(exercise))

    return min(exercises, key=distance)


def promote_figures(book: Path, work: Path | None, warnings: list[str]) -> None:
    """Promote rebuilt page figures without clearing the durable book library."""
    library = book / "figures"
    if not library.resolve().is_relative_to(book.resolve()):
        raise ValueError(f"figure library redirects its owner: {library}")
    library.mkdir(parents=True, exist_ok=True)
    page_root = work if work is not None else book
    seen = {}
    for png in sorted(page_root.glob("pages/*/figures/*.png")):
        if png.stem in seen:
            warnings.append(
                f"图号 {png.stem} 在 {seen[png.stem]} 和 {png.parent.parent.name} 各出现一次")
        seen[png.stem] = png.parent.parent.name
        for source in (png, png.with_suffix(".svg")):
            if source.exists():
                target = library / source.name
                if write_if_changed(target, source.read_bytes(), root=book):
                    shutil.copystat(source, target)


def claim_figures(
    lessons: list[dict],
    stream: list[dict],
    binding_errors: list[dict] | None = None,
) -> tuple[list[str], list[str]]:
    """按语义认领图：正文图留正文，练习共享图只在练习区展示一次。"""
    errors, warn = [], []
    def owner_error(figure: dict, message: str) -> None:
        errors.append(message)
        if binding_errors is not None:
            binding_errors.append({
                "page": figure["page"], "ref": figure["ref"], "error": message,
                "affected_refs": [
                    ref for candidate in lessons for exercise in candidate["exercises"]
                    if B.owner_ref(exercise["number"]) == B.owner_ref(figure["owner_exercise"])
                    or B.owner_ref(_source_number(exercise)) == B.owner_ref(figure["owner_exercise"])
                    for ref in exercise.get("pages", [])
                ],
            })
    fig_by_num, all_figs = {}, []
    for b in stream:
        if b["kind"] != "fig":
            continue
        all_figs.append(b)
        for n in FIGREF.findall(b.get("label") or ""):
            fig_by_num.setdefault(n, []).append(b)

    referenced = set()
    for lesson in lessons:
        exercises_by_number: dict[str, list[dict]] = {}
        exercises_by_source: dict[str, list[dict]] = {}
        exercises_by_group_source: dict[str, list[dict]] = {}
        for exercise in lesson["exercises"]:
            exercises_by_number.setdefault(str(exercise["number"]), []).append(exercise)
            source_number = _source_number(exercise)
            if source_number is not None:
                exercises_by_source.setdefault(source_number, []).append(exercise)
                scoped_key = f"{exercise.get('group_id', 'g0')}-{_slug(source_number)}"
                exercises_by_group_source.setdefault(scoped_key, []).append(exercise)
        explicitly_owned = set()
        for figure in (block for block in lesson["blocks"] if block["kind"] == "fig"):
            owner_number = figure.get("owner_exercise")
            if not owner_number:
                continue
            owner_key = B.owner_ref(owner_number)
            source_matches = exercises_by_source.get(owner_key, [])
            identity_matches = exercises_by_number.get(owner_key, [])
            scoped_matches = exercises_by_group_source.get(owner_key, [])
            if len(scoped_matches) == 1:
                matches = scoped_matches
            elif len(source_matches) > 1:
                owner_error(figure,
                    f"{figure['id']} 的 owner-ex {owner_number} 在本小节跨栏目重复，"
                    "必须写栏目限定标识（例如 g2-1）")
                continue
            else:
                matches = identity_matches or source_matches
            if len(matches) != 1:
                owner_error(figure,
                    f"{figure['id']} 指定给第 {owner_number} 题，但本小节没有这道题")
                continue
            owner = matches[0]
            explicitly_owned.add(figure["id"])
            if figure["id"] not in owner["figure_refs"]:
                owner["figure_refs"].append(figure["id"])
            if figure["id"] not in {item["id"] for item in owner["figures"]}:
                owner["figures"].append({
                    "id": figure["id"],
                    "label": figure.get("label"),
                })

        real_prose_refs = {
            n
            for block in lesson["prose"]
            if block["kind"] not in ("fig", "cap")
            for n in FIGREF.findall(B.text_of(block))
        }
        exercise_users: dict[str, list[dict]] = {}
        for exercise in lesson["exercises"]:
            for n in dict.fromkeys(FIGREF.findall(exercise["text"])):
                referenced.add(n)
                exercise_users.setdefault(n, []).append(exercise)
                for figure in fig_by_num.get(n, []):
                    if figure["id"] not in exercise["figure_refs"]:
                        exercise["figure_refs"].append(figure["id"])
                if n not in fig_by_num:
                    warn.append(f"第 {exercise['number']} 题引用「图 {n}」，全书没有这张图")

        for n, users in exercise_users.items():
            for figure in fig_by_num.get(n, []):
                owner = _figure_owner(figure, users)
                if figure["id"] not in {item["id"] for item in owner["figures"]}:
                    owner["figures"].append({"id": figure["id"], "label": figure.get("label")})

        # cap 的「图 N」只是图题，不是正文引用。若图只被练习使用，图和图题都从
        # prose 移出；若真正正文也提到它，则正文和练习各展示一次是有意行为。
        exercise_refs = set(exercise_users)
        kept_prose = []
        for block in lesson["prose"]:
            if block["kind"] == "fig" and block.get("id") in explicitly_owned:
                continue
            label_text = " ".join(filter(None, (block.get("label"), B.text_of(block))))
            nums = set(FIGREF.findall(label_text))
            exercise_only = (
                block["kind"] in ("fig", "cap")
                and nums
                and nums <= exercise_refs
                and not (nums & real_prose_refs)
            )
            if not exercise_only:
                kept_prose.append(block)
        lesson["prose"] = kept_prose

        for b in lesson["prose"]:
            for n in FIGREF.findall(B.text_of(b)):
                referenced.add(n)
        lesson["figures"] = [{"id": b["id"], "label": b.get("label"), "page": b["page"]}
                             for b in lesson["blocks"] if b["kind"] == "fig"]

    for f in all_figs:
        nums = FIGREF.findall(f.get("label") or "")
        if nums and not (set(nums) & referenced):
            warn.append(f"{f['id']}（{f.get('label')}）全书没有任何正文引用它")
    return errors, warn


def _source_number(exercise: dict) -> str | None:
    value = exercise.get("source_number", exercise.get("number"))
    return str(value) if value is not None else None


def _numeric_source_numbers(exercises: list[dict]) -> list[int]:
    return [
        int(number)
        for exercise in exercises
        if (number := _source_number(exercise)) is not None and number.isdigit()
    ]


def _audit_number_sequence(numbers: list[int], label: str) -> list[str]:
    errors = []
    ordered = sorted(numbers)
    if len(ordered) != len(set(ordered)):
        duplicates = sorted({number for number in ordered if ordered.count(number) > 1})
        errors.append(f"{label}题号重复: {duplicates}")
    gaps = [
        number
        for number in range(ordered[0], ordered[-1])
        if number not in set(ordered)
    ] if ordered else []
    if gaps:
        errors.append(f"{label}题号缺号: {gaps}（可能漏页或漏题）")
    return errors


def audit(
    lessons: list[dict],
    stream: list[dict],
    profile_path: Path,
    exercise_numbering: str = "book",
    scoped: bool = False,
) -> dict:
    """对象级对账。页级像素对账管不到的东西，这里全能看见。"""
    errors, warns = [], []

    if exercise_numbering not in {"book", "lesson", "lesson-group"}:
        errors.append(f"未知 exercise numbering scope: {exercise_numbering!r}")
    for lesson in lessons:
        identifiers = [str(exercise["number"]) for exercise in lesson["exercises"]]
        duplicated = sorted({
            identifier
            for identifier in identifiers
            if identifiers.count(identifier) > 1
        })
        if duplicated:
            errors.append(f"{lesson['title']}: 内部题目标识重复: {duplicated}")
    if exercise_numbering == "lesson":
        for lesson in lessons:
            errors += _audit_number_sequence(
                _numeric_source_numbers(lesson["exercises"]),
                f"{lesson['title']}: ",
            )
    if exercise_numbering == "lesson-group":
        for lesson in lessons:
            groups: dict[str, list[dict]] = {}
            for exercise in lesson["exercises"]:
                groups.setdefault(exercise.get("group_id", "g0"), []).append(exercise)
            for group_id, exercises in groups.items():
                group = exercises[0].get("group") or "未命名栏目"
                errors += _audit_number_sequence(
                    _numeric_source_numbers(exercises),
                    f"{lesson['title']}/{group}({group_id}): ",
                )
    nums = [
        number
        for lesson in lessons
        for number in _numeric_source_numbers(lesson["exercises"])
    ]
    seq = sorted(nums)
    if exercise_numbering == "book":
        if len(seq) != len(set(seq)):
            dup = sorted({n for n in seq if seq.count(n) > 1})
            errors.append(f"题号重复: {dup}")
        # 缺号是全书级判断：窗口的头尾本来就把号列切断了，窄读时不能当缺号报。
        for first_page, last_page in (
                [] if scoped else _page_segments({b["page"] for b in stream})):
            segment_nums = sorted(
                int(number)
                for lesson in lessons
                for exercise in lesson["exercises"]
                if (number := _source_number(exercise)) is not None
                and number.isdigit()
                and any(
                    (position := _block_position(ref)) is not None
                    and first_page <= position // 10_000 <= last_page
                    for ref in exercise.get("pages", [])
                )
            )
            gaps = [
                n for n in range(segment_nums[0], segment_nums[-1])
                if n not in set(segment_nums)
            ] if segment_nums else []
            if gaps:
                errors.append(
                    f"题号缺号（页段 {first_page}-{last_page}）: {gaps}（可能漏页或漏题）")

    fignums = sorted({int(n) for b in stream if b["kind"] == "fig"
                      for n in FIGREF.findall(b.get("label") or "")})
    for first_page, last_page in (
            [] if scoped else _page_segments({b["page"] for b in stream})):
        segment_fignums = sorted({
            int(n)
            for b in stream
            if b["kind"] == "fig" and first_page <= b["page"] <= last_page
            for n in FIGREF.findall(b.get("label") or "")
        })
        fgaps = [
            n for n in range(segment_fignums[0], segment_fignums[-1])
            if n not in set(segment_fignums)
        ] if segment_fignums else []
        if fgaps:
            errors.append(
                f"图号缺号（页段 {first_page}-{last_page}）: {fgaps}（可能漏裁）")

    for lesson in lessons:
        exercise_figure_ids = [
            figure["id"]
            for exercise in lesson["exercises"]
            for figure in exercise.get("figures", [])
        ]
        duplicated = sorted({
            figure_id
            for figure_id in exercise_figure_ids
            if exercise_figure_ids.count(figure_id) > 1
        })
        if duplicated:
            errors.append(f"{lesson['title']}: 练习区重复展示插图 {duplicated}")

        real_prose_refs = {
            n
            for block in lesson["prose"]
            if block["kind"] not in ("fig", "cap")
            for n in FIGREF.findall(B.text_of(block))
        }
        exercise_refs = {
            n
            for exercise in lesson["exercises"]
            for n in FIGREF.findall(exercise["text"])
        }
        leaked = []
        for block in lesson["prose"]:
            if block["kind"] not in ("fig", "cap"):
                continue
            label_text = " ".join(filter(None, (block.get("label"), B.text_of(block))))
            nums = set(FIGREF.findall(label_text))
            if nums and nums <= exercise_refs and not (nums & real_prose_refs):
                leaked.append(block.get("id") or block.get("label") or block["ref"])
        if leaked:
            errors.append(f"{lesson['title']}: 练习专用插图泄漏进正文 {leaked}")

    # 拼完整之后再校验公式——跨页残片在 cap1 是配不平的，义务推到了这里
    items = []
    for li, l in enumerate(lessons):
        for b in l["prose"]:
            items.append({"id": f"{l['title']}/{b['ref']}", "text": B.text_of(b)})
        for e in l["exercises"]:
            items.append({"id": f"{l['title']}/第{e['number']}题", "text": e["text"]})
    m_err, m_warn = mathcheck.collect_and_check(items, lambda x: [("text", x["text"])])
    errors += m_err

    open_tail = [b["ref"] for b in stream if b.get("open")]
    if open_tail:
        warns.append(f"仍有 {len(open_tail)} 个块标着 open 没接上（书还没抽完是正常的）: "
                     + ", ".join(open_tail[:5]))
    exercise_count = sum(len(lesson["exercises"]) for lesson in lessons)
    return {"errors": errors, "warnings": warns,
            "exercise_numbering": exercise_numbering, "exercise_range":
            [seq[0], seq[-1]] if seq else None, "exercise_count": exercise_count,
            "figure_numbers": fignums, "katex_warnings": m_warn}


def _toc_cards(toc: dict) -> list[dict]:
    """展开目录中所有可发布卡片，包括无印刷编号的练习卡。"""
    cards = []
    for content in toc.get("contents", []):
        if content.get("kind") != "chapter":
            cards.append(content)
        for section in content.get("lessons", []):
            topics = section.get("topics") or []
            has_numbered_topics = any(
                topic.get("printedNumber") is not None
                for topic in topics
            )
            if not topics or not has_numbered_topics:
                cards.append(section)
            cards.extend(topics)
    return cards


def _card_printed_number(card: dict) -> object:
    if card.get("printedNumber") is not None:
        return card["printedNumber"]
    source = card.get("source", {})
    if source.get("printedSection") is not None:
        return source["printedSection"]
    named = SEC_NUM.fullmatch(source.get("printedName", "").strip())
    return named.group(1) if named else None


def check_toc(lessons: list[dict], toc_path: Path, book_id: str,
              extracted_printed_pages: set[int] | None = None) -> list[str]:
    """TOC 是外部真源，做两件事：核对覆盖，并把小节钉到目录的**卡片 id** 上。

    app 的目录就是这份 TOC，一张「卡片」正是书里的一个小节（`math5-c1-s1-n1` = 子集），
    可用性按 id 查库。所以这里认领 id 不是锦上添花——不认领，抽出来的课就没有地址。
    印刷号和起始印刷页都对得上才算认领；printedName 还须标题严格一致，不猜。
    """
    toc = json.loads(toc_path.read_text(encoding="utf-8"))
    cards = _toc_cards(toc)
    warn = []
    valid_cards = []
    for card in cards:
        source = card.get("source", {})
        named = SEC_NUM.fullmatch(source.get("printedName", "").strip())
        if named and (
            named.group(2).strip() != card.get("title")
            or any(
                number is not None and str(number) != named.group(1)
                for number in (card.get("printedNumber"), source.get("printedSection"))
            )
        ):
            warn.append(f"TOC 卡片 {card['id']} 的 printedName 与编号或标题不一致，未认领")
            continue
        valid_cards.append(card)
    numbered_cards = [
        card for card in valid_cards if _card_printed_number(card) is not None
    ]
    unnumbered_cards = [
        card for card in valid_cards if _card_printed_number(card) is None
    ]
    for l in lessons:
        if l["number"]:
            by_num = [
                card
                for card in numbered_cards
                if str(_card_printed_number(card)) == l["number"]
            ]
            hit = [
                t for t in by_num
                if t["page"] == l["start_printed"]
                and (
                    not SEC_NUM.fullmatch(t.get("source", {}).get("printedName", "").strip())
                    or t["title"] == l["title"]
                )
            ]
        else:
            by_num = []
            by_page = [
                card for card in unnumbered_cards
                if card["page"] == l["start_printed"]
            ]
            by_title = [card for card in by_page if card.get("title") == l["title"]]
            hit = by_title or by_page
        if len(hit) == 1:
            l["card_id"] = hit[0]["id"]
            l["toc_title"] = hit[0]["title"]
        elif len(hit) > 1:
            warn.append(
                f"小节「{l['number'] or ''} {l['title']}」的印刷页 {l['start_printed']} "
                f"对应多个目录卡片 {[card['id'] for card in hit]}，未认领卡片 id")
        elif by_num:
            warn.append(
                f"小节「{l['number']}. {l['title']}」与 TOC 页码/印刷名称不一致，"
                f"目录是 {[(t['page'], t['title']) for t in by_num]}，"
                f"抽出来的是 {l['start_printed']}，未认领卡片 id")
        elif l["number"]:
            warn.append(f"小节「{l['number']}. {l['title']}」在 TOC 里找不到对应条目")

    covered = {l.get("card_id") for l in lessons if l.get("card_id")}
    pages = extracted_printed_pages or {
        l["start_printed"] for l in lessons if l["start_printed"]
    }
    segments = _page_segments(pages)
    if segments:
        missing = [
            (
                f"{card['printedNumber']}. {card['title']}（印刷页 {card['page']}）"
                if card.get("printedNumber") is not None
                else f"{card['title']}（印刷页 {card['page']}）"
            )
            for card in cards
            if any(lo <= card["page"] <= hi for lo, hi in segments)
            and card["id"] not in covered
        ]
        if missing:
            warn.append(f"TOC 里这些小节落在已抽范围内却没装订出来: {'; '.join(missing)}")
    return warn


def _toc_nodes(toc: dict) -> list[dict]:
    """目录里每一个带 id 的层级条目——章、节、编号单元，不筛可发布性。"""
    nodes = []
    for content in toc.get("contents", []):
        nodes.append(content)
        for section in content.get("lessons", []) or []:
            nodes.append(section)
            nodes.extend(section.get("topics") or [])
    return [node for node in nodes if node.get("id")]


def check_card_closure(
    lessons: list[dict], toc_path: Path, extracted_printed_pages: set[int],
) -> list[dict]:
    """哪些卡片的末页没有被下一张卡片收口——连续三课漏题就是漏了这条检查。

    小节边界常落在印刷页中间：TOC 说这张卡起于印刷页 40、下一张起于 43，那么 40–42
    属于这张卡，而**只有把 43 也转写出来**，才知道第 42 页之后没有本卡的内容了。
    43 没转写时，装订照样产出一课、题号连续性照样过（本卡自己的题号没缺），
    页级行数对账也照样全绿——它只看单页。于是一课少几道题是静默的。

    返回每张未收口卡片一条记录，而不是一句话：驱动要按卡片判定本次交付能不能放行。
    """
    toc = json.loads(toc_path.read_text(encoding="utf-8"))
    # 收口边界是**目录里下一个带页码的条目**，不只是可发布卡片：一张卡的后面常常
    # 直接是下一章的章头（3m 的 math3-c1-ex5 之后是 math3-c2，而 c2 的第一张卡片
    # 远在 21 页之后），按卡片找边界会把范围算得太大。
    boundaries = [
        node for node in _toc_nodes(toc) if node.get("page") is not None
    ]
    boundaries.sort(key=lambda node: node["page"])
    cards = [card for card in _toc_cards(toc) if card.get("page") is not None]
    next_page = {}
    for card in cards:
        next_page[card["id"]] = next(
            (
                node for node in boundaries
                if node["page"] > card["page"] and node["id"] != card["id"]
            ),
            None,
        )
    open_cards = []
    for lesson in lessons:
        card_id = lesson.get("card_id")
        if not card_id or card_id not in next_page:
            continue
        following = next_page[card_id]
        if following is None:      # 全书最后一张卡，没有下一张来收口
            continue
        if following["page"] in extracted_printed_pages:
            continue
        own = next(
            (card for card in cards if card["id"] == card_id), {"page": None},
        )
        open_cards.append({
            "card_id": card_id,
            "title": lesson.get("title"),
            "start_printed": own.get("page"),
            "next_card": following["id"],
            "next_printed": following["page"],
            "message": (
                f"{card_id}「{lesson.get('title')}」可能没收完：下一张卡片 "
                f"{following['id']} 起于印刷页 {following['page']}，而这一页还没转写，"
                f"所以印刷页 {own.get('page')}–{following['page'] - 1} 里本卡的内容"
                "有没有被吃完无从判断。把那一页也转写出来（只发布本卡）再交付"
            ),
        })
    return open_cards


def edition_bindings_broken(book: Path, lesson_id: str, new_bytes: bytes) -> list[str]:
    """已发布的哪些 edition 会因为写入这份新 lesson.json 而失去绑定。

    一课的 edition 记着它改写时所依据的 raw lesson.json 的 sha256。而 assemble 是
    全书重算：交付一课也会重算邻课，邻课的字节一变，已发布 edition 的绑定就被静默
    打断，而且要等到以后校验别人没碰过的那一课时才暴露出来。所以写之前先问一句。
    """
    digest = hashlib.sha256(new_bytes).hexdigest()
    broken = []
    for index in sorted((book / "editions").glob(f"*/lessons/{lesson_id}/lesson.json")):
        try:
            recorded = json.loads(index.read_text(encoding="utf-8")).get("source", {}).get("sha256")
        except (OSError, json.JSONDecodeError):
            continue
        if recorded and recorded != digest:
            broken.append(index.parent.parent.parent.name)
    return broken


def printed_page_offset(book: Path) -> int | None:
    """印刷页 → PDF 页的偏移。一册之内恒定（实测 8p=12、7a=6、10c=6、3m=4、9c=7）。"""
    for page_json in sorted(book.glob("pages/*/page.json")):
        meta = json.loads(page_json.read_text(encoding="utf-8")).get("meta", {})
        page, printed = meta.get("page"), meta.get("printed_page")
        if isinstance(page, int) and isinstance(printed, int):
            return page - printed
    return None


def lesson_window(book: Path, card_id: str, toc_path: Path,
                  max_pages: int = PAGE_WINDOW_MAX) -> list[int]:
    """本课占的 PDF 页，加上一页和下一页。只认目录，不扫全书。"""
    cards = [card for card in _toc_cards(json.loads(toc_path.read_text(encoding="utf-8")))
             if isinstance(card.get("page"), int)]
    cards.sort(key=lambda card: card["page"])
    here = next((i for i, card in enumerate(cards) if card.get("id") == card_id), None)
    if here is None:
        raise ValueError(f"目录里没有卡片 {card_id}：{toc_path}")
    start = cards[here]["page"]
    # 下一张卡片起的那一页上半页仍可能是本课的尾巴，所以它也要读进来。
    following = next((card["page"] for card in cards[here + 1:]
                      if card["page"] > start), start)
    offset = printed_page_offset(book)
    if offset is None:
        raise ValueError(f"{book} 下没有一页 page.json 能定印刷页偏移")
    window = list(range(start - 1 + offset, following + 1 + offset + 1))
    if len(window) > max_pages:
        # 章末习题集和全书总复习本身就有二三十页，那不是错。其余情况下这么宽的窗口
        # 意味着偏移算错或目录页码写错，拦住比静悄悄读掉半本书强。
        raise ValueError(
            f"{card_id} 要读 {len(window)} 页（印刷页 {start - 1}–{following + 1}），"
            f"超过上限 {max_pages} 页。先确认页码和目录没写错；这一课确实这么长，"
            f"加 --max-pages {len(window)} 放行")
    return window


def toc_headings(toc: dict) -> dict[str, tuple[str | None, str | None]]:
    """卡片 id → (chapter, section)，照目录的层级算。

    目录的层级就是原书印的层级：`contents` 是「编／部分」，它的 `lessons` 是
    「第N章」，`topics` 是教学条目。所以 chapter 取浅的那层、section 取深的那层
    （实测 9p `chapter='第一编 热现象 分子物理学'` / `section='第一章…'`，
    库里 chapter 与 section 都有值的课全是这个形状）。

    只有层级是书本身的事实，和读了哪几页无关；窗口里看不见章标题也照样算得出。
    """
    headings: dict[str, tuple[str | None, str | None]] = {}

    def put(card: dict, chapter: str | None, section: str | None) -> None:
        if isinstance(card.get("id"), str):
            headings[card["id"]] = (chapter, section)

    for content in toc.get("contents", []):
        outer = content.get("title")
        if content.get("kind") != "chapter":
            # 不挂在任何「编」下面的整册附件（附录、符号表、总复习）自己就是一层。
            put(content, None, None)
        for section in content.get("lessons", []):
            inner = section.get("title")
            # 这一层本身就是一张卡时（原书没给它编号的教学条目，`_toc_cards` 会把它
            # 当课收走），它的标题已经是课名了，再抄进 `section` 只是重复。所以只给
            # chapter——实测 6p 这类课 54 门里 48 门就是 chapter 有值、section 空。
            put(section, outer, None)
            for topic in section.get("topics") or []:
                put(topic, outer, inner)
    return headings


def inherited_headings(
    book: Path, card_id: str, toc: dict | None = None,
) -> tuple[str | None, str | None]:
    """窗口外的 h1/h2 看不见，章节名另外取。

    先认目录：层级是书的事实，一课读哪几页都不改变它，所以这是唯一对新课也成立的
    来源。盘上已有的课和索引只当回退——它们记的是**上次**抽到了什么，一课第一次
    交付时两个都是空的，于是 `concept`（发布器把 chapter·section 拼出来的）就空着
    进了生产库：库里 496 行有 113 行是这么来的。
    """
    if toc is not None:
        chapter, section = toc_headings(toc).get(card_id, (None, None))
        if chapter or section:
            return chapter, section
    existing = book / "lessons" / card_id / "lesson.json"
    if existing.is_file():
        doc = json.loads(existing.read_text(encoding="utf-8"))
        if doc.get("chapter") or doc.get("section"):
            return doc.get("chapter"), doc.get("section")
    index_path = book / "book.json"
    if index_path.is_file():
        for row in json.loads(index_path.read_text(encoding="utf-8")).get("lessons", []):
            if (row.get("card_id") or row.get("id")) == card_id:
                return row.get("chapter"), row.get("section")
    return None, None


def run(
    book: Path,
    toc: Path | None,
    profile: Path,
    strict: bool = True,
    work: Path | None = None,
    exercise_numbering: str = "book",
    allow_rebind: bool = False,
    scope: set[str] | None = None,
    only: str | None = None,
    max_pages: int = PAGE_WINDOW_MAX,
) -> int:
    pages = None
    if only:
        if toc is None:
            print("ERROR: --only 要配 --toc：页码从目录来", file=sys.stderr)
            return 2
        try:
            wanted = set(lesson_window(book, only, toc, max_pages))
        except ValueError as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
        pages = [(page_json, json.loads(page_json.read_text(encoding="utf-8")))
                 for page_json in sorted(book.glob("pages/*/page.json"))
                 if page_json.parent.name.isdigit()
                 and int(page_json.parent.name) in wanted]
        if not pages:
            print(f"ERROR: {only} 的页范围（PDF 页 {min(wanted)}–{max(wanted)}）"
                  "里一页都还没转写", file=sys.stderr)
            return 2
        scope = {only}
        # 前缀不能是 `[assemble]`：那是最后一行完成标记，驱动靠它判断装订真的
        # 跑完了。这行在最前面打，占用它等于让任何中途退出都报成「装订通过」。
        print(f"[window] {only}: 只读 PDF 页 "
              + ", ".join(str(int(pj.parent.name)) for pj, _ in pages)
              + f"（窗口 {min(wanted)}–{max(wanted)}，共 {len(pages)} 页在盘上）")
    stream = load_stream(book, pages)
    if not stream:
        print(f"ERROR: {book}/pages 下没有 page.json", file=sys.stderr)
        return 2

    merged, warn_merge = merge_across_pages(stream)
    lessons = cut_lessons(merged)
    toc_warnings: list[str] = []
    if only:
        # 窗口外的 h1/h2 看不见，章节名从目录的层级取（STEMROBIN-211）。认领卡片 id
        # 必须在筛掉邻课之前做：id 是课的地址，不认领就写不出课。
        chapter, section = inherited_headings(
            book, only, json.loads(toc.read_text(encoding="utf-8")) if toc else None)
        for l in lessons:
            l["chapter"] = l["chapter"] or chapter
            l["section"] = l["section"] or section
        toc_warnings = check_toc(
            lessons, toc, book.name,
            {b["printed_page"] for b in stream if b.get("printed_page") is not None})
        lessons = [l for l in lessons if l.get("card_id") == only]
        if not lessons:
            print(f"ERROR: 窗口里切不出 {only}——目录认领失败。"
                  "印刷页或标题与目录不一致，先核对。", file=sys.stderr)
            for line in toc_warnings:
                print(f"       {line}", file=sys.stderr)
            return 2
    for l in lessons:
        l["prose"], l["exercises"] = split_lesson(l, exercise_numbering)
    figure_errors, warn_fig = claim_figures(lessons, merged)
    report = audit(lessons, merged, profile, exercise_numbering, scoped=bool(only))
    report["errors"] = figure_errors + report["errors"]
    report["warnings"] = warn_merge + warn_fig + toc_warnings + report["warnings"]
    report["unclosed_cards"] = []
    if toc:
        extracted_printed = {
            b["printed_page"] for b in stream if b.get("printed_page") is not None
        }
        if not only:
            report["warnings"] += check_toc(lessons, toc, book.name, extracted_printed)
        # 收口检查在窗口上照样成立，而且必须留着：窗口特意把下一张卡的首页也读进来，
        # 就是为了确认本课的内容没有越过边界。漏掉这条检查连续让三课漏题。
        report["unclosed_cards"] = check_card_closure(
            lessons, toc, extracted_printed,
        )
        report["warnings"] += [
            card["message"] for card in report["unclosed_cards"]
        ]

    # 全书图库：.tmp 页目录里的裁图按原书图号提升，重号即报。
    # 只覆盖本次重建的图，不清空已有图库；这样删掉 .tmp 后重新 assemble 也不会丢图。
    promote_figures(book, work, report["warnings"])

    out = book / "lessons"
    index = []
    rebind_blocked: list[tuple[str, list[str]]] = []
    outside_changed: list[str] = []
    for i, l in enumerate(lessons, 1):
        lid = l.get("card_id") or f"{l['number'] or f'x{i}'}-{_slug(l['title'])}"
        d = out / lid
        if not d.resolve().is_relative_to(book.resolve()):
            raise ValueError(f"lesson output redirects its owner: {d}")
        d.mkdir(parents=True, exist_ok=True)
        head = " · ".join(x for x in (l["chapter"], l["section"]) if x)
        pending_lesson_bytes = (json.dumps(
            {"id": lid, "card_id": l.get("card_id"),
             "chapter": l["chapter"], "section": l["section"],
             "number": l["number"], "title": l["title"],
             "printed_title": l["printed_title"], "start_page": l["start_page"],
             "start_printed": l["start_printed"],
             "figures": l["figures"], "exercise_count": len(l["exercises"]),
             "prose": [{"kind": b["kind"], "text": B.text_of(b),
                        "id": b.get("id"), "label": b.get("label"),
                        "printed_page": b.get("printed_page"),
                        "source_refs": b.get("spans") or [b["ref"]]}
                       for b in l["prose"]]},
            ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        rebound = edition_bindings_broken(book, lid, pending_lesson_bytes)
        frozen = bool(rebound) and not allow_rebind
        # 本次交付只认这几门课。别的课照算（课边界、题号、图号都要整本才算得出来），
        # 但算出来跟盘上不一样就不写、报出来——交付一门课不该顺手改另一门。
        out_of_scope = scope is not None and lid not in scope
        if out_of_scope:
            existing = (d / "lesson.json").read_bytes() if (d / "lesson.json").is_file() else None
            if existing != pending_lesson_bytes:
                # 不写，但这不算本次交付的过错：交付一门课的人管不了另一门课为什么会变。
                # 所以记成警告，不要走 rebind 那条 error ——否则门禁永远红着，
                # 跑的人就学会了无视它。
                frozen = True
                rebound = []
                outside_changed.append(lid)
        md = [f"# {l['printed_title'] or l['title']}", ""]
        if head:
            md += [f"> {head}", ""]
        for b in l["prose"]:
            if b["kind"] == "fig":
                md += [f"![{b.get('label') or ''}](../../figures/{b['id']}.svg)", ""]
            elif b["kind"] == "cap":
                md += [f"*{B.text_of(b)}*", ""]
            else:
                md += [B.text_of(b), ""]
        if not frozen:
            write_if_changed(
                d / "lesson.md",
                ("\n".join(md).rstrip() + "\n").encode("utf-8"),
                root=book,
            )
        exercises_document = {
            "lesson": lid,
            "count": len(l["exercises"]),
            "exercises": l["exercises"],
        }
        previous_path = d / "exercises.json"
        previous = json.loads(previous_path.read_bytes()) if previous_path.is_file() else None
        if not frozen and (
            previous is None or not can_reuse_exercises(previous, exercises_document)
        ):
            write_if_changed(
                d / "exercises.json",
                (json.dumps(exercises_document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"),
                root=book,
            )
        if frozen:
            if rebound:
                rebind_blocked.append((lid, rebound))
        else:
            write_if_changed(d / "lesson.json", pending_lesson_bytes, root=book)
        index.append({"id": lid, "card_id": l.get("card_id"),
                      "title": l["title"], "number": l["number"],
                      "chapter": l["chapter"], "section": l["section"],
                      "start_printed": l["start_printed"],
                      "prose_blocks": len(l["prose"]),
                      "exercises": len(l["exercises"]), "figures": len(l["figures"])})

    for lesson_id, editions in rebind_blocked:
        report["errors"].append(
            f"{lesson_id}: 重算出的 lesson.json 与已发布 edition 记录的 source.sha256 不符"
            f"（{', '.join(editions)}）；已保留该课全部原文件（lesson.json / lesson.md / "
            "exercises.json）、未写入。若本次交付本不该动这一课，"
            "先查清它为什么变了；确实要重新改写它，加 --allow-rebind 重跑"
        )

    if scope:
        # 打错 id 的后果是这次交付一门课都不写，而且静悄悄的。切完才知道这一册
        # 有哪些课，所以这道检查放在这里，不放在命令行预检（新课那时还不存在）。
        missing = sorted(scope - {row["id"] for row in index})
        if missing:
            report["errors"].append(
                "--lesson 点名的课这一册里没有：" + "、".join(missing)
                + "。课 id 打错了，或者这一册的转写还没覆盖到它的页；"
                "照这样跑下去，本次交付一门课都不会写出来"
            )

    if outside_changed:
        report["warnings"].append(
            f"本次交付之外有 {len(outside_changed)} 门课重算后与盘上不符，已原样保留、未写入："
            + "、".join(outside_changed)
            + "。要一起改写就把它们加进 --lesson"
        )

    document = {"book": book.name, "pages": len({b["page"] for b in stream}),
                "exercise_numbering": exercise_numbering,
                "lessons": index, "audit": report}
    if only:
        # 窄读只看见一门课。索引要并进去，不能用这一门把整册的索引覆盖掉。
        report["scope"] = [only]
        report["read_pages"] = sorted({b["page"] for b in stream})
        previous = (json.loads((book / "book.json").read_text(encoding="utf-8"))
                    if (book / "book.json").is_file() else {})
        rows = list(previous.get("lessons", []))
        at = next((i for i, row in enumerate(rows)
                   if (row.get("card_id") or row.get("id")) == only), None)
        if at is None:
            # 同一印刷页上常有两门课（上半页一门、下半页一门）。不能按页重排——
            # 页码分不出先后，一排就把阅读顺序打乱了。只插在该去的位置上。
            start = index[0].get("start_printed")
            at = next(
                (i for i, row in enumerate(rows)
                 if start is not None
                 and row.get("start_printed") is not None
                 and row["start_printed"] > start),
                len(rows))
            rows[at:at] = index
        else:
            rows[at:at + 1] = index
        document["lessons"] = rows
        document["pages"] = previous.get("pages") or document["pages"]
        # 窄读只看见一个窗口，它的对账说不了整册的话。整册那份记录（还有哪些卡片
        # 没收口、全书多少道题）留着，别让一次交付一课把它抹掉。
        document["scoped_audit"] = report
        if previous.get("audit"):
            document["audit"] = previous["audit"]
    write_if_changed(book / "book.json", (json.dumps(
        document, ensure_ascii=False, indent=2) + "\n").encode("utf-8"), root=book)

    print(f"[assemble] {book.name}: {len({b['page'] for b in stream})} 页 → "
          f"{len(lessons)} 个小节, {report['exercise_count']} 道题, "
          f"{len(report['figure_numbers'])} 张编号插图")
    for it in index:
        print(f"    {it['id']:<24} 印刷页 {it['start_printed'] or '?':>3}  "
              f"正文 {it['prose_blocks']:>2} 块  题 {it['exercises']:>2} 道  "
              f"图 {it['figures']} 张")
    for w in report["warnings"]:
        print(f"  ⚠ {w}")
    if report["errors"]:
        print(f"  ✗ 失败 {len(report['errors'])} 项:")
        for e in report["errors"]:
            print(f"    - {e}")
        return 1 if strict else 0
    numbering_label = {
        "book": "全书题号",
        "lesson": "课内题号",
        "lesson-group": "课内分栏目题号",
    }.get(exercise_numbering, "题号")
    print(f"  ✓ 通过 {numbering_label}连续 + 图号连续 + 引用齐全 + 公式")
    return 0
