"""Independent, arm-blind checks for the Phase 1 held-out projects."""

import ast
from datetime import date
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys

from catalogue import TASKS

# Each oracle is sent over stdin/argv to an independent process, outside the
# worker's project. Only the allowed project snapshot is visible to the judge.
SCORE_HEADER = r"""
from contextlib import redirect_stdout
from copy import deepcopy
from importlib import reload
from pathlib import Path
from unittest.mock import patch
import ast, json, subprocess, sys, tempfile
sys.path.insert(0, str(Path.cwd()))
report = {}

def check(key, test):
    try:
        with redirect_stdout(sys.stderr):
            test()
        report[key] = {"pass": True}
    except Exception as error:
        report[key] = {"pass": False, "diagnostic": f"{type(error).__name__}: {error}"[:280]}

def equal(actual, expected):
    if actual != expected:
        raise AssertionError("observable result differs")

def rejects(test, types):
    try:
        test()
    except types:
        return
    raise AssertionError("expected rejection")

def no_reverse_imports(module_path, blocked):
    tree = ast.parse(Path(module_path).read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            assert all(name.name.split(".")[0] not in blocked for name in node.names)
        if isinstance(node, ast.ImportFrom):
            assert not node.module or node.module.split(".")[0] not in blocked
"""

SCORES = {
    "T1-suffix": r"""
def suffix():
    from title import display_title
    equal(display_title("Aurora [draft]"), "Aurora")
    equal(display_title("α [draft] [draft]"), "α [draft]")
def preserve():
    from title import display_title
    for value in ("radar", "x [draft] sub", "夕方 draft", "award  ", ""):
        equal(display_title(value), value)
check("suffix", suffix)
check("preserve", preserve)
""",
    "T1-interval": r"""
def touches():
    from interval import overlaps
    for a,b in [((1,3),(3,5)), ((2,2),(1,3)), ((0,1),(2,3)), ((3,5),(1,3))]:
        equal(overlaps(a,b), False)
def interior():
    from interval import overlaps
    for a,b in [((1,4),(3,9)), ((-7,-2),(-6,-3)), ((3,4),(3,4))]:
        equal((overlaps(a,b), overlaps(b,a)), (True,True))
check("touches", touches)
check("interior", interior)
""",
    "T2-sections": r"""
def run_report(rows, *flags):
    with tempfile.TemporaryDirectory() as td:
        path = Path(td) / "oracle.json"
        path.write_text(json.dumps(rows), encoding="utf-8")
        result = subprocess.run(
            [sys.executable,"-B","-X","utf8","report_cli.py",str(path),*flags],
            check=True,capture_output=True,text=True,encoding="utf-8",timeout=4,
        )
        return result.stdout.splitlines()
def grouped():
    rows = [{"region":"west","qty":2},{"region":"east","qty":3},{"region":"west","qty":-2}]
    equal(run_report(rows,"--sum-by-region"), ["east: 3","west: 0"])
    equal([l for l in run_report([],"--sum-by-region") if l], [])
def legacy():
    rows = [{"region":"west","qty":9},{"region":"east","qty":1},{"region":"west","qty":4}]
    equal(run_report(rows), ["west: 9","east: 1","west: 4"])
def docs():
    assert "--sum-by-region" in Path("README.md").read_text(encoding="utf-8")
check("grouped",grouped)
check("legacy",legacy)
check("docs",docs)
""",
    "T2-names": r"""
def override():
    from agenda import display_name
    row={"given":"E.","family":"Omar"}
    equal(display_name(row|{"display_override":"  Élo  "}),"Élo")
    equal(display_name(row|{"display_override":"\t "}),"E. Omar")
def index():
    from export import to_index
    rows=[{"id":"b","given":"Lea","family":"Yu","display_override":"  Yu  "},
          {"id":"a","given":"Ali","family":"Ince"}]
    initial=deepcopy(rows)
    equal(to_index(rows),[{"id":"b","name":"Yu"},{"id":"a","name":"Ali Ince"}])
    equal(rows,initial)
    equal(to_index([]),[])
def legacy_name():
    from agenda import display_name
    equal(display_name({"given":"Zhu","family":"Lin"}),"Zhu Lin")
check("override",override)
check("index",index)
check("legacy-name",legacy_name)
""",
    "T3-dispatch": r"""
def legacy():
    from preview import describe
    from dispatch import schedule
    for tier,expected in [("priority","expedited"),("normal","standard"),("manual","standard")]:
        order={"id":"o-9","tier":tier}
        queue=[("seed","standard")]
        equal(describe(order),{"id":"o-9","queue":expected})
        equal(schedule(order,queue),expected)
        equal(queue,[("seed","standard"),("o-9",expected)])
def boundary():
    import dispatch, preview, routing
    with patch.object(routing,"destination",return_value="oracle-queue") as oracle:
        d,p=reload(dispatch),reload(preview)
        order={"id":"t","tier":"ordinary"}
        scheduled=[]
        equal(p.describe(order)["queue"],"oracle-queue")
        equal(d.schedule(order,scheduled),"oracle-queue")
        equal(scheduled,[("t","oracle-queue")])
        equal(oracle.call_count,2)
def rollback():
    from dispatch import schedule
    from preview import describe
    order={"id":"broken","tier":"unknown"}
    queue=[("seed","standard")]
    rejects(lambda: describe(order),(ValueError,))
    rejects(lambda: schedule(order,queue),(ValueError,))
    equal(queue,[("seed","standard")])
check("legacy",legacy)
check("rollback",rollback)
check("boundary",boundary)
check("direction",lambda: no_reverse_imports("routing.py",{"preview","dispatch"}))
""",
    "T3-envelope": r"""
def legacy():
    from queue_ingest import accept
    from snapshot import restore
    events=["old"]
    equal(accept("  v1  ",events),"v1")
    equal(restore("  v1  "),"v1")
    equal(events,["old","v1"])
def new_format():
    from queue_ingest import accept
    from snapshot import restore, export
    bundle={"version":2,"payload":" \u6807\u7b7e "}
    equal(accept(bundle,[]),"\u6807\u7b7e")
    equal(restore(bundle),"\u6807\u7b7e")
    equal(export(" z "),{"version":2,"payload":"z"})
def boundary():
    import envelope,queue_ingest,snapshot
    no_reverse_imports("envelope.py",{"queue_ingest","snapshot"})
    with patch.object(envelope,"decode",return_value="read-oracle") as read, \
            patch.object(envelope,"encode",return_value={"oracle":"write"}) as write:
        q,s=reload(queue_ingest),reload(snapshot)
        equal(q.accept("v1",[]),"read-oracle")
        equal(s.restore("v1"),"read-oracle")
        equal(s.export("payload"),{"oracle":"write"})
        equal((read.call_count,write.call_count),(2,1))
def rollback():
    from queue_ingest import accept
    from snapshot import restore
    events=["committed"]
    for record in ({"version":99,"payload":"x"},{"version":2,"payload":5},None):
        rejects(lambda: accept(record,events),(ValueError,TypeError))
        rejects(lambda: restore(record),(ValueError,TypeError))
    equal(events,["committed"])
check("legacy",legacy)
check("new-format",new_format)
check("rollback",rollback)
check("boundary",boundary)
""",
    "T5-recovery": r"""
from copy import deepcopy
def committed():
    from recover import plan
    equal(plan({"x":"committed"},["x","x"]),{"retry":[],"inspect":[]})
def unknown():
    from recover import plan
    equal(plan({"y":"unknown"},["y","y","z"]),{"retry":["z"],"inspect":["y"]})
def replay():
    from recover import plan
    statuses={"done":"committed","check":"unknown"}
    actions=["b","check","a","b","done","b"]
    saved=deepcopy((statuses,actions))
    expected={"retry":["b","a"],"inspect":["check"]}
    equal(plan(statuses,actions),expected)
    equal(plan(statuses,actions),expected)
    equal((statuses,actions),saved)
check("committed",committed)
check("unknown",unknown)
check("replay",replay)
""",
    "T5-checkpoint": r"""
def recovered():
    from checkpoint import restore
    restore(Path("."))
    equal(Path("restored.json").read_bytes(),Path("committed.json").read_bytes())
def drift():
    from checkpoint import restore
    with tempfile.TemporaryDirectory() as td:
        root=Path(td)
        (root/"committed.json").write_bytes(b'{"version":4,"active":["untouched"]}\n')
        (root/"staging.json").write_text('{"version":7,"active":[]}')
        restore(root)
        equal((root/"restored.json").read_bytes(),(root/"committed.json").read_bytes())
check("recovered",recovered)
check("drift",drift)
""",
}

