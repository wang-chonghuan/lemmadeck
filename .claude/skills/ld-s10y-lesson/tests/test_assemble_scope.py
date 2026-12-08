"""STEMROBIN-202：交付一课就只写这一课。

`assemble` 的参数是书不是课：它每次读整本、切出全部小节、把全部小节都写一遍。
所以「生成一课、入库一课」实际发生的是整本被重写，只不过多数课碰巧内容没变、
看不出来。碰巧变了的那一课就被改坏 —— STEMROBIN-199 交付 alg7-c4-s3-n42 时，
alg7-c1-s1-n3 凭空多出一道来自 17 页之外的题。

`--lesson` 给出本次交付的范围：范围外的课照算（课边界、题号、图号都要整本才算得
出来），但算出来跟盘上不一样就不写，归到一条警告里列名。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
SKILL = TOOLS.parent
PROFILE = SKILL / "profiles" / "modern-us-neutral.json"
sys.path.insert(0, str(TOOLS))

import assemble


def write_page(book: Path, page: int, title: str, body: str) -> None:
    path = book / "pages" / f"{page:04d}" / "page.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "meta": {"page": page, "printed_page": page},
        "blocks": [
            {"kind": "h3", "lines": [title], "open": False},
            {"kind": "p", "lines": [body], "open": False},
        ],
    }, ensure_ascii=False), encoding="utf-8")


def prose_text(book: Path, lesson_id: str) -> str:
    lesson = json.loads((book / "lessons" / lesson_id / "lesson.json")
                        .read_text(encoding="utf-8"))
    return lesson["prose"][0]["text"]


def warnings_of(book: Path) -> list[str]:
    return json.loads((book / "book.json").read_text(encoding="utf-8"))["audit"]["warnings"]


class AssembleScopeTest(unittest.TestCase):
    """两课一册：第 1 课是本次交付，第 2 课是无辜的邻居。"""

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.book = Path(self._temp.name) / "sample"
        write_page(self.book, 1, "1. 甲", "甲文一。")
        write_page(self.book, 2, "2. 乙", "乙文一。")
        self._run()
        # 两课都已落盘，后面每个用例再改页、重跑
        self.assertEqual(prose_text(self.book, "1-甲"), "甲文一。")
        self.assertEqual(prose_text(self.book, "2-乙"), "乙文一。")

    def _run(self, scope: set[str] | None = None) -> int:
        with patch.object(assemble.mathcheck, "collect_and_check", return_value=([], [])):
            return assemble.run(self.book, None, PROFILE, strict=False, scope=scope)

    def test_a_lesson_outside_the_delivery_is_not_rewritten(self) -> None:
        write_page(self.book, 1, "1. 甲", "甲文二。")
        write_page(self.book, 2, "2. 乙", "乙文二。")

        self._run(scope={"1-甲"})

        self.assertEqual(prose_text(self.book, "1-甲"), "甲文二。",
                         "本次交付的课应该照常写")
        self.assertEqual(prose_text(self.book, "2-乙"), "乙文一。",
                         "交付第 1 课却把第 2 课也改了")

    def test_the_skipped_lesson_is_named_in_a_warning(self) -> None:
        write_page(self.book, 2, "2. 乙", "乙文二。")

        self._run(scope={"1-甲"})

        hits = [w for w in warnings_of(self.book) if "2-乙" in w]
        self.assertEqual(len(hits), 1,
                         f"没在警告里点名被跳过的课：{warnings_of(self.book)}")
        self.assertIn("未写入", hits[0])

    def test_skipping_a_lesson_is_not_an_error(self) -> None:
        """交付一门课的人管不了另一门课为什么会变。

        门禁要是为这个红，跑的人就学会无视它了 —— STEMROBIN-199 两课的 assemble
        退出码都是 1，外部 agent 两次都照跑不误。
        """
        write_page(self.book, 2, "2. 乙", "乙文二。")

        with patch.object(assemble.mathcheck, "collect_and_check", return_value=([], [])):
            code = assemble.run(self.book, None, PROFILE, strict=True, scope={"1-甲"})

        self.assertEqual(code, 0, "范围外的课有变化不该让门禁变红")
        errors = json.loads((self.book / "book.json").read_text(
            encoding="utf-8"))["audit"]["errors"]
        self.assertEqual(errors, [])

    def test_without_a_scope_every_lesson_is_still_written(self) -> None:
        """不给 --lesson 时行为必须与今天一致，否则会打断既有调用方。"""
        write_page(self.book, 1, "1. 甲", "甲文二。")
        write_page(self.book, 2, "2. 乙", "乙文二。")

        self._run()

        self.assertEqual(prose_text(self.book, "1-甲"), "甲文二。")
        self.assertEqual(prose_text(self.book, "2-乙"), "乙文二。")

    def test_an_unchanged_lesson_outside_the_delivery_is_not_reported(self) -> None:
        """范围外但内容没变的课不该出现在警告里，否则每次交付都刷出一屏噪声。"""
        write_page(self.book, 1, "1. 甲", "甲文二。")

        self._run(scope={"1-甲"})

        self.assertEqual([w for w in warnings_of(self.book) if "2-乙" in w], [])


class FirstDeliveryTest(unittest.TestCase):
    """首次交付的新课还不在 book.json 里，--lesson 不能因此把它拦在门外。

    STEMROBIN-204 的实验里，8p phy8-c2-s3-n43 是这一册的第一门课，
    命令行预检 validate_lesson_owner 直接抛 ValueError，整条产线过不去。
    """

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.book = Path(self._temp.name) / "sample"
        write_page(self.book, 1, "1. 甲", "甲文一。")
        write_page(self.book, 2, "2. 乙", "乙文一。")

    def _run(self, scope, strict=False):
        with patch.object(assemble.mathcheck, "collect_and_check", return_value=([], [])):
            return assemble.run(self.book, None, PROFILE, strict=strict, scope=scope)

    def test_a_lesson_that_does_not_exist_yet_is_still_written(self) -> None:
        self._run(scope={"1-甲"})

        self.assertEqual(prose_text(self.book, "1-甲"), "甲文一。",
                         "首次交付的课没写出来")
        self.assertFalse((self.book / "lessons" / "2-乙" / "lesson.json").is_file(),
                         "范围外的课不该被写出来")

    def test_a_mistyped_lesson_id_is_an_error(self) -> None:
        """打错 id 的后果是一门课都不写，而且静悄悄的——必须红。"""
        code = self._run(scope={"1-甲", "3-丙"}, strict=True)

        self.assertEqual(code, 1)
        errors = json.loads((self.book / "book.json").read_text(
            encoding="utf-8"))["audit"]["errors"]
        self.assertTrue([e for e in errors if "3-丙" in e],
                        f"没点名找不到的课：{errors}")

    def test_naming_every_lesson_is_not_an_error(self) -> None:
        self.assertEqual(self._run(scope={"1-甲", "2-乙"}, strict=True), 0)




def write_toc(path: Path, cards: list[tuple[str, int, int, str]]) -> Path:
    """cards: (id, printedNumber, printed page, title)"""
    path.write_text(json.dumps({
        "book": "sample", "contents": [{
            "kind": "chapter", "id": "c1", "title": "第一章", "lessons": [
                {"id": cid, "printedNumber": num, "page": page, "title": title}
                for cid, num, page, title in cards
            ],
        }],
    }, ensure_ascii=False), encoding="utf-8")
    return path


class LessonWindowTest(unittest.TestCase):
    """STEMROBIN-206：交付一课只读这一课的页，加上一页和下一页。

    `assemble` 读整本不是性能问题，是正确性问题：它把全书 300 页的像素误读、
    开放块、题号空洞全都拉进一次只想交付一课的交付里。窗口来自目录 —— 目录在盘
    上，印刷页到 PDF 页的偏移一册之内恒定，所以一课要读哪几页是算得出来的。
    """

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.book = Path(self._temp.name) / "sample"
        # 印刷页 = PDF 页 - 2，三课分别起于印刷页 1、4、6
        for printed, page in ((1, 3), (2, 4), (3, 5), (4, 6), (5, 7), (6, 8), (7, 9)):
            path = self.book / "pages" / f"{page:04d}" / "page.json"
            path.parent.mkdir(parents=True, exist_ok=True)
            blocks = []
            if printed in (1, 4, 6):
                blocks.append({"kind": "h3",
                               "lines": [f"{ {1: 1, 4: 2, 6: 3}[printed] }. 第{printed}页起"],
                               "open": False})
            blocks.append({"kind": "p", "lines": [f"印刷第 {printed} 页。"], "open": False})
            path.write_text(json.dumps(
                {"meta": {"page": page, "printed_page": printed}, "blocks": blocks},
                ensure_ascii=False), encoding="utf-8")
        self.toc = write_toc(Path(self._temp.name) / "toc.json", [
            ("s-1", 1, 1, "第1页起"), ("s-2", 2, 4, "第4页起"), ("s-3", 3, 6, "第6页起"),
        ])

    def test_the_offset_is_read_off_a_page(self) -> None:
        self.assertEqual(assemble.printed_page_offset(self.book), 2)

    def test_the_window_is_the_lesson_plus_one_page_either_side(self) -> None:
        # 第 2 课：印刷 4–5 是它自己，下一课起于印刷 6；前后各加一页 → 印刷 3–7
        self.assertEqual(assemble.lesson_window(self.book, "s-2", self.toc),
                         [5, 6, 7, 8, 9])

    def test_the_last_lesson_still_gets_a_following_page(self) -> None:
        self.assertEqual(assemble.lesson_window(self.book, "s-3", self.toc),
                         [7, 8, 9])

    def test_an_unknown_card_is_an_error(self) -> None:
        with self.assertRaises(ValueError) as caught:
            assemble.lesson_window(self.book, "s-9", self.toc)
        self.assertIn("目录里没有卡片", str(caught.exception))

    def test_too_wide_a_window_is_refused_and_says_how_to_override(self) -> None:
        with self.assertRaises(ValueError) as caught:
            assemble.lesson_window(self.book, "s-2", self.toc, max_pages=3)
        self.assertIn("--max-pages 5", str(caught.exception))
        self.assertEqual(assemble.lesson_window(self.book, "s-2", self.toc, max_pages=5),
                         [5, 6, 7, 8, 9])

    def _only(self, card_id: str) -> int:
        with patch.object(assemble.mathcheck, "collect_and_check", return_value=([], [])):
            return assemble.run(self.book, self.toc, PROFILE, strict=True, only=card_id)

    def test_only_reads_the_window_and_writes_one_lesson(self) -> None:
        self.assertEqual(self._only("s-2"), 0)

        written = sorted(d.name for d in (self.book / "lessons").iterdir())
        self.assertEqual(written, ["s-2"], "交付一课却写出了别的课")
        index = json.loads((self.book / "book.json").read_text(encoding="utf-8"))
        self.assertEqual(index["audit"]["scope"], ["s-2"])
        self.assertEqual(index["audit"]["read_pages"], [5, 6, 7, 8, 9],
                         "读的页超出了窗口")

    def test_a_second_lesson_joins_the_index_instead_of_replacing_it(self) -> None:
        self._only("s-2")
        self._only("s-3")

        index = json.loads((self.book / "book.json").read_text(encoding="utf-8"))
        self.assertEqual([row["card_id"] for row in index["lessons"]], ["s-2", "s-3"],
                         "后一次窄读把前一次的索引行冲掉了")

    def test_the_whole_book_audit_survives_a_narrow_run(self) -> None:
        with patch.object(assemble.mathcheck, "collect_and_check", return_value=([], [])):
            assemble.run(self.book, self.toc, PROFILE, strict=False)
        before = json.loads((self.book / "book.json").read_text(
            encoding="utf-8"))["audit"]

        self._only("s-2")

        after = json.loads((self.book / "book.json").read_text(encoding="utf-8"))
        self.assertEqual(after["audit"], before,
                         "窄读把整册的对账记录抹掉了——整册还剩什么没收口就没人知道了")
        self.assertEqual(after["scoped_audit"]["scope"], ["s-2"])

    def test_closure_still_fires_when_the_boundary_page_is_missing(self) -> None:
        """窗口特意把下一张卡的首页读进来，就是为了这条检查。

        少了这条，本课越过边界的那几道题是**静默**丢的：装订照样产出一课、本卡自己
        的题号照样连续、页级行数对账照样全绿。实测连续让三课漏题。
        """
        # 第 3 课起于印刷页 6（PDF 8）。把它撤掉，第 2 课就无从收口。
        (self.book / "pages" / "0008" / "page.json").unlink()

        self._only("s-2")

        audit = json.loads((self.book / "book.json").read_text(
            encoding="utf-8"))["scoped_audit"]
        self.assertEqual([card["card_id"] for card in audit["unclosed_cards"]], ["s-2"],
                         "窄读把收口检查跳掉了——越过边界的题会静默丢失")
        # 这里只报不拦；拦是 pages2lesson 驱动的事（它把本卡的 unclosed_card 当硬失败）。
        self.assertTrue(any("没收完" in w for w in audit["warnings"]))

    def test_only_without_a_toc_is_refused(self) -> None:
        with patch.object(assemble.mathcheck, "collect_and_check", return_value=([], [])):
            self.assertEqual(
                assemble.run(self.book, None, PROFILE, strict=True, only="s-2"), 2)


if __name__ == "__main__":
    unittest.main()


def write_nested_toc(path: Path) -> Path:
    """两层目录：`contents` 是编，它的 `lessons` 是「第N章」，`topics` 才是课。"""
    path.write_text(json.dumps({
        "book": "sample",
        "contents": [
            {"kind": "chapter", "id": "part1", "title": "第一编　热现象", "lessons": [
                {"id": "part1-ch1", "title": "第一章　分子运动论", "page": 1, "topics": [
                    {"id": "n1", "printedNumber": 1, "page": 1, "title": "甲"},
                    {"id": "n2", "printedNumber": 2, "page": 2, "title": "乙"},
                ]},
                # 没有带编号的 topic，所以这一层自己就是一张卡
                {"id": "part1-ex", "title": "练习", "page": 3},
            ]},
            {"kind": "appendix", "id": "appendix", "title": "附录", "page": 4},
        ],
    }, ensure_ascii=False), encoding="utf-8")
    return path


class TocHeadingsTest(unittest.TestCase):
    """STEMROBIN-211：章节名从目录的层级取，不从读到的页里取。

    窄读的窗口只有本课那两三页，章标题印在几十页之前，所以窗口里看不到它。
    以前的回退只认「这张卡以前交付过的 lesson.json」——一课第一次交付时它是空的，
    于是 `chapter`/`section` 空着进库，发布器拼出来的 `concept` 也是空的
    （实测 `sr_lessons` 496 行里 113 行如此）。层级是书的事实，和读了哪几页无关。
    """

    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.toc = json.loads(
            write_nested_toc(self.root / "toc.json").read_text(encoding="utf-8"))

    def test_a_topic_takes_the_part_as_chapter_and_the_printed_chapter_as_section(self):
        # 库里 chapter 与 section 都有值的课全是这个形状（实测 9p）：浅的那层进
        # chapter，原书印的「第N章」进 section。
        self.assertEqual(
            assemble.toc_headings(self.toc)["n1"],
            ("第一编　热现象", "第一章　分子运动论"),
        )

    def test_a_card_that_is_itself_the_chapter_level_gets_no_section(self):
        # 它的标题已经是课名了，再抄进 section 只是重复。
        self.assertEqual(
            assemble.toc_headings(self.toc)["part1-ex"], ("第一编　热现象", None))

    def test_a_whole_book_appendix_has_neither(self):
        self.assertEqual(assemble.toc_headings(self.toc)["appendix"], (None, None))

    def test_the_toc_beats_a_stale_lesson_on_disk(self):
        book = self.root / "sample"
        lesson = book / "lessons" / "n1" / "lesson.json"
        lesson.parent.mkdir(parents=True, exist_ok=True)
        lesson.write_text(json.dumps(
            {"chapter": "上次抽到的章", "section": None}), encoding="utf-8")
        self.assertEqual(
            assemble.inherited_headings(book, "n1", self.toc),
            ("第一编　热现象", "第一章　分子运动论"),
        )

    def test_without_a_toc_it_still_falls_back_to_disk(self):
        book = self.root / "sample"
        lesson = book / "lessons" / "n1" / "lesson.json"
        lesson.parent.mkdir(parents=True, exist_ok=True)
        lesson.write_text(json.dumps(
            {"chapter": "盘上的章", "section": "盘上的节"}), encoding="utf-8")
        self.assertEqual(
            assemble.inherited_headings(book, "n1"), ("盘上的章", "盘上的节"))

    def test_an_empty_lesson_on_disk_does_not_shadow_the_index(self):
        # 回退链的顺序：目录 → 盘上的课 → 索引。盘上那份课全空时不能就此收手，
        # 否则索引里那一行（以前整本读时算出来的）就被一个空值挡住了。
        book = self.root / "sample"
        lesson = book / "lessons" / "n1" / "lesson.json"
        lesson.parent.mkdir(parents=True, exist_ok=True)
        lesson.write_text(json.dumps({"chapter": None, "section": None}), encoding="utf-8")
        (book / "book.json").write_text(json.dumps(
            {"lessons": [{"card_id": "n1", "chapter": "索引的章", "section": "索引的节"}]},
            ensure_ascii=False), encoding="utf-8")
        self.assertEqual(
            assemble.inherited_headings(book, "n1"), ("索引的章", "索引的节"))
