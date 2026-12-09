---
name: ace-phase-gate
description: Plan and assess a multi-stage engineering change with explicit entry evidence, bounded execution, verification, and release decisions. Use for risky migrations or complex changes.
---

# Plan and assess a phase gate

For a small reversible change, use one acceptance condition and the smallest check that proves it. For broader work, choose the necessary stages from discovery, design, implementation, verification, review, and release.

- Trace a normal entry point to the side effect or durable state. Identify who owns data, permission checks, retries, and final acceptance. Preserve the existing owner where a narrow adaptation suffices.
- For every stage you use, record the entry prerequisite, output and evidence, allowed time or resources, owner, and stop condition. Keep the target and authorized operations visible when handing off.
- Before a migration, freeze the relevant configuration, inputs, old route, and checks. Compare the two routes on the same initial state, including a failure or rollback path when its consequence matters. List deliberate behavior changes.
- GO requires the stated evidence at the tested scope. NO-GO requires a demonstrated unmet gate condition. INCONCLUSIVE reflects missing or ambiguous evidence. Record assumptions and fault cases separately. Treat release and external operations according to the user's authorization.
