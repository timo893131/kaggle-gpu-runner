"""Load and check ``kgrun.toml``.

A project describes its GPU work as stages. Each stage becomes one private Kaggle
script notebook (one GPU session, at most 12 h). A stage can read the outputs of
earlier stages (``inputs``), which is how state and checkpoints carry over.
"""
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

DEFAULT_FILE = "kgrun.toml"
GPU_SHAPES = ("NvidiaTeslaT4", "NvidiaTeslaP100", "Gpu")


@dataclass
class Stage:
    name: str
    run: list
    inputs: list = field(default_factory=list)
    gpu: str = None          # None = project default; "" = CPU only
    budget_min: float = None


@dataclass
class Project:
    user: str
    repo: str
    slug_prefix: str
    stages: dict
    state_dir: str = "state"
    gpu: str = "NvidiaTeslaT4"
    internet: bool = True
    budget_min: float = 650
    setup: list = field(default_factory=list)
    env: dict = field(default_factory=dict)
    fail_on_error: bool = False
    root: Path = Path(".")

    def slug(self, stage):
        return f"{self.user}/{self.slug_prefix}-{stage}"

    def kernel_name(self, stage):
        return f"{self.slug_prefix}-{stage}"


class ConfigError(ValueError):
    pass


def _as_list(v, what):
    if v is None:
        return []
    if isinstance(v, str):
        return [v]
    if not isinstance(v, list) or not all(isinstance(x, str) for x in v):
        raise ConfigError(f"{what} must be a string or a list of strings")
    return v


def parse(data, root=Path(".")):
    p = data.get("project")
    if not isinstance(p, dict):
        raise ConfigError("missing [project] table")
    user = p.get("user") or os.environ.get("KAGGLE_USERNAME")
    if not user:
        raise ConfigError("project.user (Kaggle user name) is required, or set KAGGLE_USERNAME")
    for key in ("repo", "slug_prefix"):
        if not p.get(key):
            raise ConfigError(f"project.{key} is required")
    prefix = p["slug_prefix"]
    if not all(c.isalnum() or c == "-" for c in prefix) or prefix != prefix.lower():
        raise ConfigError("project.slug_prefix: use lower-case letters, digits and '-' only")
    gpu = p.get("gpu", "NvidiaTeslaT4")
    if gpu and gpu not in GPU_SHAPES:
        raise ConfigError(f"project.gpu must be one of {GPU_SHAPES} or empty for CPU")

    raw = data.get("stages")
    if not isinstance(raw, dict) or not raw:
        raise ConfigError("define at least one [stages.<name>] table")
    stages = {}
    for name, s in raw.items():
        if not name.replace("-", "").isalnum() or name != name.lower():
            raise ConfigError(f"stage name {name!r}: use lower-case letters, digits and '-'")
        run = _as_list(s.get("run"), f"stages.{name}.run")
        if not run:
            raise ConfigError(f"stages.{name}.run is empty")
        sg = s.get("gpu")
        if sg not in (None, "") and sg not in GPU_SHAPES:
            raise ConfigError(f"stages.{name}.gpu must be one of {GPU_SHAPES} or empty for CPU")
        stages[name] = Stage(name, run, _as_list(s.get("inputs"), f"stages.{name}.inputs"), sg, s.get("budget_min"))

    for st in stages.values():
        for i in st.inputs:
            if i not in stages:
                raise ConfigError(f"stage {st.name}: unknown input stage {i!r}")
    _check_acyclic(stages)

    budget = float(p.get("budget_min", 650))
    if not 0 < budget <= 715:
        raise ConfigError("project.budget_min must be in (0, 715]: Kaggle stops a session at 12 h")
    return Project(user=user, repo=p["repo"], slug_prefix=prefix, stages=stages,
                   state_dir=p.get("state_dir", "state"), gpu=gpu, internet=bool(p.get("internet", True)),
                   budget_min=budget, setup=_as_list(p.get("setup"), "project.setup"),
                   env={str(k): str(v) for k, v in (p.get("env") or {}).items()},
                   fail_on_error=bool(p.get("fail_on_error", False)), root=Path(root))


def _check_acyclic(stages):
    state = {}

    def visit(n, path):
        if state.get(n) == "done":
            return
        if state.get(n) == "active":
            raise ConfigError("stage inputs form a cycle: " + " -> ".join(path + [n]))
        state[n] = "active"
        for i in stages[n].inputs:
            visit(i, path + [n])
        state[n] = "done"

    for n in stages:
        visit(n, [])


def load(path=None):
    path = Path(path or DEFAULT_FILE)
    if not path.exists():
        raise ConfigError(f"{path} not found (run `kgrun init` to create one)")
    with open(path, "rb") as f:
        return parse(tomllib.load(f), root=path.resolve().parent)


def all_inputs(project, stage):
    """Every stage whose output this stage needs, directly or through its inputs,
    dependencies first (a stage always comes after the stages it reads)."""
    order = []

    def visit(n):
        for i in project.stages[n].inputs:
            visit(i)
            if i not in order:
                order.append(i)

    visit(stage)
    return order
