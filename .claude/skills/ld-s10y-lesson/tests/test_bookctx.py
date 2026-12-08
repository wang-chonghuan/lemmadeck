"""STEMROBIN-211：一册一份持久的公共上下文。

单元是全新子代理，只有自己那份 brief。brief 以前只给指针，于是单元自己出门找资料
——`phy8-c2-s3-n48` 的 `edition` 单元 35 次 Bash 里有 `grep -rl historical_entities`
全仓库、翻兄弟课、翻别册找先例。每多一次调用，整份上下文被原样重读一遍。

一册的事实（偏移、层级、题号约定）与读了哪几页无关，生成一次给所有 brief 用。
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import bookctx

TOC = {
    "book": "sample", "title": "物理 8年级", "subject": "physics", "grade": "8",
    "numbering": "题号按全书连续印刷序号。",
    "contents": [
        {"kind": "chapter", "id": "part1", "title": "第一编　热现象", "lessons": [
            {"id": "part1-ch1", "title": "第一章　分子运动论", "page": 1, "topics": [
                {"id": "n1", "printedNumber": 1, "page": 1, "title": "甲"},
            ]},
        ]},
    ],
}


class BookContextTest(unittest.TestCase):
    def setUp(self) -> None:
        self._temp = tempfile.TemporaryDirectory()
        self.addCleanup(self._temp.cleanup)
        self.root = Path(self._temp.name)
        self.tocs = self.root / "toc"
        self.artifacts = self.root / "artifacts"
        (self.tocs / "sample").mkdir(parents=True)
        (self.artifacts / "sample").mkdir(parents=True)
        for stem in ("en", "zh"):
            (self.tocs / "sample" / f"{stem}.json").write_text(
                json.dumps(dict(TOC, title=f"{stem} 版"), ensure_ascii=False),
                encoding="utf-8")
        patcher = patch.multiple(bookctx, TOCS=self.tocs, ARTIFACTS=self.artifacts)
        patcher.start()
        self.addCleanup(patcher.stop)

    def _page(self, page: int, printed: int) -> None:
        path = self.artifacts / "sample" / "pages" / f"{page:04d}" / "page.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(
            {"meta": {"page": page, "printed_page": printed}, "blocks": []}),
            encoding="utf-8")

    def test_it_reads_the_same_toc_the_driver_reads(self):
        # 一册下可能同时有 zh 和 en，层级与标题都不一样。按字母序取第一个会拿到
        # en，于是公共上下文描述的是另一个语言版本的书，而单元照着它写课。
        self.assertIn("zh 版", bookctx.render("sample"))
        self.assertNotIn("en 版", bookctx.render("sample"))

    def test_the_page_offset_comes_out_as_a_formula(self):
        self._page(13, 1)
        self.assertIn("PDF 页 = 印刷页 + 12", bookctx.render("sample"))

    def test_without_a_transcribed_page_it_says_so_instead_of_guessing(self):
        text = bookctx.render("sample")
        self.assertIn("还算不出", text)
        self.assertNotIn("PDF 页 = 印刷页 +", text)

    def test_the_hierarchy_table_carries_chapter_and_section(self):
        text = bookctx.render("sample")
        self.assertIn("| `n1` | 1 | 第一编 热现象 | 第一章 分子运动论 | 甲 |", text)

    def test_it_tells_the_unit_not_to_copy_other_lessons(self):
        # 这一句就是这个文件存在的理由：别去翻别的课的产物当规则。
        self.assertIn("不要去翻别的课的产物找先例", bookctx.render("sample"))

    def test_regenerating_is_stable(self):
        self._page(13, 1)
        self.assertEqual(bookctx.render("sample"), bookctx.render("sample"))

    def test_a_book_without_a_toc_is_an_error_not_an_empty_file(self):
        (self.tocs / "bare").mkdir()
        with self.assertRaises(ValueError):
            bookctx.render("bare")

    def test_all_skips_books_that_have_no_artifacts_yet(self):
        # 目录里还有几册从没抽过。给它们建 artifacts 目录会让 audit.py 看见空壳。
        (self.tocs / "never-extracted").mkdir()
        (self.tocs / "never-extracted" / "zh.json").write_text(
            json.dumps(TOC, ensure_ascii=False), encoding="utf-8")
        self.assertEqual(bookctx.main(["--book", "all"]), 0)
        self.assertFalse((self.artifacts / "never-extracted").exists())


if __name__ == "__main__":
    unittest.main()
