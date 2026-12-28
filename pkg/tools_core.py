"""THE HIDDEN BIAS — 핵심 도구 5개 (Orchestrate @tool 래퍼, 로직 없음).

import:
  orchestrate tools import -k python -f pkg/tools_core.py -p pkg -r pkg/requirements.txt
"""
from ibm_watsonx_orchestrate.agent_builder.tools import tool, ToolPermission

import hidden_bias_engine as E


@tool(permission=ToolPermission.READ_ONLY)
def load_case(case_id: str) -> dict:
    """사례의 보고서 주장 목록과 변수 목록을 불러온다. 검토는 항상 이 도구로 시작한다.

    Args:
        case_id (str): 사례 ID. "survey_bank_app"(은행앱 설문, 합성) 또는 "berkeley"(버클리 입학, 실제).

    Returns:
        dict: title, n, response_rate, variables, claims(id, text, type, target 등), route_hint(주장별 담당 검토관).
    """
    return E.load_case_api(case_id)


@tool(permission=ToolPermission.READ_ONLY)
def check_representativeness(case_id: str, variable: str) -> dict:
    """응답자 구성이 모집단 구성과 같은지 카이제곱 적합도 검정으로 확인한다 (표본 편향).

    Args:
        case_id (str): 사례 ID. 모집단 정보가 있는 "survey_bank_app"만 가능.
        variable (str): 검사할 변수. "age_group"(핵심), "gender", "region"(디코이: 편향이 없어야 정상).

    Returns:
        dict: 집단별 pop_share, sample_share, ratio(표본/모집단), flag(과대/과소), chi2, df, p_display, w(효과크기).
    """
    return E.check_representativeness_api(case_id, variable)


@tool(permission=ToolPermission.READ_ONLY)
def reweight(case_id: str, claim_id: str) -> dict:
    """수준 주장(level_vs_target)을 모집단 연령 비율로 사후층화 재가중해 다시 추정한다.

    Args:
        case_id (str): 사례 ID. 예: "survey_bank_app".
        claim_id (str): 주장 ID. 예: "C1". 집단 비교 주장을 넣으면 USE_STRATIFIED 오류.

    Returns:
        dict: raw_estimate, weighted_estimate, ci95(층내 부트스트랩, 시드 고정), n_eff, claim_check, verdict_hint.
    """
    return E.reweight_api(case_id, claim_id)


@tool(permission=ToolPermission.READ_ONLY)
def missing_sensitivity(case_id: str, claim_id: str, mode: str = "nonresponse") -> dict:
    """무응답 편향 민감도 분석. 무응답자가 응답자보다 δ%p 덜 만족한다고 가정할 때 결론이 언제 뒤집히는지 계산한다.
    시뮬레이션이 아니라 결정적 가정 격자(δ = 0~20%p, 0.5 간격)다. 수준 주장의 최종 판정은 이 도구의 verdict_hint를 쓴다.

    Args:
        case_id (str): 사례 ID. 예: "survey_bank_app".
        claim_id (str): 수준 주장 ID. 예: "C1".
        mode (str): "nonresponse"만 지원.

    Returns:
        dict: delta_star_unweighted, delta_star_weighted, delta_confirm(미달이 확정되는 δ), scenarios, verdict_hint.
    """
    return E.missing_sensitivity_api(case_id, claim_id, mode)


@tool(permission=ToolPermission.READ_ONLY)
def stratified_breakdown(case_id: str, claim_id: str, candidate_variables: str = "auto") -> dict:
    """집단 비교 주장(group_comparison)을 후보 변수별로 층화해 심슨의 역설을 찾는다.
    Mantel-Haenszel 공통오즈비, CMH 검정, Breslow-Day 이질성 검정, Benjamini-Hochberg 보정을 쓴다.

    Args:
        case_id (str): 사례 ID. "survey_bank_app" 또는 "berkeley".
        claim_id (str): 집단 비교 주장 ID. 예: "C2"(설문), "C1"(버클리).
        candidate_variables (str): "auto"(기본, 모든 범주형 변수) 또는 쉼표로 구분한 변수 이름.

    Returns:
        dict: pooled(합산 효과), variables(층별 비율, mh_or, cmh_p, flagged), flagged_variables, verdict_hint.
    """
    return E.stratified_breakdown_api(case_id, claim_id, candidate_variables)
