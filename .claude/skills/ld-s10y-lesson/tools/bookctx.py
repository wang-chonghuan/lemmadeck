"""一册一份持久的公共上下文，从目录生成。

为什么要它（STEMROBIN-211）：交付一课时每个单元都是全新子代理，它只有自己那份
brief。brief 以前只给指针（「完整字段表在 X」「先读 Y 一眼」），于是单元自己出门
找资料——实测 `phy8-c2-s3-n48` 的 `edition` 单元 35 次 Bash 里有 `grep -rl
historical_entities` 全仓库、翻兄弟课 `n43`/`n51`、翻 `4m` 找先例。而每多一次
调用，整个上下文就被原样重读一遍：那一跑 cacheRead 占 96.4%，output 只占 0.57%。

一册的事实（印刷页偏移、章节层级、题号约定）和读了哪几页无关，也不随课变，所以
生成一次、入库、所有 brief 指同一份。单元读这一个文件就够，不用再翻别的课。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import assemble

REPO = Path(__file__).resolve().parents[4]
ARTIFACTS = REPO / "ssot-resources" / "soviet10year-textbooks" / "artifacts"
TOCS = REPO / "ssot-resources" / "soviet10year-textbooks" / "toc"


def _toc_path(book: str) -> Path:
    """驱动用哪份目录，这里就得用同一份。

    一册下可能有 `zh.json` 和 `en.json`，层级与标题都不一样。驱动
    （`pages2lesson/tools/p2l.py` 的 `_toc_path`）优先 `zh`；按字母序取第一个会拿到
    `en`，于是公共上下文描述的是另一个语言版本的书，而单元照着它写课。
    """
    candidates = sorted((TOCS / book).glob("*.json"))
    if not candidates:
        raise ValueError(f"{TOCS / book} 下没有目录文件")
    preferred = [path for path in candidates if path.stem == "zh"]
    return (preferred or candidates)[0]


def _show(path: Path) -> str:
    """路径写成仓库相对的；不在仓库里（测试里把目录换到临时盘）就原样写。"""
    try:
        return str(path.relative_to(REPO))
    except ValueError:
        return str(path)


def _nbsp(text: str | None) -> str:
    """目录里用全角空格分隔章号与章名，原样留着，只是别让它在表格里看不见。"""
    return (text or "").replace("　", " ").strip()


def render(book: str) -> str:
    book_dir = ARTIFACTS / book
    toc = json.loads(_toc_path(book).read_text(encoding="utf-8"))
    headings = assemble.toc_headings(toc)
    cards = [c for c in assemble._toc_cards(toc) if isinstance(c.get("page"), int)]
    cards.sort(key=lambda c: c["page"])
    offset = assemble.printed_page_offset(book_dir) if book_dir.is_dir() else None

    transcribed = sorted(
        int(d.name) for d in (book_dir / "pages").glob("[0-9]*")
        if d.name.isdigit() and (d / "page.json").is_file()
    ) if (book_dir / "pages").is_dir() else []
    delivered = sorted(
        d.name for d in (book_dir / "lessons").glob("*") if d.is_dir()
    ) if (book_dir / "lessons").is_dir() else []

    lines: list[str] = []
    add = lines.append
    add(f"# {book} 册级公共上下文")
    add("")
    add("**这个文件是生成的**，别手改："
        f" `p2c.py bookctx --book {book}`（源头是 `{_show(_toc_path(book))}`）。")
    add("")
    add("一册的事实和你这一课读了哪几页无关。要层级、页码换算、题号约定，看这里就够，")
    add("**不要去翻别的课的产物找先例**——那是上一次抽取的结果，不是规则。")
    add("")
    add("## 这册是什么")
    add("")
    add(f"- 书册代号 `{book}`，{_nbsp(toc.get('title'))}")
    add(f"- 学科 `{toc.get('subject')}`，年级 `{toc.get('grade')}`")
    if toc.get("authority"):
        add(f"- 来源 {_nbsp(toc.get('authority'))}")
    add("")
    add("## 印刷页 → PDF 页")
    add("")
    if offset is None:
        add("**还算不出**：这册还没有一页 `page.json` 带着 `printed_page`。")
        add("第一页转写完就有了。目录里的页码都是**印刷页**。")
    else:
        add(f"**PDF 页 = 印刷页 + {offset}**（一册之内恒定，实测自本册已转写的页）。")
        add("目录里的页码都是印刷页，brief 里给你的 PDF 页已经换算过了。")
    add("")
    add("## 章节层级")
    add("")
    add("`chapter` 取浅的那层（编／部分），`section` 取深的那层（原书印的「第N章」)。")
    add("这是库里 chapter 与 section 都有值的课的形状，照着来，别自己另立一套。")
    add("")
    add("| 卡片 id | 印刷页 | chapter | section | 标题 |")
    add("|---|---|---|---|---|")
    for card in cards:
        chapter, section = headings.get(card.get("id"), (None, None))
        add("| `{id}` | {page} | {ch} | {se} | {title} |".format(
            id=card.get("id"), page=card["page"],
            ch=_nbsp(chapter) or "—", se=_nbsp(section) or "—",
            title=_nbsp(card.get("title")) or "—"))
    add("")
    add("## 题号约定")
    add("")
    numbering = _nbsp(toc.get("numbering"))
    add(numbering or "目录没写。")
    add("")
    add("## 这册现在抽到哪儿了")
    add("")
    add(f"- 目录卡片 {len(cards)} 张，已交付 {len(delivered)} 课")
    add(f"- 已转写 {len(transcribed)} 页"
        + (f"（PDF {transcribed[0]}–{transcribed[-1]}）" if transcribed else ""))
    add("")
    add("已交付只说明那一课的产物在盘上，**不说明它是对的**，也不是你该模仿的范例。")
    return "\n".join(lines) + "\n"


def write(book: str) -> Path:
    target = ARTIFACTS / book / "context.md"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(render(book), encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--book", required=True, help="书册代号，或 all")
    args = parser.parse_args(argv)
    # `all` 只走已经有产物目录的册：目录里还有几册（10-11pr、7-9pr）从没抽过，
    # 给它们建 artifacts 目录会让 audit.py 看见空壳。
    books = (
        sorted(d.name for d in TOCS.glob("*")
               if d.is_dir() and (ARTIFACTS / d.name).is_dir())
        if args.book == "all" else [args.book]
    )
    failed = 0
    for book in books:
        try:
            path = write(book)
        except ValueError as exc:
            print(f"ERROR: {book}: {exc}", file=sys.stderr)
            failed += 1
            continue
        print(f"[bookctx] {_show(path)}")
    return 2 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
