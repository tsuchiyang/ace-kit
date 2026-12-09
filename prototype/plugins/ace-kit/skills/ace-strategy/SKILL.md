---
name: ace-strategy
description: Choose the smallest sufficient engineering workflow for an explicit ACE request or a task with meaningful scope, execution risk, conflicting evidence, or costly verification.
---

# Choose an engineering strategy

1. Read the user's deliverable, constraints, and authorization. Classify by affected entry points, reversibility, unresolved dependencies, and available evidence. Routine reversible edits take the direct path. A requested opt-out takes precedence. Avoid matching on a single word.
2. If Python 3 is available, invoke `scripts/select.py` from this Skill's directory with task features. Run `--help` when the flags are unclear. Pass facts and limits only; keep the task transcript and raw artifacts out of the arguments. Omitting optional reviewer access keeps additional model requests at zero.
3. Without Python, use direct execution plus one relevant check for a small low-risk task. For a bounded change, trace the affected entry point and use an independent check. For a high-risk change or a complex architecture task, freeze the baseline and use phase gates, differential evidence, and a review pass. Research starts with the least expensive observation that distinguishes the hypotheses. Keep recovery and distillation scoped to their trigger.
4. When a route selects a workflow, read that sibling's `SKILL.md` within the same ACE skills directory if it is available. Otherwise use the verification plan returned by the selector. Execute under the task's existing permissions and budget. Explicit only Skills may also be invoked directly by the user.
5. For substantive decisions, report the methods used, why they applied, the evidence obtained, and any verification left open. A proposed method counts as used only after its steps were applied. For direct tasks, the normal change and check summary is sufficient.

Offer the smallest available verification when time is tight. For a high-risk gate without its required evidence, record INCONCLUSIVE and stop the gated transition. Council and HWC can be evaluated separately when requested; this workflow launches neither.
