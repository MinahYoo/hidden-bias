"""KOSIS를 한 번 호출해 pkg/kosis_cache.py 를 실제 값으로 덮어쓴다.

사용법:
  1) pkg/kosis_config.py 의 KOSIS_URL 에 KOSIS [URL 생성] 주소 붙여넣기
  2) KOSIS_API_KEY=발급키 python3 scripts/refresh_kosis_cache.py
  ※ 네트워크가 막혀 있으면 KOSIS 웹에서 받은 JSON 파일로도 가능:
     python3 scripts/refresh_kosis_cache.py --from-json 받은파일.json
"""
import json
import os
import pprint
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pkg"))

import hidden_bias_engine as E  # noqa: E402
from kosis_config import KOSIS_URL  # noqa: E402


def main():
    if "--from-json" in sys.argv:
        records = json.loads(Path(sys.argv[sys.argv.index("--from-json") + 1]).read_text(encoding="utf-8"))
    else:
        key = os.environ.get("KOSIS_API_KEY")
        url = os.environ.get("KOSIS_URL") or KOSIS_URL
        if not key or "PASTE" in url:
            sys.exit("KOSIS_API_KEY 환경변수와 pkg/kosis_config.py 의 KOSIS_URL 을 먼저 설정하세요")
        records = E.fetch_kosis(url, key, timeout=15)
    parsed = E.parse_kosis_records(records)
    cache = {
        "placeholder": False,
        "retrieved_at": time.strftime("%Y-%m-%d %H:%M"),
        "ref_period": parsed["ref_period"],
        "tbl_id": parsed["tbl_id"],
        "item": parsed["item"],
        "age_counts": parsed["age_counts"],
    }
    out = ROOT / "pkg" / "kosis_cache.py"
    out.write_text("# KOSIS 캐시 — scripts/refresh_kosis_cache.py 가 생성. 실제 조회값.\nKOSIS_CACHE = "
                   + pprint.pformat(cache, width=100, sort_dicts=False) + "\n", encoding="utf-8")
    _, shares, warn = E.bin_population(cache["age_counts"], E.parse_bins("20-39,40-59,60+"))
    print(f"✅ {out} 갱신 (기준 {cache['ref_period']}, 표 {cache['tbl_id']}, 항목 {cache['item']})")
    print("   20-39 / 40-59 / 60+ 비율:", {k: round(v * 100, 1) for k, v in shares.items()})
    for w in warn:
        print("   ⚠", w)
    print("   → 도구를 다시 import 해야 wxo 쪽 캐시도 바뀝니다: bash scripts/import_all.sh")


if __name__ == "__main__":
    main()
