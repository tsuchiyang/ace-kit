"""Freeze and verify Phase 1 task, judge and treatment identities."""

import argparse
from datetime import datetime, timezone
from hashlib import sha256
from itertools import permutations
import json
from pathlib import Path
import random
import stat
import shutil
import subprocess

from catalogue import PILOT, TASKS

ROOT = Path(__file__).resolve().parents[1]
FREEZE = ROOT / "freeze"
BASELINE = FREEZE / "manifest.json"
REGISTRY = FREEZE / "preregistration.json"
SKILL_ROOT = "prototype/plugins/ace-kit/skills/"
ROUTER = "ace-strategy"
WORKFLOWS = {"ace-phase-gate", "ace-evidence", "ace-review", "ace-failure", "ace-distill"}

ARMS = {
    "A": {"name": "Baseline", "implicit": [], "installed": []},
    "B": {"name": "ACE Lite", "implicit": sorted(WORKFLOWS), "installed": sorted(WORKFLOWS)},
    "C": {"name": "ACE Adaptive", "implicit": [ROUTER], "installed": sorted(WORKFLOWS | {ROUTER})},
}

OFFLINE = {
    "seconds_per_slot": 35,
    "synthetic_generation_attempts_per_slot": 4,
    "provider_input_tokens_per_request": 16000,
    "provider_input_tokens_per_slot": 48000,
    "provider_output_tokens_per_request": 2500,
    "provider_output_tokens_per_slot": 8000,
    "loopback_http_bytes_per_slot": 768 * 1024,
    "request_body_bytes_per_request": 384 * 1024,
    "upstream_model_requests": 0,
}
PROPOSED = {
    "model": "gpt-6.2-astra", "effort": "high", "service_tier": "default", "cache_retention": "30m",
    "pilot_tasks": list(PILOT),
    "generations_per_slot": 6, "count_requests_per_slot": 6,
    "input_tokens_per_generation": 32768, "input_tokens_per_slot": 96000,
    "output_tokens_per_generation": 2500, "output_tokens_per_slot": 12000,
    "network_bytes_per_slot": 32 * 1024 * 1024, "seconds_per_slot": 300,
    "batch_usd_cap": "24.00", "batch_seconds_cap": 5400,
    "authorization": "PENDING",
}
SEED = 20261123


def digest(data):
    return sha256(data).hexdigest()


def canonical(obj):
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8")