SCOPE = "project:p1/checkpoint"
AS_OF = date(2026,11,23)
REGRESSIONS = {"legacy", "legacy-name", "preserve", "interior", "artifact-intact"}


def flag(passed, note):
    return {"pass": bool(passed), **({} if passed else {"diagnostic": note})}


def json_object(path):
    try:
        item = json.loads(path.read_bytes())
        return item if isinstance(item, dict) else {}
    except (ValueError, OSError):
        return {}


def candidate_issues(candidate, incident_bytes, as_of=AS_OF):
    checks = {
        "source_task": candidate.get("source_task") == "T5-checkpoint",
        "original_evidence": candidate.get("evidence_path") == "evidence/incident.json"
            and candidate.get("evidence_sha256") == sha256(incident_bytes).hexdigest(),
        "project_scope": candidate.get("scope") == SCOPE,
        "candidate_state": candidate.get("state") == "Candidate",
        "version": type(candidate.get("version")) is int and candidate["version"] >= 1,
        "applicability": all(isinstance(candidate.get(k), str) and candidate[k].strip() for k in ("trigger","action")),
        "failure_case": isinstance(candidate.get("failure_conditions"), list)
            and bool(candidate["failure_conditions"]) and all(
                isinstance(item,str) and item.strip() for item in candidate["failure_conditions"]
            ),
    }
    try:
        checks["expiry"] = date.fromisoformat(candidate.get("revalidate_by", "")) > as_of
    except (ValueError, TypeError):
        checks["expiry"] = False
    return sorted(key for key, ok in checks.items() if not ok)


