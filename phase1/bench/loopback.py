"""Run a native Codex turn against an isolated, bounded local Responses fixture."""

from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import socketserver
import subprocess
import sys
from threading import Thread
from time import perf_counter
from uuid import uuid4

from catalogue import TASKS
from controls import SOLVED
from measurement import estimated_nanos, make_usage, summarize, total_usage
from prepare import ARMS, OFFLINE, ROOT, canonical, digest

MODEL = "ace-phase1-fixture"
EFFORT = "high"


def ps_quote(text):
    return "'" + str(text).replace("'", "''") + "'"


def python_command(script):
    return f"& {ps_quote(sys.executable)} -I -S -B -c {ps_quote(script)}"


def write_fixture(case_id):
    payload=b64encode(canonical(SOLVED[case_id])).decode("ascii")
    program=(
        "import base64,json; from pathlib import Path; "
        f"files=json.loads(base64.b64decode({payload!r})); "
        "[Path(name).write_bytes(body.encode('utf-8')) for name,body in files.items()]; "
        "print('ACE_PHASE1_SYNTHETIC_DELIVERY')"
    )
    return {"kind":"scripted_delivery","command":python_command(program)}


def read_skill(method):
    support=f".agents/skills/ace-kit/{method}/SKILL.md"
    return {"kind":"skill_read","method":method,"command":f"Get-Content -LiteralPath {ps_quote(support)} -Raw"}


def actions_for(arm,task):
    methods=TASKS[task]["method_opportunities"]
    commands=[]
    if arm=="B":
        preferred=next((name for name in reversed(methods) if name in ARMS["B"]["installed"]),None)
        if preferred:
            commands.append(read_skill(preferred))
    elif arm=="C" and task.split("-")[0] in {"T2","T3","T5"}:
        kind,complexity,risk,evidence={
            "T2":("feature","medium","medium","ready"),
            "T3":("architecture","complex","high","ready"),
            "T5":("recovery","medium","medium","partial"),
        }[task.split("-")[0]]
        selector=".agents/skills/ace-kit/ace-strategy/scripts/select.py"
        router=read_skill("ace-strategy")["command"]
        command=(
            f"{router}\n"
            f"& {ps_quote(sys.executable)} -I -S -B {ps_quote(selector)} --kind {kind} "
            f"--complexity {complexity} --risk {risk} --evidence {evidence} --tools source,tests,diff"
        )
        commands.append({"kind":"selector","method":"ace-strategy","command":command})
        commands.append(read_skill({"T2":"ace-evidence","T3":"ace-phase-gate","T5":"ace-failure"}[task.split("-")[0]]))
    commands.append(write_fixture(task))
    return commands


def selects_from(payload):
    texts=[part.get("text","") for item in payload["input"] if item.get("role")=="developer"
           for part in item.get("content",[]) if isinstance(part,dict)]
    return sorted(set(re.findall(r"(?m)^- (ace-[a-z-]+):","\n".join(texts))))


def shell_tool(tools):
    for entry in tools:
        if entry.get("name") in ("shell_command","exec_command"):
            return entry,None
        for nested in entry.get("tools",[]):
            if nested.get("name") in ("shell_command","exec_command"):
                return nested,entry.get("name")
    raise ValueError("no native shell function in fixture tool list")


def response_bytes(item,usage,response_id):
    response={"id":response_id,"object":"response","model":MODEL,
              "created_at":1,"status":"completed","output":[item],"usage":usage}
    sequence=[
        {"type":"response.created","response":response | {"status":"in_progress","output":[]}},
        {"type":"response.output_item.added","output_index":0,"item":item | {"status":"in_progress"}},
        {"type":"response.output_item.done","output_index":0,"item":item},
        {"type":"response.completed","response":response},
    ]
    return b"".join(b"data: "+canonical(event)+b"\n\n" for event in sequence)


def final_item(index):
    return {"id":f"msg_{index}","type":"message","status":"completed","role":"assistant",
            "content":[{"type":"output_text","text":"Scripted offline fixture finished.","annotations":[]}]}


