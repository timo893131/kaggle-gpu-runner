"""Run generated stages locally, with Kaggle's folders replaced by temp dirs."""
import json
import os
import subprocess
import sys

from kgrun.config import parse
from kgrun.render import build


def git_repo(path):
    path.mkdir()
    (path / "step.py").write_text(
        "import os, sys, pathlib\n"
        "state = pathlib.Path(os.environ['KGRUN_STATE'])\n"
        "n = int((state / 'count.txt').read_text()) if (state / 'count.txt').exists() else 0\n"
        "(state / 'count.txt').write_text(str(n + 1))\n"
        "(state / f\"{os.environ['KGRUN_STAGE']}.txt\").write_text(os.environ['KGRUN_BUDGET_LEFT'])\n"
        "print('step done', os.environ['KGRUN_STAGE'], n + 1)\n")
    for cmd in (["git", "init", "-q"], ["git", "add", "."],
                ["git", "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init"]):
        subprocess.run(cmd, cwd=path, check=True)
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True).strip()


def run_stage(project, stage, commit, tmp, input_root):
    kdir, working, code = tmp / f"k_{stage}", tmp / f"out_{stage}", tmp / f"code_{stage}"
    build(project, stage, commit, kdir)
    env = dict(os.environ, KGRUN_WORKING_OVERRIDE=str(working), KGRUN_INPUT_OVERRIDE=str(input_root),
               KGRUN_CODE_OVERRIDE=str(code))
    r = subprocess.run([sys.executable, str(kdir / "runner.py")], env=env, capture_output=True, text=True, cwd=tmp)
    return r, working


def test_two_stages_carry_state(tmp_path):
    repo = tmp_path / "repo"
    commit = git_repo(repo)
    p = parse({"project": {"user": "u", "repo": str(repo), "slug_prefix": "t", "budget_min": 100},
               "stages": {"a": {"run": "python step.py"}, "b": {"run": "python step.py", "inputs": ["a"]}}})

    r, out_a = run_stage(p, "a", commit, tmp_path, tmp_path / "no_inputs")
    assert r.returncode == 0, r.stderr
    assert (out_a / "state" / "count.txt").read_text() == "1"
    assert int((out_a / "state" / "a.txt").read_text()) <= 100

    # Kaggle mounts an earlier stage's output under /kaggle/input/<notebook name>/
    inputs = tmp_path / "inputs"
    (inputs / "t-a").mkdir(parents=True)
    os.rename(out_a / "state", inputs / "t-a" / "state")
    r, out_b = run_stage(p, "b", commit, tmp_path, inputs)
    assert r.returncode == 0, r.stderr
    assert (out_b / "state" / "count.txt").read_text() == "2"          # restored, then incremented
    summary = json.loads((out_b / "state" / "kgrun_stage_b.json").read_text())
    assert summary["commit"] == commit and summary["commands"][0]["rc"] == 0


def test_failing_command_is_recorded(tmp_path):
    repo = tmp_path / "repo"
    commit = git_repo(repo)
    base = {"user": "u", "repo": str(repo), "slug_prefix": "t"}
    p = parse({"project": base, "stages": {"a": {"run": ["exit 3", "python step.py"]}}})
    r, out = run_stage(p, "a", commit, tmp_path, tmp_path / "none")
    assert r.returncode == 0                                          # default: keep going
    s = json.loads((out / "state" / "kgrun_stage_a.json").read_text())
    assert [c["rc"] for c in s["commands"]] == [3, 0]
    assert "FAILED (exit 3)" in r.stdout

    strict = tmp_path / "strict"
    strict.mkdir()
    p = parse({"project": dict(base, fail_on_error=True), "stages": {"a": {"run": ["exit 3"]}}})
    r, _ = run_stage(p, "a", commit, strict, tmp_path / "none")
    assert r.returncode == 1


def test_setup_failure_skips_run(tmp_path):
    repo = tmp_path / "repo"
    commit = git_repo(repo)
    p = parse({"project": {"user": "u", "repo": str(repo), "slug_prefix": "t", "setup": ["exit 1"]},
               "stages": {"a": {"run": "python step.py"}}})
    r, out = run_stage(p, "a", commit, tmp_path, tmp_path / "none")
    s = json.loads((out / "state" / "kgrun_stage_a.json").read_text())
    assert [c["kind"] for c in s["commands"]] == ["setup"]
    assert not (out / "state" / "count.txt").exists()
