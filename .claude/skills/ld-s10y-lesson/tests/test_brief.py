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


if __name__ == "__main__":
    unittest.main()
