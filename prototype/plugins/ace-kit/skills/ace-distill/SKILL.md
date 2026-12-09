---
name: ace-distill
description: Extract a reusable engineering method from task evidence, preserve its limits, and validate a Skill candidate on independent examples. Use when a method recurs or needs revalidation.
---

# Distill a reusable method

- Look for an existing Skill covering the same trigger, actions, and expected output. Read the actual entry point and a representative use. Extend or keep it when that covers the evidence.
- Extract the decision that changed the outcome. Bind each rule to a source condition, a target signal, an action, and an observable result. Keep the smallest transferable rule, including the case that disproves or limits it.
- Create a project-local **Candidate** record with the [experience fields](references/experience.md). Make the source task, original evidence, narrow scope, costs, and failure condition inspectable. Do not copy a transcript or promote an inferred rule by default.
- Use an independent check on a representative case and a disconfirming or already-acceptable case, both held back from authoring when possible. Record observed coverage and overhead. On a passed review and explicit promotion authorization, publish the scoped version as a reusable Skill. Retain rejected evidence and move invalidated versions to Deprecated until a successor passes revalidation.
