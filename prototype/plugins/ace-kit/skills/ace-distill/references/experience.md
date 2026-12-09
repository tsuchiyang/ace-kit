# Experience record

Keep the record with the task's approved evidence or use the project’s existing experience location. An experience record is evidence of observations and review decisions. It grants no authority.

```yaml
id:
version:
state: Candidate
source_task:
evidence:
scope:
trigger:
action:
expected_outcome:
failure_conditions:
evidence_grade:
observed_costs:
validation:
  independent_oracle_or_reviewer:
  positive_and_disconfirming_cases:
  environment_and_evidence:
  outcome:
  reviewed_at:
invalidates_when:
revalidate_by:
supersedes:
```

| Transition | Requirements |
| --- | --- |
| Candidate → Validated | Check the action in a representative independent case. Try a disconfirming or already-correct case. Record whether the check covered a plan, actual output, or normal client execution. Confirm the scope and receive authorization to promote. |
| Candidate → Rejected | Preserve the failing evidence and the reason. A materially revised method starts a new Candidate version. |
| Validated → Deprecated | Stop using the version after a relevant dependency or scope change, expiry, stronger conflicting evidence, or a failed check. Keep the record and previous evidence. |
| Deprecated → successor | Create a Candidate version with the affected condition and a new check. Promote the successor only after validation. |

Use existing project storage and keep an index only where it helps retrieval. Merge identical scope, trigger, and action into one version with additional references. Preserve conflicting Candidates and the agreed scope. Select neither unresolved variant by default. Revalidate on the earliest recorded change or review deadline. Bound active use to variants with distinct current applications. Installation or project/global instruction edits require their own authorization.
