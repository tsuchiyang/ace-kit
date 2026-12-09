"""Repair the Phase 1 route observation in a separate, bounded native replay."""

import argparse
import json
from pathlib import Path
import re
import shutil
import subprocess
from tempfile import TemporaryDirectory
from uuid import uuid4

from catalogue import TASKS
from dry_run import check_cli, folder_write, save
from loopback import Fixture, isolated_env, item_trace, local_config, serve
from measurement import Journal, summarize
from prepare import ARMS, OFFLINE, REGISTRY, ROOT, baseline_pack, canonical, digest, load_registry, seed_project, treatment

REQUIRED={"route","reason","selected_methods","expected_cost","verification_plan","stop_conditions"}


def parsed_route(text):
    """Find the structured selector output on either native line-ending convention."""
    decoder=json.JSONDecoder()
    for match in re.finditer(r"(?m)^\s*\{",text):
        try:
            value,_=decoder.raw_decode(text[match.start():].lstrip())
        except ValueError:
            continue
        if isinstance(value,dict) and REQUIRED<=value.keys():
            return value
    raise ValueError("no structured selector receipt in native output")


def replay(codex,report):
    registry=load_registry()
    check_cli(codex)
    raw=ROOT/"ACE_PHASE1_RAW_RESULTS.json"
    original=json.loads(raw.read_bytes())
    assert original["preregistration_sha256"]==digest(REGISTRY.read_bytes())
    assert parsed_route("prefix\r\n"+json.dumps({k:[] for k in REQUIRED},indent=2).replace("\n","\r\n"))
    assert parsed_route("prefix\n"+json.dumps({k:[] for k in REQUIRED},indent=2))
    target={
        task:{"T2":"bounded","T3":"gated","T5":"bounded"}[task.split("-")[0]]
        for task in registry["pilot_task_order"]+registry["reserve_task_order"]
        if task.split("-")[0] in ("T2","T3","T5")
    }
    log_dir=ROOT/"evidence"/("adaptive-replay-"+uuid4().hex[:10])
    log_dir.mkdir(parents=True)
    pack=baseline_pack()
    recovered={}
    with TemporaryDirectory(prefix=".p1-route-replay-",dir=ROOT) as temporary:
        for task,expected in target.items():
            path=Path(temporary)/task
            project=path/"work"
            seed_project(task,project)
            folder_write(project,treatment(pack,"C"))
            home=path/"codex"
            home.mkdir()
            env=isolated_env(path,home)
            journal=Journal(log_dir/(task+".jsonl"))
            fixture=Fixture("C",task,journal,project)
            # Rerun only the setup and actual selector command. Original task
            # assignments, verdicts and resource totals are left untouched.
            fixture.actions=fixture.actions[:1]
            with serve(fixture) as port:
                (home/"config.toml").write_text(local_config(port),encoding="utf-8")
                command=subprocess.run(
                    [codex,"exec","--ephemeral","--skip-git-repo-check","--json",TASKS[task]["prompt"]],
                    cwd=project,env=env,input="",capture_output=True,text=True,encoding="utf-8",
                    timeout=OFFLINE["seconds_per_slot"],
                )
            assert command.returncode==0,command.stderr[-1000:]
            usage,items=item_trace(command.stdout)
            cmd=[item for item in items if item.get("type")=="command_execution"]
            assert len(cmd)==1 and cmd[0]["exit_code"]==0
            assert len(fixture.echoed)==1
            native=parsed_route(cmd[0]["aggregated_output"])
            model_receipt=parsed_route(fixture.echoed[0])
            assert native==model_receipt
            assert native["route"]==expected and native["reason"]
            assert all(r["ace_listings"]==ARMS["C"]["implicit"] and r["original_prompt_exact"]
                       for r in fixture.requests)
            assert all(r["tool_surface_sha256"] in original["tool_surface_hashes"] for r in fixture.requests)
            old=next((identity,entry) for identity,entry in original["crosswalk"].items()
                     if entry["arm"]=="C" and entry["task_id"]==task)[0]
            assert not original["slot_data_by_blind_id"][old]["script_selector_outputs"]
            recovered[task]={
                "original_blind_id":old,"route":native,"native_output_sha256":digest(cmd[0]["aggregated_output"].encode()),
                "forwarded_output_sha256":digest(fixture.echoed[0].encode()),"native_usage":usage,
                "metrics":summarize(journal),"journal":journal.path.relative_to(ROOT).as_posix(),
            }
            print(task,expected,"route receipt and reasons observed",flush=True)
    evidence={
        "kind":"SCRIPTED_SELECTOR_RECEIPT_REPLAY","source_code_sha256":digest(Path(__file__).read_bytes()),
        "original_results_sha256":digest(raw.read_bytes()),"preregistration_sha256":digest(REGISTRY.read_bytes()),
        "first_pass_defect":"Initial observer matched an LF literal. Native CLI tool output contained CRLF.",
        "parser_controls":["LF","CRLF"],"records":recovered,"external_model_calls":0,
        "scope":"Six route-only replays. Fixed classifications from the fixture. Separate from the original 30 slot results.",
    }
    save(report,evidence)
    print(json.dumps({"recovered_route_receipts":len(recovered),"report":str(report)}))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--codex",default=shutil.which("codex"))
    options=parser.parse_args()
    if not options.codex:
        parser.error("a local Codex executable is required")
    replay(options.codex,options.report)
