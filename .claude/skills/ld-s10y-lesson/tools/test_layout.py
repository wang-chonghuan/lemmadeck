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


class LineBandsScannerDustTests(unittest.TestCase):
    """7a p0254 卡在这上面：下边距里一条 4px 高的扫描浮尘被数成了印刷行。

    实测它同时躲开了现有的三道判据 —— 不在页顶 2% 内、够不到图像最后一行
    （所以不是纸边阴影），宽度 169px 落在「横线」的 0.3*版心 与「孤立墨点」的
    0.05*版心 中间。但它只有本页中位行高的 1/16：印刷出来的字行不会这么矮。
    同一条浮尘在 7a p0244 和 10c p0019 上也有，那两页验收时账面就没数它。
    """

    def _content_w(self, ink):
        cols = ink.any(axis=0).nonzero()[0]
        return int(cols[-1] - cols[0] + 1) if cols.size else ink.shape[1]

    def test_dust_streak_in_the_bottom_margin_is_not_a_printed_row(self):
        ink = _page()
        for i in range(6):
            _text_row(ink, 300 + i * 200)
        before = len(layout.line_bands(ink, self._content_w(ink)))
        # 7a p0254 实测：高 4px、宽 169px、墨很稀（每行 10~22 个像素），
        # 距图像底部还有 90px。按 2481px 版心等比放到 280px 宽，高度仍是 4px。
        ink[3650:3654, 1000:1280:4] = True
        self.assertEqual(
            len(layout.line_bands(ink, self._content_w(ink))), before,
            "下边距的扫描浮尘被数成了印刷行——行数对账会要求单元凭空多写一行",
        )

    def test_a_real_page_number_row_is_still_counted(self):
        """反例：页码那一行又矮又窄，但它是铅字，必须留着。

        7a p0244 的页码行实测高 30px（本页中位行高 44px 的 0.68 倍）、宽 216px。
        这里照它的形状摆三个数字块。
        """
        ink = _page()
        for i in range(6):
            _text_row(ink, 300 + i * 200)
        before = len(layout.line_bands(ink, self._content_w(ink)))
        for k in range(3):
            ink[3600:3630, 1150 + k * 46:1150 + k * 46 + 30] = True
        self.assertEqual(
            len(layout.line_bands(ink, self._content_w(ink))), before + 1,
            "页码行被当成浮尘滤掉了",
        )


if __name__ == "__main__":
    unittest.main()
