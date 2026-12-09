#!/usr/bin/env python3
"""Select an ACE workflow using only the supplied task features."""

import argparse
import json

KINDS = ("bug", "feature", "architecture", "recovery", "review", "research", "distill", "other")
TOOLS = {"source", "tests", "diff", "reviewer"}


def nonnegative(value):
    number = int(value)
    if number < 0:
        raise argparse.ArgumentTypeError("expected a non-negative number")
    return number


def tool_set(value):
    names = set(value.split(",")) if value else set()
    if names - TOOLS:
        raise argparse.ArgumentTypeError(f"expected a comma-separated subset of {', '.join(sorted(TOOLS))}")
    return names


def select(args):
    expected_cost = {
        "selector_model_requests": 0,
        "selector_network_requests": 0,
        "planned_checks": 0,
        "max_checks": args.max_checks,
        "remaining_seconds": args.time_seconds,
        "remaining_input_tokens": args.input_tokens,
        "extra_model_request_allowance": args.extra_model_requests,
        "note": "Planning limits only. Codex execution and external usage require separate measurement.",
    }
    decision = {
        "route": args.mode,
        "selected_methods": [],
        "reason": [],
        "expected_cost": expected_cost,
        "stop_conditions": ["User scope or permission reached", "Required evidence obtained, or the next check exceeds the available budget"],
        "verification_plan": [],
        "gate": "NOT_STARTED",
    }
    if args.mode != "adaptive":
        decision["reason"] = ["Project routing is disabled; explicitly invoked skills are separate."]
        return decision

    methods = decision["selected_methods"]
    reasons = decision["reason"]
    plan = decision["verification_plan"]
    gated = args.risk == "high" or (args.kind == "architecture" and args.complexity == "complex")
    specialized = args.kind in ("recovery", "review", "research", "distill")
    direct = (
        args.risk == "low"
        and not gated
        and not specialized
        and args.complexity != "complex"
        and (
            args.preference == "direct"
            or (args.complexity == "small" and args.preference != "thorough")
        )
    )
    decision["route"] = "gated" if gated else "direct" if direct else "bounded"
    if direct:
        methods.append("direct-execution")
        reasons.append("The change is low-risk and small or the user prefers a direct approach.")
    elif gated:
        methods.extend(("ace-phase-gate", "ace-evidence", "ace-review"))
        reasons.append("High risk or complex architecture requires evidence before a gated transition.")
        decision["stop_conditions"].append("Required evidence is missing or the independent review found an unresolved problem")
    else:
        methods.append("ace-evidence")
        reasons.append("Use a bounded claim-to-evidence pass to cover the task contract.")

    for kind, method, reason in (
        ("recovery", "ace-failure", "A failure or interrupted action needs a bounded recovery decision."),
        ("review", "ace-review", "The user requested review of the outcome."),
        ("distill", "ace-distill", "Distillation requires explicit intent and a validation record."),
    ):
        if args.kind == kind:
            if method not in methods:
                methods.append(method)
            reasons.append(reason)

    if args.kind == "research":
        reasons.append("Compare plausible explanations with the least expensive distinguishing observation.")
    if args.evidence == "none":
        reasons.append("Current evidence is absent. Begin with source discovery where possible.")
    elif args.evidence == "partial":
        reasons.append("Existing evidence needs a check against the current artifact.")

    if "source" in args.tools and (not direct or "tests" not in args.tools):
        plan.append("Bind the acceptance condition to current source, artifact identity, and a normal entry point.")
    if "tests" in args.tools:
        plan.append("Run the smallest independent test or oracle for the acceptance condition.")
    if gated and "diff" in args.tools:
        plan.append("Compare the frozen and candidate paths from the same state.")
    if gated and args.kind in ("architecture", "recovery") and "tests" in args.tools:
        plan.append("Exercise one relevant fault or rollback condition if the fixture is isolated.")
    if "ace-review" in methods and "reviewer" in args.tools and args.extra_model_requests:
        plan.append("Use one already authorized independent reviewer pass if the execution limit permits it.")
    elif "ace-review" in methods:
        reasons.append("A second reviewer is unavailable within the stated resources; use an independent oracle when possible.")
    if args.kind == "research" and plan:
        plan[0] = "Choose the least expensive available observation that could rule out one competing explanation."

    exhausted = args.time_seconds == 0 or args.input_tokens == 0
    tight = (args.time_seconds is not None and args.time_seconds < 60) or (
        args.input_tokens is not None and args.input_tokens < 1024
    )
    limit = min(args.max_checks, 1) if direct or tight else args.max_checks
    if tight and not exhausted:
        reasons.append("Use one initial check under the short budget and reassess before the next.")
    del plan[0 if exhausted else limit:]
    expected_cost["planned_checks"] = len(plan)
    if not plan or (gated and (args.evidence == "none" or "tests" not in args.tools)):
        decision["gate"] = "INCONCLUSIVE"
    if exhausted or not plan:
        reasons.append("No verification action fits the stated resources or tools.")
    return decision


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mode", choices=("adaptive", "lite", "off"), default="adaptive")
    parser.add_argument("--kind", choices=KINDS, required=True)
    parser.add_argument("--complexity", choices=("small", "medium", "complex"), required=True)
    parser.add_argument("--risk", choices=("low", "medium", "high"), required=True)
    parser.add_argument("--evidence", choices=("none", "partial", "ready"), required=True)
    parser.add_argument("--tools", type=tool_set, default="source,tests")
    parser.add_argument("--preference", choices=("direct", "balanced", "thorough"), default="balanced")
    parser.add_argument("--max-checks", type=nonnegative, default=4)
    parser.add_argument("--time-seconds", type=nonnegative, help="remaining wall-clock budget")
    parser.add_argument("--input-tokens", type=nonnegative, help="remaining input token budget, if known")
    parser.add_argument("--extra-model-requests", type=nonnegative, default=0)
    args = parser.parse_args()
    print(json.dumps(select(args), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
