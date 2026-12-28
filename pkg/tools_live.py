"""THE HIDDEN BIAS — 라이브 도구 2개 (통계청 KOSIS 연동).

API 키는 코드에 없다. Orchestrate connection "kosis"(key_value, 키 이름 api_key)에서 읽는다.
로컬 테스트 때는 환경변수 KOSIS_API_KEY 를 쓴다.

import:
  orchestrate tools import -k python -f pkg/tools_live.py -p pkg -r pkg/requirements.txt -a kosis
"""
import os

from ibm_watsonx_orchestrate.agent_builder.tools import tool, ToolPermission
from ibm_watsonx_orchestrate.agent_builder.connections import ConnectionType

import hidden_bias_engine as E
from kosis_cache import KOSIS_CACHE
from kosis_config import KOSIS_APP_ID, KOSIS_URL

_CREDS = [{"app_id": KOSIS_APP_ID, "type": ConnectionType.KEY_VALUE}]


def _kosis_key():
    try:
        from ibm_watsonx_orchestrate.run import connections
        creds = connections.key_value(KOSIS_APP_ID)
        for k in ("api_key", "apiKey", "API_KEY"):
            try:
                v = creds[k]
            except Exception:
                v = getattr(creds, k, None)
            if v:
                return v
    except Exception:
        pass
    return os.environ.get("KOSIS_API_KEY")


def _kosis_url():
    return os.environ.get("KOSIS_URL") or KOSIS_URL


@tool(permission=ToolPermission.READ_ONLY, expected_credentials=_CREDS)
def get_population_kosis(age_bins: str = "20-39,40-59,60+") -> dict:
    """통계청 KOSIS 주민등록인구에서 실제 연령 구성을 가져온다. 보고서 응답자 구성과 비교할 '진짜 국민' 기준선이다.
    실시간 호출이 실패하면 캐시를 쓰고 source에 그 사실을 표시한다.

    Args:
        age_bins (str): 쉼표로 구분한 연령 구간. 예: "20-39,40-59,60+". 5세 단위 경계에 맞출 것.

    Returns:
        dict: shares(구간별 비율), counts(인구수), ref_period(기준 시점), source("live"/"cache"/"placeholder"), source_label.
    """
    return E.get_population_kosis_api(age_bins, _kosis_key(), _kosis_url(), KOSIS_CACHE)


@tool(permission=ToolPermission.READ_ONLY, expected_credentials=_CREDS)
def audit_summary_table(groups: str, target: float = 80.0, claim_text: str = "",
                        direction: str = "above") -> dict:
    """원자료 없이 보고서에 공개된 연령별 교차표만으로 결론을 검증한다.
    KOSIS 실제 인구 비율로 재가중하고, 대표성(카이제곱)·신뢰구간·판정(verdict_hint)·막대 그림(display_bars)을 돌려준다.

    Args:
        groups (str): "구간:응답자수:비율%"를 세미콜론으로 연결. 예: "20-39:600:91; 40-59:300:84; 60+:100:50".
            "20~30대"는 "20-39", "40~50대"는 "40-59", "60대 이상"은 "60+"로 바꿔 넣는다.
        target (float): 주장의 기준값(%). 예: "80% 이상 만족"이면 80.
        claim_text (str): 검토할 주장 원문(짧게).
        direction (str): "above"(목표 초과 주장, 기본) 또는 "below".

    Returns:
        dict: raw_estimate, weighted_estimate, ci95, n_eff, representativeness, display_bars, population(출처), verdict_hint.
    """
    return E.audit_summary_table_api(groups, target, claim_text, direction, _kosis_key(), _kosis_url(), KOSIS_CACHE)
