"""ADK가 설치돼 있으면: 도구 7개 스펙 생성, 에이전트 YAML 3개 스펙 검증, 도구 이름 일치."""
from pathlib import Path

import pytest

adk = pytest.importorskip("ibm_watsonx_orchestrate")
yaml = pytest.importorskip("yaml")

ROOT = Path(__file__).resolve().parents[1]


def _tool_names():
    import tools_core
    import tools_live
    names = set()
    for m in (tools_core, tools_live):
        for n in dir(m):
            o = getattr(m, n)
            if hasattr(o, "__tool_spec__"):
                names.add(o.__tool_spec__.name)
    return names


def test_seven_tools():
    assert _tool_names() == {"load_case", "check_representativeness", "reweight", "missing_sensitivity",
                             "stratified_breakdown", "get_population_kosis", "audit_summary_table"}


def test_agent_specs_and_tool_refs():
    from ibm_watsonx_orchestrate.agent_builder.agents.types import AgentSpec
    names = _tool_names()
    specs = {}
    for f in (ROOT / "agents").glob("*.yaml"):
        d = yaml.safe_load(f.read_text(encoding="utf-8"))
        d["llm"] = d.get("llm") or "watsonx/placeholder"
        s = AgentSpec(**d)
        specs[s.name] = s
        assert set(s.tools) <= names, f"{s.name}: 없는 도구 {set(s.tools) - names}"
    assert set(specs["hidden_bias_reviewer"].collaborators) == {"sampling_auditor", "paradox_auditor"}
    used = set().union(*(set(s.tools) for s in specs.values()))
    assert used == names, f"어느 에이전트에도 안 붙은 도구: {names - used}"
