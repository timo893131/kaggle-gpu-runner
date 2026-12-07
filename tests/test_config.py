import pytest

from kgrun.config import ConfigError, all_inputs, parse

BASE = {"project": {"user": "me", "repo": "https://example.com/r.git", "slug_prefix": "proj"}}


def make(stages, **project):
    d = {"project": dict(BASE["project"], **project), "stages": stages}
    return parse(d)


def test_minimal_and_defaults():
    p = make({"a": {"run": "python a.py"}})
    assert p.stages["a"].run == ["python a.py"]
    assert p.gpu == "NvidiaTeslaT4" and p.internet and p.budget_min == 650 and p.state_dir == "state"
    assert p.slug("a") == "me/proj-a"


def test_user_from_env(monkeypatch):
    monkeypatch.setenv("KAGGLE_USERNAME", "envuser")
    d = {"project": {"repo": "r", "slug_prefix": "p"}, "stages": {"a": {"run": "x"}}}
    assert parse(d).user == "envuser"


@pytest.mark.parametrize("stages,project,msg", [
    ({"a": {"run": "x", "inputs": ["zzz"]}}, {}, "unknown input"),
    ({"a": {"run": "x", "inputs": ["b"]}, "b": {"run": "x", "inputs": ["a"]}}, {}, "cycle"),
    ({"a": {"run": []}}, {}, "empty"),
    ({"a": {"run": "x"}}, {"gpu": "H100"}, "project.gpu"),
    ({"a": {"run": "x"}}, {"budget_min": 800}, "12 h"),
    ({"A": {"run": "x"}}, {}, "lower-case"),
    ({"a": {"run": "x"}}, {"slug_prefix": "Bad_Name"}, "slug_prefix"),
])
def test_rejects(stages, project, msg):
    with pytest.raises(ConfigError, match=msg):
        make(stages, **project)


def test_all_inputs_dependencies_first():
    p = make({"a": {"run": "x"}, "b": {"run": "x", "inputs": ["a"]}, "c": {"run": "x", "inputs": ["a"]},
              "d": {"run": "x", "inputs": ["c", "b"]}})
    order = all_inputs(p, "d")
    assert set(order) == {"a", "b", "c"} and order.index("a") < order.index("b") and order.index("a") < order.index("c")
    assert all_inputs(p, "a") == []
