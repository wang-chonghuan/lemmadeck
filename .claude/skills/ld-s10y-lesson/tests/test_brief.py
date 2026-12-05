"""STEMROBIN-199: 备料 capability 的三条判据。

三条都是跑 `brief` 当场踩到的，不是想出来的：

1. `finalize` 失败时**照样写** audit.json。所以「audit.json 在」不等于这页收口过了。
   按文件存在判断，会把一页没转写的页标成「已验收，别动」，外部 agent 就跳过它，
   整课少一页还一路绿到装订。
2. 全书图库里混着 `tbl-pNNNN-NN` 这种表格 id。拿 `\d+` 去抓第一串数字，
   `tbl-p0220-01` 会算成 220，把图号窗口推到两百开外。
3. `brief` 会往 artifacts 下建持久 page.md。只是想看一课要动哪些页时也建，
   894 课预检一遍就在仓库里铺出几千个空壳；`--dry` 必须一个都不建。
"""
from __future__ import annotations

import argparse
import json
import sys
import tempfile
import unittest
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import p2c


def book_at(root: Path, book: str = "7a") -> argparse.Namespace:
    (root / book / "pages").mkdir(parents=True, exist_ok=True)
    return argparse.Namespace(root=str(root), book=book)


def write_page(a, page: int, audit: dict) -> None:
    page_dir = p2c._page_dir(a, page)
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "audit.json").write_text(json.dumps(audit), encoding="utf-8")


class AcceptedPageTests(unittest.TestCase):
    def test_failed_finalize_leaves_an_audit_but_the_page_is_not_done(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = book_at(Path(tmp))
            write_page(a, 253, {"page": 253, "lines_printed": 26, "lines_md": 0,
                                "errors": ["行数对不上：印刷 26 行，块体 0 行"]})
            self.assertFalse(p2c._page_is_accepted(a, 253))

    def test_a_green_audit_counts_as_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = book_at(Path(tmp))
            write_page(a, 252, {"page": 252, "lines_printed": 14, "lines_md": 14,
                                "errors": []})
            self.assertTrue(p2c._page_is_accepted(a, 252))

    def test_a_page_with_no_audit_is_not_accepted(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = book_at(Path(tmp))
            (p2c._page_dir(a, 254)).mkdir(parents=True, exist_ok=True)
            self.assertFalse(p2c._page_is_accepted(a, 254))


class FigureWindowTests(unittest.TestCase):
    def test_tables_do_not_move_the_figure_window(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = book_at(Path(tmp))
            write_page(a, 252, {"lines_md": 14, "errors": [],
                                "figures": [{"id": "fig-56"}, {"id": "fig-57"}]})
            write_page(a, 220, {"lines_md": 9, "errors": [],
                                "figures": [{"id": "tbl-p0220-01"}]})
            write_page(a, 315, {"lines_md": 9, "errors": [],
                                "figures": [{"id": "fig-67"}]})
            window = p2c._figure_window(a, 252, 255)
            self.assertIn("图 58", window)
            self.assertIn("图 66", window)
            self.assertNotIn("221", window)

    def test_figures_on_an_accepted_first_page_belong_to_the_previous_lesson(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = book_at(Path(tmp))
            write_page(a, 252, {"lines_md": 14, "errors": [],
                                "figures": [{"id": "fig-57"}]})
            self.assertIn("图 58", p2c._figure_window(a, 252, 255))


class DryRunTests(unittest.TestCase):
    def test_the_scaffold_write_is_behind_the_dry_flag(self):
        """只是冒烟：确认建 page.md 那一步受 --dry 管。端到端那条要跑真 PDF，太重，
        实跑验证记在工单里。"""
        import inspect
        source = inspect.getsource(p2c.cmd_brief)
        self.assertIn("not md_path.exists() and not a.dry", source,
                      "建持久 page.md 的那一步必须受 --dry 管住")


class GapOrphanTests(unittest.TestCase):
    """STEMROBIN-199 第二轮：派活之前要知道这一册会不会顺手改写别的课。

    7a 实测有 5 个接不上的 `cont` 块，它们跨着没转写的页洞，assemble 只记 warning
    就把它们挂到前面那张还没收口的卡片上（STEMROBIN-201）。相邻页接不上是另一回事
    —— 那只是标注错，内容本来就属于附近那一课，不该跟着一起拦。
    """

    def _scan(self, stream):
        import assemble as AS
        real = AS.load_stream
        AS.load_stream = lambda *args, **kwargs: stream
        try:
            return p2c._gap_orphans(argparse.Namespace(root="/x", book="7a"))
        finally:
            AS.load_stream = real

    @staticmethod
    def _block(page, index, kind, **extra):
        return {"kind": kind, "lines": ["x"], "page": page,
                "ref": f"p{page:04d}#{index}", **extra}

    def test_a_cont_across_an_untranscribed_hole_is_reported(self):
        stream = [
            self._block(16, 1, "h3", lines=["3. 分母不同的分式的和"]),
            self._block(16, 2, "p"),
            self._block(33, 1, "ex", cont=True, label="82"),
        ]
        found = self._scan(stream)
        self.assertEqual(len(found), 1, found)
        self.assertEqual(found[0]["from_page"], 16)
        self.assertEqual(found[0]["page"], 33)

    def test_a_cont_on_the_very_next_page_is_not_reported(self):
        """相邻页：页洞不存在，只是标注错，归属没错。"""
        stream = [
            self._block(20, 1, "h3", lines=["6. 分子的质量"]),
            self._block(20, 2, "p"),
            self._block(21, 1, "p", cont=True),
        ]
        self.assertEqual(self._scan(stream), [])

    def test_a_cont_that_pairs_normally_is_not_reported(self):
        stream = [
            self._block(20, 1, "h3", lines=["标题"]),
            self._block(20, 2, "p", open=True),
            self._block(21, 1, "p", cont=True),
        ]
        self.assertEqual(self._scan(stream), [])


class HeadingIsCardTests(unittest.TestCase):
    """落进本课的孤儿块挡不住，落进别的课的由 --lesson 挡（STEMROBIN-202）。

    所以派活前必须分清这两种。实测 8p `phy8-c2-s1-n27`「力」：页 140 有个孤儿块，
    上一块在页 122，中间 125–139 整段没转写，于是它被算进了「27. 力」——
    而这门课只有物理页 122–124。交付出去就是把别处的课文写进本课。
    """

    def test_a_numbered_heading_matches_its_card(self):
        card = {"id": "phy8-c2-s1-n27", "title": "力"}
        self.assertTrue(p2c._heading_is_card(card, "27. 力"))

    def test_a_bold_heading_still_matches(self):
        card = {"id": "phy8-c2-s4-n60", "title": "力和动量"}
        self.assertTrue(p2c._heading_is_card(card, "**60. 力和动量**"))

    def test_a_different_lesson_with_an_overlapping_title_does_not_match(self):
        """「力」是「电磁力」的子串——按文字包含去判会把两门课混成一门。"""
        card = {"id": "phy8-c2-s1-n27", "title": "力"}
        self.assertFalse(p2c._heading_is_card(card, "32. 电磁力"))

    def test_an_unnumbered_card_falls_back_to_the_title(self):
        card = {"id": "phy8-c3-summary", "title": "第三章　提要"}
        self.assertTrue(p2c._heading_is_card(card, "**第三章　提要**"))
        self.assertFalse(p2c._heading_is_card(card, "**第四章　提要**"))

    def test_no_heading_matches_nothing(self):
        self.assertFalse(p2c._heading_is_card({"id": "x-n1", "title": "甲"}, None))


if __name__ == "__main__":
    unittest.main()
