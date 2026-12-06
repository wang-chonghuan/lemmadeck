#!/usr/bin/env python
"""ld-s10y-lesson —— 扫描教材 PDF → 按小节成课、按题成件。

    p2c.py prepare   --book 5m --page 15      # 在 .tmp 渲染整页 + 坐标网格图
    #  ↓ 视觉环节：读 .tmp 里的 page.grid.png，写持久 page.md（带类型的块）
    p2c.py finalize  --book 5m --page 15      # 吸附裁图 + 规范化 + 页级体检
    p2c.py assemble  --book 5m                # 跨页装订 → 小节 + 独立编号的题
    p2c.py vectorize --book 5m                # 插图 PNG → SVG（描摹 + 保真自检）
    p2c.py adapt-prepare  --book 5m --edition modern-us-neutral --lesson id
    p2c.py adapt-finalize --book 5m --edition modern-us-neutral --lesson id
    p2c.py render    --book 5m --edition modern-us-neutral [--lesson id]
    p2c.py publish   --book 5m --edition modern-us-neutral --lesson id

机器不猜哪里是图、哪一段是第几题——那是模型看图的活；
模型也不量像素、不做跨页拼接、不做全书对账——那是机器的活。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import blocks as B
import layout
import mathcheck
import normalize as nz
from PIL import Image

SKILL = Path(__file__).resolve().parent.parent
TOOLS = SKILL / "tools"
REPO = Path(__file__).resolve().parents[4]
DEFAULT_ROOT = Path("ssot-resources/soviet10year-textbooks/artifacts")
DEFAULT_BOOKS = Path("ssot-resources/soviet10year-textbooks/sources")
DEFAULT_WORK = Path(".tmp/ld-s10y-lesson")
DEFAULT_PROFILE = SKILL / "profiles" / "soviet-cn.json"

ENUM_LINE = re.compile(r"^\s*(?:\d+\.\s*)?([A-Za-z\u0400-\u04ff])\s*[)）]", re.M)


def _dump(p: Path, o) -> None:
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(o, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _book_dir(a) -> Path:
    return Path(a.root) / a.book


def _page_dir(a, page: int) -> Path:
    return _book_dir(a) / "pages" / f"{page:04d}"


def _work_page_dir(a, page: int) -> Path:
    return Path(a.work) / a.book / "pages" / f"{page:04d}"


def _source_manifest(a) -> tuple[Path, dict] | None:
    path = Path(a.books) / "manifest.json"
    if not path.is_file():
        return None
    try:
        return path, json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise SystemExit(f"ERROR: source manifest 不是有效 JSON: {path}: {error}")


def _catalog_config(a) -> dict:
    loaded = _source_manifest(a)
    if loaded is None:
        return {}
    _, manifest = loaded
    return next(
        (
            catalog
            for catalog in manifest.get("catalogs", [])
            if catalog.get("book") == a.book
        ),
        {},
    )


def _manifest_path(manifest_path: Path, value: str) -> Path:
    path = Path(value)
    if path.is_absolute():
        return path
    candidates = (REPO / path, manifest_path.parent / path)
    return next((candidate for candidate in candidates if candidate.exists()), candidates[-1])


def _find_pdf(a) -> Path:
    if getattr(a, "pdf", None):
        return Path(a.pdf)
    loaded = _source_manifest(a)
    if loaded is not None:
        manifest_path, manifest = loaded
        catalog = next(
            (
                item
                for item in manifest.get("catalogs", [])
                if item.get("book") == a.book
            ),
            None,
        )
        if catalog is not None:
            source_id = catalog.get("sourcePdf")
            if not source_id:
                raise SystemExit(f"ERROR: {a.book!r} 没有可用的 sourcePdf")
            record = next(
                (
                    item
                    for item in manifest.get("pdfs", [])
                    if item.get("book") == source_id
                ),
                None,
            )
            if record is None:
                raise SystemExit(
                    f"ERROR: {a.book!r} 的 sourcePdf {source_id!r} 未在 manifest.pdfs 声明"
                )
            pdf_root = _manifest_path(manifest_path, manifest.get("pdfRoot", ""))
            pdf = pdf_root / record.get("file", "")
            if not pdf.is_file():
                raise SystemExit(f"ERROR: source manifest 指向的 PDF 不存在: {pdf}")
            return pdf
    books = Path(a.books)
    pattern = f"{a.series}/*.pdf" if getattr(a, "series", None) else "*/*.pdf"
    hits = sorted(p for p in books.glob(pattern)
                  if p.stem == a.book or p.stem.startswith(a.book + " "))
    if not hits:
        raise SystemExit(f"ERROR: {books}/{pattern} 里找不到书名以 {a.book!r} 开头的 PDF")
    if len(hits) > 1:
        raise SystemExit(f"ERROR: {a.book!r} 匹配到多本，用 --series 指明: "
                         + ", ".join(f"{p.parent.name}/{p.name}" for p in hits))
    return hits[0]


def _reusable_figure_geometry(
    meta: dict,
    prior_audit: dict,
    figure_id: str,
    requested_box: list[int],
    render_sha256: str,
) -> tuple[list[int], dict] | None:
    if not meta.get("provenance", {}).get("normalized"):
        return None
    if meta.get("render", {}).get("sha256") != render_sha256:
        return None

    for figure in prior_audit.get("figures", []):
        if figure.get("id") != figure_id or figure.get("box") != requested_box:
            continue
        info = {
            key: value
            for key, value in figure.items()
            if key not in {"id", "label", "box"}
        }
        return list(requested_box), info
    return None


TEMPLATE = """---
{meta}
---

<!-- 照着 page.grid.png 写。块头声明这一块是什么，块体里**一行 = 印刷一行**：

  <!-- h1 --> 章  <!-- h2 --> §  <!-- h3 --> 小节标题
  <!-- p -->  正文段
  <!-- exhead --> 习题栏标题（复习题/家庭作业题）
  <!-- ex 20 --> 第 20 题（原书题号）
  <!-- fig 图 7 box 790,1640,490,250 -->  插图/表格，框照网格估，收口会吸附
  <!-- cap 图 7 --> 印刷出来的图题行     <!-- foot --> 页码

