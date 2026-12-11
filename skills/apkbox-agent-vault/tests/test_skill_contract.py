"""Skill/API contract checks so agent instructions cannot drift from live MCP tools."""
from __future__ import annotations

import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = ROOT.parents[1]
APP = REPO_ROOT / "tools" / "agent_vault" / "native_integration" / "mcp_app.py"


def _registered_tool_names():
    tree = ast.parse(APP.read_text(encoding="utf-8"))
    registered = set()
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        if any(
            isinstance(decorator, ast.Call)
            and isinstance(decorator.func, ast.Attribute)
            and isinstance(decorator.func.value, ast.Name)
            and decorator.func.value.id == "server"
            and decorator.func.attr == "tool"
            for decorator in node.decorator_list
        ):
            registered.add(node.name)
    return registered


def test_skill_documents_actual_registered_operations():
    contract = (ROOT / "references" / "tool-contract.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `([a-z_]+)` \|", contract, flags=re.MULTILINE))
    actual = _registered_tool_names()
    assert actual
    assert documented == actual
    assert all(not v.startswith(("delete", "remove", "trash", "install")) for v in actual)


def test_skill_references_resolve_and_describe_exact_identity():
    skill = (ROOT / "SKILL.md").read_text(encoding="utf-8")
    assert skill.startswith("---\n")
    frontmatter = skill.split("---", 2)[1]
    assert re.search(r"^name:\s*apkbox-agent-vault$", frontmatter, flags=re.MULTILINE)
    assert "description:" in frontmatter
    for link in re.findall(r"\]\((references/[^)]+)\)", skill):
        assert (ROOT / link).is_file(), link
    assert "SHA-256" in skill
    assert "65536" in skill
    assert "No single point of failure" in skill


def test_tool_examples_are_parseable_and_access_is_not_guessed():
    contract = (ROOT / "references" / "tool-contract.md").read_text(encoding="utf-8")
    for name, raw in re.findall(r"`([a-z_]+)\((\{[^\n`]+\})\)`", contract):
        import json
        assert name in _registered_tool_names()
        assert isinstance(json.loads(raw), dict)
    assert "Do not" in contract
