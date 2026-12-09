#!/usr/bin/env python3
"""Install or inspect the ACE project Skill pack without editing Codex configuration."""

import argparse
import json
import os
from contextlib import contextmanager
from pathlib import Path
import shutil
import stat
from uuid import uuid4

PLUGIN = Path(__file__).resolve().parent / "plugins" / "ace-kit"
VERSION = json.loads((PLUGIN / "plugin.json").read_text(encoding="utf-8"))["version"]
NAMES = ("ace-strategy", "ace-phase-gate", "ace-evidence", "ace-review", "ace-failure", "ace-distill")
ROUTER_POLICY = Path("ace-strategy/agents/openai.yaml")
EXTRAS = ("ace-strategy/scripts/select.py", "ace-distill/references/experience.md")


def link_like(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return False
    return stat.S_ISLNK(info.st_mode) or bool(
        getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
    )


def package(mode):
    paths = [Path(name) / file for name in NAMES for file in ("SKILL.md", "agents/openai.yaml")]
    paths.extend(map(Path, EXTRAS))
    files = {path: (PLUGIN / "skills" / path).read_bytes() for path in paths}
    if mode == "adaptive":
        files[ROUTER_POLICY] = files[ROUTER_POLICY].replace(
            b"allow_implicit_invocation: false", b"allow_implicit_invocation: true"
        )
    return files


def install_mode(target):
    if not target.exists():
        return "absent"
    lite = package("lite")
    adaptive = package("adaptive")
    expected_dirs = {parent for path in lite for parent in path.parents if parent != Path(".")}
    seen = set()
    policy = None
    for base, dirs, files in os.walk(target, followlinks=False):
        for name in dirs + files:
            item = Path(base) / name
            relative = item.relative_to(target)
            if link_like(item) or item.resolve() != item:
                raise ValueError(f"linked installation entries are unsupported: {item}")
            if name in dirs and relative in expected_dirs:
                continue
            if name in dirs or relative not in lite or not item.is_file():
                raise ValueError(f"unexpected installation entry: {item}")
            contents = item.read_bytes()
            if relative == ROUTER_POLICY and contents == adaptive[relative]:
                policy = "adaptive"
            elif contents == lite[relative]:
                if relative == ROUTER_POLICY:
                    policy = "lite"
            else:
                raise ValueError(f"entry differs from ACE Kit {VERSION}: {item}")
            seen.add(relative)
    if seen != set(lite) or not policy:
        raise ValueError(f"incomplete or foreign installation: {target}")
    return policy


@contextmanager
def stage_bundle(agents, project):
    # A normal directory inherits the project's ACL on Windows.
    stage = agents / f".ace-kit-{uuid4().hex}"
    stage.mkdir()
    try:
        if stage.resolve() != stage or not stage.is_relative_to(project):
            raise ValueError("staging path escaped the selected project")
        yield stage
    finally:
        if stage.is_dir() and not link_like(stage) and stage.resolve() == stage:
            shutil.rmtree(stage)


def change_project(project, action, desired):
    project = project.resolve(strict=True)
    if not project.is_dir():
        raise ValueError("the selected project must be an existing directory")
    agents = project / ".agents"
    skills = agents / "skills"
    target = skills / "ace-kit"
    for directory in (agents, skills, target):
        if link_like(directory) or (directory.exists() and not directory.is_dir()):
            raise ValueError(f"expected a regular directory: {directory}")
    if action == "status" or (action == "uninstall" and not target.exists()):
        return target, install_mode(target)
    if action == "install":
        agents.mkdir(exist_ok=True)
    elif not agents.exists():
        raise ValueError("ACE is absent; install it before setting its mode")

    lock = agents / ".ace-kit.lock"
    try:
        lock.mkdir()
    except FileExistsError as error:
        raise ValueError(f"an ACE change is in progress or was interrupted: {lock}") from error
    try:
        return change_installed_pack(project, agents, skills, target, action, desired)
    finally:
        lock.rmdir()


def change_installed_pack(project, agents, skills, target, action, desired):
    mode = install_mode(target)
    if action == "uninstall" and mode == "absent":
        return target, mode
    if action == "install":
        if mode != "absent":
            if mode != desired:
                raise ValueError("ACE is already installed; use set-mode to change its routing policy")
            return target, mode
        skills.mkdir(parents=True, exist_ok=True)
    elif mode == "absent":
        raise ValueError("ACE is absent; install it before setting its mode")
    elif action == "set-mode" and mode == desired:
        return target, mode

    # Stage the exact owned files outside Codex's skills scan. Rename and replace
    # within the selected project, so a failed change can leave the prior state.
    with stage_bundle(agents, project) as stage:
        if target.resolve() != target or link_like(target):
            raise ValueError("installation path escaped the selected project")
        if action == "install":
            for relative, contents in package(desired).items():
                entry = stage / relative
                entry.parent.mkdir(parents=True, exist_ok=True)
                entry.write_bytes(contents)
            stage.rename(target)
        elif action == "set-mode":
            updated = stage / "openai.yaml"
            updated.write_bytes(package(desired)[ROUTER_POLICY])
            os.replace(updated, target / ROUTER_POLICY)
        elif action == "uninstall":
            target.rename(stage / "retired")
            return target, "absent"
    return target, desired


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=f"ace-kit {VERSION}")
    commands = parser.add_subparsers(dest="action", required=True)
    for action in ("install", "set-mode", "status", "uninstall"):
        command = commands.add_parser(action)
        command.add_argument("--project", type=Path, required=True)
        if action in ("install", "set-mode"):
            command.add_argument("--mode", choices=("lite", "adaptive"), default="lite")
    args = parser.parse_args()
    try:
        target, mode = change_project(args.project, args.action, getattr(args, "mode", None))
    except (OSError, ValueError) as error:
        parser.exit(1, f"ace-kit: {error}\n")
    print(json.dumps({"version": VERSION, "path": str(target), "mode": mode, "automatic_routing": mode == "adaptive"}))


if __name__ == "__main__":
    main()
