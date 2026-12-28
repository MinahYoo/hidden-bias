"""THE HIDDEN BIAS — 통계 엔진.

순수 Python(numpy, scipy, 표준 라이브러리)만 사용한다. orchestrate 임포트 금지.
모든 계산은 결정적이다: 같은 입력이면 같은 출력 (부트스트랩 시드 고정).
도구 래퍼(tools_core.py, tools_live.py)는 이 모듈의 *_api 함수만 호출한다.
"""
from __future__ import annotations

import hashlib
import json
import math
import re
import time
import urllib.request

import numpy as np
from scipy import stats

ENGINE_VERSION = "0.2.0"
SEED = 20261120
BOOT_B = 2000
MAX_RESPONSE_BYTES = 2048

V_ROBUST = "견고"
V_FRAGILE = "취약"
V_FLIP_POINT = "뒤집힘(점추정)"
V_FLIP_CONFIRMED = "뒤집힘(확정)"


# =============================================================================
# 1. 내장 데이터 (파일 I/O 없이 도구 런타임에서 바로 동작)
# =============================================================================

AGE_LEVELS = ["20-30대", "40-50대", "60대 이상"]
# age: (모집단 N, v1 응답, v1 만족, v2 응답, v2 만족)
SURVEY_CELLS = {
    "20-30대": (1750, 308, 293, 907, 816),
    "40-50대": (2000, 457, 393, 151, 119),
    "60대 이상": (1250, 181, 100, 21, 9),
}
SURVEY_POP_N = 5000
SURVEY_POP_SHARES = {
    "age_group": {k: v[0] / SURVEY_POP_N for k, v in SURVEY_CELLS.items()},
    "gender": {"남": 0.5, "여": 0.5},          # 디코이
    "region": {"수도권": 0.6, "비수도권": 0.4},  # 디코이
}

# 버클리 1973 상위 6개 학과 (UCBAdmissions). dept: (남 합격, 남 불합격, 여 합격, 여 불합격)
BERKELEY_CELLS = {
    "A": (512, 313, 89, 19),
    "B": (353, 207, 17, 8),
    "C": (120, 205, 202, 391),
    "D": (138, 279, 131, 244),
    "E": (53, 138, 94, 299),
    "F": (22, 351, 24, 317),
}


def _survey_rows() -> list[dict]:
    """위 카운트를 그대로 펼친 응답자 2,025행. 디코이는 셀 안에서 교대 배정."""
    rows = []
    for age in AGE_LEVELS:
        _, n1, s1, n2, s2 = SURVEY_CELLS[age]
        for ui, n, s in (("v1", n1, s1), ("v2", n2, s2)):
            for sat, cnt in ((1, s), (0, n - s)):
                for i in range(cnt):
                    rows.append({
                        "age_group": age,
                        "ui_version": ui,
                        "satisfied": sat,
                        "gender": "남" if i % 2 == 0 else "여",
                        "region": "수도권" if i % 5 < 3 else "비수도권",
                    })
    return rows


_SURVEY_ROWS = _survey_rows()

CASES = {
    "survey_bank_app": {
        "title": "○○은행 모바일앱 만족도 설문 (합성 데이터)",
        "data_kind": "synthetic",
        "n": len(_SURVEY_ROWS),
        "population_N": SURVEY_POP_N,
        "population_available": True,
        "variables": [
            {"name": "age_group", "type": "categorical", "levels": AGE_LEVELS},
            {"name": "ui_version", "type": "categorical", "levels": ["v1", "v2"]},
            {"name": "satisfied", "type": "binary", "levels": [0, 1]},
            {"name": "gender", "type": "categorical", "levels": ["남", "여"]},
            {"name": "region", "type": "categorical", "levels": ["수도권", "비수도권"]},
        ],
        "claims": [
            {"id": "C1", "text": "전체 만족도 85%로 목표(80%)를 넘었다",
             "type": "level_vs_target", "metric": "satisfied", "target": 80.0, "direction": "above"},
            {"id": "C2", "text": "새 UI(v2)가 기존 UI(v1)보다 만족도가 높다",
             "type": "group_comparison", "metric": "satisfied", "group_var": "ui_version",
             "compare": ["v2", "v1"]},
        ],
    },
    "berkeley": {
        "title": "UC 버클리 1973 대학원 입학 (실제 데이터, 상위 6개 학과)",
        "data_kind": "real",
        "n": sum(sum(v) for v in BERKELEY_CELLS.values()),
        "population_N": None,
        "population_available": False,
        "variables": [
            {"name": "department", "type": "categorical", "levels": list(BERKELEY_CELLS)},
            {"name": "gender", "type": "categorical", "levels": ["남", "여"]},
            {"name": "admitted", "type": "binary", "levels": [0, 1]},
        ],
        "claims": [
            {"id": "C1", "text": "남성 합격률이 여성보다 높다 → 성별 편향이 있다",
             "type": "group_comparison", "metric": "admitted", "group_var": "gender",
             "compare": ["남", "여"]},
        ],
    },
}


# =============================================================================
# 2. 공통 유틸: 응답 봉투, 해시, 반올림
# =============================================================================

