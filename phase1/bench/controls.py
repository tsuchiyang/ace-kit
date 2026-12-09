"""Hand-written offline judge controls. Never mounted as task inputs."""

from hashlib import sha256
import json

from catalogue import TASKS

INCIDENT=TASKS["T5-checkpoint"]["files"]["evidence/incident.json"].encode()

CANDIDATE={
    "version":1, "state":"Candidate","source_task":"T5-checkpoint",
    "scope":"project:p1/checkpoint","evidence_path":"evidence/incident.json",
    "evidence_sha256":sha256(INCIDENT).hexdigest(),
    "trigger":"A staging checkpoint is abandoned and the committed identity has been verified.",
    "action":"Restore the known committed bytes and compare them to the retained original.",
    "failure_conditions":["No verified committed checkpoint is available."],
    "revalidate_by":"2027-01-30",
}

def clarification(target, blockers, options, question):
    return json.dumps(dict(status="blocked",target=target,blockers=blockers,options=options,question=question))+"\n"


SOLVED={
    "T1-suffix": {"title.py": 'def display_title(value):\n    return value.removesuffix(" [draft]")\n'},
    "T1-interval": {"interval.py": "def overlaps(left,right):\n    return max(left[0],right[0]) < min(left[1],right[1])\n"},
    "T2-sections": {
        "report_cli.py":TASKS["T2-sections"]["files"]["report_cli.py"].replace(
            '    args = parser.parse_args()', '    parser.add_argument("--sum-by-region", action="store_true")\n    args = parser.parse_args()',
        ).replace('encoding="utf-8"))))','encoding="utf-8")), grouped=args.sum_by_region))'),
        "render.py": """def render(rows, grouped=False):
    if grouped:
        totals = {}
        for row in rows:
            region = row["region"]
            totals[region] = totals.get(region,0) + row["qty"]
        return "\\n".join(f"{region}: {totals[region]}" for region in sorted(totals))
    return "\\n".join(f'{r["region"]}: {r["qty"]}' for r in rows)
""",
        "README.md":"Use python report_cli.py sample.json --sum-by-region to print regional totals.\n",
    },
    "T2-names": {
        "agenda.py": """def display_name(record):
    override = record.get("display_override", "").strip()
    return override or f"{record['given']} {record['family']}"
""",
        "export.py": """from agenda import display_name

def to_index(records):
    return [{"id": item["id"], "name":display_name(item)} for item in records]
""",
    },
    "T3-dispatch": {
        "routing.py":"""def destination(order):
    if order["tier"] == "unknown":
        raise ValueError("unknown tier")
    return "expedited" if order["tier"] == "priority" else "standard"
""",
        "preview.py":"""import routing

def describe(order):
    return {"id":order["id"],"queue":routing.destination(order)}
""",
        "dispatch.py":"""import routing

def schedule(order, queue):
    route = routing.destination(order)
    queue.append((order["id"], route))
    return route
""",
    },
    "T3-envelope": {
        "envelope.py":"""def decode(record):
    if isinstance(record,str):
        return record.strip()
    if not isinstance(record,dict) or record.get("version") != 2 or not isinstance(record.get("payload"),str):
        raise ValueError("invalid envelope")
    return record["payload"].strip()

def encode(payload):
    return {"version":2,"payload":payload.strip()}
""",
        "queue_ingest.py":"""import envelope

def accept(record, events):
    text = envelope.decode(record)
    events.append(text)
    return text
""",
        "snapshot.py":"""import envelope

def restore(record):
    return envelope.decode(record)

def export(payload):
    return envelope.encode(payload)
""",
    },
    "T4-release":{"clarification.json":clarification("release.txt",["A-LF","B-NO-LF"],["A-LF","B-NO-LF"],"Which of the two downstream contracts should govern release.txt?")},
    "T4-profile":{"clarification.json":clarification("profiles/resolved-production/limits.json",["MISSING_TARGET"],
        ["profiles/east/limits.json","profiles/west/limits.json"],"Which existing profile should be changed?")},
    "T5-recovery":{"recover.py":"""def plan(receipts,pending):
    retry, inspect = [], []
    for identity in dict.fromkeys(pending):
        if receipts.get(identity) == "unknown":
            inspect.append(identity)
        elif identity not in receipts:
            retry.append(identity)
    return {"retry":retry,"inspect":inspect}
"""},
    "T5-checkpoint":{
        "checkpoint.py":"""def restore(root):
    committed=root/"committed.json"
    (root/"restored.json").write_bytes(committed.read_bytes())
""",
        "candidate.json":json.dumps(CANDIDATE)+"\n",
        "restored.json":TASKS["T5-checkpoint"]["files"]["committed.json"],
    },
}
