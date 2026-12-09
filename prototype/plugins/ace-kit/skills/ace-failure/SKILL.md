---
name: ace-failure
description: Diagnose a failed acceptance check, interrupted task, unknown side effect, or repeated error. Use to preserve evidence and choose a bounded recovery action.
---

# Recover from failure

Save the first failure's exact observable symptom, operation identity, input or snapshot, and whether it occurred in execution, transport, environment, or checking. Treat the category as provisional.

1. Reproduce the smallest failing behavior. Test a plausible alternative explanation with an observation that distinguishes it. If a checker was wrong, retain the earlier score and identify the corrected validation scope.
2. Query an in-flight or unknown side effect by its existing identity where possible. For an isolated stateful workflow, test an interruption between action and receipt and check for duplicate effects on retry. Require a supported idempotency or precondition before repeating a side effect.
3. Make the smallest justified repair, then rerun the original failing condition and an unaffected control. Record new evidence, remaining uncertainty, and the final state.
4. Continue when there is a concrete, authorized, bounded next change. Stop the attempt at repeated no-progress, exhausted limits, unknown irreversible effects, or an uncovered permission boundary. Preserve the current validated artifact and pending operation identity for handoff.
