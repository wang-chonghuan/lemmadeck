"""ld-s10y-lesson 版面几何（确定性，只做模型做不好的事）。

分工：**哪里是图由模型看图决定，框到哪里由这里算。**

放弃了纯机械的图/文判据——长横线、连通域高度、尺寸下限那一套，每换一种版面就
要加一条规则，补了五轮仍在漏（图题被裁进图、坐标轴被行带切断、页码被切成三截）。
模型一眼就能看出哪块是插图、哪块是半张表，但**给不准像素坐标**。所以模型只负责
指认，这里负责把粗框吸附到真实墨迹上。
"""
from __future__ import annotations

import hashlib
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy import ndimage

INK_THRESHOLD = 128          # 灰度低于此值视为墨迹
ROW_INK_MIN_RATIO = 0.008    # 行墨迹占版心宽比例低于此值视为空白（抑制扫描噪点）
COLUMN_STREAK_RATIO = 0.5    # 一列墨迹占全页高比例高于此值视为书脊/扫描竖条，不是字
MIN_BAND_HEIGHT = 3          # 保留拆成上下笔画的短标号（如表格前单独一行的 а)）
MIN_BAND_WIDTH = 14          # Retain a single printed quotient digit.
# 一条行带的墨迹全部落在页面左/右外缘以内时，它是扫描到的纸边或装订黑楔，不是印刷行。
# 判据取「够不到版心」而不是「贴着页边」：正文行必然伸进版心（实测 3m 印刷页 73–79
# 最短的真行也到 x=644），而黑楔止于 x≤107，两者之间差 6 倍，取页宽 10% 作界。
# 不能改成按绝对位置裁边：黑楔宽到 107px，而版心左缘的题号就起于 x≈122。
MARGIN_BAND_RATIO = 0.10
# 只用来把同一行里断开的笔画（分式、上下标、页码的点）接回去。不能取大：取 0.6
# 会把行距紧的相邻几行并成一行，数出来的行数就少了。
GLYPH_GAP_FACTOR = 0.4       # Keep captions separate from the following printed row.
SNAP_OVERLAP = 0.45          # 连通域与粗框的重叠比例超过此值才吸附进来
GRID = 100                   # 坐标网格间距（px），画在 page.grid.png 上供读图取坐标


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def render_page(pdf: Path, page: int, out_png: Path, dpi: int = 300) -> Path:
    out_png.parent.mkdir(parents=True, exist_ok=True)
    prefix = out_png.parent / "__render"
    subprocess.run(
        ["pdftoppm", "-png", "-r", str(dpi), "-f", str(page), "-l", str(page),
         str(pdf), str(prefix)],
        check=True, capture_output=True,
    )
    produced = sorted(out_png.parent.glob("__render-*.png"))
    if not produced:
        raise RuntimeError(f"pdftoppm 未产出页 {page}")
    produced[0].replace(out_png)
    for leftover in out_png.parent.glob("__render-*.png"):
        leftover.unlink()
    return out_png


