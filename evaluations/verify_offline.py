#!/usr/bin/env python3
"""Verify the ACE project pack and Codex request assembly using a loopback provider."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
INSTALLER = ROOT / "prototype" / "ace.py"
NAMES = {"ace-strategy", "ace-phase-gate", "ace-evidence", "ace-review", "ace-failure", "ace-distill"}
PLUGIN_ID = "ace-kit@ace-phase0-local"
TIMEOUT = 22


def command(argv, *, env=None, cwd=None):
    return subprocess.run(
        argv, env=env, cwd=cwd, input="", capture_output=True,
        text=True, encoding="utf-8", timeout=TIMEOUT,
    )


def require(result, step):
    if result.returncode:
        raise RuntimeError(f"{step} exited {result.returncode}: {result.stderr[-2200:]}")
    return result.stdout.strip()


def manage(project, action, *args):
    return command([sys.executable, "-I", "-S", str(INSTALLER), action, "--project", str(project), *args])


def isolated_env(scratch, home):
    inherited = {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "SYSTEMDRIVE", "COMSPEC", "TEMP", "TMP"}
    env = {key: val for key, val in os.environ.items() if key.upper() in inherited}
    env.update(
        CODEX_HOME=str(home), USERPROFILE=str(scratch),
        HTTP_PROXY="http://127.0.0.1:1", HTTPS_PROXY="http://127.0.0.1:1",
        ALL_PROXY="http://127.0.0.1:1", NO_PROXY="127.0.0.1,localhost",
    )
    for name in ("APPDATA", "LOCALAPPDATA", "XDG_CONFIG_HOME"):
        path = scratch / name
        path.mkdir()
        env[name] = str(path)
    return env


def discover(codex, project, env, *flags):
    with subprocess.Popen(
        [codex, "app-server", *flags], env=env, cwd=project,
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        text=True, encoding="utf-8",
    ) as process:
        incoming = Queue()

        def read_messages():
            for line in process.stdout:
                try:
                    incoming.put(json.loads(line))
                except json.JSONDecodeError:
                    continue
            incoming.put(None)

        reader = Thread(target=read_messages, daemon=True)
        reader.start()

        def send(message):
            process.stdin.write(json.dumps(message) + "\n")
            process.stdin.flush()

        def response(id_):
            until = perf_counter() + TIMEOUT
            while perf_counter() < until:
                message = incoming.get(timeout=max(0.01, until - perf_counter()))
                if message is None:
                    break
                if message.get("id") == id_:
                    if "error" in message:
                        raise RuntimeError(f"Codex RPC {id_}: {message['error']}")
                    return message["result"]
            raise RuntimeError(f"No response to Codex RPC {id_}")

        try:
            send({"id": 0, "method": "initialize", "params": {
                "clientInfo": {"name": "ace-kit-offline", "version": "0.1.0"},
            }})
            response(0)
            send({"method": "initialized"})
            send({"id": 1, "method": "skills/list", "params": {
                "cwds": [str(project)], "forceReload": True,
            }})
            data = response(1)["data"]
            assert len(data) == 1 and not data[0]["errors"], data
            return {
                skill["name"].rsplit(":", 1)[-1]: {
                    "enabled": skill["enabled"], "scope": skill["scope"], "plugin": skill["pluginId"],
                }
                for skill in data[0]["skills"] if skill["name"].rsplit(":", 1)[-1] in NAMES
            }
        finally:
            process.terminate()
            process.wait(timeout=5)
            reader.join(timeout=2)


def seeded_config(port):
    return f"""model = "ace-loopback"
model_provider = "ace_fixture"
web_search = "disabled"

[features]
apps = false
remote_plugin = false
hooks = false

[analytics]
enabled = false

