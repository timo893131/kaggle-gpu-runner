"""Turn one stage into a Kaggle kernel folder: runner.py + kernel-metadata.json."""
import json
from importlib import resources
from pathlib import Path

from kgrun.config import all_inputs


def spec(project, stage, commit):
    st = project.stages[stage]
    return {"stage": stage, "repo": project.repo, "commit": commit, "state_dir": project.state_dir,
            "setup": project.setup, "run": st.run, "env": project.env,
            "budget_min": st.budget_min or project.budget_min, "fail_on_error": project.fail_on_error,
            "inputs": [project.kernel_name(s) for s in all_inputs(project, stage)]}


def runner_code(project, stage, commit):
    template = resources.files("kgrun").joinpath("runner_template.py").read_text(encoding="utf-8")
    payload = json.dumps(spec(project, stage, commit), indent=1)
    if "'''" in payload:
        raise ValueError("commands may not contain three single quotes in a row")
    return template.replace("__SPEC__", payload)


def metadata(project, stage):
    st = project.stages[stage]
    gpu = project.gpu if st.gpu is None else st.gpu
    meta = {
        "id": project.slug(stage),
        "title": project.kernel_name(stage),
        "code_file": "runner.py",
        "language": "python",
        "kernel_type": "script",
        "is_private": True,
        "enable_gpu": bool(gpu),
        "enable_internet": project.internet,
        "dataset_sources": [],
        "competition_sources": [],
        "kernel_sources": [project.slug(s) for s in all_inputs(project, stage)],
        "model_sources": [],
    }
    if gpu and gpu != "Gpu":
        meta["machine_shape"] = gpu
    return meta


def build(project, stage, commit, out_dir):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "runner.py").write_text(runner_code(project, stage, commit), encoding="utf-8")
    meta = metadata(project, stage)
    (out / "kernel-metadata.json").write_text(json.dumps(meta, indent=1), encoding="utf-8")
    return meta