def ink_mask(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L")) < INK_THRESHOLD


def _runs(live: np.ndarray) -> list[tuple[int, int]]:
    out, start = [], None
    for i, on in enumerate(live):
        if on and start is None:
            start = i
        elif not on and start is not None:
            out.append((start, i - 1))
            start = None
    if start is not None:
        out.append((start, len(live) - 1))
    return out


def _merge_close(spans, gap: float):
    if not spans:
        return []
    out = [list(spans[0])]
    for a, b in spans[1:]:
        if a - out[-1][1] <= gap:
            out[-1][1] = b
        else:
            out.append([a, b])
    return [(a, b) for a, b in out]


def grid_overlay(png: Path, out: Path, step: int = GRID) -> Path:
    """在整页图上画坐标网格。读图时照着网格报框，能把误差压到半格以内。"""
    img = Image.open(png).convert("RGB")
    d = ImageDraw.Draw(img)
    for x in range(0, img.width, step):
        d.line([(x, 0), (x, img.height)], fill=(255, 120, 120), width=1)
        d.text((x + 3, 3), str(x), fill=(200, 0, 0))
    for y in range(0, img.height, step):
        d.line([(0, y), (img.width, y)], fill=(120, 160, 255), width=1)
        d.text((3, y + 3), str(y), fill=(0, 0, 200))
    img.save(out)
    return out


def _row_fragments(ink: np.ndarray, content_w: int) -> list[tuple[int, int]]:
    counts = ink.sum(axis=1)
    body_lo = MARGIN_BAND_RATIO * ink.shape[1]
    body_hi = (1.0 - MARGIN_BAND_RATIO) * ink.shape[1]
    raw = []
    for a, b in _runs(counts > 8):
        if b - a + 1 < MIN_BAND_HEIGHT:
            continue
        xs = np.flatnonzero(ink[a:b + 1].any(axis=0))
        if counts[a:b + 1].max() <= ROW_INK_MIN_RATIO * content_w and (
            not xs.size or xs[-1] - xs[0] + 1 > 0.08 * content_w
        ):
            continue
        if not xs.size:
            continue
        # 够不到版心的行带是纸边/黑楔，不是印刷行。留着它，行数对账会凭空多出一行，
        # 而页面上并没有那一行可写——单元只能靠伪造内容去凑，所以必须在这里挡掉。
        if xs[-1] < body_lo or xs[0] > body_hi:
            continue
        if xs[-1] - xs[0] + 1 >= MIN_BAND_WIDTH:
            raw.append((a, b))
    return raw


def _single_fraction_row(ink: np.ndarray, a: int, b: int, line_h: float) -> bool:
    """Distinguish tall inline fractions from two full text rows."""
    band = ink[a:b + 1].copy()
    height = band.shape[0]
    # 分子、分数线、分母是被分数线串起来的，彼此只隔几个像素；两行正文之间隔的
    # 是真行距。带里出现四分之一行高的整行空白，它就是两行，不是一个分式行。
    # （8p 印刷页 174 的「…叫做 / 重力.」中间空 15px = 0.31 行高，而实测的真分式
    # 行里 11/12 根本没有整行空白。）
    blank = ~band.any(axis=1)
    if blank.any():
        edges = np.flatnonzero(np.diff(np.concatenate(
            ([0], blank.view(np.int8), [0]))))
        if int((edges[1::2] - edges[::2]).max()) >= 0.25 * line_h:
            return False
    rules = []
    components, _ = ndimage.label(band)
    for bounds in ndimage.find_objects(components):
        if bounds is None:
            continue
        rows, columns = bounds
        if (
            columns.stop - columns.start >= 0.7 * line_h
            and rows.stop - rows.start <= 0.2 * line_h
            and 0.3 * height <= (rows.start + rows.stop) / 2 <= 0.7 * height
        ):
            rules.append((columns.start, columns.stop - 1))
    horizontal = ndimage.binary_opening(
        band, structure=np.ones((1, max(2, int(0.7 * line_h))), dtype=bool)
    )
    rule_components, _ = ndimage.label(horizontal)
    for bounds in ndimage.find_objects(rule_components):
        if bounds is None:
            continue
        rows, columns = bounds
        if (
            rows.stop - rows.start <= 0.25 * line_h
            and (
                0.3 * height <= (rows.start + rows.stop) / 2 <= 0.7 * height
                # A nested denominator moves its long outer rule above centre.
                or height > 3 * line_h
                and columns.stop - columns.start >= 2 * line_h
                and 0.2 * height <= (rows.start + rows.stop) / 2 <= 0.8 * height
            )
        ):
            rules.append((columns.start, columns.stop - 1))
    if not rules:
        return False
    for left, right in rules:
        margin = int(0.5 * line_h)
        band[:, max(0, left - margin):min(band.shape[1], right + margin + 1)] = False
    components, _ = ndimage.label(band)
    for component_id, bounds in enumerate(ndimage.find_objects(components), 1):
        if bounds is None:
            continue
        rows, columns = bounds
        if (
            rows.stop - rows.start > 1.8 * line_h
            and columns.stop - columns.start < 0.6 * line_h
        ):
            region = band[bounds]
            region[components[bounds] == component_id] = False
    counts = band.sum(axis=1)
    remaining = np.flatnonzero(counts > max(8, 0.25 * counts.max()))
    return not remaining.size or remaining[-1] - remaining[0] + 1 <= 2.0 * line_h


def line_bands(ink: np.ndarray, content_w: int) -> list[tuple[int, int]]:
    """Count printed rows after masking model-identified figures."""
    # Work on a counting-only copy; extraction pixels are never changed.
    ink = ink.copy()
    edge = max(1, int(ink.shape[1] * 0.01))
    ink[:, :edge] = False
    ink[:, -edge:] = False
    # A gutter streak can land just inside the fixed edge trim. A column inked
    # down most of the page is a binding shadow, not type, and one such column
    # joins every projection row into a single band, so the page reports zero
    # printed lines instead of failing visibly.
    streak = ink.mean(axis=0) > COLUMN_STREAK_RATIO
    if streak.any():
        ink[:, streak] = False
    raw = _row_fragments(ink, content_w)
    if not raw:
        return []
    line_h = int(np.median([b - a + 1 for a, b in raw]))
    components, _ = ndimage.label(ink)
    bounds_list = ndimage.find_objects(components)
    glyph_heights = [
        rows.stop - rows.start
        for bounds in bounds_list if bounds is not None
        for rows, columns in [bounds]
        if 0.25 * line_h <= rows.stop - rows.start <= 1.3 * line_h
        and 0.2 * line_h <= columns.stop - columns.start <= 1.3 * line_h
    ]
    glyph_h = (
        float(np.percentile(glyph_heights, 75)) if len(glyph_heights) >= 3 else line_h
    )
    # Dense, joined shallow blemishes are not glyphs or thin fraction rules.
    # Remove them only when they occupy an otherwise isolated projection row.
    for component_id, bounds in enumerate(bounds_list, 1):
        if bounds is None:
            continue
        rows, columns = bounds
        height, width = rows.stop - rows.start, columns.stop - columns.start
        area = np.count_nonzero(components[bounds] == component_id)
        if (
            0.35 * glyph_h <= height <= 0.65 * glyph_h
            and width >= 1.5 * glyph_h
            and area >= 0.35 * width * height
            and any(
                a - 0.15 * glyph_h <= rows.start
                and rows.stop - 1 <= b + 0.15 * glyph_h
                and b - a + 1 <= 0.65 * glyph_h
                and np.count_nonzero(ink[a:b + 1]) <= area * 1.1
                for a, b in raw
            )
        ):
            region = ink[bounds]
            region[components[bounds] == component_id] = False
    for component_id, bounds in enumerate(ndimage.find_objects(components), 1):
        if bounds is None:
            continue
        rows, columns = bounds
        height, width = rows.stop - rows.start, columns.stop - columns.start
        if height > 1.8 * line_h and width < 0.5 * line_h and width < 0.2 * height:
            region = ink[bounds]
            region[components[bounds] == component_id] = False
    raw = _row_fragments(ink, content_w)
    if not raw:
        return []
    line_h = int(np.median([b - a + 1 for a, b in raw]))
    # Projection thresholds can miss a narrow standalone quotient such as 1 or 7.
    for component_id, bounds in enumerate(ndimage.find_objects(components), 1):
        if bounds is None:
            continue
        rows, columns = bounds
        height, width = rows.stop - rows.start, columns.stop - columns.start
        if (
            0.6 * line_h <= height <= 1.3 * line_h
            and 0.3 * line_h <= width <= line_h
            and np.count_nonzero(components[bounds] == component_id) >= 0.12 * line_h ** 2
            and not any(a <= rows.start and rows.stop - 1 <= b for a, b in raw)
        ):
            raw.append((rows.start, rows.stop - 1))
    raw.sort()
    merged = []
    merge_gap = max(2.0, GLYPH_GAP_FACTOR * min(line_h, glyph_h))
    for a, b in _merge_close(raw, 0):
        if merged:
            prev_a, prev_b = merged[-1]
            separate_tall_rows = (
                min(prev_b - prev_a + 1, b - a + 1) >= 1.8 * glyph_h
                and not _single_fraction_row(ink, prev_a, b, glyph_h)
            )
            if a - prev_b <= merge_gap and not separate_tall_rows:
                merged[-1] = (prev_a, b)
                continue
        merged.append((a, b))
    joined = []
    fraction_starts = set()
    for a, b in merged:
        if joined:
            prev_a, prev_b = joined[-1]
            prev_x = np.flatnonzero(ink[prev_a:prev_b + 1].any(axis=0))
            next_x = np.flatnonzero(ink[a:b + 1].any(axis=0))
            widths = (prev_x[-1] - prev_x[0] + 1, next_x[-1] - next_x[0] + 1)
            compact_fragment = min(prev_b - prev_a + 1, b - a + 1) < 0.75 * line_h
            aligned = abs((prev_x[0] + prev_x[-1]) - (next_x[0] + next_x[-1])) < line_h
            heights = (prev_b - prev_a + 1, b - a + 1)
            small, large = (prev_x, next_x) if widths[0] < widths[1] else (next_x, prev_x)
            fraction_spill = (
                b - prev_a + 1 <= (
                    4.8 if prev_a in fraction_starts else 3.2
                ) * max(line_h, glyph_h)
                and min(heights) <= 1.2 * line_h
                and (
                    max(heights) >= 1.8 * line_h
                    or min(heights) < 0.4 * line_h
                    and max(heights) >= 1.35 * line_h
                )
                and min(widths) <= (
                    0.4 if min(heights) < 0.4 * line_h else 0.3
                ) * max(widths)
                and large[0] <= small[0] <= small[-1] <= large[-1]
            )
            if (
                a - prev_b <= (
                    0.6 if min(heights) < 0.4 * line_h else 0.5
                ) * min(line_h, 1.5 * glyph_h)
                and (
                    compact_fragment and aligned
                    and min(widths) / max(widths) >= 0.65
                    or fraction_spill
                )
            ):
                joined[-1] = (prev_a, b)
                if fraction_spill:
                    fraction_starts.add(prev_a)
                continue
        joined.append((a, b))
    merged = joined

    # Dense glyphs or staggered side-by-side text can keep the row projection
    # continuously live across two or more printed rows. Recover the row count
    # from the page's normal band height and inter-line gap instead of treating
    # one unusually tall projection band as one line.
    typical_h = float(line_h)
    nearby_gaps = [
        next_a - prev_b - 1
        for (_, prev_b), (next_a, _) in zip(merged, merged[1:])
        if 0 < next_a - prev_b - 1 <= 1.5 * typical_h
    ]
    typical_gap = float(np.median(nearby_gaps)) if nearby_gaps else typical_h * 0.75
    pitch = typical_h + typical_gap
    counts = ink.sum(axis=1)
    expanded = []
    for a, b in merged:
        band_h = b - a + 1
        count = 1
        if a not in fraction_starts and band_h > 2.2 * typical_h and pitch > 0:
            # Brace-connected rows are often shorter than an integral pitch
            # multiple. Count the nearest number of row centres, not a floor.
            count = max(2, int(round((band_h + typical_gap) / pitch)))
            core = counts[a:b + 1]
            strong_rows = _merge_close(
                [(a + x, a + y) for x, y in _runs(core > 0.4 * core.max())],
                max(2, 0.25 * typical_h),
            )
            strong_rows = [
                (x, y) for x, y in strong_rows if y - x + 1 >= 0.3 * typical_h
            ]
            if count == 3 and len(strong_rows) == 2:
                count = 2
            if (
                count == 2 and _single_fraction_row(ink, a, b, typical_h)
                or _single_fraction_row(ink, a, b, min(typical_h, glyph_h))
            ):
                count = 1
        if count == 1:
            expanded.append((a, b))
            continue
        step = band_h / count
        expanded.extend(
            (
                int(round(a + index * step)),
                int(round(a + (index + 1) * step)) - 1,
            )
            for index in range(count)
        )
    merged = expanded

    # 扫描页常有页顶黑边、章标题横线和孤立墨点。它们能通过最小宽高阈值，却不是
    # 印刷文字行；只过滤明显偏薄且过宽/过窄的孤立带，页底的页码装饰则保留。
    # 页底判据比页顶严：页码行下面总有留白，而一条一直压到图像最后一行的墨迹
    # 是扫描裁切处的纸边阴影，不是铅字（页顶黑边允许落在上 2% 内）。
    out = []
    page_h = ink.shape[0]
    for a, b in merged:
        xs = np.flatnonzero(ink[a:b + 1].any(axis=0))
        band_h = b - a + 1
        band_w = int(xs[-1] - xs[0] + 1)
        thin = band_h < 0.4 * typical_h
        edge_border = (a < 0.02 * page_h or b >= page_h - 1) and (
            thin or band_w > 0.7 * content_w
        )
        short_text = False
        if thin and not edge_border and band_w < 0.05 * content_w:
            labels, _ = ndimage.label(ink[a:b + 1])
            glyphs = [
                bounds for bounds in ndimage.find_objects(labels)
                if bounds is not None
                and bounds[0].stop - bounds[0].start >= 0.25 * typical_h
                and bounds[1].stop - bounds[1].start >= 0.2 * typical_h
                and bounds[0].stop - bounds[0].start >= (
                    0.35 * (bounds[1].stop - bounds[1].start)
                )
            ]
            # A short final number can be lower than the Chinese body glyphs.
            short_text = bool(glyphs) and band_w >= 0.8 * typical_h
        # 下边距里的扫描浮尘：比本页正文行矮一个数量级，却卡在两个宽度判据中间
        # ——够不着「横线/黑边」的过宽判据，也够不着「孤立墨点」的过窄判据。
        # 印出来的字行不会只有中位行高的 1/7（7a p0254 实测 4px / 64px）。
        featherweight = band_h <= 0.15 * typical_h
        # 比最小字高还矮的带里装不下铅字（上面 short_text 的字形筛选也用 0.25）。
        # 但分数线和分隔横线一样矮，而它们是印出来的行，不能掉。两者的区别不在
        # 高度也不在墨量，在墨是不是连成一道：横线的最宽连通域占满带宽（实测
        # 6-8g p0161 0.66、9p p0047 0.74、9p p0149 0.73、7a p0010 1.00），
        # 扫描浮尘的最宽连通域只占零头（8p p0073 0.04、7a p0008 0.06）。
        speck = False
        if not featherweight and band_h < 0.25 * typical_h:
            labels, _ = ndimage.label(ink[a:b + 1])
            widest = max(
                (bounds[1].stop - bounds[1].start
                 for bounds in ndimage.find_objects(labels) if bounds is not None),
                default=0,
            )
            speck = widest < 0.5 * band_w
        decoration = edge_border or featherweight or speck or (
            thin
            and (band_w > 0.3 * content_w or band_w < 0.05 * content_w)
            and not short_text
        )
        if not decoration:
            out.append((a, b))
    return out


def snap(ink: np.ndarray, box: list[int]) -> tuple[list[int], dict]:
    """把粗框吸附到它覆盖的连通域上：框歪一点、小一点都能救回来。

    判据是「连通域有多大比例落在框内」——整体在框内的（图形本身、被框住的标注）
    并进来，只被蹭到边的（相邻正文行）排除在外。
    """
    x, y, w, h = box
    H, W = ink.shape
    x0, y0 = max(0, x), max(0, y)
    x1, y1 = min(W - 1, x + w - 1), min(H - 1, y + h - 1)
    labels, n = ndimage.label(ink)
    if n == 0:
        return [x0, y0, x1 - x0 + 1, y1 - y0 + 1], {"components": 0}

    sizes = np.bincount(labels.ravel())
    inside = np.bincount(labels[y0:y1 + 1, x0:x1 + 1].ravel(), minlength=len(sizes))
    boxes = ndimage.find_objects(labels)

    took, nx0, ny0, nx1, ny1 = 0, x1, y1, x0, y0
    for lab in np.flatnonzero(inside[1:]) + 1:
        if inside[lab] < SNAP_OVERLAP * sizes[lab]:
            continue
        sy, sx = boxes[lab - 1]
        # 贯通整页的连通域是扫描件页边黑线，吞进来会把整页当成插图
        if (sy.stop - sy.start) > 0.9 * H or (sx.stop - sx.start) > 0.9 * W:
            continue
        took += 1
        nx0, ny0 = min(nx0, sx.start), min(ny0, sy.start)
        nx1, ny1 = max(nx1, sx.stop - 1), max(ny1, sy.stop - 1)
    if took == 0:
        return [x0, y0, x1 - x0 + 1, y1 - y0 + 1], {"components": 0}
    return [int(nx0), int(ny0), int(nx1 - nx0 + 1), int(ny1 - ny0 + 1)],  {
        "components": int(took), "from": box}


# 候选区域（STEMROBIN-192）。以前模型要自己画粗框，框歪了对不上行数、再画一次——
# 裁图框来回试四次是实测数据。机器本来就有连通域、行带和页边过滤，缺的只是「把非字形
# 连通域聚成簇、编号、画出来」这一步。模型因此只认领 r3，不再报坐标。
REGION_DILATE_FACTOR = 1.2   # 以字形高为单位的垂直膨胀半径：接住断开的笔画与标注
# 横向膨胀取垂直的 3 倍：一张表的各列落在同一批印刷行上、横向间距比行距大得多，
# 等向膨胀会把一张表拆成三个候选（实测 3m p0043 的宽表被拆成 r2/r3/r4）。
REGION_DILATE_ASPECT = 3.0
REGION_MIN_GLYPHS = 6.0      # 面积下限（字形高²）：比这还小的簇就是正文，不是图
REGION_MIN_HEIGHT = 1.6      # 高度下限（字形高）：一行高的东西不是插图


def _glyph_height(ink: np.ndarray, content_w: int) -> float:
    """字形高的稳健估计，判据与 line_bands 一致。"""
    raw = _row_fragments(ink, content_w)
    if not raw:
        return 0.0
    line_h = float(np.median([b - a + 1 for a, b in raw]))
    components, _ = ndimage.label(ink)
    heights = [
        rows.stop - rows.start
        for bounds in ndimage.find_objects(components) if bounds is not None
        for rows, columns in [bounds]
        if 0.25 * line_h <= rows.stop - rows.start <= 1.3 * line_h
        and 0.2 * line_h <= columns.stop - columns.start <= 1.3 * line_h
    ]
    return float(np.percentile(heights, 75)) if len(heights) >= 3 else line_h


def candidate_regions(ink: np.ndarray, content_w: int) -> list[dict]:
    """机器提出的裁图候选区域，按阅读顺序编号 r1..rN。

    这不是「机械判断哪里是图」——那条路试过并放弃了（见模块注释）。这里只提出
    *候选*：墨迹里明显不是单个字形的连通域（高的、长横线、面积大的），聚成簇、
    吸附到真实墨迹上。模型照旧负责说「r3 是图 7」或者「r3 不是图」。
    """
    height_px, width_px = ink.shape
    glyph_h = _glyph_height(ink, content_w)
    if glyph_h <= 0:
        return []
    components, count = ndimage.label(ink)
    if count == 0:
        return []
    bounds_list = ndimage.find_objects(components)

    seeds = np.zeros_like(ink)
    for component_id, bounds in enumerate(bounds_list, 1):
        if bounds is None:
            continue
        rows, columns = bounds
        h = rows.stop - rows.start
        w = columns.stop - columns.start
        # 贯通整页的连通域是扫描黑边或书脊，不是内容（判据与 snap 一致）
        if h > 0.9 * height_px or w > 0.9 * width_px:
            continue
        tall = h > 2.0 * glyph_h
        rule = w > 4.0 * glyph_h and h < 0.6 * glyph_h
        bulky = w * h > 6.0 * glyph_h * glyph_h and h > 1.2 * glyph_h
        if tall or rule or bulky:
            seeds |= components == component_id

    if not seeds.any():
        return []
    radius = max(2, int(round(REGION_DILATE_FACTOR * glyph_h)))
    grown = ndimage.binary_dilation(
        seeds,
        structure=np.ones(
            (radius, max(radius, int(round(radius * REGION_DILATE_ASPECT)))),
            dtype=bool,
        ),
    )
    clusters, cluster_count = ndimage.label(grown)
    regions: list[list[int]] = []
    for cluster_id in range(1, cluster_count + 1):
        rows, columns = ndimage.find_objects(clusters)[cluster_id - 1]
        box = [
            int(columns.start), int(rows.start),
            int(columns.stop - columns.start), int(rows.stop - rows.start),
        ]
        # snap 把整体落在簇里的连通域（图内标注、坐标轴刻度）一并吸进来
        snapped, info = snap(ink, box)
        if info.get("components", 0) == 0:
            continue
        if (
            snapped[2] * snapped[3] < REGION_MIN_GLYPHS * glyph_h * glyph_h
            or snapped[3] < REGION_MIN_HEIGHT * glyph_h
        ):
            continue
        # 贴着纸边的窄条是扫描黑边与邻页透字，不是内容；真图不会又贴边又细长
        touches_border = (
            snapped[0] <= 1 or snapped[1] <= 1
            or snapped[0] + snapped[2] >= width_px - 1
            or snapped[1] + snapped[3] >= height_px - 1
        )
        if touches_border and min(snapped[2], snapped[3]) < 4.0 * glyph_h:
            continue
        regions.append(snapped)

    # 膨胀后仍可能有两簇吸附到重叠的框：合并，否则同一块墨迹会被裁两次
    merged: list[list[int]] = []
    for box in sorted(regions, key=lambda b: (-b[2] * b[3])):
        for index, kept in enumerate(merged):
            if (
                box[0] < kept[0] + kept[2] and kept[0] < box[0] + box[2]
                and box[1] < kept[1] + kept[3] and kept[1] < box[1] + box[3]
            ):
                x0 = min(box[0], kept[0]); y0 = min(box[1], kept[1])
                x1 = max(box[0] + box[2], kept[0] + kept[2])
                y1 = max(box[1] + box[3], kept[1] + kept[3])
                merged[index] = [x0, y0, x1 - x0, y1 - y0]
                break
        else:
            merged.append(box)

    bands = line_bands(ink, content_w)
    result = []
    for index, box in enumerate(sorted(merged, key=lambda b: (b[1], b[0])), 1):
        x, y, w, h = box
        region_ink = ink[y:y + h, x:x + w]
        labels_in, taken = ndimage.label(region_ink)
        result.append({
            "id": f"r{index}",
            "box": box,
            "components": int(taken),
            "ink_px": int(region_ink.sum()),
            "printed_rows": sum(
                1 for a, b in bands if a < y + h and y < b + 1
            ),
            "glyph_h": round(glyph_h, 1),
        })
    return result


def region_overlay(
    png: Path, out: Path, regions: list[dict], step: int = GRID,
) -> Path:
    """候选区域画在整页图上并标号，供模型认领。"""
    img = Image.open(png).convert("RGB")
    d = ImageDraw.Draw(img)
    for x in range(0, img.width, step):
        d.line([(x, 0), (x, img.height)], fill=(235, 235, 235), width=1)
    for y in range(0, img.height, step):
        d.line([(0, y), (img.width, y)], fill=(235, 235, 235), width=1)
    for region in regions:
        x, y, w, h = region["box"]
        d.rectangle([x, y, x + w, y + h], outline=(0, 160, 0), width=4)
        tag = region["id"]
        d.rectangle([x, max(0, y - 30), x + 14 + 18 * len(tag), y], fill=(0, 160, 0))
        d.text((x + 6, max(0, y - 26)), tag, fill=(255, 255, 255))
    img.save(out)
    return out


def crop(png: Path, box: list[int], out: Path, pad: int = 12) -> None:
    img = Image.open(png)
    x, y, w, h = box
    out.parent.mkdir(parents=True, exist_ok=True)
    img.crop((max(0, x - pad), max(0, y - pad),
              min(img.width, x + w + pad), min(img.height, y + h + pad))).save(out)


def ink_coverage(ink: np.ndarray, boxes: list[list[int]]) -> dict:
    """墨迹里有多少落在给定框之外。用于「文字行数」以外的第二重体检。"""
    H, W = ink.shape
    cov = np.zeros_like(ink)
    for x, y, w, h in boxes:
        cov[max(0, y):min(H, y + h), max(0, x):min(W, x + w)] = True
    resid = ink & ~cov
    total = int(ink.sum())
    return {"ink_px": total, "outside_px": int(resid.sum()),
            "outside_ratio": round(int(resid.sum()) / max(total, 1), 5)}
