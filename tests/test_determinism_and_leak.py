"""결정성(같은 입력 → 같은 해시·결과)과 응답 크기·원자료 비노출."""
import json

import pytest

import hidden_bias_engine as E
from kosis_cache import KOSIS_CACHE

G = "20-39:600:91; 40-59:300:84; 60+:100:50"
CALLS = [
    lambda: E.load_case_api("survey_bank_app"),
    lambda: E.load_case_api("berkeley"),
    lambda: E.check_representativeness_api("survey_bank_app", "age_group"),
    lambda: E.check_representativeness_api("survey_bank_app", "gender"),
    lambda: E.reweight_api("survey_bank_app", "C1"),
    lambda: E.missing_sensitivity_api("survey_bank_app", "C1"),
    lambda: E.stratified_breakdown_api("survey_bank_app", "C2"),
    lambda: E.stratified_breakdown_api("berkeley", "C1"),
    lambda: E.get_population_kosis_api("20-39,40-59,60+", None, None, KOSIS_CACHE),
    lambda: E.audit_summary_table_api(G, 80, "국민 대다수(80% 이상)가 만족", "above", None, None, KOSIS_CACHE),
]


@pytest.mark.parametrize("call", CALLS)
def test_deterministic(call):
    a, b = call(), call()
    assert a["ok"]
    assert a["input_hash"] == b["input_hash"]
    assert json.dumps(a, sort_keys=True, ensure_ascii=False) == json.dumps(b, sort_keys=True, ensure_ascii=False)


@pytest.mark.parametrize("call", CALLS)
def test_response_small_and_no_rows(call):
    out = call()
    s = json.dumps(out, ensure_ascii=False)
    assert len(s.encode("utf-8")) <= E.MAX_RESPONSE_BYTES, len(s.encode("utf-8"))
    assert "rows" not in out["result"]
    assert '"satisfied": 1' not in s  # 개별 응답 행이 섞여 나오지 않음


def test_input_hash_changes_with_input():
    a = E.audit_summary_table_api(G, 80, "x", "above", None, None, KOSIS_CACHE)
    b = E.audit_summary_table_api(G, 75, "x", "above", None, None, KOSIS_CACHE)
    assert a["input_hash"] != b["input_hash"]
