"""kgrun: run staged GPU work on Kaggle from the command line.

    kgrun init                       write a starter kgrun.toml
    kgrun check                      validate kgrun.toml and print the stage graph
    kgrun render STAGE -o DIR        write the kernel folder without pushing (dry run)
    kgrun push STAGE [--commit SHA]  push the stage as a private GPU notebook and start it
    kgrun status [STAGE ...]         one line per stage
    kgrun logs STAGE [--grep RE]     the run log as plain text
    kgrun watch STAGE ... [--requeue-after MIN]
                                     print status changes and new log lines until all stages end
    kgrun output STAGE -o DIR [--exclude GLOB ...]
                                     download a stage's output
    kgrun quota                      weekly GPU hours used / left
    kgrun delete STAGE               delete the stage's notebook (also drops a queued run)

The Kaggle CLI must be installed and authenticated (KAGGLE_API_TOKEN, ~/.kaggle/access_token,
or a proxy that injects the token: then set KGRUN_TOKEN_VIA_PROXY=1 and KAGGLE_USERNAME).
"""
import argparse
import fnmatch
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from kgrun import config as cfg
from kgrun.render import build

STATUS_RE = re.compile(r'status "(?:KernelWorkerStatus\.)?([A-Za-z_]+)"')
TERMINAL = {"COMPLETE", "ERROR", "CANCEL_ACKNOWLEDGED", "CANCEL_REQUESTED"}
DEFAULT_GREP = r"\[kgrun\]|Traceback|Error|FAILED|Killed|out of memory"
PUSHED_FILE = ".kgrun/pushed.json"


# --- talking to Kaggle ---------------------------------------------------------------
AUTH_NOTICE = re.compile(r"Authentication required to call the Kaggle API\..*?Save the token to ~/\.kaggle/access_token\n?",
                         re.S)


def strip_auth_notice(text):
    """Kaggle CLI 2.x prints a login how-to block before some commands even when the call
    then succeeds with the token; drop it so output stays readable."""
    return AUTH_NOTICE.sub("", text or "")


def kaggle(*args, check=True):
    """Run the Kaggle CLI (through kgrun.kaggle_cli) and return stdout."""
    r = subprocess.run([sys.executable, "-m", "kgrun.kaggle_cli", *args], capture_output=True, text=True)
    out = strip_auth_notice(r.stdout)
    if check and r.returncode != 0:
        raise RuntimeError(f"kaggle {' '.join(args)} failed:\n{r.stderr[-2000:] or out[-2000:]}")
    return out


def parse_status(text):
    m = STATUS_RE.search(text or "")
    return m.group(1).upper() if m else None


def parse_log(text):
    """Kaggle returns the run log as a JSON list of {stream_name, time, data}; join the data."""
    i = (text or "").find("[")
    if i < 0:
        return ""
    try:
        entries = json.loads(text[i:])
    except json.JSONDecodeError:
        return ""
    return "".join(e.get("data", "") for e in entries if isinstance(e, dict))


def status(project, stage, call=kaggle):
    return parse_status(call("kernels", "status", project.slug(stage), check=False))


def log_text(project, stage, call=kaggle):
    return parse_log(call("kernels", "logs", project.slug(stage), check=False))


# --- commands ------------------------------------------------------------------------
STARTER = '''# kgrun.toml: staged GPU work on Kaggle. Docs: README of kaggle-gpu-runner.
[project]
user = "your-kaggle-user"            # or set KAGGLE_USERNAME
repo = "https://github.com/OWNER/REPO.git"   # must be clonable from Kaggle (public, or a token in the URL is NOT recommended)
slug_prefix = "myproj"               # notebooks are named <slug_prefix>-<stage>
state_dir = "state"                  # $KGRUN_STATE: carried from stage to stage and kept as output
gpu = "NvidiaTeslaT4"                # "" for CPU
internet = true
budget_min = 650                     # minutes per stage; Kaggle stops a session at 12 h
setup = ["pip install -q -r requirements.txt"]

[stages.train]
run = ["python train.py --out $KGRUN_STATE --budget-min $KGRUN_BUDGET_LEFT"]

[stages.eval]
inputs = ["train"]
run = ["python eval.py --ckpt $KGRUN_STATE"]
'''