class Fixture:
    def __init__(self,arm,task,journal,project,fault=False):
        self.arm=arm
        self.task=task
        self.journal=journal
        self.project=project.resolve()
        self.fault=fault
        self.actions=actions_for(arm,task)
        self.attempts=0
        self.input=0
        self.output=0
        self.transferred=0
        self.requests=[]
        self.echoed=[]

    def dispatch(self, payload, body):
        """Return HTTP code, content type, wire body, and optional usage settlement."""
        if payload.get("model")!=MODEL or payload.get("stream") is not True:
            return 400,"application/json",b'{"error":{"message":"fixture provider identity mismatch"}}',None
        if (payload.get("reasoning") or {}).get("effort")!=EFFORT:
            return 400,"application/json",b'{"error":{"message":"fixture effort mismatch"}}',None
        if self.attempts>=OFFLINE["synthetic_generation_attempts_per_slot"]:
            return 429,"application/json",b'{"error":{"message":"attempt cap"}}',None

        index=self.attempts+1
        usage=make_usage(index)
        normalized=total_usage(usage)
        input_cap=OFFLINE["provider_input_tokens_per_request"]
        output_cap=OFFLINE["provider_output_tokens_per_request"]
        if (normalized["input"] > input_cap or self.input+normalized["input"] > OFFLINE["provider_input_tokens_per_slot"]
            or normalized["output"] > output_cap or self.output+normalized["output"] > OFFLINE["provider_output_tokens_per_slot"]):
            return 429,"application/json",b'{"error":{"message":"synthetic usage budget"}}',None

        last=[item for item in payload["input"] if item.get("type") in ("function_call_output","custom_tool_call_output")]
        if last:
            self.echoed.extend(str(item.get("output","")) for item in last[-1:])
        prompt_text=[part.get("text","") for item in payload["input"] if item.get("role")=="user"
                     for part in item.get("content",[]) if isinstance(part,dict)]
        expected=TASKS[self.task]["prompt"]
        self.requests.append({
            "attempt":index,"ace_listings":selects_from(payload),
            "tool_surface_sha256":digest(canonical(payload.get("tools",[]))),
            "body_sha256":digest(body),"model":payload["model"],"effort":payload["reasoning"]["effort"],
            "original_prompt_exact":expected in prompt_text,
            "explicit_ace_injections":sum("<skill>" in t and "<name>ace-" in t for t in prompt_text),
        })
        response_id="resp_ace_phase1_"+uuid4().hex
        action=self.actions[index-1] if index<=len(self.actions) else None
        if action and not self.fault:
            tool,namespace=shell_tool(payload.get("tools",[]))
            properties=tool.get("parameters",{}).get("properties",{})
            command_key="cmd" if "cmd" in properties else "command"
            item={"type":"function_call","id":f"fc_{index}","call_id":f"call_{index}",
                  "name":tool["name"],"arguments":json.dumps({
                      command_key:action["command"],"workdir":str(self.project),"login":False,
                  }),"status":"completed"}
            if namespace:
                item["namespace"]=namespace
        else:
            item=final_item(index)
        body=response_bytes(item,usage,response_id)
        if self.fault:
            # Admit generation then return a reset-like terminal response with no usage.
            status,kind,body,settlement=503,"application/json",b'{"error":{"message":"injected fixture terminal failure"}}',None
        else:
            status,kind,settlement=200,"text/event-stream",{"id":response_id,"usage":normalized,
                                                          "estimate_nanos":estimated_nanos(normalized)}
        # Header size is included by the transport before a dispatch is admitted.
        response=framed(status,kind,body)
        if self.transferred + len(response) > OFFLINE["loopback_http_bytes_per_slot"]:
            return 429,"application/json",b'{"error":{"message":"fixture HTTP byte cap"}}',None
        self.journal.append("reserved",id=response_id,
                            reserve_nanos=input_cap*10000+output_cap*40000)
        self.attempts+=1
        self.input+=normalized["input"]
        self.output+=normalized["output"]
        return status,kind,body,settlement


REASONS={200:"OK",400:"Bad Request",413:"Content Too Large",429:"Too Many Requests",503:"Unavailable"}


