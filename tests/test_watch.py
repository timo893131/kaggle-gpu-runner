import json

from kgrun.cli import parse_log, parse_status, strip_auth_notice, watch
from kgrun.config import parse


def test_parse_status_and_log():
    assert parse_status('u/p-a has status "KernelWorkerStatus.RUNNING"') == "RUNNING"
    assert parse_status('noise\nu/p-a has status "complete"') == "COMPLETE"
    assert parse_status("Authentication required") is None
    raw = 'Authentication required...\n[{"stream_name":"stdout","time":1,"data":"a\\n"},{"stream_name":"stderr","time":2,"data":"b\\n"}]'
    assert parse_log(raw) == "a\nb\n"
    assert parse_log("garbage") == ""


class FakeKaggle:
    """Scripted statuses per stage; records every call."""

    def __init__(self, script, logs):
        self.script, self.logs, self.calls = script, logs, []

    def __call__(self, *args, check=True):
        self.calls.append(args)
        if args[:2] == ("kernels", "status"):
            stage = args[2].rsplit("-", 1)[1]
            seq = self.script[stage]
            st = seq.pop(0) if len(seq) > 1 else seq[0]
            return f'{args[2]} has status "KernelWorkerStatus.{st}"'
        if args[:2] == ("kernels", "logs"):
            stage = args[2].rsplit("-", 1)[1]
            return json.dumps([{"data": ln + "\n"} for ln in self.logs.get(stage, [])])
        return "Kernel version 1 successfully pushed."


def test_watch_requeues_stuck_stage_and_streams_logs(tmp_path):
    p = parse({"project": {"user": "u", "repo": "r", "slug_prefix": "t"}, "stages": {"a": {"run": "x"}}}, root=tmp_path)
    (tmp_path / ".kgrun").mkdir()
    (tmp_path / ".kgrun" / "pushed.json").write_text(json.dumps({"a": {"commit": "abc"}}))
    fake = FakeKaggle({"a": ["QUEUED", "QUEUED", "QUEUED", "RUNNING", "COMPLETE"]},
                      {"a": ["[kgrun] $ python x", "noise", "[kgrun] stage a finished in 3 min"]})
    clock = iter(range(0, 10_000, 600))   # each poll is 10 min later
    out = []
    final = watch(p, ["a"], interval=0, requeue_after=15, call=fake, sleep=lambda s: None,
                  now=lambda: next(clock), emit=out.append)
    assert final == {"a": "COMPLETE"}
    assert ("kernels", "delete", "u/t-a", "-y") in fake.calls
    assert any(c[:2] == ("kernels", "push") for c in fake.calls)
    text = "\n".join(out)
    assert "deleting and pushing again" in text and "RUNNING" in text and "COMPLETE" in text
    assert "stage a finished" in text and "noise" not in text
    assert text.count("$ python x") == 1     # log lines are not repeated across polls


def test_watch_without_recorded_commit_does_not_requeue(tmp_path):
    p = parse({"project": {"user": "u", "repo": "r", "slug_prefix": "t"}, "stages": {"a": {"run": "x"}}}, root=tmp_path)
    fake = FakeKaggle({"a": ["QUEUED"]}, {})
    clock = iter(range(0, 10_000, 600))
    out = []
    watch(p, ["a"], interval=0, requeue_after=5, call=fake, sleep=lambda s: None, now=lambda: next(clock),
          emit=out.append, max_polls=3)
    assert not any(c[:2] == ("kernels", "delete") for c in fake.calls)
    assert any("not requeuing" in o for o in out)


def test_strip_auth_notice():
    noisy = ("Authentication required to call the Kaggle API.\n\nFirst, you will need...\n"
             "    Save the token to ~/.kaggle/access_token\nKernel u/x deleted successfully\n")
    assert strip_auth_notice(noisy) == "Kernel u/x deleted successfully\n"
    assert strip_auth_notice("plain") == "plain"