块头可加 cont（承接上页同一对象）/ open（延续到下页），跨页装订全靠这两个标记。
一条公式被印刷从中间切开时：公式写完整，断点处写 ↵。
确认的数学印刷错误仍照抄，并在 frontmatter 的 errata 中登记
{{"id":"pNNNN-math-1","block":"pNNNN#K","original":"$原式$","reason":"核验说明"}}。
删掉本条注释。 -->
"""


def _validate_page_errata(meta: dict, blocks: list[dict], page: int) -> list[str]:
    records = meta.get("errata", [])
    if not isinstance(records, list):
        return ["errata 必须是数组"]
    errors = []
    seen = set()
    by_ref = {
        f"p{page:04d}#{index + 1}": block
        for index, block in enumerate(blocks)
    }
    for index, record in enumerate(records):
        label = f"errata[{index}]"
        if not isinstance(record, dict):
            errors.append(f"{label} 必须是对象")
            continue
        erratum_id = record.get("id")
        block_ref = record.get("block")
        original = record.get("original")
        reason = record.get("reason")
        if not isinstance(erratum_id, str) or not erratum_id.strip():
            errors.append(f"{label}.id 不能为空")
        elif erratum_id in seen:
            errors.append(f"{label}.id={erratum_id!r} 重复")
        else:
            seen.add(erratum_id)
        if block_ref not in by_ref:
            errors.append(f"{label}.block 必须指向本页现有块")
            continue
        if not isinstance(original, str) or not original.strip():
            errors.append(f"{label}.original 不能为空")
        elif original not in B.text_of(by_ref[block_ref]):
            errors.append(f"{label}.original 不在 {block_ref} 的忠实转写中")
        if not isinstance(reason, str) or not reason.strip():
            errors.append(f"{label}.reason 不能为空")
    return errors


# ---------------------------------------------------------------- cap1 备料
def cmd_prepare(a) -> int:
    pdf = _find_pdf(a)
    pdir = _work_page_dir(a, a.page)
    pdir.mkdir(parents=True, exist_ok=True)

    png = layout.render_page(pdf, a.page, pdir / "page.png", dpi=a.dpi)
    layout.grid_overlay(png, pdir / "page.grid.png")
    img = Image.open(png)
    ink = layout.ink_mask(img)
    cols = ink.any(axis=0).nonzero()[0]
    content_w = int(cols[-1] - cols[0] + 1) if cols.size else img.width
    bands = layout.line_bands(ink, content_w)

    profile = json.loads(DEFAULT_PROFILE.read_text(encoding="utf-8"))
    meta = {
        "schema": "ld-s10y-lesson/page@3", "book": a.book, "page": a.page,
        "printed_page": None,
        "source": {"pdf": pdf.name, "pdf_sha256": layout.sha256_file(pdf),
                   "pdf_page": a.page},
        "render": {"dpi": a.dpi, "w": img.width, "h": img.height,
                   "sha256": layout.sha256_file(png)},
        "profile": {"id": profile["id"], "sha256": layout.sha256_file(DEFAULT_PROFILE)},
        "notes": [],
        "errata": [],
    }
    # 候选裁图区域：机器提框，模型只认领编号（STEMROBIN-192）
    regions = layout.candidate_regions(ink, content_w)
    layout.region_overlay(png, pdir / "page.regions.png", regions)
    _dump(pdir / "layout.json", {"w": img.width, "h": img.height,
                                 "content_width": content_w,
                                 "line_bands": [[int(x), int(y)] for x, y in bands],
                                 "candidate_regions": regions})
    if not (pdir / "page.template.md").exists() or a.force:
        (pdir / "page.template.md").write_text(
            TEMPLATE.format(meta=json.dumps(meta, ensure_ascii=False, indent=2)),
            encoding="utf-8")
    print(f"[prepare] {a.book} p{a.page:04d} -> {pdir}")
    print(f"  {img.width}x{img.height} @{a.dpi}dpi  印刷行 {len(bands)} 行"
          f"  读图用 page.grid.png（网格 {layout.GRID}px）")
    print(f"  候选裁图区域 {len(regions)} 个（看 page.regions.png，块头写 region <id>）:")
    for region in regions:
        print(f"    {region['id']}: box {region['box']}"
              f"  连通域 {region['components']}  跨印刷行 {region['printed_rows']}")
    print(f"  按模板写入持久文件 {_page_dir(a, a.page) / 'page.md'}")
    return 0


# ---------------------------------------------------------------- cap1 收口
def cmd_finalize(a) -> int:
    pdir = _page_dir(a, a.page)
    work = _work_page_dir(a, a.page)
    md_path = pdir / "page.md"
    if not md_path.exists():
        print(f"ERROR: 缺少 {md_path}（视觉转写尚未产出）", file=sys.stderr)
        return 2

    meta, blks = B.parse(md_path.read_text(encoding="utf-8"))
    profile = nz.load_profile(DEFAULT_PROFILE)
    render_path = work / "page.png"
    if not render_path.exists():
        print(f"ERROR: 缺少 {render_path}（先运行 prepare；.tmp 可随时重建）", file=sys.stderr)
        return 2
    img = Image.open(render_path)
    ink = layout.ink_mask(img)
    render_sha256 = layout.sha256_file(render_path)
    audit_path = pdir / "audit.json"
    prior_audit = {}
    if audit_path.exists():
        try:
            prior_audit = json.loads(audit_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            prior_audit = {}
    errors: list[str] = []

    # 候选裁图区域（STEMROBIN-192）：块头写 `region r3`，这里按 id 取回 prepare 算好的
    # 精确框。候选框本来就贴着连通域，不再吸附一次——重复 finalize 几何因此稳定。
    layout_path = work / "layout.json"
    candidates: dict[str, list[int]] = {}
    if layout_path.exists():
        try:
            candidates = {
                region["id"]: region["box"]
                for region in json.loads(
                    layout_path.read_text(encoding="utf-8")
                ).get("candidate_regions", [])
            }
        except (json.JSONDecodeError, OSError, KeyError, TypeError):
            candidates = {}

    def _claimed_box(block: dict) -> tuple[list[int] | None, str | None]:
        claimed = block.get("regions") or []
        boxes, unknown = [], []
        for region_id in claimed:
            if region_id in candidates:
                boxes.append(candidates[region_id])
            else:
                unknown.append(region_id)
        if unknown:
            return None, (
                f"region {'+'.join(unknown)} 不在本页候选里"
                f"（可用: {', '.join(sorted(candidates)) or '无'}；"
                "先跑 prepare，或改用 box）"
            )
        x0 = min(box[0] for box in boxes)
        y0 = min(box[1] for box in boxes)
        x1 = max(box[0] + box[2] for box in boxes)
        y1 = max(box[1] + box[3] for box in boxes)
        return [x0, y0, x1 - x0, y1 - y0], None

    # 1) 插图：粗框吸附到真实墨迹再裁；文件名用原书图号，跨页唯一
    figs, seq = [], 0
    for b in blks:
        if b["kind"] != "fig":
            continue
        seq += 1
        resolved_from_region = False
        if not b.get("box") and b.get("regions"):
            box_from_region, region_error = _claimed_box(b)
            if region_error:
                errors.append(f"fig {b.get('label')}: {region_error}")
                continue
            b["box"] = box_from_region
            resolved_from_region = True
        if not b.get("box"):
            errors.append(
                f"fig {b.get('label')}: 缺 box 或 region"
                "（看 page.regions.png 认领候选区域）"
            )
            continue
        b["id"] = B.fig_id(b.get("label"), a.page, seq)
        reused = _reusable_figure_geometry(
            meta, prior_audit, b["id"], b["box"], render_sha256
        )
        if reused is not None:
            box, info = reused
        elif resolved_from_region:
            # 候选框已经贴着连通域；再吸附一次没有收益，只会引入几何漂移
            box = b["box"]
            _, info = layout.snap(ink, b["box"])
            info = {**info, "from": "region " + "+".join(b["regions"])}
        else:
            box, info = layout.snap(ink, b["box"])
        b["box"] = box
        layout.crop(render_path, box, work / "figures" / f"{b['id']}.png")
        figs.append({"id": b["id"], "label": b.get("label"), "box": box, **info})
        if info.get("components", 0) == 0:
            errors.append(f"{b['id']}: 粗框里没有完整连通域，框可能给错了")
    for i in range(len(figs)):
        for j in range(i + 1, len(figs)):
            (x1, y1, w1, h1), (x2, y2, w2, h2) = figs[i]["box"], figs[j]["box"]
            if x1 < x2 + w2 and x2 < x1 + w1 and y1 < y2 + h2 and y2 < y1 + h1:
                errors.append(f"{figs[i]['id']} 与 {figs[j]['id']} 框重叠，"
                              "同一块墨迹会被裁两次")
    keep = {f"{f['id']}.png" for f in figs}
    for stale in (work / "figures").glob("*.png"):
        if stale.name not in keep:
            stale.unlink()

    # 2) 行数对账：挖掉插图后的印刷行数 == 块体行数。页级唯一的完整性硬证据。
    masked = ink.copy()
    for f in figs:
        x, y, w, h = f["box"]
        masked[max(0, y):y + h, max(0, x):x + w] = False
    cols = ink.any(axis=0).nonzero()[0]
    content_w = int(cols[-1] - cols[0] + 1) if cols.size else img.width
    want = len(layout.line_bands(masked, content_w))
    got = B.printed_lines(blks)
    if want != got:
        errors.append(f"行数对不上：印刷 {want} 行，块体 {got} 行"
                      "（块体一行 = 印刷一行；公式跨行用 ↵ 标断点）")

    # 3) 规范化 + 字符 + 公式 + 小问标号
    applied = []
    for b in blks:
        for i, ln in enumerate(b["lines"]):
            new, ch = nz.normalize_text(ln, profile)
            if new != ln:
                b["lines"][i] = new
                applied.append({"kind": b["kind"], "rules": sorted({c["rule"] for c in ch})})

    unknown, texts = [], []
    for n, b in enumerate(blks):
        t = B.text_of(b, join="")
        if not t and b["kind"] in B.KINDS_TEXT:
            errors.append(f"块 #{n+1} ({b['kind']}) 是空的")
        texts.append({"id": f"{b['kind']}#{n+1}", "text": t})
        for bad in nz.check_charset(t, profile):
            unknown.append({**bad, "block": f"{b['kind']}#{n+1}"})
    if unknown:
        errors.append("白名单外字符 %d 处: %s" % (
            len(unknown), ", ".join(f"{u['char']}({u['codepoint']})" for u in unknown[:8])))

    join_defects = B.join_defects(blks)
    errors += join_defects
    join_warnings = B.join_warnings(blks)

    m_err, m_warn = mathcheck.collect_and_check(texts, lambda x: [("text", x["text"])])
    # 跨页残片的公式配不平是必然的，校验义务推给 assemble（那时才有完整公式）
    open_ids = {f"{b['kind']}#{i+1}" for i, b in enumerate(blks) if b["open"] or b["cont"]}
    for e in m_err:
        if e.split(".")[0] in open_ids and "花括号" in e or e.split(".")[0] in open_ids and "配对" in e:
            continue
        errors.append(e)

    for i, b in enumerate(blks):
        if profile.get("enum_marker_script") != "cyrillic":
            break
        for key in ENUM_LINE.findall(B.text_of(b, join="\n")):
            if nz.enum_key_script(key) not in ("cyrillic", "numeric"):
                errors.append(f"{b['kind']}#{i+1}: 小问标号 {key!r} 不是西里尔")

    errors += _validate_page_errata(meta, blks, a.page)

    if meta.get("printed_page") is None:
        errors.append("printed_page 未填（页码承载溯源，不能空）")

    pdf = _find_pdf(a)
    meta |= {
        "schema": "ld-s10y-lesson/page@3", "book": a.book, "page": a.page,
        "source": {"pdf": pdf.name, "pdf_sha256": layout.sha256_file(pdf),
                   "pdf_page": a.page},
        "render": {"dpi": meta.get("render", {}).get("dpi", 300),
                   "w": img.width, "h": img.height,
                   "sha256": render_sha256},
        "profile": {"id": profile["id"], "sha256": layout.sha256_file(DEFAULT_PROFILE)},
        "printed_lines": got, "figures": [{"id": f["id"], "label": f["label"],
                                           "box": f["box"]} for f in figs],
        "provenance": {"cap": "1", "normalized": True},
    }
    md_path.write_text(B.dump(meta, blks, a.page), encoding="utf-8")
    _dump(pdir / "page.json", {"meta": meta, "blocks": blks})
    _dump(pdir / "audit.json", {"page": a.page, "lines_printed": want, "lines_md": got,
                                "figures": figs, "normalizations": applied,
                                "unknown_chars": unknown, "join_defects": join_defects,
                                "join_warnings": join_warnings,
                                "katex_warnings": m_warn,
                                "errata": len(meta.get("errata", [])),
                                "errors": errors})

    print(f"[finalize] {a.book} p{a.page:04d}: {len(blks)} 块 / {got} 行"
          f"（印刷 {want}）, 插图 {len(figs)} 张, 规范化 {len(applied)} 处")
    for f in figs:
        print(f"    {f['id']}({f['label']}) → {f['box']}")
    for w in join_warnings:
        print(f"  ⚠ {w}")
    if errors:
        print(f"  ✗ 失败 {len(errors)} 项:")
        for e in errors:
            print(f"    - {e}")
        return 1
    print("  ✓ 通过 行数对账 + 白名单 + 公式 + 行尾拼接")
    return 0


def _exercise_numbering(a) -> str:
    """本书题号怎么编——取自 source manifest。

    十七本已编目的书里有十三本没声明它，所以全书默认保留；但这个没声明的值决定
    assemble 是按全书还是按课检查题号连续性，选错了就会把一课自己的编号报成重号，
    而且报在别的课上。所以宁可每次说清楚按哪个值在跑。
    """
    catalog = _catalog_config(a)
    declared = catalog.get("exerciseNumbering")
    if declared is None:
        print(f"  ⚠ source manifest 未声明 {a.book} 的 exerciseNumbering，按 'book'（全书题号）处理；"
              "若本书题号按课重排，在 manifest 里写明 'lesson' 或 'lesson-group'")
        return "book"
    return declared


# ---------------------------------------------------------------- cap2 装订
def cmd_assemble(a) -> int:
    import assemble
    catalog = _catalog_config(a)
    return assemble.run(_book_dir(a), Path(a.toc) if a.toc else None,
                        DEFAULT_PROFILE, strict=not a.lenient,
                        work=Path(a.work) / a.book,
                        exercise_numbering=_exercise_numbering(a),
                        allow_rebind=a.allow_rebind,
                        scope=set(a.lesson) if getattr(a, "lesson", None) else None,
                        only=getattr(a, "only", None),
                        max_pages=a.max_pages or assemble.PAGE_WINDOW_MAX)


def cmd_bookctx(a) -> int:
    """生成一册的公共上下文。brief 指向它，单元就不用去翻别的课找先例。"""
    import bookctx
    return bookctx.main(["--book", a.book])


def cmd_window(a) -> int:
    """这一课要读哪几页。prepare/finalize 照这个清单跑，不多读一页。"""
    import assemble
    book = _book_dir(a)
    try:
        window = assemble.lesson_window(book, a.only, Path(a.toc),
                                        a.max_pages or assemble.PAGE_WINDOW_MAX)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    done = {int(d.name) for d in (book / "pages").glob("[0-9]*") if d.name.isdigit()
            and (d / "page.json").is_file()}
    print(" ".join(str(page) for page in window))
    missing = [page for page in window if page not in done]
    print(f"# {a.only}: {len(window)} 页；还没转写 {len(missing)} 页"
          + (f"：{' '.join(str(p) for p in missing)}" if missing else ""),
          file=sys.stderr)
    return 0


def cmd_reindex(a) -> int:
    """Index retained source lessons without rebuilding their approved bytes."""
    book = _book_dir(a)
    rows = []
    for directory in sorted((book / "lessons").iterdir()):
        if not directory.is_dir():
            continue
        lesson = json.loads((directory / "lesson.json").read_text(encoding="utf-8"))
        exercises = json.loads((directory / "exercises.json").read_text(encoding="utf-8"))
        if lesson["id"] != directory.name or exercises["lesson"] != directory.name:
            raise SystemExit(f"ERROR: retained lesson identity mismatch: {directory}")
        rows.append({
            "id": lesson["id"], "card_id": lesson.get("card_id"),
            "title": lesson["title"], "number": lesson["number"],
            "start_printed": lesson["start_printed"],
            "prose_blocks": len(lesson["prose"]),
            "exercises": len(exercises["exercises"]),
            "figures": len(lesson["figures"]),
        })
    if not rows:
        raise SystemExit("ERROR: no retained source lessons to index")
    toc = json.loads(Path(a.toc).read_text(encoding="utf-8"))
    import assemble
    order = {card["id"]: index for index, card in enumerate(assemble._toc_cards(toc))}
    if any(row["id"] not in order for row in rows):
        raise SystemExit("ERROR: retained lesson is absent from TOC")
    rows.sort(key=lambda row: order[row["id"]])
    _dump(book / "book.json", {
        "book": a.book, "pages": len(list((book / "pages").glob("*/page.json"))),
        "exercise_numbering": _exercise_numbering(a),
        "lessons": rows,
        "audit": {"warnings": ["Index rebuilt from retained source snapshots; no new source approval."]},
    })
    print(f"[reindex] {a.book}: {len(rows)} retained lessons")
    return 0


# ---------------------------------------------------------------- cap3 矢量化
def cmd_vectorize(a) -> int:
    import vectorize as V
    work = Path(a.work) / a.book
    pngs = sorted(work.glob("pages/*/figures/*.png"))
    if a.page:
        pngs = [p for p in pngs if f"/{a.page:04d}/" in str(p)]
    ok = fail = 0
    for png in pngs:
        svg = png.with_suffix(".svg")
        r = V.vectorize(png, svg, turdsize=a.turdsize)
        mark = "✓" if r["ok"] else "✗"
        if "mismatch_ratio" in r:
            detail = (
                f"不匹配 {r['mismatch_ratio'] * 100:.3f}%  "
                f"{svg.stat().st_size // 1024}KB"
            )
        else:
            detail = r.get("error", "矢量化失败")
        print(f"  {mark} {png.parent.parent.name}/{png.stem}  {detail}")
        ok, fail = (ok + 1, fail) if r["ok"] else (ok, fail + 1)
    print(f"[vectorize] {ok} 张通过, {fail} 张不匹配超限")
    return 1 if fail else 0


# ---------------------------------------------------------------- cap4 现代 edition
def cmd_adapt(a, command: str) -> int:
    args = [
        sys.executable, str(TOOLS / "edition.py"), command,
        "--book", a.book,
        "--edition", a.edition,
        "--root", a.root,
        "--work", a.work,
    ]
    for lesson in a.lesson or []:
        args += ["--lesson", lesson]
    if command == "prepare" and a.force:
        args.append("--force")
    return subprocess.run(args).returncode


def cmd_adapt_prepare(a) -> int:
    return cmd_adapt(a, "prepare")


def cmd_adapt_finalize(a) -> int:
    return cmd_adapt(a, "finalize")


# ---------------------------------------------------------------- cap5 成品
def cmd_render(a) -> int:
    book = _book_dir(a)
    out = Path(a.work) / "render" / a.book / (a.edition or "source")
    args = ["node", str(TOOLS / "render_lesson.js"), str(book), "--out", str(out)]
    if a.edition:
        args += ["--edition", a.edition]
    for lesson in a.lesson or []:
        args += ["--lesson", lesson]
    return subprocess.run(args).returncode


# ---------------------------------------------------------------- cap6 入库
def cmd_publish(a) -> int:
    args = [
        "node", str(TOOLS / "publish.mjs"), str(_book_dir(a)),
        "--edition", a.edition,
    ]
    for lesson in a.lesson or []:
        args += ["--lesson", lesson]
    if a.dry:
        args.append("--dry")
    args += ["--env", a.env]
    return subprocess.run(args).returncode


# ------------------------------------------- cap8 备料：给外部 agent 的自包含工作目录
BRIEF_ASSETS = SKILL / "references" / "brief"
IMAGE_SKILL = REPO / ".agents" / "skills" / "ld-s10y-image"
DEFAULT_TOC_ROOT = Path("ssot-resources/soviet10year-textbooks/toc")

BRIEF_REFS = (
    ("cap1-转写契约.md", "SKILL.md", (206, 281)),
    ("cap4-现代版契约.md", "SKILL.md", (333, 400)),
    ("edition-text-contract.md", "references/edition-text-contract.md", None),
    ("figure-generation.md", "references/figure-generation.md", None),
    ("production-resume.md", "references/production-resume.md", None),
)
BRIEF_IMAGE_REFS = ("figure-spec.md", "quality-gate.md", "routing.md")


def _toc_path(a) -> Path:
    if getattr(a, "toc", None):
        return Path(a.toc)
    return DEFAULT_TOC_ROOT / a.book / "zh.json"


def _toc_cards(toc: dict) -> list[dict]:
    cards: list[dict] = []
    for chapter in toc.get("contents", []):
        for section in chapter.get("lessons", []):
            topics = section.get("topics") or []
            rows = topics or [section]
            for row in rows:
                cards.append({
                    "id": row.get("id") or section.get("id"),
                    "page": row.get("page"),
                    "title": row.get("title") or section.get("title"),
                    "section": section.get("title"),
                })
    return cards


def _page_meta(md_path: Path) -> dict:
    try:
        meta, _ = B.parse(md_path.read_text(encoding="utf-8"))
        return meta or {}
    except Exception:
        return {}


def _pdf_offset(a) -> int:
    """物理页 - 印刷页。从本书已填 printed_page 的页里取众数。"""
    if getattr(a, "offset", None) is not None:
        return int(a.offset)
    votes: dict[int, int] = {}
    for page_dir in sorted((_book_dir(a) / "pages").glob("[0-9][0-9][0-9][0-9]")):
        printed = _page_meta(page_dir / "page.md").get("printed_page")
        if isinstance(printed, int):
            delta = int(page_dir.name) - printed
            votes[delta] = votes.get(delta, 0) + 1
    if not votes:
        raise SystemExit(
            f"无法推断 {a.book} 的 PDF 偏移：还没有任何已填 printed_page 的页。"
            f"显式传 --offset <物理页减印刷页>")
    return max(votes.items(), key=lambda kv: kv[1])[0]


def _page_is_accepted(a, page: int) -> bool:
    """失败的 finalize 也会写 audit.json，所以文件在不等于这页收口过了。"""
    audit_path = _page_dir(a, page) / "audit.json"
    if not audit_path.exists():
        return False
    try:
        audit = json.loads(audit_path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return False
    return not audit.get("errors") and int(audit.get("lines_md") or 0) > 0


def _heading_is_card(card: dict, heading: str | None) -> bool:
    """块流里的 h3 标题行是不是 TOC 上这张卡片。

    标题行长这样：`27. 力`、`**60. 力和动量**`。卡片 id 末尾带 `-n27`，所以编号
    对得上就够了；没有编号的卡片（提要、补充习题）退回比标题文字。
    """
    if not heading:
        return False
    text = heading.strip().strip("*").strip()
    matched = re.match(r"(\d+)\s*[.．、]\s*(.*)", text)
    number, title = (matched.group(1), matched.group(2).strip()) if matched else (None, text)
    card_number = re.search(r"-n(\d+)$", str(card.get("id") or ""))
    if number and card_number:
        return number == card_number.group(1)
    return bool(card.get("title")) and title == str(card["title"]).strip()


def _gap_orphans(a) -> list[dict]:
    """本册里「接不上、而且跨着未转写页洞」的 cont 块。

    这种块 assemble 只记一条 warning，然后照样把它挂到前面那张还没收口的卡片上
    —— 哪怕中间隔了几十页没转写的书（STEMROBIN-201）。后果是：随便交付本册哪一课，
    `assemble` 重算整册时都会顺手改写另一门不相干的课。派活之前必须先说清楚。
    """
    import assemble as AS
    import blocks as B
    transparent = ("foot", "fig", "cap")
    try:
        stream = AS.load_stream(_book_dir(a))
    except Exception:
        return []
    present = {b["page"] for b in stream}
    out: list[dict] = []
    kept: list[dict] = []
    current = None
    for b in stream:
        if b["kind"] == "h3":
            current = B.text_of(b)
        prev = next((x for x in reversed(kept) if x["kind"] not in transparent), None)
        if b["kind"] in transparent:
            kept.append(dict(b))
            continue
        if b.get("cont"):
            paired = (
                prev is not None and prev.get("open")
                and prev["kind"] == b["kind"]
                and not (b["kind"] == "ex"
                         and prev.get("label") not in (None, b.get("label")))
            )
            if paired:
                prev["lines"] += b["lines"]
                prev["open"] = b.get("open", False)
                continue
            prev_page = prev["page"] if prev else None
            # 相邻页接不上只是标注错，内容本来就属于附近那一课；跨着没转写的页才是归错门
            if prev_page is not None and any(
                    page not in present for page in range(prev_page + 1, b["page"])):
                out.append({"ref": b["ref"],
                            "kind": b["kind"] + str(b.get("label") or ""),
                            "from_page": prev_page, "page": b["page"],
                            "lands_in": current})
        kept.append(dict(b))
    return out


def _figure_window(a, first: int, last: int) -> str:
    """本课的图号应落在哪一段：前一张已登记图之后、后一张之前。"""
    before, after = [], []
    for page_dir in sorted((_book_dir(a) / "pages").glob("[0-9][0-9][0-9][0-9]")):
        audit_path = page_dir / "audit.json"
        if not audit_path.exists():
            continue
        try:
            audit = json.loads(audit_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            continue
        page = int(page_dir.name)
        for figure in audit.get("figures") or []:
            # 只数 fig-NN；tbl-pNNNN-NN 是表格，编号体系不同，混进来会把窗口算错
            match = re.fullmatch(r"fig-(\d+)", str(figure.get("id") or ""))
            if not match:
                continue
            number = int(match.group(1))
            # 边界页已收口时，它上面登记的图属于邻课，算在窗口外
            if page <= first:
                before.append(number)
            if page >= last:
                after.append(number)
    low = max(before) + 1 if before else None
    high = min(after) - 1 if after else None
    if low and high and low <= high:
        return f"图号应落在 **图 {low} – 图 {high}** 之间（前后页已登记的图号夹出来的）"
    if low:
        return f"图号应从 **图 {low}** 往后排（前一张已登记的是图 {low - 1}）"
    return "本书前后页还没有已登记的图号，按扫描件上印的图号写"


def _nearest_published(a, cards: list[dict], card_id: str, edition: str) -> tuple[str | None, list[str]]:
    """同册最近的已发布现代版课，以及它用到的图。"""
    lessons_root = _book_dir(a) / "editions" / edition / "lessons"
    if not lessons_root.is_dir():
        return None, []
    published = {d.name for d in lessons_root.iterdir() if d.is_dir()}
    order = [c["id"] for c in cards]
    if card_id not in order:
        return None, []
    here = order.index(card_id)
    ranked = sorted((c for c in order if c in published),
                    key=lambda cid: abs(order.index(cid) - here))
    best_with_figures = None
    for cid in ranked:
        figures_path = lessons_root / cid / "figures.json"
        ids: list[str] = []
        if figures_path.exists():
            try:
                payload = json.loads(figures_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                payload = []
            rows = payload if isinstance(payload, list) else payload.get("figures") or []
            ids = [str(r.get("id")) for r in rows if isinstance(r, dict) and r.get("id")]
        if ids and best_with_figures is None:
            best_with_figures = (cid, ids)
    if ranked and best_with_figures and best_with_figures[0] != ranked[0]:
        return ranked[0], list(best_with_figures[1])
    if best_with_figures:
        return best_with_figures
    return (ranked[0] if ranked else None), []


def _copy_slice(src: Path, dst: Path, span: tuple[int, int] | None) -> None:
    text = src.read_text(encoding="utf-8")
    if span:
        lines = text.splitlines(keepends=True)
        text = "".join(lines[span[0] - 1:span[1]])
    dst.write_text(text, encoding="utf-8")


def _profile_rules() -> list[str]:
    """转写约定从 profile 读，不要在 brief 里硬写——各书的句点、标号体系不一样。"""
    profile = json.loads(DEFAULT_PROFILE.read_text(encoding="utf-8"))
    period = profile.get("sentence_period")
    period_name = {".": "半角句点 `.`", "。": "全角句号 `。`"}.get(period, f"`{period}`")
    markers = profile.get("enum_marker_sequence") or []
    rows = [
        "| 项 | 本书取值 |",
        "|---|---|",
        f"| 正文句末 | **{period_name}** —— 凭印象最容易写反的就是这一条 |",
        f"| 其余中文标点 | {profile.get('cjk_punctuation')} |",
        f"| 数字 / 拉丁字母 | {profile.get('digits')} / {profile.get('latin')} |",
        f"| 数学区减号 | {profile.get('math_minus')} `-` |",
        f"| 分式 / 上下标 | `{profile.get('fraction_macro')}` / {profile.get('script_style')}"
        f"（`x^2`，不要 Unicode 上标） |",
        f"| 小问标号 | {profile.get('enum_marker_script')}"
        + (f" {' '.join(m + ')' for m in markers[:6])}" if markers else "")
        + " |",
        f"| 开区间 | {profile.get('interval_notation')} |",
        "",
    ]
    rows += [f"- {note}" for note in profile.get("notes") or []]
    return rows


def cmd_readiness(a) -> int:
    """哪些册现在可以直接派出去批量跑，哪些得先处理 STEMROBIN-201。

    判据只有一条硬的：本册有没有跨页洞的孤儿 cont 块。有，就意味着交付本册任何一课，
    assemble 都会顺手改写另一门不相干的课；没有，这一册就可以无人值守地跑。
    """
    root = Path(a.root)
    books = [a.book] if a.book else sorted(
        d.name for d in root.iterdir() if (d / "pages").is_dir())
    rows = []
    for book in books:
        probe = argparse.Namespace(**{**vars(a), "book": book})
        try:
            orphans = _gap_orphans(probe)
        except Exception as error:                      # 单册坏了不该挡住整张表
            rows.append((book, None, None, None, str(error)[:40]))
            continue
        bdir = root / book
        pages = sum(1 for d in (bdir / "pages").glob("[0-9][0-9][0-9][0-9]")
                    if (d / "audit.json").exists())
        done = sum(1 for d in (bdir / "lessons").glob("*")
                   if (d / "lesson.json").exists()) if (bdir / "lessons").is_dir() else 0
        rows.append((book, len(orphans), pages, done, None))

    width = max(len(r[0]) for r in rows) if rows else 4
    print(f"{'册':<{width}}  {'跨洞孤儿':>8}  {'已转写页':>8}  {'已产课':>6}  判定")
    ready = []
    for book, orphans, pages, done, error in rows:
        if error is not None:
            print(f"{book:<{width}}  {'—':>8}  {'—':>8}  {'—':>6}  扫描失败：{error}")
            continue
        verdict = "可以批量跑" if orphans == 0 else f"先处理 {orphans} 个孤儿块（STEMROBIN-201）"
        if orphans == 0:
            ready.append(book)
        print(f"{book:<{width}}  {orphans:>8}  {pages:>8}  {done:>6}  {verdict}")
    print()
    print(f"现在可以直接批量跑的册：{' '.join(ready) if ready else '（没有）'}")
    return 0


def cmd_brief(a) -> int:
    toc_path = _toc_path(a)
    if not toc_path.exists():
        print(f"ERROR: 找不到 TOC {toc_path}", file=sys.stderr)
        return 2
    toc = json.loads(toc_path.read_text(encoding="utf-8"))
    cards = _toc_cards(toc)
    index = {c["id"]: i for i, c in enumerate(cards)}
    if a.card not in index:
        print(f"ERROR: {toc_path} 里没有卡片 {a.card}", file=sys.stderr)
        return 2
    here = index[a.card]
    card = cards[here]
    printed_first = card["page"]
    printed_last = cards[here + 1]["page"] if here + 1 < len(cards) else None
    if printed_first is None:
        print(f"ERROR: {a.card} 在 TOC 里没有起始页", file=sys.stderr)
        return 2
    offset = _pdf_offset(a)
    # 下一张卡片的起始印刷页同时是本课的最后一页（同一页上换课是常态）
    printed_end = printed_last if printed_last is not None else printed_first
    first, last = printed_first + offset, printed_end + offset

    # 本册跨页洞的孤儿块（STEMROBIN-201）。这些块重算时会落到别的课上，但 assemble
    # 的 --lesson 交付范围已经挡住了写入（STEMROBIN-202），所以只报不拦。
    orphans = _gap_orphans(a)
    mine = [o for o in orphans if _heading_is_card(card, o["lands_in"])]
    others = [o for o in orphans if o not in mine]
    if others:
        print(f"注意：本册有 {len(others)} 个跨页洞的孤儿 cont 块落在别的课上"
              "（STEMROBIN-201）：", file=sys.stderr)
        for o in others:
            print(f"  {o['ref']}  {o['kind']}  页 {o['from_page']} → {o['page']}"
                  f"  落进「{o['lands_in']}」", file=sys.stderr)
        print("assemble 带 --lesson 跑不会写到它们头上，BRIEF 里的命令已经带了。",
              file=sys.stderr)
    if mine:
        # 交付范围保护的是别的课。落进本课的孤儿块会被正常写进交付物里，
        # 挡不住——那就是把一段别处的课文塞进这一课，必须先把缺的页补上。
        print(f"\n拒绝备料：有 {len(mine)} 个跨页洞的孤儿块会被算进本课：",
              file=sys.stderr)
        for o in mine:
            print(f"  {o['ref']}  {o['kind']}  上块在页 {o['from_page']}，"
                  f"本块在页 {o['page']}", file=sys.stderr)
        print(f"本课是印刷页 {printed_first}–{printed_end}（物理页 {first}–{last}）。"
              "这些块来自更后面的页，中间整段没转写，交付出去就是把别处的内容"
              "写进本课。先把中间缺的页转写出来，或者改派别的课。", file=sys.stderr)
        return 3

    out = Path(a.out) if a.out else Path(a.work) / "brief" / a.book / a.card
    from production import validate_output_owner
    validate_output_owner(REPO, out)
    for sub_dir in ("refs", "example"):
        target = out / sub_dir
        if target.exists():
            for child in sorted(target.rglob("*"), reverse=True):
                child.unlink() if child.is_file() else child.rmdir()
        target.mkdir(parents=True, exist_ok=True)

    # ① 每页 prepare + 补建持久 page.md
    page_rows = []
    for page in range(first, last + 1):
        accepted = _page_is_accepted(a, page)
        work = _work_page_dir(a, page)
        if not (work / "page.png").exists() or a.force:
            prepared = argparse.Namespace(**vars(a))
            prepared.page = page
            prepared.dpi = a.dpi
            prepared.force = a.force
            with open(os.devnull, "w", encoding="utf-8") as sink:
                stdout, sys.stdout = sys.stdout, sink
                try:
                    cmd_prepare(prepared)
                finally:
                    sys.stdout = stdout
        layout_path = work / "layout.json"
        facts = json.loads(layout_path.read_text(encoding="utf-8")) if layout_path.exists() else {}
        lines = len(facts.get("line_bands") or [])
        regions = facts.get("candidate_regions") or []
        md_path = _page_dir(a, page) / "page.md"
        created = False
        if not md_path.exists() and not a.dry:
            template = (work / "page.template.md").read_text(encoding="utf-8")
            template = template.replace('"printed_page": null',
                                        f'"printed_page": {page - offset}')
            md_path.parent.mkdir(parents=True, exist_ok=True)
            md_path.write_text(template, encoding="utf-8")
            created = True
        page_rows.append({"page": page, "printed": page - offset, "accepted": accepted,
                          "lines": lines, "regions": regions, "created": created})

    # ② 契约片段
    ref_lines = ["| 文件 | 是什么 |", "|---|---|"]
    for name, rel, span in BRIEF_REFS:
        _copy_slice(SKILL / rel, out / "refs" / name, span)
    for name in BRIEF_IMAGE_REFS:
        _copy_slice(IMAGE_SKILL / "references" / name, out / "refs" / name, None)
    ref_notes = {
        "cap1-转写契约.md": "块格式和转写要点，逐条照做",
        "cap4-现代版契约.md": "现代版改写规则",
        "edition-text-contract.md": "edition 字段契约",
        "figure-spec.md": "FigureSpec 字段",
        "quality-gate.md": "图的验收判据",
        "routing.md": "图走哪种 mode",
        "figure-generation.md": "图生成流程",
        "production-resume.md": "交付 SOP",
    }
    for name, note in ref_notes.items():
        ref_lines.append(f"| `refs/{name}` | {note} |")

    # ③ 范例
    for row in page_rows:
        if row["accepted"]:
            src = _page_dir(a, row["page"]) / "page.md"
            shutil.copy2(src, out / "example" / f"page-{row['page']:04d}-已验收.md")
            ref_lines.append(
                f"| `example/page-{row['page']:04d}-已验收.md` | 本课边界页，已验收，转写风格照它 |")
    neighbour, figure_ids = _nearest_published(a, cards, a.card, a.edition)
    if neighbour:
        src = _book_dir(a) / "editions" / a.edition / "lessons" / neighbour
        dst = out / "example" / f"lesson-{neighbour}-已发布"
        dst.mkdir(parents=True, exist_ok=True)
        for item in sorted(src.glob("*.json")):
            shutil.copy2(item, dst / item.name)
        ref_lines.append(f"| `example/lesson-{neighbour}-已发布/` | 同册最近的已发布现代版课，照它的形状写 |")
    for figure_id in figure_ids[:1]:
        spec = _book_dir(a) / "editions" / a.edition / "figures" / f"{figure_id}.spec.json"
        png = _book_dir(a) / "figures" / f"{figure_id}.png"
        if spec.exists():
            shutil.copy2(spec, out / "example" / spec.name)
            ref_lines.append(f"| `example/{spec.name}` | 同册已验收的图 spec，grid/axis/arrow 字段照它 |")
        if png.exists():
            shutil.copy2(png, out / "example" / png.name)
    for asset in ("functionGraph-可用例.spec.json", "functionGraph-可用例.png"):
        shutil.copy2(BRIEF_ASSETS / asset, out / "example" / asset)
    ref_lines.append("| `example/functionGraph-可用例.spec.json` | **见第 4 节**，必读 |")

    # ④ BRIEF.md
    todo = [r for r in page_rows if not r["accepted"]]
    page_table = ["| PDF 物理页 | 印刷页 | 状态 | 印刷行 | 候选裁图区 |", "|---|---|---|---|---|"]
    for row in page_rows:
        regions = "、".join(
            f"`{r['id']}` box {r['box']}（跨 {r['printed_rows']} 行）" for r in row["regions"]
        ) or "0 个"
        page_table.append(
            f"| {row['page']:04d} | {row['printed']} | "
            f"{'已验收，别动' if row['accepted'] else '**待转写**'} | {row['lines']} | {regions} |")
    figure_facts = ["### 图", "", _figure_window(a, first, last), ""]
    total_regions = sum(len(r["regions"]) for r in todo)
    if total_regions:
        figure_facts.append(f"待转写各页一共 {total_regions} 个候选裁图区，框已经由机器量好，"
                            f"块头写 `<!-- fig 图 N region rX -->` 就能取回精确框。")
    else:
        figure_facts.append("待转写各页没有候选裁图区 —— 本课大概率没有新图。")
    exercise_numbering = _exercise_numbering(a)

    template = (BRIEF_ASSETS / "BRIEF.template.md").read_text(encoding="utf-8")
    replacements = {
        "@@REPO@@": str(REPO),
        "@@BOOK@@": a.book,
        "@@CARD@@": a.card,
        "@@TITLE@@": f"{card['title']}（{card['section']}）",
        "@@PRINTED_RANGE@@": f"{printed_first}–{printed_end}",
        "@@PHYSICAL_RANGE@@": f"{first:04d}–{last:04d}",
        "@@OFFSET@@": f"+{offset}" if offset >= 0 else str(offset),
        "@@EDITION@@": a.edition,
        "@@TOC@@": str(toc_path),
        "@@WORKDIR@@": str(Path(a.work) / a.book / "pages"),
        "@@ADAPTDIR@@": str(Path(a.work) / "adapt" / a.book / a.edition / "lessons"),
        "@@EXERCISE_NUMBERING@@": exercise_numbering,
        "@@REF_TABLE@@": "\n".join(ref_lines),
        "@@PAGE_TABLE@@": "\n".join(page_table),
        "@@FIGURE_FACTS@@": "\n".join(figure_facts),
        "@@PROFILE_PATH@@": str(DEFAULT_PROFILE.relative_to(REPO)),
        "@@PROFILE_RULES@@": "\n".join(_profile_rules()),
        "@@FINALIZE_CMDS@@": "\n".join(
            f"$P $S finalize --book {a.book} --page {r['page']}" for r in todo) or "# 本课没有待转写的页",
        "@@VECTORIZE_CMDS@@": "\n".join(
            f"$P $S vectorize --book {a.book} --page {r['page']}"
            for r in todo if r["regions"]) or f"$P $S vectorize --book {a.book}",
    }
    brief = template
    for key, value in replacements.items():
        brief = brief.replace(key, value)
    (out / "BRIEF.md").write_text(brief, encoding="utf-8")

    prompt = (
        f"读 {out}/BRIEF.md，按它做完 {a.book} 的 {a.card}。\n\n"
        f"BRIEF 里的 refs/ 和 example/ 已经摆好，不要去仓库里翻别的文件。\n"
        f"每一步跑完贴出门禁输出，红的回去改，不许放行。\n"
        f"做到 push 为止，不要 publish 到生产库。\n"
        f"第一次调工具之前，先说你实际有多大上下文窗口。\n")
    (out / "PROMPT.txt").write_text(prompt, encoding="utf-8")

    print(f"[brief] {a.book} {a.card} -> {out}")
    print(f"  {card['title']}　印刷 {printed_first}–{printed_end} / PDF {first:04d}–{last:04d}"
          f"（偏移 {offset:+d}）")
    print(f"  页 {len(page_rows)} 张：待转写 {len(todo)} 张，已验收边界页 {len(page_rows) - len(todo)} 张")
    if a.dry:
        missing = [r["page"] for r in page_rows if not (_page_dir(a, r["page"]) / "page.md").exists()]
        print(f"  --dry：没有建任何持久 page.md；真跑时会建 {len(missing)} 份"
              + (f"（{', '.join(f'{m:04d}' for m in missing)}）" if missing else ""))
    for row in page_rows:
        if row["created"]:
            print(f"    建了持久 page.md: {_page_dir(a, row['page']) / 'page.md'}")
    print(f"  契约 {len(BRIEF_REFS) + len(BRIEF_IMAGE_REFS)} 份，范例 "
          f"{len(list((out / 'example').iterdir()))} 件")
    print(f"  粘这一句进外部 agent：{out / 'PROMPT.txt'}")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(prog="p2c.py", description="扫描教材 → 小节 + 题")
    sub = ap.add_subparsers(dest="cmd", required=True)

    def common(p, page=True):
        p.add_argument("--book", required=True)
        if page:
            p.add_argument("--page", type=int, required=True)
        p.add_argument("--root", default=str(DEFAULT_ROOT))
        p.add_argument("--books", default=str(DEFAULT_BOOKS))
        p.add_argument("--work", default=str(DEFAULT_WORK))
        p.add_argument("--series", default=None)
        p.add_argument("--pdf", default=None)

    p = sub.add_parser("prepare", help="渲染整页 + 坐标网格图")
    common(p); p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--force", action="store_true"); p.set_defaults(fn=cmd_prepare)

    p = sub.add_parser("brief", help="备料：给外部 agent 的自包含工作目录")
    common(p, page=False)
    p.add_argument("--card", required=True, help="TOC 里的卡片 id，可以还没产出")
    p.add_argument("--edition", default="modern-us-neutral")
    p.add_argument("--toc", default=None)
    p.add_argument("--offset", type=int, default=None, help="物理页减印刷页；默认从已有页推断")
    p.add_argument("--out", default=None)
    p.add_argument("--dpi", type=int, default=300)
    p.add_argument("--force", action="store_true", help="重新 prepare，不复用 .tmp")
    p.add_argument("--dry", action="store_true",
                   help="只看这一课要动哪些页，不在 artifacts 下建任何持久 page.md")
    p.set_defaults(fn=cmd_brief)

    p = sub.add_parser("readiness", help="哪些册现在可以直接批量跑")
    p.add_argument("--book", default=None, help="只看一册；不给就扫全部")
    p.add_argument("--root", default=str(DEFAULT_ROOT))
    p.add_argument("--books", default=str(DEFAULT_BOOKS))
    p.add_argument("--work", default=str(DEFAULT_WORK))
    p.add_argument("--series", default=None)
    p.add_argument("--pdf", default=None)
    p.set_defaults(fn=cmd_readiness)

    p = sub.add_parser("finalize", help="吸附裁图 + 规范化 + 页级体检")
    common(p); p.set_defaults(fn=cmd_finalize)

    p = sub.add_parser("assemble", help="跨页装订 → 小节 + 独立编号的题")
    common(p, page=False)
    p.add_argument("--toc", default=None, help="TOC JSON；给了就核对小节覆盖")
    p.add_argument("--lenient", action="store_true", help="对账不通过也写出产物")
    p.add_argument("--allow-rebind", action="store_true",
                   help="允许重写已发布 edition 所绑定的 lesson.json（会打断绑定，确认要重新改写时才用）")
    p.add_argument("--lesson", action="append",
                   help="本次交付的课；给了就只写这几门，别的课算出来有变化只报不写")
    p.add_argument("--only", default=None,
                   help="交付一课：只读这一课自己的页加上一页和下一页（页码取自 --toc），"
                        "只写这一课")
    p.add_argument("--max-pages", type=int, default=None,
                   help="--only 的页数上限（默认 20）；章末习题集这类真的更长，核对后加大")
    p.set_defaults(fn=cmd_assemble)

    p = sub.add_parser("bookctx", help="生成一册的公共上下文 context.md（供 brief 引用）")
    # 全册一次生成走 `tools/bookctx.py --book all`：p2c 的 validate_book 只认
    # manifest 里的单册代号，`all` 到不了这里。
    p.add_argument("--book", required=True, help="书册代号")
    p.set_defaults(fn=cmd_bookctx)

    p = sub.add_parser("window", help="这一课要读哪几页（本课的页 + 上一页 + 下一页）")
    common(p, page=False)
    p.add_argument("--toc", required=True)
    p.add_argument("--only", required=True, help="课的卡片 id")
    p.add_argument("--max-pages", type=int, default=None)
    p.set_defaults(fn=cmd_window)

    p = sub.add_parser("reindex", help="从已保留原课重建索引，不重写课件")
    common(p, page=False)
    p.add_argument("--toc", required=True)
    p.set_defaults(fn=cmd_reindex)

    p = sub.add_parser("vectorize", help="插图 PNG → SVG（描摹 + 保真自检）")
    common(p, page=False); p.add_argument("--page", type=int, default=None)
    p.add_argument("--turdsize", type=int, default=2); p.set_defaults(fn=cmd_vectorize)

    for command, handler in (
        ("adapt-prepare", cmd_adapt_prepare),
        ("adapt-finalize", cmd_adapt_finalize),
    ):
        p = sub.add_parser(command, help="生成或验证现代主题 edition")
        common(p, page=False)
        p.add_argument("--edition", required=True)
        p.add_argument("--lesson", action="append", required=True)
        if command == "adapt-prepare":
            p.add_argument("--force", action="store_true")
        p.set_defaults(fn=handler)

    p = sub.add_parser("render", help="自包含 HTML：课文页 + 习题页")
    common(p, page=False)
    p.add_argument("--edition", default=None)
    p.add_argument("--lesson", action="append")
    p.set_defaults(fn=cmd_render)

    p = sub.add_parser("publish", help="把已通过审计的 edition 写进内容库")
    common(p, page=False)
    p.add_argument("--edition", required=True)
    p.add_argument("--lesson", action="append", required=True)
    p.add_argument("--dry", action="store_true", help="只打印要写什么，不连库")
    p.add_argument("--env", default=".env", help="连接串所在的 .env")
    p.set_defaults(fn=cmd_publish)

    a = ap.parse_args()
    from production import (validate_book, validate_lesson_identity,
                            validate_output_owner, validate_workspace)
    validate_workspace(REPO)
    # readiness 不带 --book 时是扫全部册，没有单册可校验
    if getattr(a, "book", None) is not None:
        validate_book(REPO, a.book)
        for root in (Path(a.root) / a.book, Path(a.work) / a.book):
            validate_output_owner(REPO, root)
    if getattr(a, "page", None) is not None:
        for page_dir in (_page_dir(a, a.page), _work_page_dir(a, a.page)):
            validate_output_owner(REPO, page_dir)
    # 只验 id 本身。「这一册有没有这门课」要等 assemble 切完才知道，而且首次
    # 交付的新课本来就还不在 book.json 里——在这里拦，新课一门都交付不出来。
    for lesson in getattr(a, "lesson", None) or []:
        validate_lesson_identity(lesson)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
