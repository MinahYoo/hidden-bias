#!/usr/bin/env bash
# KOSIS API 키를 Orchestrate connection "kosis"에 저장한다 (키는 코드에 남지 않는다).
# 사용법:  KOSIS_API_KEY=발급받은키 bash scripts/setup_kosis.sh
set -euo pipefail
: "${KOSIS_API_KEY:?KOSIS_API_KEY 환경변수를 먼저 설정하세요}"

orchestrate connections add -a kosis || echo "(이미 있으면 무시)"
for env in draft live; do
  orchestrate connections configure -a kosis --env "$env" --kind key_value --type team
  orchestrate connections set-credentials -a kosis --env "$env" -e "api_key=${KOSIS_API_KEY}"
done
echo "✅ connection 'kosis' 설정 완료 (draft, live)"