def cmd_init(args):
    p = Path(args.config)
    if p.exists():
        sys.exit(f"{p} already exists")
    p.write_text(STARTER, encoding="utf-8")
    print(f"wrote {p}")


def cmd_check(args, project):
    for name, st in project.stages.items():
        gpu = project.gpu if st.gpu is None else st.gpu
        print(f"{name:12s} <- {', '.join(cfg.all_inputs(project, name)) or '(none)':20s} "
              f"{gpu or 'CPU'}  budget {st.budget_min or project.budget_min:.0f} min  "
              f"notebook {project.slug(name)}")


def head_commit(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def commit_is_pushed(root, commit):
    r = subprocess.run(["git", "branch", "-r", "--contains", commit], cwd=root, capture_output=True, text=True)
    return r.returncode == 0 and r.stdout.strip() != ""


def cmd_render(args, project):
    commit = args.commit or head_commit(project.root)
    meta = build(project, args.stage, commit, args.out)
    print(json.dumps(meta, indent=1))
    print(f"wrote {args.out}/runner.py (commit {commit[:10]})")


def _remember(project, stage, commit):
    p = project.root / PUSHED_FILE
    p.parent.mkdir(exist_ok=True)
    data = json.loads(p.read_text()) if p.exists() else {}
    data[stage] = {"commit": commit, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    p.write_text(json.dumps(data, indent=1))


def _last_commit(project, stage):
    p = project.root / PUSHED_FILE
    return json.loads(p.read_text()).get(stage, {}).get("commit") if p.exists() else None


def push(project, stage, commit, call=kaggle):
    with tempfile.TemporaryDirectory() as d:
        build(project, stage, commit, d)
        out = call("kernels", "push", "-p", d)
    _remember(project, stage, commit)
    return out


def cmd_push(args, project):
    commit = args.commit or head_commit(project.root)
    if not args.allow_unpushed and not commit_is_pushed(project.root, commit):
        sys.exit(f"commit {commit[:10]} is not on any remote branch: Kaggle clones the repo, so push it first "
                 "(or pass --allow-unpushed)")
    for i in cfg.all_inputs(project, args.stage):
        st = status(project, i)
        if st != "COMPLETE":
            print(f"warning: input stage {i} is {st or 'not found'}; its output may be missing", file=sys.stderr)
    print(push(project, args.stage, commit).strip().splitlines()[-1])


def cmd_status(args, project):
    for s in args.stages or project.stages:
        print(f"{s:12s} {status(project, s) or 'NOT_FOUND'}")


def cmd_logs(args, project):
    text = log_text(project, args.stage)
    rx = re.compile(args.grep) if args.grep else None
    for line in text.splitlines():
        if rx is None or rx.search(line):
            print(line)


def watch(project, stages, interval=90, grep=DEFAULT_GREP, requeue_after=None, call=kaggle,
          sleep=time.sleep, now=time.time, emit=print, max_polls=None):
    """Poll until every stage ends. Prints '[stage] STATUS' on each change and new log lines
    matching ``grep``. With ``requeue_after`` (minutes), a stage still QUEUED that long is
    deleted and pushed again with the same commit: Kaggle batch runs sometimes sit in the
    queue for hours, and a fresh push usually starts at once."""
    rx = re.compile(grep) if grep else None
    last = {s: None for s in stages}
    seen = {s: 0 for s in stages}
    queued_since = {s: now() for s in stages}
    polls = 0
    while True:
        polls += 1
        for s in stages:
            st = status(project, s, call)
            if st != last[s]:
                emit(f"[{s}] {time.strftime('%H:%M')} {st or 'NOT_FOUND'}")
                last[s] = st
                if st == "QUEUED":
                    queued_since[s] = now()
            if st == "QUEUED" and requeue_after and now() - queued_since[s] > requeue_after * 60:
                commit = _last_commit(project, s)
                if commit:
                    emit(f"[{s}] queued for over {requeue_after:.0f} min: deleting and pushing again")
                    call("kernels", "delete", project.slug(s), "-y", check=False)
                    push(project, s, commit, call)
                    queued_since[s] = now()
                else:
                    emit(f"[{s}] queued for over {requeue_after:.0f} min, but no pushed commit is recorded; not requeuing")
                    queued_since[s] = now()
            if st not in (None, "QUEUED"):
                lines = [ln for ln in log_text(project, s, call).splitlines() if rx is None or rx.search(ln)]
                for ln in lines[seen[s]:]:
                    emit(f"[{s}] {ln[:300]}")
                seen[s] = max(seen[s], len(lines))
        if all(last[s] in TERMINAL for s in stages):
            return last
        if max_polls and polls >= max_polls:
            return last
        sleep(interval)


def cmd_watch(args, project):
    final = watch(project, args.stages, args.interval, args.grep, args.requeue_after)
    bad = [s for s, st in final.items() if st != "COMPLETE"]
    sys.exit(1 if bad else 0)


def cmd_output(args, project):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    kaggle("kernels", "output", project.slug(args.stage), "-p", str(out))
    removed = 0
    for pattern in args.exclude or []:
        for p in sorted(out.rglob("*"), reverse=True):
            rel = p.relative_to(out).as_posix()
            if p.exists() and (fnmatch.fnmatch(rel, pattern) or fnmatch.fnmatch(p.name, pattern)):
                shutil.rmtree(p) if p.is_dir() else p.unlink()
                removed += 1
    print(f"downloaded {project.slug(args.stage)} to {out}" + (f" ({removed} excluded path(s) removed)" if removed else ""))


def cmd_quota(args, project=None):
    print(kaggle("quota").strip())


def cmd_delete(args, project):
    print(kaggle("kernels", "delete", project.slug(args.stage), "-y").strip())


def main(argv=None):
    ap = argparse.ArgumentParser(prog="kgrun", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-c", "--config", default=cfg.DEFAULT_FILE)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("init")
    sub.add_parser("check")
    p = sub.add_parser("render")
    p.add_argument("stage")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--commit")
    p = sub.add_parser("push")
    p.add_argument("stage")
    p.add_argument("--commit")
    p.add_argument("--allow-unpushed", action="store_true")
    p = sub.add_parser("status")
    p.add_argument("stages", nargs="*")
    p = sub.add_parser("logs")
    p.add_argument("stage")
    p.add_argument("--grep")
    p = sub.add_parser("watch")
    p.add_argument("stages", nargs="+")
    p.add_argument("--interval", type=float, default=90)
    p.add_argument("--grep", default=DEFAULT_GREP)
    p.add_argument("--requeue-after", type=float, help="minutes queued before deleting and pushing again")
    p = sub.add_parser("output")
    p.add_argument("stage")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--exclude", nargs="*", help="globs to delete after download, e.g. 'data_cache' '*.pt'")
    sub.add_parser("quota")
    p = sub.add_parser("delete")
    p.add_argument("stage")
    args = ap.parse_args(argv)

    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "quota":
        return cmd_quota(args)
    try:
        project = cfg.load(args.config)
    except cfg.ConfigError as e:
        sys.exit(f"kgrun: {e}")
    stage = getattr(args, "stage", None)
    for s in ([stage] if stage else []) + list(getattr(args, "stages", None) or []):
        if s not in project.stages:
            sys.exit(f"kgrun: unknown stage {s!r} (have: {', '.join(project.stages)})")
    {"check": cmd_check, "render": cmd_render, "push": cmd_push, "status": cmd_status, "logs": cmd_logs,
     "watch": cmd_watch, "output": cmd_output, "delete": cmd_delete}[args.cmd](args, project)


if __name__ == "__main__":
    main()
