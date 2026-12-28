# KOSIS 호출 URL.
# kosis.kr 공유서비스(OpenAPI) → 개발가이드 → 통계자료 → "통계표선택" 에서
# 주민등록인구 연령별(5세별) 표를 고르고 [URL 생성]으로 만든 주소를 그대로 붙여넣는다.
#  - 조건: 전국 1개, 연령 전체(5세 단위), 항목 총인구수, 최신 1개 시점(newEstPrdCnt=1), format=json, jsonVD=Y
#  - apiKey 값은 지우거나 {apiKey} 로 바꿔 둔다. 키는 코드에 쓰지 않고 Orchestrate connection "kosis"에서 읽는다.
KOSIS_URL = "PASTE_KOSIS_URL_HERE"

# Orchestrate connection 이름 (key_value, 키 이름 api_key)
KOSIS_APP_ID = "kosis"