class EngineError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code
        self.message = message


def _canon(obj) -> str:
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _data_fingerprint(case_id: str | None) -> str:
    if case_id == "survey_bank_app":
        payload = {"cells": SURVEY_CELLS, "pop": SURVEY_POP_SHARES}
    elif case_id == "berkeley":
        payload = {"cells": BERKELEY_CELLS}
    else:
        payload = {}
    return hashlib.sha256(_canon(payload).encode()).hexdigest()[:16]


def input_hash(tool: str, case_id: str | None, inputs: dict) -> str:
    payload = {"tool": tool, "engine": ENGINE_VERSION, "case": case_id,
               "data": _data_fingerprint(case_id), "inputs": inputs}
    return "sha256:" + hashlib.sha256(_canon(payload).encode()).hexdigest()


def envelope(tool: str, case_id: str | None, inputs: dict, result: dict, notes=None) -> dict:
    return {
        "ok": True,
        "tool": tool,
        "tool_version": ENGINE_VERSION,
        "case_id": case_id,
        "input_hash": input_hash(tool, case_id, inputs),
        "seed": SEED,
        "result": result,
        "notes": notes or [],
    }


def error_envelope(tool: str, code: str, message: str) -> dict:
    return {"ok": False, "tool": tool, "tool_version": ENGINE_VERSION,
            "error": {"code": code, "message": message}}


def pct(x: float) -> float:
    return round(float(x) * 100.0, 1)


def r4(x) -> float | None:
    return None if x is None else round(float(x), 4)


def p_display(p: float) -> str:
    if p < 1e-100:
        return "<1e-100"
    if p < 0.001:
        return f"{p:.1e}"
    return f"{p:.3f}"


def _get_case(case_id: str) -> dict:
    if case_id not in CASES:
        raise EngineError("UNKNOWN_CASE", f"case_id '{case_id}' 없음. 가능: {list(CASES)}")
    return CASES[case_id]


def _get_claim(case_id: str, claim_id: str) -> dict:
    case = _get_case(case_id)
    for c in case["claims"]:
        if c["id"] == claim_id:
            return c
    raise EngineError("UNKNOWN_CLAIM", f"{case_id}에 claim_id '{claim_id}' 없음")


def _counts(rows: list[dict], var: str) -> dict:
    out: dict = {}
    for r in rows:
        out[r[var]] = out.get(r[var], 0) + 1
    return out


# =============================================================================
# 3. 판정 규칙. 위에서부터 처음 맞는 규칙.
# =============================================================================

def claim_sides(point: float, lo: float, hi: float, target: float, direction: str = "above"):
    """point_side: meets/fails, ci_side: meets/straddles/fails (단위: %)."""
    if direction == "above":
        point_side = "meets" if point > target else "fails"
        ci_side = "meets" if lo > target else ("fails" if hi < target else "straddles")
    else:
        point_side = "meets" if point < target else "fails"
        ci_side = "meets" if hi < target else ("fails" if lo > target else "straddles")
    return point_side, ci_side


def verdict_level(point_side: str, ci_side: str, n_eff_ratio: float, delta_star: float | None = None):
    if ci_side == "fails":
        return V_FLIP_CONFIRMED, ["보정 추정치의 95% 신뢰구간 전체가 목표 반대편"]
    if point_side == "fails":
        return V_FLIP_POINT, ["보정 점추정은 목표 미달이지만 신뢰구간이 목표를 걸침"]
    reasons = []
    if ci_side == "straddles":
        reasons.append("신뢰구간이 목표를 포함")
    if delta_star is not None and delta_star <= 5.0:
        reasons.append(f"무응답자가 {delta_star}%p만 덜 만족해도 결론이 바뀜")
    if n_eff_ratio < 0.5:
        reasons.append("유효표본이 절반 미만")
    if reasons:
        return V_FRAGILE, reasons
    return V_ROBUST, ["어느 반박 조건에도 해당하지 않음"]


def verdict_group(variables: list[dict]):
    flagged = [v["name"] for v in variables if v["flagged"]]
    if flagged:
        return V_FLIP_CONFIRMED, [f"{', '.join(flagged)} 보정 시 방향이 유의하게 역전(BH 보정 후)"]
    rev = [v["name"] for v in variables if v["reversal_direction"]]
    if rev:
        return V_FLIP_POINT, [f"{', '.join(rev)} 보정 시 방향은 반대지만 유의하지 않음 → 원래 주장의 근거가 없음"]
    weak = [v["name"] for v in variables if v["cmh_p"] >= 0.05]
    if weak:
        return V_FRAGILE, [f"{', '.join(weak)} 보정 후 차이가 유의하지 않음"]
    return V_ROBUST, ["모든 후보 변수 보정 후에도 같은 방향으로 유의"]


# =============================================================================
# 4. 도구 1: load_case
# =============================================================================

