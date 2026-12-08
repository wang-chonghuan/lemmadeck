"""pages2lesson 驱动自己的防线。

这些判据保护的是**生产会话不要花回合调驱动**：页码范围推错、把别的课的既有失败
当成本次失败、渲染失败报不出试过什么，三者任一出错都会把一课的成本打回原样。
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from argparse import Namespace
from pathlib import Path

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path.insert(0, str(TOOLS))

import p2l


def args(**overrides) -> Namespace:
    base = {
        "book": "3m", "lesson": None, "pages": None,
        "edition": "modern-us-neutral", "json": False,
        "force_prepare": False, "no_publish": False, "edition_ready": False,
    }
    return Namespace(**{**base, **overrides})


class PageRangeTest(unittest.TestCase):
    def test_pages_forms(self) -> None:
        self.assertEqual(p2l._parse_pages("44"), [44])
        self.assertEqual(p2l._parse_pages("44-47"), [44, 45, 46, 47])
        self.assertEqual(p2l._parse_pages(" 44 - 46 "), [44, 45, 46])
        with self.assertRaises(SystemExit):
            p2l._parse_pages("44..47")
        with self.assertRaises(SystemExit):
            p2l._parse_pages("47-44")


class ResolveTest(unittest.TestCase):
    """用仓库里真实的 3m TOC：这本书正是「边界落在印刷页中间」的现场。"""

    def test_lesson_derives_a_range_that_includes_the_closing_page(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        plan = p2l.resolve(args(lesson="math3-c1-ex5"), report)
        self.assertEqual(report.stops, [])
        self.assertEqual(report.failures, [])
        self.assertEqual(plan["card"], "math3-c1-ex5")
        self.assertEqual(plan["next_card"], "math3-c2")
        self.assertEqual(plan["next_printed_page"], 43)
        # 卡片起于印刷页 40、下一张起于 43 —— 43 必须在范围内，否则无从判断收完没有
        self.assertEqual(plan["printed_pages"], [40, 41, 42, 43])
        self.assertEqual(plan["pdf_pages"], [44, 45, 46, 47])

    def test_pages_alone_derives_the_card(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        plan = p2l.resolve(args(pages="44-47"), report)
        self.assertEqual(report.stops, [])
        self.assertEqual(plan["card"], "math3-c1-ex5")

    def test_the_two_arguments_cross_check(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        plan = p2l.resolve(args(lesson="math3-c1-ex5", pages="50-52"), report)
        self.assertIsNone(plan)
        self.assertTrue(
            any("两个参数对不上" in stop for stop in report.stops), report.stops,
        )

    def test_a_range_that_drops_the_closing_page_is_a_failure(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        p2l.resolve(args(lesson="math3-c1-ex5", pages="44-46"), report)
        self.assertTrue(
            any("没有包含收口页" in failure for failure in report.failures),
            report.failures,
        )

    def test_an_unknown_card_stops(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        self.assertIsNone(p2l.resolve(args(lesson="math3-c9-s9"), report))
        self.assertTrue(report.stops)


class PagesEntryTest(unittest.TestCase):
    """正确的页码范围必然含收口页，所以「只覆盖一张卡」做不了判据。"""

    def test_pages_picks_the_card_the_range_starts_at(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        plan = p2l.resolve(args(pages="44-47"), report)
        self.assertEqual(report.stops, [])
        self.assertEqual(plan["card"], "math3-c1-ex5")

    def test_a_range_not_starting_at_a_card_stops(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        self.assertIsNone(p2l.resolve(args(pages="45-47"), report))
        self.assertTrue(
            any("不是任何一张卡片的首页" in stop for stop in report.stops),
            report.stops,
        )


class PollutionOwnerTest(unittest.TestCase):
    def test_owner_is_read_from_either_lessons_path(self) -> None:
        self.assertEqual(
            p2l._owner_of("ssot-resources/.../artifacts/3m/lessons/other/lesson.json"),
            "other",
        )
        self.assertEqual(
            p2l._owner_of(".../editions/modern-us-neutral/lessons/other/lesson.json"),
            "other",
        )
        self.assertIsNone(p2l._owner_of(".../artifacts/3m/book.json"))
        self.assertIsNone(
            p2l._owner_of(".../artifacts/3m/lessons/"),
            "目录本身没有归属——这正是 -uall 要解决的那个漏网情况",
        )


class AssembleVerdictTest(unittest.TestCase):
    """对账按本次交付的那张卡作用域——否则 3m 的既有红让这条路径永远过不去。"""

    def verdict(
        self, audit: dict, card: str = "math3-c1-ex5",
        lessons: list[dict] | None = None, completed: bool = True,
        printed_pages: list[int] | None = None,
    ) -> p2l.Report:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        with tempfile.TemporaryDirectory() as temp:
            book_dir = Path(temp)
            (book_dir / "book.json").write_text(
                json.dumps({
                    "audit": audit,
                    "lessons": lessons if lessons is not None else [
                        {"id": "math3-c1-ex1", "card_id": "math3-c1-ex1",
                         "title": "巩固练习"},
                        {"id": "math3-c1-ex5", "card_id": "math3-c1-ex5",
                         "title": "巩固练习"},
                        {"id": "x1-承上页", "card_id": None, "title": "（承上页）"},
                    ],
                }),
                encoding="utf-8",
            )
            p2l._assemble_verdict(
                book_dir,
                {"card": card, "title": "巩固练习",
                 "printed_pages": printed_pages or [40, 41, 42, 43]},
                report, completed,
            )
        return report

    def test_a_crashed_assemble_is_not_a_pass(self) -> None:
        """book.json 是 assemble 最后一步才写的；崩了的话磁盘上留着上一次的 audit。"""
        report = self.verdict({"errors": []}, completed=False)
        self.assertTrue(report.failures)
        self.assertIn("没有跑完", report.failures[0])

    def test_a_page_segment_error_in_our_range_is_ours(self) -> None:
        """「题号缺号（页段 44-47）」既不含卡片 id 也不含 title，却正是本次漏题的信号。"""
        report = self.verdict({
            "errors": ["题号缺号（页段 40-43）: [21, 22]（可能漏页或漏题）"],
        })
        self.assertEqual(len(report.failures), 1)
        self.assertIn("题号缺号", report.failures[0])

    def test_a_page_segment_error_outside_our_range_is_not_ours(self) -> None:
        report = self.verdict({
            "errors": ["题号缺号（页段 64-67）: [90]（可能漏页或漏题）"],
        })
        self.assertEqual(report.failures, [])

    def test_a_same_titled_other_card_does_not_steal_the_blame(self) -> None:
        """3m 的 math3-c1-ex1 和 ex5 都叫「巩固练习」，按 title 匹配会把本卡锁死。"""
        report = self.verdict({"errors": ["math3-c1-ex1: 题号重复: [3]"]})
        self.assertEqual(
            report.failures, [],
            "点名别的卡 id 的错误不该算本卡的，哪怕两张卡同名",
        )

    def test_an_unattributable_error_fails_closed(self) -> None:
        report = self.verdict({"errors": ["某条谁也认不出来的失败"]})
        self.assertEqual(
            len(report.failures), 1,
            "认不出归属时要拦住——静默放行一条可能是漏题的失败代价更大",
        )

    def test_another_cards_pre_existing_error_does_not_fail_this_delivery(self) -> None:
        report = self.verdict({
            "errors": ["（承上页）/未命名栏目(g0): 题号缺号: [17, 24, 25]（可能漏页或漏题）"],
        }, card="math3-c1-s4")
        self.assertEqual(report.failures, [])
        self.assertTrue(
            any("既有失败" in item["step"] for item in report.steps), report.steps,
        )

    def test_an_error_naming_this_card_fails(self) -> None:
        report = self.verdict({"errors": ["math3-c1-ex5: 题号重复: [3]"]})
        self.assertEqual(len(report.failures), 1)
        self.assertIn("math3-c1-ex5", report.failures[0])

    def test_an_unclosed_card_fails_this_delivery(self) -> None:
        report = self.verdict({
            "errors": [],
            "unclosed_cards": [
                {"card_id": "math3-c1-ex5", "message": "可能没收完：下一张卡片 math3-c2 …"},
            ],
        })
        self.assertEqual(len(report.failures), 1)
        self.assertIn("小节边界", report.failures[0])

    def test_another_cards_unclosed_warning_is_ignored(self) -> None:
        report = self.verdict({
            "errors": [],
            "unclosed_cards": [{"card_id": "math3-c2", "message": "可能没收完"}],
        })
        self.assertEqual(report.failures, [])

    def test_a_missing_book_json_is_a_failure(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        with tempfile.TemporaryDirectory() as temp:
            p2l._assemble_verdict(
                Path(temp), {"card": "x", "title": "", "printed_pages": []},
                report, True,
            )
        self.assertTrue(report.failures)


class RenderFailureReportTest(unittest.TestCase):
    """渲染失败必须报出它试过哪些布局，而不是一句「碰撞」。"""

    def failures(self, payload: dict) -> list[str]:
        class Result:
            returncode = 2
            stderr = json.dumps(payload)
            stdout = ""
        with tempfile.TemporaryDirectory() as temp:
            return p2l._render_failures("fig-01", Result(), Path(temp) / "absent.json")

    def test_a_collision_names_the_ladder(self) -> None:
        failures = self.failures({
            "collisions": [{
                "id": "a-label", "text": "A", "position": "NE", "gapScale": 3,
                "score": 10000,
                "tried": [{"position": "NE", "gapScale": 1, "score": 10000}],
            }],
            "layout": {"attempts": [
                {"margin": 0, "collisions": 1, "display": "pass"},
                {"margin": 96, "collisions": 1, "display": "fail"},
            ]},
            "displayChecks": [], "imageFits": [], "layoutErrors": [],
        })
        self.assertEqual(len(failures), 1)
        self.assertIn("NE×1=10000", failures[0])
        self.assertIn("margin 0(碰撞1/显示pass)", failures[0])
        self.assertIn("margin 96(碰撞1/显示fail)", failures[0])

    def test_a_display_failure_reports_the_measured_size(self) -> None:
        failures = self.failures({
            "collisions": [], "layout": {"attempts": []}, "layoutErrors": [],
            "displayChecks": [{
                "width": 331, "minTextPx": 16, "measuredMinPx": 9.4,
                "status": "fail", "failures": [{"text": "12"}],
            }],
            "imageFits": [],
        })
        self.assertEqual(len(failures), 1)
        self.assertIn("331px", failures[0])
        self.assertIn("9.4px", failures[0])

    def test_an_unsupported_placement_is_surfaced(self) -> None:
        failures = self.failures({
            "collisions": [], "layout": {"attempts": []},
            "layoutErrors": ["Unsupported label placement: NNE"],
            "displayChecks": [], "imageFits": [],
        })
        self.assertTrue(any("NNE" in failure for failure in failures), failures)

    def test_a_non_json_crash_still_reports_something(self) -> None:
        class Result:
            returncode = 1
            stderr = "ERROR: node blew up"
            stdout = ""
        with tempfile.TemporaryDirectory() as temp:
            failures = p2l._render_failures(
                "fig-01", Result(), Path(temp) / "absent.json",
            )
        self.assertEqual(len(failures), 1)
        self.assertIn("node blew up", failures[0])


class UnitBriefTest(unittest.TestCase):
    """brief 必须自包含，且失败重试要把报错带进去——否则子代理还得回头问。"""

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self._work = p2l.WORK
        p2l.WORK = Path(self.tmp.name)

    def tearDown(self) -> None:
        p2l.WORK = self._work
        self.tmp.cleanup()

    def test_a_brief_is_self_contained(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        ok = p2l._add_unit(
            report, "3m", "card-1", "page-0045", "page",
            "转写第 45 页", "读 foo.png，写 bar.md",
        )
        self.assertTrue(ok)
        self.assertEqual(len(report.units), 1)
        unit = report.units[0]
        self.assertEqual(unit["attempt"], 1)
        text = (Path(self.tmp.name) / "3m/card-1/units/page-0045.md").read_text()
        self.assertIn("转写第 45 页", text)
        self.assertIn("读 foo.png，写 bar.md", text)
        # 自包含的意思是纪律也在里面，子代理不必再去问环境怎么用
        self.assertIn(".venv/bin/python", text)
        self.assertIn("不要重装依赖", text)
        # 同一项目有多个工作树，子代理不先 cd 会写到别的分支上，而且没有工具会报警
        self.assertIn(f"cd {p2l.REPO}", text.splitlines()[2])

    def test_a_retry_carries_the_failures_into_the_brief(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        p2l._add_unit(report, "3m", "c", "page-1", "page", "t", "body")
        report2 = p2l.Report(book="3m", edition="modern-us-neutral")
        p2l._add_unit(
            report2, "3m", "c", "page-1", "page", "t", "body",
            ["行数对不上：印刷 27 行，块体 26 行", "白名单外字符 1 处"],
        )
        self.assertEqual(report2.units[0]["attempt"], 2)
        text = (Path(self.tmp.name) / "3m/c/units/page-1.md").read_text()
        self.assertIn("上一次没通过", text)
        self.assertIn("行数对不上", text)
        self.assertIn("白名单外字符", text)

    def test_attempts_run_out_and_then_stop(self) -> None:
        for expected in range(1, p2l.UNIT_MAX_ATTEMPTS + 1):
            report = p2l.Report(book="3m", edition="modern-us-neutral")
            self.assertTrue(p2l._add_unit(report, "3m", "c", "u", "page", "t", "b"))
            self.assertEqual(report.units[0]["attempt"], expected)
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        self.assertFalse(p2l._add_unit(report, "3m", "c", "u", "page", "t", "b"))
        self.assertEqual(report.units, [])
        self.assertTrue(any("不再自动重试" in stop for stop in report.stops))

    def test_attempts_are_never_cleared_mid_flow(self) -> None:
        """中途清会让图单元每轮从 1 重新开始——无限循环、永不硬停。

        `phase_figures` 通过后再清 `figure-`，而 `phase_adapt_finalize` 还会把带图 id
        的失败路由回图单元，于是计数永远回到 1。所以代码里不该有任何中途清的调用点。
        """
        source = (
            Path(p2l.__file__).read_text(encoding="utf-8")
        )
        calls = [
            line.strip() for line in source.splitlines()
            if "_clear_attempts(" in line and not line.strip().startswith("def ")
        ]
        self.assertEqual(
            len(calls), 1,
            f"_clear_attempts 只该在交付成功后调一次，实际 {calls}",
        )

    def test_clearing_is_scoped_by_prefix_when_asked(self) -> None:
        for unit in ("page-1", "figure-a"):
            report = p2l.Report(book="3m", edition="modern-us-neutral")
            p2l._add_unit(report, "3m", "c", unit, "page", "t", "b")
        p2l._clear_attempts("3m", "c", "page-")
        self.assertEqual(p2l._attempt_count("3m", "c", "page-1"), 0)
        self.assertEqual(p2l._attempt_count("3m", "c", "figure-a"), 1)

    def test_emit_prints_paths_not_brief_content(self) -> None:
        import contextlib, io
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        report.gate = p2l.GATE_PAGES
        p2l._add_unit(
            report, "3m", "c", "page-1", "page", "t",
            "SECRET-BRIEF-BODY-SHOULD-NOT-BE-PRINTED",
        )
        buffer = io.StringIO()
        with contextlib.redirect_stdout(buffer):
            report.emit(Path(self.tmp.name) / "r.json", as_json=False)
        out = buffer.getvalue()
        self.assertIn("units/page-1.md", out)
        self.assertNotIn("SECRET-BRIEF-BODY", out, "brief 内容不该进主会话的上下文")
        self.assertIn("不要用 fork", out)


class AssembleContentRoutingTest(unittest.TestCase):
    """装订报的「题号重复」必须回灌到那一页的单元，不能当机械失败硬停。

    这一条是真跑 3m/math3-c2-ex1 时暴露的：驱动把 `内部题目标识重复: ['16']`
    当成机械失败报给人，而它恰恰是某一页把跨页题的 `<!-- ex 16 open -->` 写成了
    `<!-- ex 16 -->`。走机械通道就意味着再跑同一条命令只会同样失败——循环卡死，
    而这正是 STEMROBIN-191 连丢三课的那一类失败。
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._work, self._body = p2l.WORK, p2l._page_brief_body
        p2l.WORK = self.root / "work"
        p2l._page_brief_body = lambda a, plan, page: f"body p{page}"
        self.book_dir = self.root / "3m"
        for page, markers in (
            (69, ["<!-- ex 13 open -->"]),
            (70, ["<!-- ex 13 cont -->", "<!-- ex 15 -->", "<!-- ex 16 -->"]),
            (71, ["<!-- ex 16 cont -->", "<!-- ex 17 -->"]),
        ):
            directory = self.book_dir / "pages" / f"{page:04d}"
            directory.mkdir(parents=True)
            (directory / "page.md").write_text("\n".join(markers), encoding="utf-8")

    def tearDown(self) -> None:
        p2l.WORK, p2l._page_brief_body = self._work, self._body
        self.tmp.cleanup()

    def plan(self) -> dict:
        return {"card": "math3-c2-ex1", "pdf_pages": [69, 70, 71]}

    def route(self, failures: list[str]) -> tuple[p2l.Report, int]:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        report.failures = list(failures)
        routed = p2l._route_page_content_failures(
            args(lesson="math3-c2-ex1"), self.plan(), report, self.book_dir,
        )
        return report, routed

    def test_duplicate_numbers_are_read_off_both_error_shapes(self) -> None:
        self.assertEqual(
            p2l._duplicate_numbers("巩固练习: 内部题目标识重复: ['16']"), ["16"],
        )
        self.assertEqual(
            p2l._duplicate_numbers("笔算下列各题：(g2): 题号重复: [16, 18]"),
            ["16", "18"],
        )
        # 缺号与小节边界点不出哪一页写错了，所以归属不了，必须留给人
        self.assertEqual(p2l._duplicate_numbers("题号缺号（页段 64-68）: [17]"), [])
        self.assertEqual(p2l._duplicate_numbers("小节边界: 本卡没覆盖下一张卡首页"), [])

    def test_the_index_maps_a_number_to_every_page_carrying_it(self) -> None:
        index = p2l._pages_by_exercise(self.book_dir, [69, 70, 71])
        self.assertEqual(index["16"], [70, 71])
        self.assertEqual(index["13"], [69, 70])
        self.assertEqual(index["17"], [71])

    def test_a_cross_page_duplicate_goes_to_the_earlier_page_alone(self) -> None:
        """`open` 要加在靠前那一页，所以只派一个子代理——两个会各改一半同一道题。"""
        report, routed = self.route(["装订: 巩固练习: 内部题目标识重复: ['16']"])
        self.assertEqual(routed, 1)
        self.assertEqual(report.gate, p2l.GATE_PAGES)
        self.assertEqual([unit["id"] for unit in report.units], ["page-0070"])
        # 回灌掉的失败不能再留在硬失败里，否则退出码还是 1，循环照样出不去
        self.assertEqual(report.failures, [])
        text = (p2l.WORK / "3m/math3-c2-ex1/units/page-0070.md").read_text()
        self.assertIn("内部题目标识重复", text)
        # 跨页题的另一半在哪，brief 里必须写出来
        self.assertIn("PDF 第 71 页", text)

    def test_an_unattributable_failure_keeps_everything_a_hard_stop(self) -> None:
        """一条归属不了就全部硬停：派出去也白花钱，那条红照样挡着这一课。"""
        failures = [
            "装订: 巩固练习: 内部题目标识重复: ['16']",
            "装订: 题号缺号（页段 64-68）: [19]",
        ]
        report, routed = self.route(failures)
        self.assertEqual(routed, 0)
        self.assertIsNone(report.gate)
        self.assertEqual(report.units, [])
        self.assertEqual(report.failures, failures)

    def test_a_number_outside_our_pages_is_not_routed(self) -> None:
        report, routed = self.route(["装订: 题号重复: [99]"])
        self.assertEqual(routed, 0)
        self.assertIsNone(report.gate)
        self.assertEqual(report.failures, ["装订: 题号重复: [99]"])

    def test_a_mechanical_failure_is_still_a_mechanical_failure(self) -> None:
        report, routed = self.route(["vectorize: potrace 没装"])
        self.assertEqual(routed, 0)
        self.assertIsNone(report.gate)
        self.assertEqual(report.failures, ["vectorize: potrace 没装"])

    def test_exhausted_retries_do_not_leave_a_half_set_gate(self) -> None:
        """重试用光时 `_add_unit` 变硬停；gate 和 units 不能留着半套。"""
        for _ in range(p2l.UNIT_MAX_ATTEMPTS):
            p2l._add_unit(
                p2l.Report(book="3m", edition="modern-us-neutral"),
                "3m", "math3-c2-ex1", "page-0070", "page", "t", "b",
            )
        report, routed = self.route(["装订: 巩固练习: 内部题目标识重复: ['16']"])
        self.assertEqual(routed, 0)
        self.assertIsNone(report.gate)
        self.assertEqual(report.units, [])
        self.assertTrue(report.stops)
        self.assertEqual(report.failures, ["装订: 巩固练习: 内部题目标识重复: ['16']"])