[model_providers.ace_fixture]
name = "ACE loopback fixture"
base_url = "http://127.0.0.1:{port}/v1"
wire_api = "responses"
request_max_retries = 0
stream_max_retries = 0
"""


def scripted_response():
    response = {"id": "resp_ace_fixture", "object": "response", "model": "ace-loopback",
                "created_at": 1, "status": "completed", "output": []}
    item = {"type": "message", "id": "msg_ace_fixture", "role": "assistant",
            "status": "completed", "content": [
                {"type": "output_text", "text": "ACE offline fixture completed.", "annotations": []},
            ]}
    events = [
        {"type": "response.created", "response": response | {"status": "in_progress"}},
        {"type": "response.output_item.added", "output_index": 0,
         "item": item | {"status": "in_progress", "content": []}},
        {"type": "response.output_text.delta", "output_index": 0, "content_index": 0,
         "item_id": item["id"], "delta": item["content"][0]["text"]},
        {"type": "response.output_item.done", "output_index": 0, "item": item},
        {"type": "response.completed", "response": response | {"output": [item], "usage": {
            "input_tokens": 0, "input_tokens_details": {"cached_tokens": 0},
            "output_tokens": 0, "output_tokens_details": {"reasoning_tokens": 0}, "total_tokens": 0,
        }}},
    ]
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events).encode("utf-8")


@contextmanager
def fixture():
    observations = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            length = int(self.headers.get("Content-Length", "-1"))
            if self.path != "/v1/responses" or not 0 < length <= 1024 * 1024:
                self.send_error(400)
                return
            if len(observations) >= 6:
                self.send_error(429)
                return
            raw = self.rfile.read(length)
            payload = json.loads(raw)
            if payload["model"] != "ace-loopback" or not payload["stream"]:
                self.send_error(400)
                return
            texts = [part["text"] for item in payload["input"] if "role" in item
                     for part in item["content"] if "text" in part]
            listed = {name for message in texts
                      for name in re.findall(r"(?m)^- (ace-[a-z-]+):", message)}
            loaded = {name for message in texts
                      for name in re.findall(r"<skill>\s*<name>(ace-[a-z-]+)</name>", message)}
            observations.append({
                "first_request_bytes": len(raw), "fixture_posts": 1,
                "listed_ace_skills": sorted(listed), "explicitly_injected_ace_skills": sorted(loaded),
                "tool_definitions": len(payload.get("tools", [])),
                "ordered_tool_definitions_sha256": sha256(json.dumps(
                    payload.get("tools", []), sort_keys=True, separators=(",", ":"),
                ).encode("utf-8")).hexdigest(),
            })
            result = scripted_response()
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(result)))
            self.end_headers()
            self.wfile.write(result)

        def log_message(self, *args):
            pass

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        reader = Thread(target=server.serve_forever, daemon=True)
        reader.start()
        try:
            yield server.server_port, observations
        finally:
            server.shutdown()
            reader.join(timeout=5)


def native_turn(codex, project, env, observations, listed, explicit=None):
    before = len(observations)
    prompt = "Inspect the fixture's evidence."
    if explicit:
        prompt = "$" + explicit + " " + prompt
    started = perf_counter()
    result = command([
        codex, "exec", "--ephemeral", "--skip-git-repo-check", "--json", "-s", "read-only", prompt,
    ], env=env, cwd=project)
    assert result.returncode == 0 and '"type":"turn.completed"' in result.stdout, (result.stdout[-1400:], result.stderr[-1400:])
    assert len(observations) == before + 1
    observed = observations[-1]
    assert observed["listed_ace_skills"] == sorted(listed), observed
    assert observed["explicitly_injected_ace_skills"] == ([explicit] if explicit else []), observed
    return observed | {"elapsed_seconds": round(perf_counter() - started, 3)}


def selector_cases(project):
    selector = project / ".agents/skills/ace-kit/ace-strategy/scripts/select.py"
    cases = {
        "small_bug": ("bug small low partial", {"direct-execution"}, "direct"),
        "medium_feature": ("feature medium medium ready", {"ace-evidence"}, "bounded"),
        "architecture": ("architecture complex high ready", {"ace-phase-gate", "ace-evidence", "ace-review"}, "gated"),
        "recovery": ("recovery medium medium partial", {"ace-evidence", "ace-failure"}, "bounded"),
        "independent_review": ("review medium medium partial", {"ace-evidence", "ace-review"}, "bounded"),
        "research": ("research medium medium none", {"ace-evidence"}, "bounded"),
        "distillation": ("distill medium low ready", {"ace-evidence", "ace-distill"}, "bounded"),
    }
    options = ("--kind", "--complexity", "--risk", "--evidence")
    receipts = {}
    for case, (features, methods, route) in cases.items():
        args = [part for pair in zip(options, features.split()) for part in pair]
        started = perf_counter()
        parsed = json.loads(require(command([
            sys.executable, "-I", "-S", str(selector), *args, "--tools", "source,tests,diff",
        ]), case))
        assert set(parsed["selected_methods"]) == methods, parsed
        assert parsed["reason"] and parsed["verification_plan"] and parsed["route"] == route, parsed
        assert parsed["expected_cost"]["selector_model_requests"] == 0 and parsed["expected_cost"]["selector_network_requests"] == 0
        receipts[case] = parsed | {"elapsed_seconds": round(perf_counter() - started, 3)}

    invoke = [sys.executable, "-I", "-S", str(selector)]
    common = ["--kind", "architecture", "--complexity", "complex", "--risk", "high", "--evidence", "none"]
    for name, extra in {
        "no_tools": ["--tools", ""], "budget_exhausted": ["--time-seconds", "0"],
        "one_check": ["--time-seconds", "20", "--preference", "direct"],
        "off": ["--mode", "off"], "lite": ["--mode", "lite"],
    }.items():
        result = json.loads(require(command([*invoke, *common, *extra]), name))
        if name in {"off", "lite"}:
            assert result["selected_methods"] == result["verification_plan"] == []
        elif name == "one_check":
            assert result["gate"] == "INCONCLUSIVE" and result["route"] == "gated"
            assert len(result["verification_plan"]) == 1
        else:
            assert result["gate"] == "INCONCLUSIVE" and result["verification_plan"] == []
        receipts[name] = result
    invalid = command([*invoke, *common, "--max-checks", "-1"])
    assert invalid.returncode == 2
    receipts["invalid_budget"] = {"exit_code": invalid.returncode}
    return receipts


def validate_pack(codex, scratch):
    project = scratch / "project"
    project.mkdir()
    require(command(["git", "init", "--quiet"], cwd=project), "initialize synthetic Git project")
    sentinels = {
        "AGENTS.md": b"# Fixture project\nKeep this instruction file intact.\n",
        ".codex/config.toml": b"# Project config sentinel.\n",
        ".agents/skills/unrelated-example/SKILL.md": (
            b"---\nname: unrelated-example\ndescription: fixture\n---\n\nKeep this.\n"
        ),
    }
    for name, content in sentinels.items():
        entry = project / name
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_bytes(content)
    codex_home = scratch / "codex"
    codex_home.mkdir()
    env = isolated_env(scratch, codex_home)
    results = {
        "codex_version": require(command([codex, "--version"], env=env, cwd=project), "Codex version"),
        "ace_version": require(command([sys.executable, str(INSTALLER), "--version"]), "ACE version"),
        "discoveries": {}, "turns": {},
    }
    discoveries = results["discoveries"]
    turns = results["turns"]
    with fixture() as (port, posts):
        settings = codex_home / "config.toml"
        trust = f'\n[projects.{json.dumps(str(project))}]\ntrust_level = "trusted"\n'
        settings.write_text(seeded_config(port) + trust, encoding="utf-8")
        discoveries["baseline"] = discover(codex, project, env)
        assert discoveries["baseline"] == {}
        turns["baseline"] = native_turn(codex, project, env, posts, set())

        assert json.loads(require(manage(project, "install"), "install"))["mode"] == "lite"
        assert manage(project, "install").returncode == 0
        discoveries["lite"] = discover(codex, project, env)
        assert set(discoveries["lite"]) == NAMES and all(
            row["enabled"] and row["scope"] == "repo" for row in discoveries["lite"].values()
        ), discoveries
        turns["lite"] = native_turn(codex, project, env, posts, set())
        turns["lite_explicit"] = native_turn(codex, project, env, posts, set(), "ace-evidence")
        results["selector_cases"] = selector_cases(project)

        owned = project / ".agents/skills/ace-kit/ace-evidence/SKILL.md"
        original = owned.read_bytes()
        owned.write_bytes(original + b"\nlocal addition\n")
        assert manage(project, "uninstall").returncode == 1 and owned.read_bytes().endswith(b"local addition\n")
        owned.write_bytes(original)
        results["uninstall_preserves_local_edits"] = True

        assert json.loads(require(manage(project, "set-mode", "--mode", "adaptive"), "enable routing"))["automatic_routing"]
        discoveries["adaptive"] = discover(codex, project, env)
        assert set(discoveries["adaptive"]) == NAMES
        turns["adaptive"] = native_turn(codex, project, env, posts, {"ace-strategy"})
        assert not json.loads(require(manage(project, "set-mode", "--mode", "lite"), "disable routing"))["automatic_routing"]
        turns["disabled"] = native_turn(codex, project, env, posts, set())
        assert json.loads(require(manage(project, "uninstall"), "uninstall"))["mode"] == "absent"
        assert manage(project, "uninstall").returncode == 0
        discoveries["uninstalled"] = discover(codex, project, env)
        assert discoveries["uninstalled"] == {}

        market = [codex, "plugin", "marketplace"]
        require(command([*market, "add", str(ROOT / "prototype")], env=env, cwd=project), "marketplace add")
        added = json.loads(require(command(
            [codex, "plugin", "add", PLUGIN_ID, "--json"], env=env, cwd=project,
        ), "native plugin install"))
        discoveries["native_plugin"] = discover(codex, project, env)
        assert set(discoveries["native_plugin"]) == NAMES and all(
            row["enabled"] and row["plugin"] == PLUGIN_ID for row in discoveries["native_plugin"].values()
        ), discoveries
        project_config = project / ".codex/config.toml"
        project_config.write_bytes(sentinels[".codex/config.toml"] + (
            f'\n[plugins."{PLUGIN_ID}"]\nenabled = false\n'.encode("utf-8")
        ))
        try:
            discoveries["native_plugin_disabled"] = discover(codex, project, env)
            assert not any(row["enabled"] for row in discoveries["native_plugin_disabled"].values()), discoveries
            turns["native_plugin_disabled"] = native_turn(codex, project, env, posts, set())
        finally:
            project_config.write_bytes(sentinels[".codex/config.toml"])
        discoveries["native_plugin_reenabled"] = discover(codex, project, env)
        assert set(discoveries["native_plugin_reenabled"]) == NAMES
        require(command([codex, "plugin", "remove", PLUGIN_ID, "--json"], env=env, cwd=project), "native plugin remove")
        discoveries["native_plugin_removed"] = discover(codex, project, env)
        assert discoveries["native_plugin_removed"] == {}
        require(command([*market, "remove", "ace-phase0-local"], env=env, cwd=project), "marketplace remove")
        results["native_plugin"] = {key: added[key] for key in ("pluginId", "version")}
        results["loopback_posts"] = len(posts)
        surfaces = {turn["ordered_tool_definitions_sha256"] for turn in turns.values()}
        assert len(surfaces) == 1, "tool definitions changed across the matched fixtures"
        results["loopback_request_body_bytes"] = sum(turn["first_request_bytes"] for turn in turns.values())
        results["scratch_final_bytes"] = sum(path.stat().st_size for path in scratch.rglob("*") if path.is_file())
        assert results["scratch_final_bytes"] <= 32 * 1024 * 1024

    assert all((project / name).read_bytes() == contents for name, contents in sentinels.items())
    results["project_sentinels_unchanged"] = True
    results["fixture_made_real_model_requests"] = 0
    results["measurement_scope"] = "Local stdio and scripted loopback responses. Request bytes are uncompressed bodies. No live usage, quality, cache or bill measurement."
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--codex", default=shutil.which("codex"))
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    if not args.codex:
        parser.error("supply a local Codex executable with --codex")
    started = perf_counter()
    with TemporaryDirectory(prefix=".ace-verification-", dir=ROOT) as temporary:
        evidence = validate_pack(args.codex, Path(temporary))
    evidence["elapsed_seconds"] = round(perf_counter() - started, 3)
    evidence["verification_script_sha256"] = sha256(Path(__file__).read_bytes()).hexdigest()
    packs = ROOT / "prototype"
    evidence["prototype_sha256"] = {
        path.relative_to(packs).as_posix(): sha256(path.read_bytes()).hexdigest()
        for path in sorted(packs.rglob("*")) if path.is_file()
    }
    if args.report:
        args.report.write_text(json.dumps(evidence, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print("PASS: project discovery, routing, 13 selector cases, native plugin lifecycle, protected local edits, zero external model calls.")


if __name__ == "__main__":
    main()