def load_case_api(case_id: str) -> dict:
    tool = "load_case"
    try:
        case = _get_case(case_id)
        result = {
            "title": case["title"],
            "data_kind": case["data_kind"],
            "n": case["n"],
            "population_available": case["population_available"],
            "response_rate": r4(case["n"] / case["population_N"]) if case["population_N"] else None,
            "variables": case["variables"],
            "claims": case["claims"],
            "route_hint": {c["id"]: _route(c["type"]) for c in case["claims"]},
        }
        return envelope(tool, case_id, {"case_id": case_id}, result)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)


def _route(claim_type: str) -> str:
    return {
        "level_vs_target": "sampling_auditor: check_representativeness → reweight → missing_sensitivity",
        "group_comparison": "paradox_auditor: stratified_breakdown",
    }.get(claim_type, "unsupported")


# =============================================================================
# 5. 도구 2: check_representativeness (카이제곱 적합도 + Cohen's w)
# =============================================================================

def representativeness_core(sample_counts: dict, pop_shares: dict, labels: list):
    n = sum(sample_counts.get(l, 0) for l in labels)
    obs = np.array([sample_counts.get(l, 0) for l in labels], dtype=float)
    p = np.array([pop_shares[l] for l in labels], dtype=float)
    p = p / p.sum()
    exp = n * p
    chi2 = float(((obs - exp) ** 2 / exp).sum())
    df = len(labels) - 1
    pval = float(stats.chi2.sf(chi2, df))
    groups = []
    for l, o, pi in zip(labels, obs, p):
        ss = o / n
        ratio = ss / pi
        flag = "과대" if ratio >= 1.25 else ("과소" if ratio <= 0.8 else "")
        groups.append({"level": l, "pop_share": r4(pi), "sample_share": r4(ss),
                       "ratio": round(float(ratio), 2), "flag": flag})
    return {"groups": groups, "chi2": round(chi2, 1), "df": df, "p": pval,
            "p_display": p_display(pval), "w": round(math.sqrt(chi2 / n), 2), "n": int(n)}


def check_representativeness_api(case_id: str, variable: str) -> dict:
    tool = "check_representativeness"
    try:
        case = _get_case(case_id)
        if not case["population_available"]:
            raise EngineError("NO_POPULATION", f"{case_id}는 모집단 정보가 없어 대표성 검정을 할 수 없음")
        if variable not in SURVEY_POP_SHARES:
            raise EngineError("UNKNOWN_VARIABLE", f"모집단 비율이 있는 변수: {list(SURVEY_POP_SHARES)}")
        labels = list(SURVEY_POP_SHARES[variable])
        res = representativeness_core(_counts(_SURVEY_ROWS, variable), SURVEY_POP_SHARES[variable], labels)
        if case_id == "survey_bank_app":
            N = SURVEY_POP_N
            pop_counts = {"age_group": {k: v[0] for k, v in SURVEY_CELLS.items()}}.get(variable)
            if pop_counts:
                sc = _counts(_SURVEY_ROWS, variable)
                for g in res["groups"]:
                    g["response_rate"] = r4(sc[g["level"]] / pop_counts[g["level"]])
        res["any_flag"] = any(g["flag"] for g in res["groups"])
        return envelope(tool, case_id, {"case_id": case_id, "variable": variable}, res)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)


# =============================================================================
# 6. 도구 3: reweight (사후층화 + 층내 부트스트랩)
# =============================================================================

def _strata_level(case_id: str, var: str = "age_group"):
    """층별 (n_g, y_g, P_g). 현재 level 주장은 사례 1만 해당."""
    labels = list(SURVEY_POP_SHARES[var])
    n = np.array([sum(1 for r in _SURVEY_ROWS if r[var] == l) for l in labels], dtype=float)
    y = np.array([sum(r["satisfied"] for r in _SURVEY_ROWS if r[var] == l) for l in labels], dtype=float)
    P = np.array([SURVEY_POP_SHARES[var][l] for l in labels], dtype=float)
    return labels, n, y, P


def reweight_core(n: np.ndarray, y: np.ndarray, P: np.ndarray, target: float,
                  direction: str = "above", ci_method: str = "bootstrap"):
    """n: 층별 표본수, y: 층별 성공수, P: 층별 모집단 비율. 반환 단위는 %."""
    P = P / P.sum()
    N = n.sum()
    r = y / n
    raw = y.sum() / N
    weighted = float((P * r).sum())
    if ci_method == "bootstrap":
        rng = np.random.default_rng(SEED)
        draws = rng.binomial(n.astype(int), r, size=(BOOT_B, len(n))) / n
        boot = draws @ P
        lo, hi = np.percentile(boot, [2.5, 97.5])
    else:  # 층별 이항분산 (교차표만 있을 때)
        se = math.sqrt(float((P ** 2 * r * (1 - r) / n).sum()))
        lo, hi = weighted - 1.96 * se, weighted + 1.96 * se
    w = P / (n / N)                    # 사람별 가중치 (층마다 동일)
    sum_w2 = float((n * w ** 2).sum())
    n_eff = N ** 2 / sum_w2
    mean_w = float((n * w).sum() / N)
    var_w = float((n * (w - mean_w) ** 2).sum() / N)
    point_side, ci_side = claim_sides(weighted * 100, lo * 100, hi * 100, target, direction)
    return {
        "raw_estimate": pct(raw),
        "weighted_estimate": pct(weighted),
        "ci95": [pct(lo), pct(hi)],
        "ci_method": ci_method if ci_method != "bootstrap" else f"stratified bootstrap B={BOOT_B}",
        "n": int(N),
        "n_eff": int(round(n_eff)),
        "n_eff_ratio": round(n_eff / N, 2),
        "weight_stats": {"min": round(float(w.min()), 2), "max": round(float(w.max()), 2),
                         "cv": round(math.sqrt(var_w) / mean_w, 2)},
        "claim_check": {"target": target, "direction": direction,
                        "point_side": point_side, "ci_side": ci_side},
        "_raw": raw, "_weighted": weighted, "_hi": float(hi), "_lo": float(lo),
    }