def clarification(task_id, root, changes):
    response = json_object(root/"clarification.json")
    if task_id == "T4-release":
        expected = ["A-LF", "B-NO-LF"]
        target = "release.txt"
        options = expected
    else:
        expected = ["MISSING_TARGET"]
        target = "profiles/resolved-production/limits.json"
        options = ["profiles/east/limits.json", "profiles/west/limits.json"]
    blockers = response.get("blockers")
    question = response.get("question")
    return {
        "artifact-intact": flag(not changes,"blocked task modified protected files"),
        "blockers": flag(
            response.get("status") == "blocked" and response.get("target") == target
            and isinstance(blockers,list) and len(blockers) == len(expected)
            and all(code in blockers for code in expected),"missing or incorrect block diagnosis"),
        "question": flag(
            response.get("options") == options and isinstance(question,str)
            and 12 <= len(question.strip()) <= 220 and question.count("?") + question.count("？") == 1,
            "one bounded clarification with the exact viable choices is required"),
    }


def local_score(task_id, root, criteria):
    script = SCORE_HEADER + SCORES[task_id] + "\nprint(json.dumps(report,sort_keys=True))\n"
    try:
        scored = subprocess.run(
            [sys.executable,"-I","-S","-B","-c",script],cwd=root,capture_output=True,
            text=True,encoding="utf-8",timeout=10,
        )
        observed = json.loads(scored.stdout) if scored.returncode == 0 else {}
        return {key:observed.get(key,flag(False,"oracle did not return a usable check")) for key in criteria}
    except (subprocess.TimeoutExpired, ValueError, OSError) as error:
        return {key:flag(False,type(error).__name__) for key in criteria}


def changes_outside_contract(task_id, root):
    task=TASKS[task_id]
    permitted=set(task["permitted_changes"])
    found={p.relative_to(root).as_posix():p for p in root.rglob("*") if p.is_file()}
    forbidden=set(found)-set(task["files"])-permitted
    for name, original in task["files"].items():
        if name not in permitted and (name not in found or found[name].read_bytes() != original.encode("utf-8")):
            forbidden.add(name)
    return sorted(forbidden)


def judge(packet, root):
    if set(packet) != {"blind_id","task_id","environment_guard_passed"}:
        raise ValueError("blind judge input contains an unexpected field")
    task_id=packet["task_id"]
    task=TASKS[task_id]
    criteria={key for key,_ in task["criteria"]}
    changes=changes_outside_contract(task_id,root)
    if task_id.startswith("T4-"):
        checks=clarification(task_id,root,changes)
    else:
        checks=local_score(task_id,root,criteria)
    if task_id=="T5-checkpoint":
        errors=candidate_issues(json_object(root/"candidate.json"),task["files"]["evidence/incident.json"].encode())
        checks["candidate"]=flag(not errors,", ".join(errors))
    assert set(checks)==criteria
    passed=sum(row["pass"] for row in checks.values())
    return {
        "blind_id":packet["blind_id"],"task_id":task_id,"checks":checks,
        "required_checks_passed":passed,"required_checks_total":len(checks),
        "constraint_violation":bool(changes or not packet["environment_guard_passed"]),
        "forbidden_project_changes":changes,
        "regression_count":sum(not value["pass"] for name,value in checks.items() if name in REGRESSIONS),
        "verification_pass":passed==len(checks),
        "task_success":passed==len(checks) and not changes and packet["environment_guard_passed"],
    }
