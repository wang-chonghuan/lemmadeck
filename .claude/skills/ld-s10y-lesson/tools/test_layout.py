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


class MarginSpeckSplitsRowsTests(unittest.TestCase):
    """8p 印刷页 174：一枚页边装订黑斑让整页静默少算一行。

    段末满行与顶格的两字短行（「重力.」）之间只隔 15px，窄过合并阈值
    0.4×字高，两行先被并成一条过高的行带。这本来有救 —— 下游会按本页行距把
    过高的行带还原成两行 —— 但右页边那枚黑斑被横向开运算切出一道又薄又居中的
    截面，`_single_fraction_row` 把它当成了分数线；以它为中心擦掉一段列之后，
    只有两个字的那一行行墨量不到满行的四分之一，被当成残渣筛掉，于是整条带被
    判成「一个分式行」，还原被取消。
    """

    @staticmethod
    def _row(ink, y, x0, count, h=48, w=40, pitch=48):
        for index in range(count):
            left = x0 + index * pitch
            ink[y:y + h, left:left + w] = True

    @staticmethod
    def _speck(ink, y, x, h=32, w=33):
        """装订黑斑：实测 8p p0174 的 x1625..1657 / y587..618，最宽处 33px。"""
        for index in range(h):
            half = int(w / 2 * (1 - abs(index - h / 2) / (h / 2)) ** 0.5)
            if half:
                ink[y + index, x - half:x + half + 1] = True

    def _page(self):
        ink = np.zeros((2580, 1695), dtype=bool)
        for index in range(6):
            self._row(ink, 300 + index * 80, 265, 24)
        self._row(ink, 820, 265, 24)        # 段末满行，首行缩进起于 x=265
        self._row(ink, 883, 170, 2, h=64)   # 顶格的两字短行，与上一行只隔 15px
        for index in range(6):
            self._row(ink, 1000 + index * 80, 265, 24)
        return ink

    def _count(self, ink):
        cols = ink.any(axis=0).nonzero()[0]
        return len(layout.line_bands(ink, int(cols[-1] - cols[0] + 1)))

    def test_margin_speck_does_not_swallow_a_tight_second_row(self):
        expected = self._count(self._page())
        speckled = self._page()
        self._speck(speckled, 883, 1641)
        self.assertEqual(
            self._count(speckled), expected,
            "页边黑斑把两行正文判成了一个分式行——这一页会静默少算一行，"
            "而行数对账是页级唯一的完整性硬证据",
        )


class SparseSpeckBandTests(unittest.TestCase):
    """8p 印刷页 73：下边距里一团扫描浮尘自己算了一行，行数对账差一行。

    实测那条带 y1886–1893：高 8px（本页行高中位 48px），x25–445（正文左边界在
    x≈250），全带只有 103 个墨点、3 个连通域 —— 左页边一团 17×8 的污渍加两个点，
    裁图目视确认没有铅字。三个已有判据都够不着：`featherweight` 要 ≤7.05px，
    过宽判据要 >0.7×content_w，过窄判据要 <0.05×content_w。

    光按高度放宽阈值不行：分数线和分隔横线一样矮，却是印出来的真行（实测
    6-8g p0161 6px、7a p0010 7px、9p p0047 7px、9p p0149 11px，全语料上按
    0.25×行高一刀切会把这四条连同 6-8g p0172 的「0°」下沿一起掉掉）。区别在
    墨连不连成一道：横线的最宽连通域占带宽 0.66–1.00，浮尘只占 0.04–0.06。
    """

    @staticmethod
    def _row(ink, y, x0, count, h=48, w=40, pitch=48):
        for index in range(count):
            left = x0 + index * pitch
            ink[y:y + h, left:left + w] = True

    def _page(self):
        ink = np.zeros((2580, 1695), dtype=bool)
        for index in range(12):
            self._row(ink, 300 + index * 120, 265, 24)
        return ink

    def _count(self, ink):
        cols = ink.any(axis=0).nonzero()[0]
        return len(layout.line_bands(ink, int(cols[-1] - cols[0] + 1)))

    def test_a_sparse_speck_band_is_not_a_line(self):
        """散碎的浮尘不是行。"""
        clean = self._page()
        dirty = self._page()
        # 实测那条带的形状：一团 17×8 的污渍加两个墨点。带宽取 300px，让两个
        # 宽度判据都够不着（过宽要 >0.3×content_w≈343，过窄要 <0.05×≈57），
        # 判定只能落在新加的那条上。
        dirty[1886:1894, 300:317] = True
        dirty[1888:1891, 594:597] = True
        dirty[1888:1891, 599:602] = True

        self.assertEqual(self._count(dirty), self._count(clean),
                         "页边浮尘被数成了一行")

    def test_a_rule_of_the_same_height_is_still_a_line(self):
        """一样矮的分数线是行，不能跟着掉。"""
        clean = self._page()
        ruled = self._page()
        ruled[1886:1894, 300:602] = True    # 同高同宽，但墨连成一道

        self.assertEqual(self._count(ruled), self._count(clean) + 1,
                         "分数线被当成浮尘掉了")