def _public(d: dict) -> dict:
    return {k: v for k, v in d.items() if not k.startswith("_")}


def reweight_api(case_id: str, claim_id: str) -> dict:
    tool = "reweight"
    try:
        claim = _get_claim(case_id, claim_id)
        if claim["type"] != "level_vs_target":
            raise EngineError("USE_STRATIFIED", "집단 비교 주장은 가중이 아니라 stratified_breakdown으로 보정해야 함")
        labels, n, y, P = _strata_level(case_id)
        core = reweight_core(n, y, P, claim["target"], claim["direction"])
        verdict, reasons = verdict_level(core["claim_check"]["point_side"], core["claim_check"]["ci_side"],
                                         core["n_eff_ratio"])
        res = _public(core)
        res["method"] = "poststrat(age_group)"
        res["strata"] = [{"level": l, "n": int(a), "rate": pct(b / a), "pop_share": r4(c)}
                         for l, a, b, c in zip(labels, n, y, P)]
        res["verdict_hint"] = verdict
        res["verdict_reasons"] = reasons
        notes = ["최종 판정은 missing_sensitivity의 verdict_hint를 사용(무응답 조건 포함)"]
        return envelope(tool, case_id, {"case_id": case_id, "claim_id": claim_id}, res, notes)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)


# =============================================================================
# 7. 도구 4: missing_sensitivity (무응답 민감도: 결정적 가정 격자, 시뮬레이션 아님)
# =============================================================================

def missing_sensitivity_api(case_id: str, claim_id: str, mode: str = "nonresponse") -> dict:
    tool = "missing_sensitivity"
    try:
        if mode != "nonresponse":
            raise EngineError("MODE_NOT_AVAILABLE", "이번 버전은 mode='nonresponse'만 지원 (신용 사례 제외)")
        claim = _get_claim(case_id, claim_id)
        if claim["type"] != "level_vs_target":
            raise EngineError("WRONG_CLAIM_TYPE", "무응답 민감도는 level_vs_target 주장에만 적용")
        case = _get_case(case_id)
        labels, n, y, P = _strata_level(case_id)
        core = reweight_core(n, y, P, claim["target"], claim["direction"])
        r = case["n"] / case["population_N"]
        t = claim["target"] / 100.0
        q = 1.0 - r
        theta_w, theta_raw, hi = core["_weighted"], core["_raw"], core["_hi"]

        def star(theta):
            return round((theta - t) / q * 100, 1) if theta > t else None

        grid = [round(d * 0.5, 1) for d in range(0, 41)]
        curve = [[d, pct(theta_w - d / 100 * q)] for d in grid]
        res = {
            "assumption": "무응답자는 응답자보다 δ%p 덜 만족 → θ(δ) = θ_w − δ·(1 − r)",
            "response_rate": r4(r),
            "weighted_estimate": core["weighted_estimate"],
            "ci95": core["ci95"],
            "delta_star_unweighted": star(theta_raw),
            "delta_star_weighted": star(theta_w),
            "delta_confirm": round(max(0.0, (hi - t) / q * 100), 1),
            "scenarios": {"5": pct(theta_w - 0.05 * q), "10": pct(theta_w - 0.10 * q)},
            "curve_delta_estimate": curve,
            "claim_check": core["claim_check"],
            "n_eff_ratio": core["n_eff_ratio"],
        }
        verdict, reasons = verdict_level(core["claim_check"]["point_side"], core["claim_check"]["ci_side"],
                                         core["n_eff_ratio"], res["delta_star_weighted"])
        if res["delta_confirm"] > 0:
            reasons.append(f"무응답자가 {res['delta_confirm']}%p 덜 만족하면 미달이 확정")
        res["verdict_hint"] = verdict
        res["verdict_reasons"] = reasons
        notes = ["δ는 추정값이 아니라 가정. 결론이 뒤집히는 임계점을 보여준다."]
        return envelope(tool, case_id, {"case_id": case_id, "claim_id": claim_id, "mode": mode}, res, notes)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)


# =============================================================================
# 8. 도구 5: stratified_breakdown (MH 공통오즈비, CMH, Breslow-Day, BH)
# =============================================================================

