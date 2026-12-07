import ast
import json

from kgrun.config import parse
from kgrun.render import build, metadata, runner_code


def project(**kw):
    stages = {"a": {"run": ["echo hi"]}, "b": {"run": "x", "inputs": ["a"]},
              "c": {"run": "x", "inputs": ["b"], "gpu": ""}, "d": {"run": "x", "gpu": "Gpu"}}
    return parse({"project": dict({"user": "me", "repo": "https://e/r.git", "slug_prefix": "p"}, **kw), "stages": stages})


def test_metadata():
    p = project()
    a, b, c, d = (metadata(p, s) for s in "abcd")
    assert a["id"] == "me/p-a" and a["is_private"] and a["enable_gpu"] and a["machine_shape"] == "NvidiaTeslaT4"
    assert a["code_file"] == "runner.py" and a["kernel_type"] == "script" and a["kernel_sources"] == []
    assert b["kernel_sources"] == ["me/p-a"]
    assert c["kernel_sources"] == ["me/p-a", "me/p-b"]       # transitive, dependencies first
    assert not c["enable_gpu"] and "machine_shape" not in c   # CPU stage
    assert d["enable_gpu"] and "machine_shape" not in d       # generic GPU


def test_runner_is_valid_python_with_spec(tmp_path):
    p = project(env={"FOO": "1"})
    meta = build(p, "c", "abc123", tmp_path)
    code = (tmp_path / "runner.py").read_text()
    tree = ast.parse(code)
    assert json.loads((tmp_path / "kernel-metadata.json").read_text()) == meta
    spec_src = code.split("r'''", 1)[1].split("'''", 1)[0]
    spec = json.loads(spec_src)
    assert spec["commit"] == "abc123" and spec["stage"] == "c" and spec["env"] == {"FOO": "1"}
    assert spec["inputs"] == ["p-a", "p-b"]
    assert tree is not None


def test_triple_quote_rejected():
    import pytest

    p = parse({"project": {"user": "u", "repo": "r", "slug_prefix": "p"}, "stages": {"a": {"run": "echo '''"}}})
    with pytest.raises(ValueError):
        runner_code(p, "a", "x")
