from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))
import assemble


def h3(text: str) -> dict:
    return {"kind": "h3", "lines": [text], "page": 193, "printed_page": 181}


def title_of(text: str) -> str:
    return assemble.cut_lessons([h3(text)])[0]["title"]


class FootnoteMarkInTheTitle(unittest.TestCase):
    """原书在小节标题末尾印的脚注标记不该跟着课题进库。"""

    def test_a_trailing_footnote_superscript_is_dropped(self):
        lesson = assemble.cut_lessons([h3("48. 行星的运动$^{1}$")])[0]
        self.assertEqual(lesson["title"], "行星的运动")
        self.assertEqual(lesson["number"], "48")

    def test_the_printed_heading_keeps_it(self):
        # 印刷事实不丢：lesson.md 的 h1 走 printed_title。
        lesson = assemble.cut_lessons([h3("48. 行星的运动$^{1}$")])[0]
        self.assertEqual(lesson["printed_title"], "48. 行星的运动$^{1}$")

    def test_the_braceless_form_is_dropped_too(self):
        self.assertEqual(title_of("48. 行星的运动$^1$"), "行星的运动")

    def test_two_markers_in_a_row_are_dropped(self):
        self.assertEqual(title_of("7. 分子运动$^{1}$$^{2}$"), "分子运动")

    def test_real_maths_in_a_title_is_left_alone(self):
        for printed, expected in [
            ("39．式$y=ax^2$给出的函数及其图象", "式$y=ax^2$给出的函数及其图象"),
            ("35. 函数 $y=\\sqrt{x}$ 和它的图象", "函数 $y=\\sqrt{x}$ 和它的图象"),
            ("19. 等比数列前$n$项的和的公式", "等比数列前$n$项的和的公式"),
            ("12. 一摩尔是 $6\\times10^{23}$", "一摩尔是 $6\\times10^{23}$"),
        ]:
            with self.subTest(printed=printed):
                self.assertEqual(title_of(printed), expected)

    def test_a_title_that_is_nothing_but_a_marker_is_kept_as_is(self):
        # 剥干净会得到空标题，那比带标记更糟；宁可原样留着让人看见。
        self.assertEqual(title_of("9. $^{1}$"), "$^{1}$")

    def test_the_toc_card_can_now_be_claimed(self):
        """printedName 认领要求标题严格相等，带着标记就认领不上，课就没地址。"""
        card = {
            "id": "phy8-c2-s3-n48",
            "kind": "topic",
            "number": "2.3.48",
            "title": "行星的运动",
            "page": 181,
            "printedNumber": 48,
            "source": {"printedName": "48. 行星的运动"},
        }
        lessons = assemble.cut_lessons([h3("48. 行星的运动$^{1}$")])
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "toc.json"
            path.write_text(json.dumps(
                {"contents": [{"kind": "chapter", "lessons": [
                    {"kind": "section", "title": "第六章", "page": 180,
                     "topics": [card]}]}]}, ensure_ascii=False), encoding="utf-8")
            warnings = assemble.check_toc(lessons, path, "8p")
        self.assertEqual(lessons[0].get("card_id"), "phy8-c2-s3-n48")
        self.assertEqual([w for w in warnings if "未认领" in w], [])


class PrintedDecorationsOnTheHeading(unittest.TestCase):
    """编号上的印刷装饰认不出来，课就认领不到目录卡片、没有地址。"""

    def test_the_optional_material_marker_does_not_hide_the_number(self):
        for printed, number, title in [
            # 原书给选学条目印的角标。页单元为过字符白名单写成 LaTeX 上标，
            # 整个编号也可能被一起包进数学里。
            ("77$^{*}$. 三角函数的连续性", "77", "三角函数的连续性"),
            ("$114^{*}$. 自然对数作为具有可变积分上限的积分",
             "114", "自然对数作为具有可变积分上限的积分"),
            ("125*. 历史知识", "125", "历史知识"),
            ("33▼．非欧几何．几何和物理", "33", "非欧几何．几何和物理"),
        ]:
            with self.subTest(printed=printed):
                lesson = assemble.cut_lessons([h3(printed)])[0]
                self.assertEqual((lesson["number"], lesson["title"]), (number, title))

    def test_a_full_width_space_also_separates_number_from_title(self):
        # 10c 有些选学条目印的是空格而不是点。
        lesson = assemble.cut_lessons([h3("78$^{*}$　弦长与弦所对的弧长的比的极限")])[0]
        self.assertEqual((lesson["number"], lesson["title"]),
                         ("78", "弦长与弦所对的弧长的比的极限"))

    def test_markdown_bold_written_into_the_heading_is_dropped(self):
        lesson = assemble.cut_lessons([h3("**13. 匀加速运动的位移**")])[0]
        self.assertEqual((lesson["number"], lesson["title"]), ("13", "匀加速运动的位移"))
        # 星号是 cap1 的书写噪声，不是印刷事实，所以 printed_title 也不留。
        self.assertEqual(lesson["printed_title"], "13. 匀加速运动的位移")

    def test_the_marker_is_kept_in_the_printed_heading(self):
        # 选学角标相反：它是原书印出来的，lesson.md 的 h1 该照印。
        lesson = assemble.cut_lessons([h3("125*. 历史知识")])[0]
        self.assertEqual(lesson["printed_title"], "125*. 历史知识")

    def test_an_unnumbered_heading_still_has_no_number(self):
        for printed in ["第一章提要", "**第三章　提要**", "练习 30"]:
            with self.subTest(printed=printed):
                lesson = assemble.cut_lessons([h3(printed)])[0]
                self.assertIsNone(lesson["number"])

    def test_real_maths_is_not_mistaken_for_a_marker(self):
        lesson = assemble.cut_lessons([h3("31. 恒等式$(\\sqrt{a})^2=a$（$a\\geqslant0$）")])[0]
        self.assertEqual(lesson["number"], "31")
        self.assertEqual(lesson["title"], "恒等式$(\\sqrt{a})^2=a$（$a\\geqslant0$）")


if __name__ == "__main__":
    unittest.main()