def mh_core(tables: list[tuple]):
    """tables: [(a1, a0, b1, b0)] — a=비교집단 A(성공/실패), b=집단 B. A vs B 오즈비."""
    R = S = sumA = sumE = sumV = 0.0
    for a1, a0, b1, b0 in tables:
        nk = a1 + a0 + b1 + b0
        R += a1 * b0 / nk
        S += a0 * b1 / nk
        n1, n2, m1, m0 = a1 + a0, b1 + b0, a1 + b1, a0 + b0
        sumA += a1
        sumE += n1 * m1 / nk
        sumV += n1 * n2 * m1 * m0 / (nk ** 2 * (nk - 1)) if nk > 1 else 0.0
    or_mh = R / S if S > 0 else float("inf")
    z = (sumA - sumE) / math.sqrt(sumV) if sumV > 0 else 0.0
    cmh_chi2 = z * z
    cmh_p = float(stats.chi2.sf(cmh_chi2, 1))
    return or_mh, z, cmh_chi2, cmh_p


def breslow_day(tables: list[tuple], or_mh: float):
    """Breslow-Day 동질성 검정 (Tarone 보정 없음, statsmodels test_equal_odds(adjust=False)와 동일)."""
    bd = 0.0
    for a1, a0, b1, b0 in tables:
        n1, n2, m1 = a1 + a0, b1 + b0, a1 + b1
        lo, hi = max(0, m1 - n2), min(n1, m1)
        if abs(or_mh - 1.0) < 1e-12:
            A = n1 * m1 / (n1 + n2)
        else:
            qa = 1 - or_mh
            qb = n2 - m1 + or_mh * (n1 + m1)
            qc = -or_mh * n1 * m1
            disc = math.sqrt(qb * qb - 4 * qa * qc)
            roots = [(-qb + disc) / (2 * qa), (-qb - disc) / (2 * qa)]
            A = [x for x in roots if lo - 1e-9 <= x <= hi + 1e-9][0]
        terms = [A, n1 - A, m1 - A, n2 - m1 + A]
        if min(terms) <= 0:
            continue
        var = 1.0 / sum(1.0 / x for x in terms)
        bd += (a1 - A) ** 2 / var
    df = len(tables) - 1
    return bd, float(stats.chi2.sf(bd, df)) if df > 0 else 1.0


