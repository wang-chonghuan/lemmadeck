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


if __name__ == "__main__":
    unittest.main()
