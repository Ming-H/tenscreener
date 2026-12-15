"""--as-of 时点判定 纯函数测试(2026-12-15 v5.2)

覆盖: ① f10_periods 的披露日截断逻辑(经 _visible 语义) ② _series_asof 序列白名单
③ three_sheets_check 三张表交叉核验 ④ _quarter_end 期末日换算。
全部纯函数离线可测(网络函数由 e2e 覆盖)。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "scripts"))

import judge  # noqa: E402


def test_quarter_end():
    assert judge._quarter_end("2025Q2") == "2025-06-30"
    assert judge._quarter_end("2024Q1") == "2024-03-31"
    assert judge._quarter_end("2025Q4") == "2025-12-31"


def test_series_asof_filters_by_label():
    rows = [{"label": "2025Q2", "v": 1}, {"label": "2025Q3", "v": 2}, {"label": "2025Q1", "v": 3}]
    kept = judge._series_asof(rows, {"2025Q1", "2025Q2"})
    assert [r["label"] for r in kept] == ["2025Q2", "2025Q1"]
    # 无白名单 → 原样返回
    assert judge._series_asof(rows, set()) == rows
    # 无 label 的行(异常输入)保留, 不误删
    assert judge._series_asof([{"x": 1}], {"2025Q1"}) == [{"x": 1}]


def _mk_singles():
    # 8季单季: 营收/归母 两年各4季, 同比+50%/+60%
    singles = {}
    for y in (2024, 2025):
        for q in range(1, 5):
            singles["%dQ%d" % (y, q)] = (100.0 * (1.5 ** (y - 2024)), 10.0 * (1.6 ** (y - 2024)))
    return singles


def test_three_sheets_check_backs():
    singles = _mk_singles()
    bal = [{"label": "2025Q4", "应收账款": 11.0, "存货": 20.0, "有息负债": 5.0, "商誉": 0.0},
           {"label": "2024Q4", "应收账款": 10.0, "存货": 19.0, "有息负债": 5.0, "商誉": 0.0}]
    # 现金流 6期: TTM经营净额 = 90-30 = 60亿, TTM归母 = 4×16 = 64 → 覆盖 0.94 ✓
    cf = [{"label": "2025Q%d" % q, "经营净额": 22.5 * q} for q in (1, 2, 3, 4)]
    cf = [{"label": "2024Q%d" % q, "经营净额": 7.5 * q} for q in (1, 2, 3, 4)] + cf
    out = judge.three_sheets_check(singles, bal, [], cf)
    assert any("现金背书" in c or "覆盖" in c for c in out["chain"]), out["chain"]
    assert out["verdict"] in ("背书", "中性")
    assert not [f for f in out["flags"] if "应收" in f]      # 应收+10% 未超营收+50%+10pct


def test_three_sheets_check_flags_receivable():
    singles = _mk_singles()
    bal = [{"label": "2025Q4", "应收账款": 30.0, "存货": 20.0},
           {"label": "2025Q2", "应收账款": 12.0, "存货": 18.0},
           {"label": "2025Q1", "应收账款": 10.0, "存货": 18.0}]
    out = judge.three_sheets_check(singles, bal, [], [])
    assert any("应收" in f for f in out["flags"]), out["flags"]
    assert out["verdict"] == "存疑"


def test_three_sheets_check_insufficient():
    out = judge.three_sheets_check({}, [], [], [])
    assert any("不足" in c for c in out["chain"])


def test_f10_periods_asof_semantics():
    """披露日截断语义(用打桩 rows 验证 emoney.f10_periods 的过滤分支)。"""
    import emoney
    rows = [
        {"REPORT_DATE": "2025-06-30 00:00:00", "NOTICE_DATE": "2025-08-27 00:00:00",
         "TOTALOPERATEREVE": 147, "PARENTNETPROFIT": 39, "KCFJCXSYJLR": 39},
        {"REPORT_DATE": "2025-09-30 00:00:00", "NOTICE_DATE": "2025-10-31 00:00:00",
         "TOTALOPERATEREVE": 250, "PARENTNETPROFIT": 71, "KCFJCXSYJLR": 70},
    ]
    orig = emoney._get
    emoney._get = lambda report, code: rows
    try:
        full = emoney.f10_periods("300308")
        assert set(full) == {"2025Q2", "2025Q3"}
        cut = emoney.f10_periods("300308", asof="2025-08-27")
        assert set(cut) == {"2025Q2"}, cut            # 25Q3 披露日 10-31 > asof → 不可见
        cut2 = emoney.f10_periods("300308", asof="2025-08-26")
        assert cut2 == {}                              # 中报披露前一日: 什么都看不见
    finally:
        emoney._get = orig
