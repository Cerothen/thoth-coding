from thoth_router.routing import (Alias, Cooldowns, RouteTable, Target, candidate_targets,
                                  contains_sensitive, should_escalate)


def make_table():
    aliases = {
        "thoth-coordinator": Alias("thoth-coordinator", targets=[Target("ollama", "thoth-coordinator", "ollama")],
                                   escalate_to="sonnet"),
        "sonnet": Alias("sonnet", targets=[
            Target("cliproxy", "claude-sonnet-5-5", "claude", 1),
            Target("cliproxy", "op/claude-sonnet-5-5", "op", 2, privacy_ok=False),
        ]),
    }
    return RouteTable(aliases, {"claude-sonnet-*": "sonnet"}, "thoth-coordinator", {})


def test_resolve_exact_glob_and_default():
    table = make_table()
    assert table.resolve("sonnet").name == "sonnet"
    assert table.resolve("claude-sonnet-5-5-20261101").name == "sonnet"
    assert table.resolve("unknown-model").name == "thoth-coordinator"
    assert table.resolve(None).name == "thoth-coordinator"


def test_cooldown_skips_target():
    table = make_table()
    cooldowns = Cooldowns()
    first = table.aliases["sonnet"].targets[0]
    cooldowns.hit(first, 60)
    remaining = candidate_targets(table.aliases["sonnet"], cooldowns, sensitive=False)
    assert [t.provider for t in remaining] == ["op"]


def test_privacy_filter_excludes_untrusted_provider():
    table = make_table()
    remaining = candidate_targets(table.aliases["sonnet"], Cooldowns(), sensitive=True)
    assert [t.provider for t in remaining] == ["claude"]


def test_contains_sensitive_patterns():
    assert contains_sensitive({"messages": [{"role": "user", "content": "key sk-ant-abcdefghijklmnop1234"}]})
    assert contains_sensitive({"messages": [{"role": "user", "content": "cat .env\nDB_PASSWORD=hunter2hunter2"}]})
    assert contains_sensitive({"messages": [{"role": "user", "content": "-----BEGIN OPENSSH PRIVATE KEY-----"}]})
    assert not contains_sensitive({"messages": [{"role": "user", "content": "refactor the parser please"}]})


def _tool_result(text, is_error=True):
    return {"role": "user", "content": [{"type": "tool_result", "tool_use_id": "x", "content": text, "is_error": is_error}]}


def test_escalates_after_two_identical_failures():
    body = {"messages": [_tool_result("boom"), {"role": "assistant", "content": "retry"}, _tool_result("boom")]}
    assert should_escalate(body)


def test_no_escalation_for_different_errors_or_recovery():
    assert not should_escalate({"messages": [_tool_result("a"), _tool_result("b")]})
    assert not should_escalate({"messages": [_tool_result("a"), _tool_result("ok", False), _tool_result("a")]})
    assert not should_escalate({"messages": [_tool_result("a")]})
