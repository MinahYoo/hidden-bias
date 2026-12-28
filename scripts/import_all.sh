#!/usr/bin/env bash
# 도구 7개 → 검토관 2명 → 총괄 순서로 import 하고 live 로 deploy 한다.
# 먼저: orchestrate env activate <환경>,  bash scripts/setup_kosis.sh
set -euo pipefail
cd "$(dirname "$0")/.."

echo "▶ 도구 import"
orchestrate tools import -k python -f pkg/tools_core.py -p pkg -r pkg/requirements.txt
orchestrate tools import -k python -f pkg/tools_live.py -p pkg -r pkg/requirements.txt -a kosis

echo "▶ 에이전트 import (협업 에이전트 먼저, 총괄 마지막)"
orchestrate agents import -f agents/sampling_auditor.yaml
orchestrate agents import -f agents/paradox_auditor.yaml
orchestrate agents import -f agents/hidden_bias_reviewer.yaml

if [[ "${1:-}" == "--deploy" ]]; then
  echo "▶ live 배포"
  for a in sampling_auditor paradox_auditor hidden_bias_reviewer; do
    orchestrate agents deploy --name "$a"
  done
fi
echo "✅ 완료. wxo Chat 에서 hidden_bias_reviewer 선택 (Draft면 Manage agents 미리보기에서 테스트)"