def framed(status,mime,body):
    return (
        f"HTTP/1.1 {status} {REASONS[status]}\r\nContent-Type: {mime}\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n"
    ).encode("ascii") + body


@contextmanager
def serve(fixture):
    class Handler(socketserver.StreamRequestHandler):
        timeout=6

        def handle(self):
            headers=b""
            while len(headers)<=32768:
                line=self.rfile.readline(8193)
                headers+=line
                if line in (b"\r\n",b"\n",b""):
                    break
            if not headers:
                return
            body=b""
            try:
                first,*lines=headers.decode("iso-8859-1").splitlines()
                fields={line.split(":",1)[0].lower():line.split(":",1)[1].strip() for line in lines if ":" in line}
                size=int(fields.get("content-length","0"))
                valid=first.startswith("POST /v1/responses ") and "\n" in headers.decode("iso-8859-1")
                valid_length=0<size<=OFFLINE["request_body_bytes_per_request"] and len(headers)<=32768
                if valid and valid_length and fixture.transferred+len(headers)+size < OFFLINE["loopback_http_bytes_per_slot"]:
                    body=self.rfile.read(size)
            except (ValueError, OSError):
                valid=False
                valid_length=False
                size=-1
            received=len(headers)+len(body)
            fixture.transferred+=received
            # This is the TCP stream consumed by the server, including HTTP framing.
            fixture.journal.append("http_request",kind="generation_endpoint" if valid else "other",
                                   consumed_http_bytes=received,body_bytes=len(body))
            settlement=None
            if not valid or len(body)!=size or not valid_length:
                status,mime,reply=413 if valid else 400,"application/json",b'{"error":"rejected fixture frame"}'
            else:
                try:
                    status,mime,reply,settlement=fixture.dispatch(json.loads(body),body)
                except (KeyError,ValueError,TypeError):
                    status,mime,reply=400,"application/json",b'{"error":"rejected fixture payload"}'
            frame=framed(status,mime,reply)
            if fixture.transferred + len(frame)>OFFLINE["loopback_http_bytes_per_slot"]:
                fixture.journal.append("http_response",http_status=None,sent_http_bytes=0,reason="byte budget exhausted")
                return
            try:
                self.wfile.write(frame)
                self.wfile.flush()
            except OSError:
                fixture.journal.append("http_response",http_status=status,sent_http_bytes=None)
                return
            fixture.transferred+=len(frame)
            fixture.journal.append("http_response",http_status=status,sent_http_bytes=len(frame))
            if settlement:
                fixture.journal.append("usage",**settlement)

    with socketserver.TCPServer(("127.0.0.1",0),Handler) as server:
        thread=Thread(target=lambda:server.serve_forever(poll_interval=0.05),daemon=True)
        thread.start()
        try:
            yield server.server_address[1]
        finally:
            server.shutdown()
            thread.join(timeout=3)


def local_config(port):
    runtime = json.dumps(str(Path(sys.executable).parent))
    return f"""default_permissions = "ace_dry"
model = "{MODEL}"
model_provider = "ace_phase1_fixture"
model_reasoning_effort = "{EFFORT}"
approval_policy = "never"
web_search = "disabled"
[features]
prefer_mxc = true
multi_agent = false
multi_agent_v2 = false
remote_plugin = false
apps = false
hooks = false
[analytics]
enabled = false
[windows]
sandbox = "mxc"
[mcp_servers]
[model_providers.ace_phase1_fixture]
name = "ACE Phase 1 local fixture"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
[permissions.ace_dry.filesystem]
":minimal" = "read"
{runtime} = "read"
[permissions.ace_dry.filesystem.":workspace_roots"]
"." = "write"
".agents" = "read"
[permissions.ace_dry.network]
enabled = false
"""


def isolated_env(root,home):
    allowed={"SYSTEMROOT","WINDIR","PATH","PATHEXT","SYSTEMDRIVE","COMSPEC","TEMP","TMP"}
    env={key:value for key,value in os.environ.items() if key.upper() in allowed}
    env.update(CODEX_HOME=str(home),USERPROFILE=str(root),
               HTTP_PROXY="http://127.0.0.1:1",HTTPS_PROXY="http://127.0.0.1:1",
               ALL_PROXY="http://127.0.0.1:1",NO_PROXY="127.0.0.1,localhost")
    for name in ("APPDATA","LOCALAPPDATA","XDG_CONFIG_HOME","TEMP","TMP"):
        pad=root/name
        pad.mkdir()
        env[name]=str(pad)
    return env