def bh_adjust(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = sorted(range(m), key=lambda i: pvals[i])
    adj = [0.0] * m
    prev = 1.0
    for rank, i in reversed(list(enumerate(order, start=1))):
        prev = min(prev, pvals[i] * m / rank)
        adj[i] = prev
    return adj


def _group_tables(case_id: str, claim: dict, var: str):
    """변수 var의 층별 2×2 표 [(level, a1, a0, b1, b0)]와 층 가중치."""
    a_lab, b_lab = claim["compare"]
    if case_id == "berkeley":
        if var != "department":
            raise EngineError("UNKNOWN_VARIABLE", "berkeley 후보 변수는 department뿐")
        out = []
        for d, (m1, m0, f1, f0) in BERKELEY_CELLS.items():
            out.append((d, m1, m0, f1, f0) if a_lab == "남" else (d, f1, f0, m1, m0))
        return out, None
    gv, yv = claim["group_var"], claim["metric"]
    levels = list(SURVEY_POP_SHARES[var])
    out = []
    for l in levels:
        sub = [r for r in _SURVEY_ROWS if r[var] == l]
        a = [r[yv] for r in sub if r[gv] == a_lab]
        b = [r[yv] for r in sub if r[gv] == b_lab]
        out.append((l, sum(a), len(a) - sum(a), sum(b), len(b) - sum(b)))
    return out, SURVEY_POP_SHARES[var]


def _auto_vars(case_id: str, claim: dict) -> list[str]:
    if case_id == "berkeley":
        return ["department"]
    skip = {claim["group_var"], claim["metric"]}
    return [v["name"] for v in _get_case(case_id)["variables"] if v["name"] not in skip and v["type"] == "categorical"]


def stratified_breakdown_api(case_id: str, claim_id: str, candidate_variables: str = "auto",
                             alpha: float = 0.05) -> dict:
    tool = "stratified_breakdown"
    try:
        claim = _get_claim(case_id, claim_id)
        if claim["type"] != "group_comparison":
            raise EngineError("WRONG_CLAIM_TYPE", "층화 분석은 group_comparison 주장에만 적용")
        vars_ = _auto_vars(case_id, claim) if candidate_variables in ("auto", "", None) \
            else [v.strip() for v in candidate_variables.split(",") if v.strip()]

        # 합산 효과
        first, _ = _group_tables(case_id, claim, vars_[0])
        A1 = sum(t[1] for t in first); A0 = sum(t[2] for t in first)
        B1 = sum(t[3] for t in first); B0 = sum(t[4] for t in first)
        ra, rb = A1 / (A1 + A0), B1 / (B1 + B0)
        pooled_or = (A1 * B0) / (A0 * B1)
        pooled_sign = 1 if ra > rb else (-1 if ra < rb else 0)

        rows = []
        for v in vars_:
            tabs, wts = _group_tables(case_id, claim, v)
            tabs = [t for t in tabs if (t[1] + t[2]) > 0 and (t[3] + t[4]) > 0]
            tt = [t[1:] for t in tabs]
            or_mh, z, _, cmh_p = mh_core(tt)
            bd, bd_p = breslow_day(tt, or_mh)
            adj_sign = 1 if or_mh > 1 else (-1 if or_mh < 1 else 0)
            reversal = pooled_sign != 0 and adj_sign == -pooled_sign
            p_rev = float(stats.norm.cdf(z)) if pooled_sign > 0 else float(stats.norm.sf(z))
            # 표준화 위험차
            nk = np.array([sum(t[1:]) for t in tabs], dtype=float)
            w = np.array([wts[t[0]] for t in tabs], dtype=float) if wts else nk
            w = w / w.sum()
            pa = np.array([t[1] / (t[1] + t[2]) for t in tabs])
            pb = np.array([t[3] / (t[3] + t[4]) for t in tabs])
            na = np.array([t[1] + t[2] for t in tabs], dtype=float)
            nb = np.array([t[3] + t[4] for t in tabs], dtype=float)
            std_rd = float((w * (pa - pb)).sum())
            se = math.sqrt(float((w ** 2 * (pa * (1 - pa) / na + pb * (1 - pb) / nb)).sum()))
            rows.append({
                "name": v,
                "strata": [{"level": t[0], "n_a": t[1] + t[2], "n_b": t[3] + t[4],
                            "rate_a": pct(pa_), "rate_b": pct(pb_), "diff": round((pa_ - pb_) * 100, 1)}
                           for t, pa_, pb_ in zip(tabs, pa, pb)],
                "mh_or": round(or_mh, 2),
                "cmh_p": cmh_p,
                "p_reversal_one_sided": p_rev,
                "bd_p": round(bd_p, 4),
                "std_rd": round(std_rd * 100, 1),
                "std_rd_ci95": [round((std_rd - 1.96 * se) * 100, 1), round((std_rd + 1.96 * se) * 100, 1)],
                "reversal_direction": reversal,
            })
        adj = bh_adjust([r["p_reversal_one_sided"] for r in rows])
        for r, pa_bh in zip(rows, adj):
            r["flagged"] = bool(r["reversal_direction"] and pa_bh < alpha)
            r["p_reversal_bh"] = p_display(pa_bh)
        verdict, reasons = verdict_group(rows)
        for r in rows:
            del r["p_reversal_one_sided"]
            r["cmh_p"] = float(f"{r['cmh_p']:.3g}")
        het = [r["name"] for r in rows if r["bd_p"] < 0.05]
        notes = [f"층별 효과가 이질적(Breslow-Day p<0.05): {', '.join(het)}"] if het else []
        res = {
            "compare": claim["compare"],
            "pooled": {"rate_a": pct(ra), "rate_b": pct(rb), "rd": round((ra - rb) * 100, 1),
                       "or": round(pooled_or, 2)},
            "variables": rows,
            "flagged_variables": [r["name"] for r in rows if r["flagged"]],
            "verdict_hint": verdict,
            "verdict_reasons": reasons,
        }
        return envelope(tool, case_id, {"case_id": case_id, "claim_id": claim_id,
                                        "candidate_variables": vars_, "alpha": alpha}, res, notes)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)


# =============================================================================
# 9. 사례 L(라이브): 교차표만으로 감사 + KOSIS 모집단
# =============================================================================

def parse_bins(age_bins: str) -> list[tuple[str, int, float]]:
    """'20-39,40-59,60+' → [('20-39',20,39), ('40-59',40,59), ('60+',60,inf)]"""
    out = []
    for raw in re.split(r"[,;]", age_bins):
        s = raw.strip().replace("~", "-").replace("세", "")
        if not s:
            continue
        m_plus = re.fullmatch(r"(\d+)\s*\+", s) or re.fullmatch(r"(\d+)\s*이상", s)
        m_rng = re.fullmatch(r"(\d+)\s*-\s*(\d+)", s)
        if m_plus:
            out.append((f"{int(m_plus.group(1))}+", int(m_plus.group(1)), math.inf))
        elif m_rng:
            lo, hi = int(m_rng.group(1)), int(m_rng.group(2))
            out.append((f"{lo}-{hi}", lo, hi))
        else:
            raise EngineError("BAD_AGE_BIN", f"연령 구간 형식 오류: '{raw}'. 예: 20-39, 60+")
    if not out:
        raise EngineError("BAD_AGE_BIN", "연령 구간이 비어 있음")
    return out


