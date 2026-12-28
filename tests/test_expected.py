"""expected.json의 사례별 수치·판정이 허용 오차 안에 들어오는지. 실패하면 테스트를 고치지 말고 원인부터 확인."""
import json
from pathlib import Path

import pytest

import hidden_bias_engine as E

X = json.loads((Path(__file__).parent / "expected.json").read_text(encoding="utf-8"))


def near(v, spec):
    return abs(v - spec["value"]) <= spec["tol"]


def test_case1_c1():
    x = X["survey_bank_app"]
    rep = E.check_representativeness_api("survey_bank_app", "age_group")["result"]
    for g in rep["groups"]:
        assert abs(g["ratio"] - x["age_ratio"][g["level"]]) <= x["age_ratio"]["tol"]
    assert near(rep["chi2"], x["chi2_age"])
    rw = E.reweight_api("survey_bank_app", "C1")["result"]
    assert near(rw["raw_estimate"], x["raw_satisfaction"])
    assert near(rw["weighted_estimate"], x["reweighted"])
    assert abs(rw["ci95"][0] - x["ci95"]["low"]) <= x["ci95"]["tol"]
    assert abs(rw["ci95"][1] - x["ci95"]["high"]) <= x["ci95"]["tol"]
    assert x["n_eff"]["min"] <= rw["n_eff"] <= x["n_eff"]["max"]
    ms = E.missing_sensitivity_api("survey_bank_app", "C1")["result"]
    assert near(ms["delta_star_unweighted"], x["delta_star_unweighted"])
    assert near(ms["delta_confirm"], x["delta_confirm"])
    assert near(ms["scenarios"]["5"], x["scenario_5"])
    assert near(ms["scenarios"]["10"], x["scenario_10"])
    assert ms["verdict_hint"] == x["verdict_C1"]


def test_case1_c2_and_decoys():
    x = X["survey_bank_app"]
    s = E.stratified_breakdown_api("survey_bank_app", "C2")["result"]
    assert near(s["pooled"]["rd"], x["pooled_rd_C2"])
    assert s["flagged_variables"] == x["flagged_variables_C2"]
    assert s["verdict_hint"] == x["verdict_C2"]
    age = next(v for v in s["variables"] if v["name"] == "age_group")
    assert all(st["diff"] < 0 for st in age["strata"])  # 모든 연령대에서 v2가 낮음


def test_decoys_not_flagged_anywhere():
    for var in ("gender", "region"):
        assert not E.check_representativeness_api("survey_bank_app", var)["result"]["any_flag"]
    s = E.stratified_breakdown_api("survey_bank_app", "C2")["result"]
    for v in s["variables"]:
        if v["name"] in ("gender", "region"):
            assert not v["flagged"] and not v["reversal_direction"]


def test_berkeley():
    x = X["berkeley"]
    assert E.CASES["berkeley"]["n"] == x["total_n"]
    s = E.stratified_breakdown_api("berkeley", "C1")["result"]
    assert near(s["pooled"]["rate_a"], x["men_admit_rate"])
    assert near(s["pooled"]["rate_b"], x["women_admit_rate"])
    v = s["variables"][0]
    assert near(v["mh_or"], x["mh_or"])
    assert v["cmh_p"] > x["cmh_p_gt"]
    assert v["reversal_direction"] and not v["flagged"]
    assert s["verdict_hint"] == x["verdict_C1"]


def test_live_press_release_fixed_shares():
    x = X["live_press_release"]
    gs = E.parse_groups(x["groups"])
    res = E.audit_summary_core(gs, x["fixed_shares"], 80)
    assert near(res["raw_estimate"], x["raw"])
    assert near(res["weighted_estimate"], x["weighted"])
    assert res["ci95"][1] < x["ci_high_lt"]
    assert res["verdict_hint"] == x["verdict"]


def test_live_with_cache_still_flips():
    from kosis_cache import KOSIS_CACHE
    r = E.audit_summary_table_api(X["live_press_release"]["groups"], 80, "t", "above", None, None, KOSIS_CACHE)
    assert r["ok"] and r["result"]["verdict_hint"] in (E.V_FLIP_CONFIRMED, E.V_FLIP_POINT)


def test_wrong_claim_type_errors():
    assert E.reweight_api("survey_bank_app", "C2")["error"]["code"] == "USE_STRATIFIED"
    assert E.stratified_breakdown_api("survey_bank_app", "C1")["ok"] is False
    assert E.check_representativeness_api("berkeley", "gender")["error"]["code"] == "NO_POPULATION"