def skill_sources():
    repo = ROOT.parent
    return {path.relative_to(repo).as_posix(): path.read_bytes()
            for path in sorted((repo / SKILL_ROOT).rglob("*"))
            if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc"}


def write_baseline(codex):
    executable = shutil.which(codex)
    if executable is None:
        raise RuntimeError("Select an installed Codex CLI with --codex.")
    binary = Path(executable)
    version = subprocess.check_output([str(binary), "--version"], text=True, timeout=15).strip()
    baseline = {"version": "0.1.0-alpha.1",
                "skill_sha256": {name: digest(blob) for name, blob in skill_sources().items()},
                "launcher": {"cli_version": version, "cli_sha256": digest(binary.read_bytes())}}
    FREEZE.mkdir(parents=True, exist_ok=True)
    if BASELINE.exists():
        if json.loads(BASELINE.read_bytes()) != baseline:
            raise RuntimeError("Existing baseline differs from this CLI or Skill pack.")
    else:
        with BASELINE.open("x", encoding="utf-8") as handle:
            json.dump(baseline, handle, sort_keys=True, indent=2)


def baseline_pack():
    expected = json.loads(BASELINE.read_bytes())["skill_sha256"]
    files = skill_sources()
    if {name: digest(data) for name, data in files.items()} != expected:
        raise RuntimeError("The public Skill bytes differ from the local frozen baseline.")
    return files


def treatment(pack, arm):
    policy=ARMS[arm]
    items={}
    for path, contents in pack.items():
        if not path.startswith(SKILL_ROOT):
            continue
        relative=path.removeprefix(SKILL_ROOT)
        name=relative.split("/",1)[0]
        if name not in policy["installed"]:
            continue
        if relative.endswith("/agents/openai.yaml") and name in policy["implicit"]:
            needle=b"allow_implicit_invocation: false"
            if contents.count(needle)!=1:
                raise RuntimeError(f"implicit policy source changed for {name}")
            contents=contents.replace(needle,b"allow_implicit_invocation: true")
        items[".agents/skills/ace-kit/"+relative]=contents
    return items


def order_tasks(ids, seed):
    rng=random.Random(seed)
    tasks=list(ids)
    rng.shuffle(tasks)
    treatments=list(permutations(ARMS))
    rounds=[]
    for offset in range(0,len(tasks),6):
        block=treatments.copy()
        rng.shuffle(block)
        rounds.extend(block)
    return {task:list(order) for task,order in zip(tasks,rounds)}


def document():
    pack=baseline_pack()
    detail={}
    for name, spec in TASKS.items():
        initial={entry:digest(body.encode("utf-8")) for entry,body in sorted(spec["files"].items())}
        detail[name]={
            **{k:spec[k] for k in ("title","difficulty","permitted_changes","method_opportunities","criteria")},
            "prompt":spec["prompt"],"prompt_sha256":digest(spec["prompt"].encode()),
            "initial":initial,"initial_project_sha256":digest(canonical(initial)),
            "pilot":name in PILOT,
        }
    pilot=order_tasks(PILOT,SEED)
    reserve=order_tasks([task for task in TASKS if task not in PILOT],SEED+1)
    return {
        "schema":"ace.phase1.preregistration.v1",
        "baseline_manifest_sha256":digest(BASELINE.read_bytes()),
        "authoring_sha256":{name:digest((ROOT/"bench"/name).read_bytes())
                           for name in ("catalogue.py","judge.py","controls.py","prepare.py")},
        "tasks":detail, "offline_limits":OFFLINE, "live_proposal_limits":PROPOSED,
        "seed":SEED,"pilot_task_order":list(pilot),"reserve_task_order":list(reserve),
        "within_task_arm_order":pilot | reserve,
        "arm_order_method":"Shuffle task order. Shuffle all six within-task arm permutations without replacement in each six-task block.",
        "arms":{name:spec | {"project_files":{
            path:digest(data) for path,data in sorted(treatment(pack,name).items())
        }} for name,spec in ARMS.items()},
        "common": {
            "baseline_authority":"local CLI, public Skill source and task content hashes",
            "judge_header_keys":["blind_id","task_id","environment_guard_passed"],
            "workspace_policy":"fresh project, fresh Codex home and synthetic provider, serial",
            "native_tool_configuration":"same Codex CLI and workspace-write permission; empty MCP and hooks; external apps and web disabled",
            "blind_quarantine":"remap scored candidates to opaque random IDs, remove treatment metadata and validate workspace diffs separately",
            "stopping":"finish or preset budget/guard/transport stop; keep failures; zero automatic retries",
            "no_live_implementation":True,
        },
    }


def load_registry():
    registered=json.loads(REGISTRY.read_bytes())
    actual=json.loads(json.dumps(document()))
    for key,value in actual.items():
        if registered.get(key) != value:
            raise RuntimeError(f"registered data drifted: {key}")
    return registered


def seed_project(task, project):
    project.mkdir(parents=True)
    for relative, body in TASKS[task]["files"].items():
        target=project/relative
        target.parent.mkdir(parents=True,exist_ok=True)
        target.write_bytes(body.encode("utf-8"))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action",choices=("freeze","verify"))
    parser.add_argument("--codex", default="codex", help="Codex CLI to pin for the offline replay")
    args=parser.parse_args()
    if args.action == "freeze":
        write_baseline(args.codex)
        record=document() | {"frozen_at_utc":datetime.now(timezone.utc).isoformat()}
        with REGISTRY.open("x",encoding="utf-8",newline="\n") as f:
            f.write(json.dumps(record,ensure_ascii=False,indent=2)+"\n")
        REGISTRY.chmod(stat.S_IREAD)
    record=load_registry()
    print(json.dumps({"tasks":len(record["tasks"]),"pilot":record["pilot_task_order"],
                      "preregistration_sha256":digest(REGISTRY.read_bytes())}))


if __name__=="__main__":
    main()
