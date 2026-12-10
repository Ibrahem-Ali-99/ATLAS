# Accessibility scan exceptions (showcase)

Axe runs with **all rules enabled**, including `color-contrast`. CI fails on **critical** and **serious** violations only.

## Documented moderate findings (not CI-blocking)

| Rule | Where | Rationale |
|------|--------|-----------|
| `landmark-unique` | Automation Studio (React Flow canvas) | xyflow renders auxiliary controls that register as a second navigation landmark beside the primary sidebar. Does not block keyboard use of the editor. |

No rules are disabled in Playwright axe configuration.