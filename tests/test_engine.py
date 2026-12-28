"""손계산 가능한 작은 예제로 엔진 함수를 검증."""
import math

import numpy as np
import pytest

import hidden_bias_engine as E

# 두 층짜리 손계산 예제: (a1, a0, b1, b0)
T = [(10, 10, 5, 15), (20, 5, 10, 10)]


def test_mh_or_hand():
    # R = 10*15/40 + 20*10/45 ; S = 10*5/40 + 5*10/45
    R = 10 * 15 / 40 + 20 * 10 / 45
    S = 10 * 5 / 40 + 5 * 10 / 45
    or_mh, *_ = E.mh_core(T)
    assert or_mh == pytest.approx(R / S)


def test_cmh_against_statsmodels():
    sm = pytest.importorskip("statsmodels.stats.contingency_tables")
    tabs = [np.array([[a1, a0], [b1, b0]]) for a1, a0, b1, b0 in T]
    st = sm.StratifiedTable(tabs)
    or_mh, z, chi2, p = E.mh_core(T)
    assert or_mh == pytest.approx(st.oddsratio_pooled, rel=1e-9)
    assert chi2 == pytest.approx(st.test_null_odds(correction=False).statistic, rel=1e-9)
    bd, bd_p = E.breslow_day(T, or_mh)
    assert bd == pytest.approx(st.test_equal_odds(adjust=False).statistic, rel=1e-6)


def test_berkeley_against_statsmodels():
    sm = pytest.importorskip("statsmodels.stats.contingency_tables")
    tt = list(E.BERKELEY_CELLS.values())
    st = sm.StratifiedTable([np.array([[a, b], [c, d]]) for a, b, c, d in tt])
    or_mh, _, chi2, _ = E.mh_core(tt)
    assert or_mh == pytest.approx(st.oddsratio_pooled, rel=1e-9)
    bd, _ = E.breslow_day(tt, or_mh)
    assert bd == pytest.approx(st.test_equal_odds(adjust=False).statistic, rel=1e-6)


def test_bh():
    assert E.bh_adjust([0.01, 0.04, 0.03]) == pytest.approx([0.03, 0.04, 0.04])


def test_poststrat_weights_sum_to_n():
    n = np.array([60.0, 30.0, 10.0])
    y = np.array([54.0, 24.0, 5.0])
    P = np.array([0.3, 0.4, 0.3])
    res = E.reweight_core(n, y, P, 80, ci_method="analytic")
    w = P / (n / n.sum())
    assert (n * w).sum() == pytest.approx(n.sum())
    assert res["weighted_estimate"] == pytest.approx(round((0.3 * 0.9 + 0.4 * 0.8 + 0.3 * 0.5) * 100, 1))


def test_representativeness_hand():
    r = E.representativeness_core({"a": 60, "b": 40}, {"a": 0.5, "b": 0.5}, ["a", "b"])
    assert r["chi2"] == pytest.approx(4.0)
    assert r["w"] == pytest.approx(0.2)


def test_parse_groups_and_bins():
    g = E.parse_groups("20-39:600:91; 40~59:300:84%; 60+:100:0.5")
    assert [x["bin"] for x in g] == ["20-39", "40-59", "60+"]
    assert g[2]["rate"] == 0.5 and g[1]["rate"] == 0.84
    assert E.parse_bins("60세 이상")[0][0] == "60+"
    with pytest.raises(E.EngineError):
        E.parse_groups("이상한 입력")


def test_kosis_parse_and_bin():
    recs = [{"C1_NM": "전국", "C2_NM": "계", "ITM_NM": "총인구수", "DT": "1000", "PRD_DE": "202510", "TBL_ID": "X"}]
    for lo in range(0, 100, 5):
        recs.append({"C1_NM": "전국", "C2_NM": f"{lo} - {lo + 4}세", "ITM_NM": "총인구수", "DT": "10",
                     "PRD_DE": "202510", "TBL_ID": "X"})
        recs.append({"C1_NM": "전국", "C2_NM": f"{lo} - {lo + 4}세", "ITM_NM": "남자인구수", "DT": "5",
                     "PRD_DE": "202510", "TBL_ID": "X"})
    recs.append({"C1_NM": "전국", "C2_NM": "100세 이상", "ITM_NM": "총인구수", "DT": "10", "PRD_DE": "202510",
                 "TBL_ID": "X"})
    p = E.parse_kosis_records(recs)
    assert p["ref_period"] == "202510" and p["item"] == "총인구수"
    assert p["age_counts"][100] == 10 and p["age_counts"][20] == 10
    counts, shares, warn = E.bin_population(p["age_counts"], E.parse_bins("20-39,40-59,60+"))
    assert counts == {"20-39": 40, "40-59": 40, "60+": 90}
    assert not warn
    _, _, warn2 = E.bin_population(p["age_counts"], E.parse_bins("18-29"))
    assert warn2


def test_kosis_error_payload():
    with pytest.raises(E.EngineError):
        E.parse_kosis_records({"err": "20", "errMsg": "인증키 오류"})


def test_kosis_falls_back_to_cache():
    from kosis_cache import KOSIS_CACHE
    out = E.population_kosis("20-39,40-59,60+", None, None, KOSIS_CACHE)
    assert out["source"] in ("placeholder", "cache")
    assert math.isclose(sum(out["shares"].values()), 1.0, abs_tol=1e-3)
