---
name: goal
description: Work toward a coding outcome by repeatedly implementing, testing, and fixing until the agreed acceptance checks pass or a concrete blocker remains.
---

Use the user's goal and constraints to define a short checklist of observable acceptance criteria. Carry forward an approved plan and any verification it already specifies. Infer routine, reversible details from the repository. Ask one focused question if a material decision prevents progress.

In Plan mode, stay read-only. Outline the smallest viable changes and the checks that would prove each outcome. In Build mode:

1. Inspect the relevant code, existing changes, and tests. Reproduce a reported bug when feasible. Start with the smallest change that addresses an unmet criterion.
2. Run the closest check through the normal entry point. Use its actual output to diagnose a failure, make a targeted fix, and rerun the failing check. Once it passes, run the relevant broader regression checks. For behavior that needs a browser, device, or service, verify it there when available within scope.
3. Repeat while an unmet criterion has a concrete in-scope next step. After two attempts on the same unchanged failure, change the diagnostic or implementation approach before trying again. Preserve user edits and previously passing behavior. Keep required checks intact.
4. Finish when every required criterion has observed evidence, or when progress requires missing input, approval, an unavailable dependency, or a scope change. Complete independent checks before reporting a blocker. Respect cancellation, time limits, and existing authorization. A goal grants no additional permissions for external actions.

Report the outcome against the checklist, with the commands or interactions actually performed and their results. Mark skipped or unavailable checks as unverified. If blocked or interrupted, give the exact failure or missing prerequisite and the next safe step for resuming.

In a single-repository OmniDev Build, Bridge separately reruns its detected verifier and may hand back a failure for repair. Treat the failure as additional evidence and keep the original acceptance criteria, including any checks outside the Bridge verifier.