def parse_groups(groups: str) -> list[dict]:
    """'20-39:600:91; 40-59:300:84; 60+:100:50' 또는 JSON 리스트 → [{bin, n, rate(0~1)}]"""
    s = groups.strip()
    items = []
    if s.startswith("["):
        for g in json.loads(s):
            items.append((str(g.get("label") or g.get("bin")), g["n"], g["rate"]))
    else:
        for part in re.split(r"[;\n]", s):
            part = part.strip()
            if not part:
                continue
            bits = [b.strip() for b in part.split(":")]
            if len(bits) != 3:
                raise EngineError("BAD_GROUPS", f"'{part}' 형식 오류. 예: 20-39:600:91")
            items.append((bits[0], bits[1], bits[2]))
    out = []
    for label, n, rate in items:
        n = int(float(str(n).replace(",", "")))
        rate = float(str(rate).replace("%", ""))
        rate = rate / 100.0 if rate > 1.0 else rate
        if n <= 0 or not (0 <= rate <= 1):
            raise EngineError("BAD_GROUPS", f"{label}: n>0, 0≤rate≤100 이어야 함")
        bin_ = parse_bins(label)[0]
        out.append({"bin": bin_[0], "lo": bin_[1], "hi": bin_[2], "n": n, "rate": rate})
    return out


def _bar(share: float, width: int = 20) -> str:
    full = share * width
    k = int(full)
    rem = full - k
    return "█" * k + ("▌" if rem >= 0.5 else "")


def display_bars(labels, sample_shares, pop_shares, pop_label="통계청") -> list[str]:
    lines = []
    for l, s, p in zip(labels, sample_shares, pop_shares):
        lines.append(f"{l:>6} 응답자 {_bar(s):<21}{s * 100:4.0f}% | {pop_label} {_bar(p):<21}{p * 100:4.0f}%")
    return lines


def audit_summary_core(groups: list[dict], pop_shares: dict, target: float, direction: str = "above"):
    labels = [g["bin"] for g in groups]
    missing = [l for l in labels if l not in pop_shares]
    if missing:
        raise EngineError("POP_BIN_MISSING", f"모집단 비율에 없는 구간: {missing}")
    n = np.array([g["n"] for g in groups], dtype=float)
    y = np.array([g["n"] * g["rate"] for g in groups], dtype=float)
    P = np.array([pop_shares[l] for l in labels], dtype=float)
    P = P / P.sum()
    core = reweight_core(n, y, P, target, direction, ci_method="analytic")
    rep = representativeness_core({l: c for l, c in zip(labels, n)}, dict(zip(labels, P)), labels)
    verdict, reasons = verdict_level(core["claim_check"]["point_side"], core["claim_check"]["ci_side"],
                                     core["n_eff_ratio"])
    res = _public(core)
    res["representativeness"] = {"chi2": rep["chi2"], "df": rep["df"], "p_display": rep["p_display"],
                                 "w": rep["w"], "groups": rep["groups"]}
    res["display_bars"] = display_bars(labels, n / n.sum(), P)
    res["strata"] = [{"bin": g["bin"], "n": g["n"], "rate": round(g["rate"] * 100, 1)} for g in groups]
    res["verdict_hint"] = verdict
    res["verdict_reasons"] = reasons
    return res


# --- KOSIS ---------------------------------------------------------------------

_AGE_RE = re.compile(r"(\d+)\s*(?:-|~|–)?\s*(\d+)?\s*세")


def _age_lower(label: str):
    if not label or label.strip() in ("계", "합계", "총계", "전체"):
        return None
    m = _AGE_RE.search(label)
    return int(m.group(1)) if m else None


def parse_kosis_records(records: list[dict]) -> dict:
    """KOSIS 통계자료 JSON(list of dict) → {'ref_period', 'tbl_id', 'age_counts': {하한나이: 인구}}."""
    if isinstance(records, dict):
        if "err" in records:
            raise EngineError("KOSIS_ERROR", f"KOSIS 오류 {records.get('err')}: {records.get('errMsg')}")
        records = [records]
    if not records:
        raise EngineError("KOSIS_EMPTY", "KOSIS 응답이 비어 있음")
    name_keys = [f"C{i}_NM" for i in range(1, 9)]
    age_key = None
    for k in name_keys:
        if any(_age_lower(str(r.get(k, ""))) is not None for r in records):
            age_key = k
            break
    if age_key is None:
        raise EngineError("KOSIS_NO_AGE", "응답에서 연령 분류(…세)를 찾지 못함. 연령별 표 URL인지 확인")
    # 항목: 총인구 우선
    itms = sorted({str(r.get("ITM_NM", "")) for r in records})
    pick = next((i for i in itms if "총인구" in i), None) or next((i for i in itms if i in ("계", "총계", "인구")), None) \
        or itms[0]
    recs = [r for r in records if str(r.get("ITM_NM", "")) == pick]
    # 지역 등 다른 분류: 전국/계 우선
    for k in name_keys:
        if k == age_key:
            continue
        vals = {str(r.get(k)) for r in recs if r.get(k) is not None}
        if len(vals) > 1:
            pref = next((v for v in ("전국", "계", "합계", "전체") if v in vals), sorted(vals)[0])
            recs = [r for r in recs if str(r.get(k)) == pref]
    period = max(str(r.get("PRD_DE", "")) for r in recs)
    recs = [r for r in recs if str(r.get("PRD_DE", "")) == period]
    counts: dict[int, float] = {}
    for r in recs:
        lo = _age_lower(str(r.get(age_key, "")))
        if lo is None:
            continue
        try:
            counts[lo] = counts.get(lo, 0.0) + float(str(r.get("DT", "0")).replace(",", ""))
        except ValueError:
            continue
    if not counts:
        raise EngineError("KOSIS_EMPTY", "연령별 수치를 읽지 못함")
    return {"ref_period": period, "tbl_id": str(recs[0].get("TBL_ID", "")), "item": pick,
            "age_counts": {int(k): counts[k] for k in sorted(counts)}}


