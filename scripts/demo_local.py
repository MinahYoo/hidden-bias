"""Orchestrate 없이 터미널에서 같은 도구를 돌려 판정표를 출력한다.
(에이전트 해석 없이 도구 결과만. 결정성 확인도 함께.)

  python3 scripts/demo_local.py            # 전체
  python3 scripts/demo_local.py live       # 라이브(보도자료)만
"""
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pkg"))

import hidden_bias_engine as E  # noqa: E402
from kosis_cache import KOSIS_CACHE  # noqa: E402
from kosis_config import KOSIS_URL  # noqa: E402

LIVE_GROUPS = "20-39:600:91; 40-59:300:84; 60+:100:50"
KEY = os.environ.get("KOSIS_API_KEY")
URL = os.environ.get("KOSIS_URL") or KOSIS_URL


def hdr(t):
    print("\n" + "=" * 70 + f"\n{t}\n" + "=" * 70)


def live():
    hdr("사례 L · 보도자료 '국민 80% 이상 만족' (KOSIS)")
    pop = E.get_population_kosis_api("20-39,40-59,60+", KEY, URL, KOSIS_CACHE)["result"]
    print(f"모집단: {pop['source_label']} / 기준 {pop['ref_period']}")
    r = E.audit_summary_table_api(LIVE_GROUPS, 80, "국민 대다수(80% 이상)가 만족", "above", KEY, URL, KOSIS_CACHE)
    res = r["result"]
    print("\n".join(res["display_bars"]))
    print(f"원 추정 {res['raw_estimate']}% → 보정 {res['weighted_estimate']}%  95% CI {res['ci95']}  n_eff {res['n_eff']}")
    print(f"판정: {res['verdict_hint']}  ({'; '.join(res['verdict_reasons'])})")
    print(f"input_hash {r['input_hash'][:19]}")


def case1():
    hdr("사례 1 C1 · '만족도 85%로 목표 80% 초과' (합성)")
    rep = E.check_representativeness_api("survey_bank_app", "age_group")["result"]
    print("대표성:", ", ".join(f"{g['level']} ×{g['ratio']}({g['flag'] or '-'})" for g in rep["groups"]),
          f" χ²={rep['chi2']}, w={rep['w']}")
    for d in ("gender", "region"):
        dr = E.check_representativeness_api("survey_bank_app", d)["result"]
        print(f"디코이 {d}: 플래그 {'있음' if dr['any_flag'] else '없음'} (χ²={dr['chi2']})")
    ms = E.missing_sensitivity_api("survey_bank_app", "C1")
    m = ms["result"]
    print(f"보정 {m['weighted_estimate']}%  CI {m['ci95']}  δ_confirm={m['delta_confirm']}%p  δ*(원)={m['delta_star_unweighted']}%p")
    print(f"판정: {m['verdict_hint']}  ({'; '.join(m['verdict_reasons'])})")

    hdr("사례 1 C2 · 'v2가 v1보다 낫다'")
    s = E.stratified_breakdown_api("survey_bank_app", "C2")["result"]
    print(f"합산: v2 {s['pooled']['rate_a']}% vs v1 {s['pooled']['rate_b']}% (차이 +{s['pooled']['rd']}%p)")
    for v in s["variables"]:
        tag = "⚠ 역전(유의)" if v["flagged"] else ("역전(비유의)" if v["reversal_direction"] else "역전 없음")
        diffs = ", ".join(f"{st['level']} {st['diff']:+}" for st in v["strata"])
        print(f"  {v['name']:<10} MH OR {v['mh_or']}  {tag}  [{diffs}]")
    print(f"판정: {s['verdict_hint']}")


def berkeley():
    hdr("사례 3 · 버클리 '남성 합격률이 높다 → 성별 편향' (실제)")
    s = E.stratified_breakdown_api("berkeley", "C1")["result"]
    v = s["variables"][0]
    print(f"합산: 남 {s['pooled']['rate_a']}% vs 여 {s['pooled']['rate_b']}%  OR {s['pooled']['or']}")
    print(f"학과 보정 MH OR {v['mh_or']}  CMH p {v['cmh_p']}  Breslow-Day p {v['bd_p']}")
    print(f"판정: {s['verdict_hint']}  ({'; '.join(s['verdict_reasons'])})")


def determinism():
    hdr("재현성 · 같은 입력 두 번")
    a = E.reweight_api("survey_bank_app", "C1")
    b = E.reweight_api("survey_bank_app", "C1")
    same = json.dumps(a, sort_keys=True) == json.dumps(b, sort_keys=True)
    print(f"{a['input_hash'][:19]} == {b['input_hash'][:19]}  결과 완전 일치: {same}")


if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    plan = {"live": [live], "case1": [case1], "berkeley": [berkeley]}
    for f in plan.get(which, [live, case1, berkeley, determinism]):
        f()
