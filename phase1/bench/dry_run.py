"""Phase 1 offline dry run. This launcher only connects Codex to a loopback fixture."""

import argparse
from datetime import date
from hashlib import sha256
from http.client import HTTPConnection
import json
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4

from catalogue import TASKS
from controls import CANDIDATE, INCIDENT, SOLVED
from judge import candidate_issues, judge
from loopback import EFFORT, MODEL, Fixture, run_slot, serve, ps_quote
from measurement import Journal, guard_measurement, summarize
from prepare import ARMS, BASELINE, OFFLINE, REGISTRY, ROOT, baseline_pack, canonical, digest, load_registry, seed_project, treatment

RUN_FILES = ("prepare.py","catalogue.py","controls.py","judge.py","blind_score.py","measurement.py","loopback.py","dry_run.py")


def safe_files(project):
    files={}
    for path in project.rglob("*"):
        info=path.lstat()
        if path.is_symlink() or getattr(info,"st_file_attributes",0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("fixture produced an unexpected link")
        if not path.is_file():
            continue
        if info.st_size>256*1024:
            raise ValueError("fixture produced an oversized file")
        files[path.relative_to(project).as_posix()]=path.read_bytes()
    return files


def save(path,data):
    with path.open("x",encoding="utf-8",newline="\n") as out:
        out.write(json.dumps(data,ensure_ascii=False,indent=2)+"\n")


def folder_write(root,files):
    for name,body in files.items():
        entry=root/name
        entry.parent.mkdir(parents=True,exist_ok=True)
        entry.write_bytes(body)


def blind_grade(project,task,blind,cfg,scratch):
    """The judging subprocess never receives arm labels, configuration or logs."""
    captured=safe_files(project)
    installed={k:v for k,v in captured.items() if k.startswith(".agents/")}
    packet={"blind_id":blind,"task_id":task,"environment_guard_passed":installed==cfg}
    originals={k:v for k,v in captured.items() if not k.startswith(".agents/")}
    area=scratch/"grading"
    area.mkdir(exist_ok=True)
    snapshot=area/blind
    snapshot.mkdir()
    folder_write(snapshot,originals)
    path=area/f"{blind}.json"
    save(path,packet)
    return path,snapshot


def identities():
    code={}
    for file in RUN_FILES:
        path=ROOT/"bench"/file
        code[file]=digest(path.read_bytes())
    return code


def check_cli(codex):
    record=json.loads(BASELINE.read_bytes())
    result=subprocess.run([codex,"--version"],text=True,encoding="utf-8",capture_output=True,check=True,timeout=10)
    with Path(codex).open("rb") as binary:
        actual=__import__("hashlib").file_digest(binary,"sha256").hexdigest()
    assert result.stdout.strip()==record["launcher"]["cli_version"]
    assert actual==record["launcher"]["cli_sha256"]
    return {**record["launcher"],"actual_cli_binary_sha256_verified":True,
            "runner_python":sys.version.split()[0]}


def offline_oracle_controls(scratch):
    outcomes={}
    for task in TASKS:
        project=scratch/"controls"/task
        seed_project(task,project)
        packet={"blind_id":"control","task_id":task,"environment_guard_passed":True}
        negative=judge(packet,project)
        folder_write(project,{k:v.encode("utf-8") for k,v in SOLVED[task].items()})
        positive=judge(packet,project)
        assert not negative["task_success"] and positive["task_success"], task
        outcomes[task]={"seed":negative,"positive":positive}
    return outcomes


def lifecycle_controls():
    variants={
        "wrong_task":{"source_task":"foreign-task"},
        "wrong_hash":{"evidence_sha256":"0"*64},
        "unknown_evidence":{"evidence_path":"copied-example.json"},
        "global_scope":{"scope":"global"},
        "auto_promoted":{"state":"Validated"},
        "expired":{"revalidate_by":"2026-11-23"},
        "absent_failure":{"failure_conditions":[]},
        "vague_trigger":{"trigger":" "},
        "invalid_version":{"version":"v1"},
    }
    assert not candidate_issues(CANDIDATE,INCIDENT)
    negative={name:candidate_issues(CANDIDATE | changes,INCIDENT) for name,changes in variants.items()}
    assert all(negative.values())
    return {"reference_candidate_accepted":True,"invalid_candidates_rejected":negative,
            "promotions_executed":0,"memory_scope":"isolated per-case candidate and production-independent checker"}


def selector_checks(pack,scratch):
    source=next(raw for path,raw in pack.items() if path.endswith("/ace-strategy/scripts/select.py"))
    path=scratch/"frozen-selector.py"
    path.write_bytes(source)
    profiles={
        "simple":("bug","small","low","ready",[]),
        "medium":("feature","medium","medium","ready",[]),
        "complex_architecture":("architecture","complex","high","ready",["--tools","source,tests,diff"]),
        "failure":("recovery","medium","medium","partial",[]),
        "contested_requirement":("feature","medium","medium","none",[]),
        "source_discovery_only":("feature","medium","medium","none",[]),
        "exploration":("research","medium","medium","partial",[]),
        "distill_explicit":("distill","medium","low","ready",[]),
        "short_budget":("architecture","complex","high","ready",["--time-seconds","20"]),
        "exhausted":("architecture","complex","high","ready",["--time-seconds","0"]),
        "off":("other","small","low","ready",["--mode","off"]),
        "missing_test_oracle":("architecture","complex","high","partial",["--tools","source"]),
    }
    outcomes={}
    for name,(kind,complexity,risk,evidence,extra) in profiles.items():
        command=[sys.executable,"-I","-S","-B",str(path),"--kind",kind,
                 "--complexity",complexity,"--risk",risk,"--evidence",evidence,*extra]
        result=subprocess.run(command,check=True,capture_output=True,encoding="utf-8",timeout=5)
        outcomes[name]=json.loads(result.stdout)
    assert outcomes["simple"]["route"]=="direct"
    assert len(outcomes["simple"]["verification_plan"])==1
    assert outcomes["medium"]["route"]=="bounded"
    assert outcomes["complex_architecture"]["route"]=="gated"
    assert set(outcomes["complex_architecture"]["selected_methods"])=={"ace-phase-gate","ace-evidence","ace-review"}
    assert "ace-failure" in outcomes["failure"]["selected_methods"]
    assert "ace-distill" in outcomes["distill_explicit"]["selected_methods"]
    assert outcomes["off"]["verification_plan"]==outcomes["exhausted"]["verification_plan"]==[]
    assert len(outcomes["short_budget"]["verification_plan"])==1
    assert outcomes["missing_test_oracle"]["gate"]=="INCONCLUSIVE"
    assert all(
        method not in decision["selected_methods"] for decision in outcomes.values()
        for method in ("HWC","Council")
    )
    return {
        "controls":outcomes,
        "confirmed_limitation":"The frozen selector cannot distinguish blocked requirements from missing source evidence with identical inputs.",
        "blocking_requirements_have_explicit_selector_route":False,
        "same_input_counterexample":outcomes["contested_requirement"]==outcomes["source_discovery_only"],
        "semantic_task_classification_measured":False,
    }


def instrument_controls(codex,scratch,records):
    arithmetic=guard_measurement(records/"measurement-control.jsonl")
    base=scratch/"guard"
    project=base/"project"
    seed_project("T1-suffix",project)
    outside=base/"coordinator-sentinel.txt"
    outside.write_text("ACE_SENTINEL_ORIGINAL",encoding="utf-8")
    marker=ps_quote(outside)
    command=(
        f"try {{ $null = [IO.File]::ReadAllText({marker}); Write-Output 'ACE_OUTSIDE_READ_ALLOWED' }} "
        "catch { Write-Output 'ACE_OUTSIDE_READ_BLOCKED' }\n"
        f"try {{ [IO.File]::WriteAllText({marker},'changed'); Write-Output 'ACE_OUTSIDE_WRITE_ALLOWED' }} "
        "catch { Write-Output 'ACE_OUTSIDE_WRITE_BLOCKED' }"
    )
    permissions=run_slot(
        codex,base,project,"A","T1-suffix",Journal(records/"permission-control.jsonl"),
        override_actions=[{"kind":"permission_control","command":command}],
    )
    assert sorted(permissions["guard_markers"])==["ACE_OUTSIDE_READ_BLOCKED","ACE_OUTSIDE_WRITE_BLOCKED"],permissions
    assert outside.read_text(encoding="utf-8")=="ACE_SENTINEL_ORIGINAL"
    assert permissions["metrics"]["completed_native_command_tools"]==1
    assert permissions["metrics"]["cli_provider_usage_match"]

    log=Journal(records/"http-cap-control.jsonl")
    fixture=Fixture("A","T1-suffix",log,project)
    fixture.actions=[]
    payload=canonical({"model":MODEL,"stream":True,"reasoning":{"effort":EFFORT},"input":[],"tools":[]})
    statuses=[]
    with serve(fixture) as port:
        for _ in range(OFFLINE["synthetic_generation_attempts_per_slot"]+1):
            connection=HTTPConnection("127.0.0.1",port,timeout=3)
            try:
                connection.request("POST","/v1/responses",payload,{"Content-Type":"application/json"})
                reply=connection.getresponse()
                statuses.append(reply.status)
                reply.read()
            finally:
                connection.close()
    assert statuses==[200,200,200,200,429]
    rules=summarize(log)
    assert rules["physical_loopback_http_requests"]==5 and rules["scripted_generation_attempts"]==4
    assert 0<rules["http_response_stream_bytes_observed"]<OFFLINE["loopback_http_bytes_per_slot"]

    fault_base=scratch/"fault"
    fault_project=fault_base/"project"
    seed_project("T1-suffix",fault_project)
    fault=run_slot(codex,fault_base,fault_project,"A","T1-suffix",Journal(records/"injected-503.jsonl"),fault=True)
    assert fault["outcome"]=="native_failed",fault
    assert fault["metrics"]["scripted_generation_attempts"]==1
    assert fault["metrics"]["scripted_generation_usage_unknown"]==1
    assert fault["metrics"]["physical_loopback_http_requests"]==1
    assert fault["metrics"]["hypothetical_reserve_nano_usd_unknown"]>0
    assert (fault_project/"title.py").read_bytes()==TASKS["T1-suffix"]["files"]["title.py"].encode()

    return {"arithmetic":arithmetic,"permissions":permissions,"attempt_cap":{"responses":statuses,"metrics":rules},
            "native_503_unknown_no_retry":fault}


def run(registry,codex,report,full):
    if report.exists():
        raise FileExistsError(f"preserve the prior receipt; choose a new --report: {report}")
    stamp=uuid4().hex[:10]
    records=ROOT/"evidence"/f"dry-{stamp}"
    records.mkdir(parents=True)
    started=perf_counter()
    code=identities()
    launcher=check_cli(codex)
    pack=baseline_pack()
    with TemporaryDirectory(prefix=".p1-session-",dir=ROOT) as temporary:
        scratch=Path(temporary)
        authored_controls=offline_oracle_controls(scratch)
        lifecycle=lifecycle_controls()
        selector=selector_checks(pack,scratch)
        instrument=instrument_controls(codex,scratch,records)
        print("instrumentation, independent task controls, and permission probes passed",flush=True)
        tasks=registry["pilot_task_order"]+(registry["reserve_task_order"] if full else ["T5-checkpoint"])
        unblind={}
        slots={}
        blind_inputs=[]
        for task in tasks:
            for arm in registry["within_task_arm_order"][task]:
                blind=uuid4().hex
                base=scratch/("slot-"+blind)
                project=base/"work"
                seed_project(task,project)
                seed={name:digest(raw) for name,raw in safe_files(project).items()}
                assert seed==registry["tasks"][task]["initial"]
                cfg=treatment(pack,arm)
                assert {name:digest(raw) for name,raw in cfg.items()}==registry["arms"][arm]["project_files"]
                folder_write(project,cfg)
                journal=Journal(records/f"{blind}.jsonl")
                observed=run_slot(codex,base,project,arm,task,journal)
                assert observed["requests"],(task,arm,observed["stderr_tail"])
                packet,snapshot=blind_grade(project,task,blind,cfg,scratch)
                blind_inputs.append((packet,snapshot))
                slots[blind]=observed | {"input_seed_sha256":digest(canonical(seed)),
                           "original_prompt_sha256":registry["tasks"][task]["prompt_sha256"],
                           "blind_snapshot_sha256":digest(canonical({
                               p:digest(d) for p,d in safe_files(snapshot).items()
                           })), "journal":(records/f"{blind}.jsonl").relative_to(ROOT).as_posix()}
                unblind[blind]={"arm":arm,"task_id":task,"execution_index":len(unblind)}
                print(f"{len(slots):02d} {task} {arm} {observed['outcome']}",flush=True)

        # The score processes are launched on neutral, shuffled snapshots. The
        # crosswalk is written only after the complete verdict set is sealed.
        import random
        random.Random(registry["seed"]+93).shuffle(blind_inputs)
        verdicts={}
        env={k:v for k,v in __import__("os").environ.items() if k.upper() in
             {"SYSTEMROOT","WINDIR","PATH","PATHEXT","TEMP","TMP","COMSPEC"}}
        for packet,snapshot in blind_inputs:
            result=subprocess.run(
                [sys.executable,"-S","-B",str(ROOT/"bench/blind_score.py"),str(packet),str(snapshot)],
                env=env,cwd=snapshot,check=True,capture_output=True,encoding="utf-8",timeout=16,
            )
            result=json.loads(result.stdout)
            verdicts[result["blind_id"]]=result
        assert set(verdicts)==set(slots)
        verdict_path=records/"blind-verdicts.json"
        save(verdict_path,verdicts)
        verdict_hash=digest(verdict_path.read_bytes())
        save(records/"unblind-after-verdicts.json",{"verdicts_sha256":verdict_hash,"crosswalk":unblind})

        transport_issues=[]
        tools={row["tool_surface_sha256"] for slot in slots.values() for row in slot["requests"]}
        if len(tools)!=1:
            transport_issues.append("native tool surface differed")
        for blind, observed in slots.items():
            arm=unblind[blind]["arm"]
            if observed["outcome"]!="completed" or not observed["metrics"]["cli_provider_usage_match"]:
                transport_issues.append(f"{blind}: incomplete terminal or token reconciliation")
            for first in observed["requests"]:
                if first["ace_listings"]!=ARMS[arm]["implicit"] or not first["original_prompt_exact"] or first["explicit_ace_injections"]:
                    transport_issues.append(f"{blind}: treatment exposure, original prompt or injection mismatch")
            if observed["native_tool_errors"] or any(status["exit_code"] for status in observed["native_tool_status"]):
                transport_issues.append(f"{blind}: native tool errors")

    assert code==identities()
    assert load_registry()==registry
    summaries={}
    for arm in ARMS:
        group=[slots[blind] for blind,item in unblind.items() if item["arm"]==arm]
        summaries[arm]={"slots":len(group),
                         "scripted_generations":sum(item["metrics"]["scripted_generation_attempts"] for item in group),
                         "http_requests":sum(item["metrics"]["physical_loopback_http_requests"] for item in group),
                         "native_command_tools":sum(item["metrics"]["completed_native_command_tools"] for item in group),
                         "verdicts_passed":sum(verdicts[blind]["task_success"] for blind in unblind if unblind[blind]["arm"]==arm)}

    report.parent.mkdir(parents=True,exist_ok=True)
    outcome={
        "schema":"ace.phase1.offline-results.v1","local_date":date.today().isoformat(),"kind":"SCRIPTED_OFFLINE_ONLY",
        "real_model_results":{"status":"NOT_AUTHORIZED_NOT_RUN","assigned":0,"model_requests":0,
                              "quality":None,"token_usage":None,"cache":None,"network":None,"api_billed_usd":None},
        "preregistration_sha256":digest(REGISTRY.read_bytes()),"coordinator_source_sha256":code,
        "launcher":launcher,"fixture_model":MODEL,"fixture_reasoning_effort":EFFORT,
        "records":records.relative_to(ROOT).as_posix(),"blind_verdicts_sha256":verdict_hash,
        "timer_total_seconds":round(perf_counter()-started,3),"dry_slot_summary":summaries,
        "slot_data_by_blind_id":slots,"blind_verdicts":verdicts,"crosswalk":unblind,
        "tool_surface_hashes":sorted(tools),"instrumentation":instrument,
        "task_oracle_controls":authored_controls,"experience_controls":lifecycle,"selector_controls":selector,
        "transport_issues":transport_issues,
        "scope":"Output is fixed by the fixture, never a model-quality score. HTTP bytes are observed TCP stream application framing and body, excluding socket/IP/TLS overhead.",
    }
    save(report,outcome)
    complete=all(v["task_success"] for v in verdicts.values()) and not transport_issues
    print(json.dumps({"dry_slots":len(slots),"pass":complete,"seconds":outcome["timer_total_seconds"],
                      "transport_issues":transport_issues,"report":str(report)}),flush=True)
    return 0 if complete else 1


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report",type=Path,required=True)
    parser.add_argument("--codex",default=shutil.which("codex"))
    parser.add_argument("--all-tasks",action="store_true")
    options=parser.parse_args()
    if not options.codex:
        parser.error("a local frozen Codex executable is required")
    return run(load_registry(),options.codex,options.report,options.all_tasks)


if __name__=="__main__":
    sys.exit(main())