class StatelessUnitTest(unittest.TestCase):
    """每份 brief 都必须禁止单元自己跑校验器。

    实测（3m/math3-c2-ex1）：9 个子代理跑了 682 轮、占掉全部开销的 92%，因为每份
    brief 都写着「跑自检改到绿为止」。驱动本来就会把全部不通过项收齐、回灌成一份新
    brief 派给全新子代理，所以单元内部那个循环是纯重复——它把同一张图和同一份 brief
    在几十轮里原样重读。单元无状态（读一次 → 写一次 → 回报）才是这条路径的全部杠杆。
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._work = p2l.WORK
        p2l.WORK = self.root / "work"
        self.paths = {
            "templates": self.root / "tpl",
            "edition": self.root / "ed",
            "lesson": self.root / "lesson",
        }
        self.figure = {
            "id": "fig-1", "spec": "figures/fig-1.json", "svg": "figures/fig-1.svg",
            "render": "figures/fig-1.render.json",
            "review": "figures/fig-1.review.json",
        }
        self.plan = {"card": "math3-c2-ex1", "title": "巩固练习", "printed_offset": -4,
                     "pdf_pages": [69]}

    def tearDown(self) -> None:
        p2l.WORK = self._work
        self.tmp.cleanup()

    def test_the_shared_discipline_forbids_self_checking(self) -> None:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        p2l._add_unit(report, "3m", "c", "page-1", "page", "t", "body")
        text = (p2l.WORK / "3m/c/units/page-1.md").read_text()
        self.assertIn("写完就回报", text)
        self.assertIn("不要跑校验器", text)
        self.assertIn("不要「改到绿为止」", text)
        # 旧契约的原话，不许再出现在任何 brief 里
        self.assertNotIn("绿了再回报", text)

    def test_the_page_brief_hands_validation_to_the_driver(self) -> None:
        body = p2l._page_brief_body(args(lesson="math3-c2-ex1"), self.plan, 69)
        self.assertIn("不要跑 `p2c.py finalize`", body)
        self.assertNotIn("绿了再回报", body)
        # 行数仍然不许凑——这条是内容正确性，不是成本
        self.assertIn("禁止加空行", body)

    def test_the_edition_brief_hands_validation_and_triage_to_the_driver(self) -> None:
        for name in ("lesson.template.json", "exercises.template.json"):
            path = self.paths["templates"] / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('{"exercises": []}', encoding="utf-8")
        body = p2l._edition_brief_body(
            args(lesson="math3-c2-ex1"), self.plan, self.paths,
        )
        self.assertIn("不要跑 `adapt-finalize`", body)
        self.assertNotIn("绿了再回报", body)
        # 分流是驱动的事：单元不再被要求判断哪条红算谁的
        self.assertNotIn("判断方法", body)

    def test_the_figure_spec_brief_writes_one_file_and_stops(self) -> None:
        body = p2l._figure_brief_body(
            args(lesson="math3-c2-ex1"), self.plan, self.paths, self.figure,
        )
        self.assertIn("不要跑 `render_spec.mjs`", body)
        self.assertIn("只写这一个文件", body)
        # 验收是另一段的事，这一段不许碰
        self.assertNotIn("record_review.py", body)

    def test_the_figure_review_brief_is_one_look_then_a_record(self) -> None:
        body = p2l._figure_review_brief_body(
            args(lesson="math3-c2-ex1"), self.plan, self.paths, self.figure,
        )
        self.assertIn("record_review.py", body)
        self.assertIn("像不像原书", body)
        # 不保真时也不许在这一段里改 spec 重渲——那会把循环搬回单元内部
        self.assertIn("不要自己改 spec", body)


class FigureStageTest(unittest.TestCase):
    """插图分两段派：写 spec（不渲染）／看渲染结果验收一次。

    合在一段里意味着写 spec 那个上下文（含原书图）要一直留到验收完，而中间还夹着
    渲染失败的来回——那正是单元轮数的来源。机械判据全绿之后剩下的「像不像原书」
    没有机械判据，必须模型看一眼，但它只是一眼。
    """

    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self._work = p2l.WORK
        self._paths = p2l._edition_paths
        self._errors = p2l._figure_tool_errors
        p2l.WORK = self.root / "work"
        self.paths = {
            "templates": self.root / "tpl",
            "edition": self.root / "ed",
            "lesson": self.root / "lesson",
        }
        p2l._edition_paths = lambda a, plan: self.paths
        self.tool_errors: list[str] = []
        p2l._figure_tool_errors = lambda a, paths, figure: list(self.tool_errors)
        self.paths["templates"].mkdir(parents=True)
        (self.paths["templates"] / "figures.template.json").write_text(json.dumps({
            "figures": [{
                "id": "fig-1", "spec": "figures/fig-1.json",
                "svg": "figures/fig-1.svg", "render": "figures/fig-1.render.json",
                "review": "figures/fig-1.review.json",
            }],
        }), encoding="utf-8")
        self.spec = self.paths["edition"] / "figures" / "fig-1.json"
        self.review = self.paths["edition"] / "figures" / "fig-1.review.json"

    def tearDown(self) -> None:
        p2l.WORK = self._work
        p2l._edition_paths = self._paths
        p2l._figure_tool_errors = self._errors
        self.tmp.cleanup()

    def write_spec(self, body: str = '{"mode": "deterministic"}') -> None:
        self.spec.parent.mkdir(parents=True, exist_ok=True)
        self.spec.write_text(body, encoding="utf-8")

    def write_review(self, status: str, notes: str = "", spec_sha: str | None = None) -> None:
        """验收文件记着它判的是哪一版 spec——驱动靠这个 sha 判它有没有过期。"""
        if spec_sha is None:
            spec_sha = hashlib.sha256(self.spec.read_bytes()).hexdigest()
        self.review.write_text(json.dumps({
            "status": status, "notes": notes,
            "spec": {"path": str(self.spec), "sha256": spec_sha},
        }), encoding="utf-8")

    def run_phase(self) -> p2l.Report:
        report = p2l.Report(book="3m", edition="modern-us-neutral")
        self.ok = p2l.phase_figures(
            args(lesson="math3-c2-ex1"),
            {"card": "math3-c2-ex1", "title": "巩固练习", "printed_offset": -4},
            report,
        )
        return report

    def test_a_missing_spec_dispatches_the_spec_stage(self) -> None:
        report = self.run_phase()
        self.assertFalse(self.ok)
        self.assertEqual(report.gate, p2l.GATE_FIGURES)
        self.assertEqual([unit["id"] for unit in report.units], ["figure-fig-1"])
        text = Path(report.units[0]["brief"])
        self.assertIn("不要跑 `render_spec.mjs`", (p2l.REPO / text).read_text())

    def test_tool_failures_go_back_to_the_spec_stage(self) -> None:
        self.write_spec()
        self.tool_errors = ["fig-1 render: 标签放不下"]
        report = self.run_phase()
        self.assertEqual([unit["id"] for unit in report.units], ["figure-fig-1"])
        brief = (p2l.REPO / report.units[0]["brief"]).read_text()
        self.assertIn("fig-1 render: 标签放不下", brief)

    def test_a_green_render_without_review_dispatches_only_the_look(self) -> None:
        self.write_spec()
        report = self.run_phase()
        self.assertFalse(self.ok)
        self.assertEqual([unit["id"] for unit in report.units], ["figure-fig-1-review"])
        brief = (p2l.REPO / report.units[0]["brief"]).read_text()
        self.assertIn("record_review.py", brief)
        # 验收段不带 FigureSpec 规则，否则这一段又变回了「写 spec」那个大上下文
        self.assertNotIn("零付费图像调用", brief)

    def test_a_failed_review_goes_back_to_the_spec_stage_with_its_notes(self) -> None:
        self.write_spec()
        self.write_review("fail", "右边少了一个方格条")
        report = self.run_phase()
        self.assertEqual([unit["id"] for unit in report.units], ["figure-fig-1"])
        brief = (p2l.REPO / report.units[0]["brief"]).read_text()
        self.assertIn("右边少了一个方格条", brief)
        self.assertIn("不要用 --status pass 盖过去", brief)

    def test_the_two_stages_count_their_attempts_separately(self) -> None:
        self.write_spec()
        self.run_phase()
        self.assertEqual(p2l._attempt_count("3m", "math3-c2-ex1", "figure-fig-1"), 0)
        self.assertEqual(
            p2l._attempt_count("3m", "math3-c2-ex1", "figure-fig-1-review"), 1,
        )

    def test_a_passing_review_closes_the_phase(self) -> None:
        self.write_spec()
        self.write_review("pass")
        report = self.run_phase()
        self.assertTrue(self.ok)
        self.assertEqual(report.units, [])

    def test_a_review_of_an_older_spec_is_redone_not_rewritten(self) -> None:
        """spec 改过之后那条 fail 就作废了：再派写 spec 的单元只会收到
        「早就修好了」。实测 3m/math3-c3-s1 的 tbl-p0079-01 / tbl-p0083-01
        就是这样各空转一轮。"""
        self.write_spec()
        self.write_review("fail", "格线盖住了空地", spec_sha="0" * 64)
        report = self.run_phase()
        self.assertFalse(self.ok)
        self.assertEqual(
            [unit["id"] for unit in report.units], ["figure-fig-1-review"],
        )

    def test_a_pass_recorded_against_an_older_spec_does_not_close_the_phase(self) -> None:
        """这一条是防线那一半：过期的 pass 会替一版没人看过的渲染背书。"""
        self.write_spec()
        self.write_review("pass", spec_sha="0" * 64)
        report = self.run_phase()
        self.assertFalse(self.ok)
        self.assertEqual(
            [unit["id"] for unit in report.units], ["figure-fig-1-review"],
        )


class PreviousPageTailTest(unittest.TestCase):
    def test_absent_previous_page_yields_nothing(self) -> None:
        self.assertEqual(p2l._previous_page_tail("3m", 1), "")

    def test_tail_comes_from_the_real_previous_page(self) -> None:
        """跨页上下文传文字不传像素——SKILL 的原话。"""
        tail = p2l._previous_page_tail("3m", 45)
        self.assertTrue(tail, "PDF 44 已转写，应该取到它的尾部")
        self.assertLessEqual(len(tail.splitlines()), 4)


class ReportTest(unittest.TestCase):
    def test_exit_codes(self) -> None:
        self.assertEqual(p2l.Report(book="b", edition="e").exit_code(), 0)
        self.assertEqual(
            p2l.Report(book="b", edition="e", gate="G1").exit_code(), 3,
        )
        self.assertEqual(
            p2l.Report(book="b", edition="e", failures=["x"]).exit_code(), 1,
        )
        self.assertEqual(
            p2l.Report(book="b", edition="e", stops=["x"], failures=["y"]).exit_code(),
            2,
            "硬停优先于失败：需要人决定的事不能被一堆失败盖住",
        )


if __name__ == "__main__":
    unittest.main()


class AssembleCompletionMarkerTest(unittest.TestCase):
    """装订的完成标记要认整行，不能认裸前缀。

    实测踩过：窄读加了一行 `[assemble] <课>: 只读 PDF 页 …`，打在最前面。它也以
    `[assemble]` 开头，于是**任何**中途退出都被判成「装订跑完了」——那一次
    `assemble` 明明打了「目录认领失败」并退出 2，P2 却报 ✓，磁盘上没有这一课的
    lesson 目录，`book.json` 还停在上一课。靠下一步崩了才暴露。
    """

    DONE = "[assemble] 8p: 4 页 → 1 个小节, 3 道题, 2 张编号插图"

    def test_the_final_line_means_done(self) -> None:
        self.assertTrue(p2l._assemble_completed(self.DONE, "8p"))
        self.assertTrue(p2l._assemble_completed(f"别的输出\n{self.DONE}\n", "8p"))

    def test_a_progress_line_wearing_the_prefix_is_not_done(self) -> None:
        """这正是踩过的那一次：窄读的进度行一度就长这样，打在最前面。"""
        output = ("[assemble] phy8-c1-s2-n14: 只读 PDF 页 72, 73（窗口 71–75）\n"
                  "ERROR: 窗口里切不出 phy8-c1-s2-n14——目录认领失败。\n")
        self.assertFalse(p2l._assemble_completed(output, "8p"),
                         "带 [assemble] 前缀的进度行被当成了完成标记")

    def test_the_current_progress_line_is_not_done(self) -> None:
        output = ("[window] phy8-c1-s2-n14: 只读 PDF 页 72, 73\n"
                  "ERROR: 窗口里切不出 phy8-c1-s2-n14——目录认领失败。\n")
        self.assertFalse(p2l._assemble_completed(output, "8p"))

    def test_another_books_completion_is_not_done(self) -> None:
        self.assertFalse(p2l._assemble_completed(self.DONE, "7a"))

    def test_no_output_at_all_is_not_done(self) -> None:
        self.assertFalse(p2l._assemble_completed("", "8p"))


class BriefIsSelfContainedTest(unittest.TestCase):
    """STEMROBIN-211：brief 给内容，不给指针。

    单元是全新子代理：brief 里没有的东西，它就出门找。实测
    `phy8-c2-s3-n48` 的 `edition` 单元 35 次 Bash 大半是 `grep -rl
    historical_entities` 全仓库、翻兄弟课 `n43`/`n51`、翻 `4m` 找先例；而每多一次
    调用，它那份上下文就被原样重读一遍（那一跑 cacheRead 占 96.4%，output 0.57%）。
    """

    def _edition_brief(self) -> str:
        args = Namespace(book="8p", edition="modern-us-neutral")
        plan = {"card": "phy8-c2-s3-n48", "title": "行星的运动",
                "pdf_pages": [193, 194], "printed_offset": -12}
        return p2l._edition_brief_body(args, plan, p2l._edition_paths(args, plan))

    def test_the_forbidden_terms_are_spelled_out_not_pointed_at(self):
        brief = self._edition_brief()
        self.assertIn("卢布", brief)
        self.assertIn("阿廖沙", brief)
        # 指针留着可以，但不能是「先读它一眼」那种必须先 cat 一次的写法
        self.assertNotIn("先读它一眼", brief)

    def test_the_declaration_fields_come_with_a_worked_example(self):
        brief = self._edition_brief()
        for field in ("historical_entities", "numeric_changes", "section_breaks"):
            self.assertIn(field, brief)
        self.assertIn('"source_term"', brief)
        self.assertIn('"from": "1787"', brief)

    def test_the_example_json_has_no_doubled_braces(self):
        # brief 的 body 是 f-string，JSON 实例里的花括号必须在源码里加倍；
        # 漏了会 IndexError，多了会把 `{{` 原样发给单元。两边都只能靠这条看出来。
        brief = self._edition_brief()
        self.assertNotIn("{{", brief)
        self.assertNotIn("}}", brief)

    def test_the_lessons_place_in_the_book_is_in_the_brief(self):
        # 窄读的窗口里看不到章标题，但层级是目录给的，算得出来。
        self.assertIn("第六章", self._edition_brief())

    def test_the_page_brief_spells_out_the_charset_whitelist(self):
        # 这一课唯一的返工：`白名单外字符 ①(U+2460)`，多付一个子代理。规则里
        # 一个字都没提过白名单，也没说脚注标记该怎么写。
        rules = p2l.PAGE_BLOCK_RULES
        self.assertIn("①", rules)
        self.assertIn("$^{1}$", rules)
        self.assertNotIn("{{", rules)

    def test_the_discipline_block_points_at_the_book_context(self):
        text = p2l.COMMON_DISCIPLINE.format(repo="/repo", book="8p")
        self.assertIn("artifacts/8p/context.md", text)
        self.assertIn("不要去翻别的课的产物找先例", text)

    def test_the_discipline_block_still_needs_the_book(self):
        # `{book}` 是后加的占位符。漏传会 KeyError，而 brief 是在 gate 停下来的那一刻
        # 才写的——炸在那里等于整课白跑。
        with self.assertRaises(KeyError):
            p2l.COMMON_DISCIPLINE.format(repo="/repo")

    def test_the_page_brief_spells_out_how_rows_are_counted(self):
        # `page-0190` 的单元为了找行数判据去 `grep -rn "def printed_lines"`
        # 读了 `blocks.py` 的源码。判据只有三条，写明就不用读源码。
        rules = p2l.PAGE_BLOCK_RULES
        self.assertIn("`↵` 是加一行，不是免一行", rules)
        self.assertIn("samerow", rules)

    def test_the_figure_rules_give_the_renderer_defaults(self):
        # `fig-127` 的单元 4 次 grep `render_spec.mjs` 找默认字号。默认是 28，
        # 刻度 26，而渲染后的门禁量的是实测像素——这三个数写出来就不用翻源码。
        rules = p2l.FIGURE_SPEC_RULES
        self.assertIn("28", rules)
        self.assertIn("minTextPx", rules)
        self.assertIn("不要去读 `render_spec.mjs` 的源码", rules)