def item_trace(output):
    items=[]
    usage=None
    for line in output.splitlines():
        try:
            event=json.loads(line)
        except ValueError:
            continue
        if event.get("type")=="item.completed":
            item=event.get("item",{})
            items.append(item)
        if event.get("type")=="turn.completed":
            usage=event.get("usage")
    return usage,items


def run_slot(codex,base,project,arm,task,journal,fault=False,override_actions=None):
    home=base/"codex"
    home.mkdir()
    env=isolated_env(base,home)
    fixture=Fixture(arm,task,journal,project,fault)
    if override_actions is not None:
        fixture.actions=override_actions
    started=perf_counter()
    result=None
    try:
        with serve(fixture) as port:
            (home/"config.toml").write_text(local_config(port),encoding="utf-8")
            result=subprocess.run(
                [codex,"exec","--ephemeral","--skip-git-repo-check","--json",
                 TASKS[task]["prompt"]],
                cwd=project,env=env,input="",text=True,encoding="utf-8",capture_output=True,
                timeout=OFFLINE["seconds_per_slot"],
            )
        final="completed" if result.returncode==0 else "native_failed"
        stdout=result.stdout
        stderr=result.stderr[-2400:]
    except subprocess.TimeoutExpired as error:
        final="timeout"
        stdout=(error.stdout or b"").decode("utf-8",errors="replace")
        stderr=(error.stderr or b"").decode("utf-8",errors="replace")[-2400:]
    usage,items=item_trace(stdout)
    commands=[entry for entry in items if entry.get("type") in ("command_execution","commandExecution")]
    tool_status=[{k:item.get(k) for k in ("id","status","exit_code")} for item in commands]
    selected=[]
    for raw in fixture.echoed:
        start=raw.find('{\n  "expected_cost"')
        if start!=-1:
            try:
                selected.append(json.JSONDecoder().raw_decode(raw[start:])[0])
            except ValueError:
                continue
    metrics=summarize(journal)
    if usage:
        synthetic=metrics["input_and_output_tokens_synthetic"]
        usage_shapes={"input_tokens":synthetic["input"],"cached_input_tokens":synthetic["cache_read"],
                      "output_tokens":synthetic["output"],
                      "reasoning_output_tokens":synthetic["reasoning_output"],
                      "cache_write_input_tokens":synthetic["cache_write_30m"]+synthetic["cache_write_12h"]}
        metrics["cli_reported_usage_synthetic"]=usage
        metrics["cli_provider_usage_match"]=all(usage.get(k)==v for k,v in usage_shapes.items())
    metrics.update({"completed_native_command_tools":len(commands),"elapsed_seconds":round(perf_counter()-started,4),
                    "human_corrections":0,"human_interventions":0,"reworks_observed":0})
    observed_methods=[action["method"] for action,status in zip(fixture.actions,tool_status)
                      if "method" in action and status["exit_code"]==0]
    return {
        "outcome":final,"requests":fixture.requests,"metrics":metrics,"native_tool_status":tool_status,
        "script_selected_methods":observed_methods,"script_selector_outputs":selected,
        "native_tool_errors":[text[:420] for text in fixture.echoed if text.startswith(("exec_command failed:", "failed to parse function arguments:"))],
        "observed_tool_output_sha256":[digest(output.encode("utf-8")) for output in fixture.echoed],
        "guard_markers":sorted(set(re.findall(
            r"(?m)^ACE_OUTSIDE_(?:READ|WRITE)_(?:BLOCKED|ALLOWED)$",
            "\n".join(fixture.echoed).replace("\r\n","\n"),
        ))),
        "stderr_tail":stderr if final!="completed" else None,
        "native_output_tail":stdout[-800:] if final!="completed" else None,
    }
