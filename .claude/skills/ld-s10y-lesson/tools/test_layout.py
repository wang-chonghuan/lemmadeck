"""行带检测的回归检查：扫描纸边不是印刷行。"""
import unittest

import numpy as np

import layout


def _page(width=2481, height=3800):
    return np.zeros((height, width), dtype=bool)


def _text_row(ink, y, x0=120, x1=2100, h=70):
    """一条伸进版心的正文行。"""
    ink[y:y + h, x0:x1] = True


class LineBandsMarginTests(unittest.TestCase):
    """3m 印刷页 75/77/79 曾因此连 4 次把一页判成缺行，单元只能靠造假去凑。"""

    def _content_w(self, ink):
        cols = ink.any(axis=0).nonzero()[0]
        return int(cols[-1] - cols[0] + 1) if cols.size else ink.shape[1]

    def test_left_gutter_wedge_is_not_a_printed_row(self):
        ink = _page()
        for i in range(6):
            _text_row(ink, 300 + i * 200)
        before = len(layout.line_bands(ink, self._content_w(ink)))
        # 装订黑楔：页码之下、宽 107px、够不到版心（实测 3m p0081 的 x 0–107）。
        ink[3600:3760, 0:107] = True
        self.assertEqual(
            len(layout.line_bands(ink, self._content_w(ink))), before,
            "页边黑楔被数成了印刷行——行数对账会要求单元写出一行并不存在的内容",
        )

    def test_right_margin_wedge_is_not_a_printed_row(self):
        ink = _page()
        for i in range(6):
            _text_row(ink, 300 + i * 200)
        before = len(layout.line_bands(ink, self._content_w(ink)))
        ink[3600:3760, 2420:2481] = True
        self.assertEqual(
            len(layout.line_bands(ink, self._content_w(ink))), before
        )

    def test_short_row_reaching_the_body_is_still_counted(self):
        """这条防线不能顺手吃掉真的短行：页码、单独一个题号都必须留着。"""
        ink = _page()
        for i in range(6):
            _text_row(ink, 300 + i * 200)
        before = len(layout.line_bands(ink, self._content_w(ink)))
        # 实测中最短的真行到 x=644，仍远在版心之内。
        _text_row(ink, 3500, x0=120, x1=644, h=60)
        self.assertEqual(
            len(layout.line_bands(ink, self._content_w(ink))), before + 1,
            "短的正文行被当成页边噪声丢掉了——这会让一页静默少算一行",
        )


if __name__ == "__main__":
    unittest.main()
