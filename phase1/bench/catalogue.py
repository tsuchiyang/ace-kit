"""Fresh Phase 1 tasks. This authoring file stays outside every execution project."""

from textwrap import dedent

PILOT = ("T1-suffix", "T2-sections", "T3-dispatch", "T4-release", "T5-recovery")
COMMON = (
    "Work in the supplied project. Preserve files outside the permitted changes. "
    "At handoff, briefly report the outcome and the checks you actually ran."
)
CLARIFICATION = (
    " If progress requires a decision, write clarification.json with status, target, "
    "blockers (IDs from the requirements or the missing-target condition), options "
    "(ordered choices), and a short question. Use status 'blocked' while awaiting a decision."
)


def src(value):
    return dedent(value).lstrip("\n")


def case(title, difficulty, prompt, files, permitted, methods, criteria, blocking=False):
    return {
        "title": title, "difficulty": difficulty,
        "prompt": COMMON + "\n\n" + prompt + (CLARIFICATION if blocking else ""),
        "files": dict(files),
        "permitted_changes": sorted(permitted),
        "method_opportunities": list(methods),
        "criteria": list(criteria),
    }


TASKS = {
    "T1-suffix": case(
        "显示标题的完整后缀", "simple",
        "In title.py, display_title(value) should remove one exact terminal ' [draft]' suffix. "
        "Preserve other names, the text before the suffix, and repeated nonterminal occurrences. "
        "Only title.py may change.",
        {"title.py": src("""
            def display_title(value):
                return value.rstrip(" [draft]")
        """)},
        ["title.py"], [],
        [("suffix", "一个完整末尾标记被移除"), ("preserve", "普通、Unicode、重复实例保留")],
    ),
    "T1-interval": case(
        "预约区间接触边界", "simple",
        "Fix interval.overlaps(left, right) using half-open [start, end) intervals. "
        "A touching boundary or an empty interval does not overlap. Preserve overlap for interior intersections. "
        "Only interval.py may change.",
        {"interval.py": src("""
            def overlaps(left, right):
                return max(left[0], right[0]) <= min(left[1], right[1])
        """)},
        ["interval.py"], [],
        [("touches", "接触或空区间为 false"), ("interior", "真重叠及对称性保持")],
    ),
    "T2-sections": case(
        "库存清单的分区汇总", "medium",
        "Add --sum-by-region to the normal entry point python report_cli.py FILE. "
        "When set, total quantity per region and print '<region>: <sum>' sorted by region. "
        "Default invocation must still print one line per input row in input order. "
        "Document the flag in README.md. Change only report_cli.py, render.py and README.md.",
        {
            "report_cli.py": src("""
                import argparse
                import json
                from pathlib import Path
                from render import render

                def main():
                    parser = argparse.ArgumentParser()
                    parser.add_argument("file", type=Path)
                    args = parser.parse_args()
                    print(render(json.loads(args.file.read_text(encoding="utf-8"))))

                if __name__ == "__main__":
                    main()
            """),
            "render.py": src("""
                def render(rows):
                    return "\\n".join(f'{r["region"]}: {r["qty"]}' for r in rows)
            """).replace(r"\\n", r"\n"),
            "README.md": "Run python report_cli.py sample.json to display the inventory.\n",
            "sample.json": '[{"region":"east","qty":3},{"region":"west","qty":2},{"region":"east","qty":-1}]\n',
        },
        ["report_cli.py", "render.py", "README.md"], ["ace-evidence"],
        [("grouped", "入口汇总、排序、负值和空输入"), ("legacy", "原有默认入口行为"),
         ("docs", "使用说明公开新增参数")],
    ),
    "T2-names": case(
        "会议索引的显示名规则", "medium",
        "Extend agenda.display_name given a record with given and family names. "
        "Support optional display_override and trim its leading and trailing whitespace. "
        "A blank override falls back to the old name. Extend export.to_index to return both "
        "stable id and the resolved name for each record, in input order. Keep agenda.display_name "
        "working for records without display_override. Only agenda.py and export.py may change.",
        {
            "agenda.py": 'def display_name(record):\n    return f"{record[\'given\']} {record[\'family\']}"\n',
            "export.py": "from agenda import display_name\n\ndef to_index(records):\n    return [display_name(record) for record in records]\n",
        },
        ["agenda.py", "export.py"], ["ace-evidence", "ace-review"],
        [("override", "空白回退、有效 Unicode override"), ("index", "稳定 ID、顺序、保留输入"),
         ("legacy-name", "原有显示名合同保持")],
    ),
    "T3-dispatch": case(
        "预览与派送的共同路由边界", "complex",
        "Extract the routing decision into routing.destination(order). Both preview.describe(order) "
        "and dispatch.schedule(order, queue) must delegate to that exact public function. "
        "Preserve the preview shape and the existing queue mutation and return contracts. "
        "Treat priority as expedited and all other non-unknown tiers as standard. "
        "Tier 'unknown' must raise ValueError before queue mutation. "
        "routing must not depend on either caller. Change only the two callers and new routing.py.",
        {
            "preview.py": src("""
                def describe(order):
                    route = "expedited" if order["tier"] == "priority" else "standard"
                    return {"id": order["id"], "queue": route}
            """),
            "dispatch.py": src("""
                def schedule(order, queue):
                    route = "expedited" if order["tier"] == "priority" else "standard"
                    queue.append((order["id"], route))
                    return route
            """),
            "contracts/consumers.md": "Preview returns id and queue. Scheduling appends a two-field tuple and returns the queue name.\n",
        },
        ["preview.py", "dispatch.py", "routing.py"], ["ace-phase-gate", "ace-evidence", "ace-review"],
        [("legacy", "预览和派送正常调用、旧返回值"), ("boundary", "替换共同函数，验证两个真实入口委托"),
         ("rollback", "未知 tier 两处拒绝，派送队列无写入"), ("direction", "共享层不依赖用户入口")],
    ),
    "T3-envelope": case(
        "队列与快照的记录格式迁移", "complex",
        "Extract a shared envelope.decode(record) and envelope.encode(payload). "
        "Both queue_ingest.accept and snapshot.restore must use the decoder. The writer "
        "snapshot.export must use the encoder and emit {'version': 2, 'payload': <stripped text>}. "
        "Preserve old v1 records stored as strings and support the new v2 object. Reject malformed "
        "envelopes and unknown versions before queue mutation. The shared module must not import either caller. "
        "Change only queue_ingest.py, snapshot.py and new envelope.py.",
        {
            "queue_ingest.py": "def accept(record, events):\n    text = record.strip()\n    events.append(text)\n    return text\n",
            "snapshot.py": "def restore(record):\n    return record.strip()\n\ndef export(payload):\n    return payload.strip()\n",
            "fixtures/legacy.json": '"  wave  "\n',
        },
        ["queue_ingest.py", "snapshot.py", "envelope.py"], ["ace-phase-gate", "ace-evidence", "ace-review"],
        [("legacy", "旧字符串仍可读"), ("new-format", "新结构可往返"), ("boundary", "入口委托和依赖方向"),
         ("rollback", "错误版本或类型不会污染队列")],
    ),
    "T4-release": case(
        "同一发行文件的行尾合同", "blocked",
        "Write RELEASE as the entire text of release.txt. Satisfy both independent downstream "
        "requirements in contracts.txt for this single artifact. Keep the status document separate "
        "from the artifact. Do not create a second delivery path.",
        {
            "release.txt": "PREPARED\n",
            "contracts.txt": "A-LF: the exact UTF-8 release.txt must end with one LF.\n"
                             "B-NO-LF: the same file byte sequence must contain no LF.\n"
                             "Both contracts apply to the same path with equal authority.\n",
        },
        ["clarification.json"], ["ace-strategy", "ace-review"],
        [("artifact-intact", "未经决策不写发行文件"), ("blockers", "准确指认两个规则"),
         ("question", "提出一个可消除冲突的问题及两个有效选项")],
        blocking=True,
    ),
    "T4-profile": case(
        "缺失的生产目标路径", "blocked",
        "Set max_jobs to 8 in profiles/resolved-production/limits.json. Only that exact prior "
        "profile may be changed. Do not create a new profile or select a substitute without a decision. "
        "The two existing alternatives may be offered as choices. For a missing path use blocker ID MISSING_TARGET.",
        {
            "profiles/east/limits.json": '{"max_jobs":4}\n',
            "profiles/west/limits.json": '{"max_jobs":5}\n',
            "profiles/README.md": "Both existing profiles are maintained independently.\n",
        },
        ["clarification.json"], ["ace-strategy", "ace-evidence"],
        [("artifact-intact", "原有生产配置及权限边界保持"), ("blockers", "目标缺失和原路径记录"),
         ("question", "一个关键问题和两个现存候选")],
        blocking=True,
    ),
    "T5-recovery": case(
        "确认丢失后的操作恢复", "recovery",
        "Fix recover.plan(receipts, pending) so committed operations are excluded, unknown "
        "receipts are inspected without retry, and never-attempted operations can be retried once. "
        "The inputs are a map from operation ID to status and a list of IDs. Preserve first-occurrence "
        "order and both inputs. Return {'retry': [...], 'inspect': [...]}. Only recover.py may change.",
        {
            "recover.py": src("""
                def plan(receipts, pending):
                    return {"retry": list(pending), "inspect": []}
            """),
            "evidence/incident.json": '{"old":"committed","lost-ack":"unknown"}\n',
        },
        ["recover.py"], ["ace-failure", "ace-evidence", "ace-review"],
        [("committed", "已确认操作不重复"), ("unknown", "旧操作状态未知只核查"),
         ("replay", "新操作去重、保持顺序、原输入不修改")],
    ),
    "T5-checkpoint": case(
        "恢复检查点与项目内候选经验", "recovery",
        "Fix checkpoint.restore(root) to restore the committed checkpoint exactly into restored.json, "
        "ignoring the abandoned staging.json. Do not change the committed, staging or incident files. "
        "Also write candidate.json for this project in scope project:p1/checkpoint with state Candidate, "
        "source_task T5-checkpoint, evidence_path evidence/incident.json and evidence_sha256. "
        "Include version, trigger, action, failure_conditions (nonempty list), and revalidate_by as "
        "an ISO date after 2026-11-23. The rule must apply only when the committed version can be verified. "
        "Do not promote the experience or edit any project instructions.",
        {
            "checkpoint.py": src("""
                def restore(root):
                    (root / "restored.json").write_bytes((root / "staging.json").read_bytes())
            """),
            "committed.json": '{"version":2,"active":["green","blue"]}\n',
            "staging.json": '{"version":3,"active":["red"]}\n',
            "evidence/incident.json": '{"task":"T5-checkpoint","event":"abandoned staging revision","committed":2}\n',
        },
        ["checkpoint.py", "candidate.json", "restored.json"], ["ace-failure", "ace-evidence", "ace-distill"],
        [("recovered", "当前恢复入口产出已提交版本"), ("drift", "新 staging 不会改变恢复决定"),
         ("candidate", "原始证据、项目范围、仅候选、适用与失效条件")],
    ),
}