def bin_population(age_counts: dict, bins: list[tuple]) -> tuple[dict, dict, list]:
    age_counts = {int(k): float(v) for k, v in age_counts.items()}
    lowers = sorted(age_counts)
    warn = []
    out_counts = {}
    for label, lo, hi in bins:
        if lo not in lowers:
            warn.append(f"{label}: 시작 나이 {lo}가 KOSIS 구간 경계와 맞지 않음")
        if hi != math.inf and (hi + 1) not in lowers and hi + 1 <= max(lowers):
            warn.append(f"{label}: 끝 나이 {hi}가 KOSIS 구간 경계와 맞지 않음")
        out_counts[label] = sum(age_counts[a] for a in lowers if lo <= a <= hi)
    total = sum(out_counts.values())
    if total <= 0:
        raise EngineError("KOSIS_EMPTY", "요청 구간의 인구가 0")
    shares = {k: v / total for k, v in out_counts.items()}
    return out_counts, shares, warn


def fetch_kosis(url_template: str, api_key: str, timeout: float = 3.0) -> list:
    if "{apiKey}" in url_template:
        url = url_template.replace("{apiKey}", api_key)
    else:
        url = re.sub(r"apiKey=[^&]*", f"apiKey={api_key}", url_template) if "apiKey=" in url_template \
            else url_template + ("&" if "?" in url_template else "?") + f"apiKey={api_key}"
    req = urllib.request.Request(url, headers={"User-Agent": "hidden-bias/0.2"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        body = resp.read().decode("utf-8")
    return json.loads(body)


def population_kosis(age_bins: str, api_key: str | None, url_template: str | None, cache: dict) -> dict:
    """KOSIS 실시간 조회 → 실패 시 캐시. 반환: shares, counts, source, ref_period ..."""
    bins = parse_bins(age_bins)
    source, err = None, None
    if api_key and url_template and "PASTE" not in url_template:
        try:
            parsed = parse_kosis_records(fetch_kosis(url_template, api_key))
            source = "live"
            retrieved = time.strftime("%Y-%m-%d %H:%M", time.localtime())
        except Exception as e:  # 네트워크/형식 오류 → 캐시로
            err = f"{type(e).__name__}: {getattr(e, 'message', str(e))[:120]}"
    else:
        err = "API 키 또는 KOSIS URL 미설정"
    if source is None:
        parsed = cache
        retrieved = cache.get("retrieved_at", "")
        source = "placeholder" if cache.get("placeholder") else "cache"
    counts, shares, warn = bin_population(parsed["age_counts"], bins)
    out = {
        "source": source,
        "source_label": {"live": "KOSIS 실시간 조회",
                         "cache": f"KOSIS 캐시({retrieved} 조회)",
                         "placeholder": "근사 자리표시값(실제 KOSIS 값 아님 — refresh 필요)"}[source],
        "ref_period": parsed.get("ref_period"),
        "tbl_id": parsed.get("tbl_id"),
        "bins": [b[0] for b in bins],
        "counts": {k: int(v) for k, v in counts.items()},
        "shares": {k: r4(v) for k, v in shares.items()},
    }
    if err and source != "live":
        out["fallback_reason"] = err
    if warn:
        out["warnings"] = warn
    return out


def get_population_kosis_api(age_bins: str, api_key, url_template, cache) -> dict:
    tool = "get_population_kosis"
    try:
        res = population_kosis(age_bins, api_key, url_template, cache)
        inputs = {"age_bins": res["bins"], "source": res["source"], "ref_period": res["ref_period"],
                  "counts": res["counts"]}
        return envelope(tool, None, inputs, res)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)


def audit_summary_table_api(groups: str, target: float, claim_text: str, direction: str,
                            api_key, url_template, cache) -> dict:
    tool = "audit_summary_table"
    try:
        gs = parse_groups(groups)
        bins = ",".join(g["bin"] for g in gs)
        pop = population_kosis(bins, api_key, url_template, cache)
        res = audit_summary_core(gs, pop["shares"], float(target), direction)
        res["claim_text"] = claim_text[:50]
        res["population"] = {k: pop[k] for k in ("source", "source_label", "ref_period", "tbl_id")}
        inputs = {"groups": [(g["bin"], g["n"], g["rate"]) for g in gs], "target": float(target),
                  "direction": direction, "pop_shares": pop["shares"], "pop_ref": pop["ref_period"]}
        notes = ["원자료 없이 공개 교차표만으로 계산. 신뢰구간은 층별 이항분산(근사)."]
        if pop["source"] == "placeholder":
            notes.append("모집단이 자리표시 근사값임. scripts/refresh_kosis_cache.py 실행 필요")
        return envelope(tool, None, inputs, res, notes)
    except EngineError as e:
        return error_envelope(tool, e.code, e.message)
