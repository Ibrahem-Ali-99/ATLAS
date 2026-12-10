# Initial visual audit (pre–Direction B polish)

Captured before the premium polish pass on `feature/engineering-showcase`. See `docs/evidence/showcase-screenshots/` for current renders after cycles 1–2.

## Findings

| Area | Issue | Severity |
|------|--------|----------|
| Landing | Strong copy but weak engineering proof above the fold | Medium |
| Landing | Scenario list felt like documentation, not entry points | Medium |
| Overview | Duplicate industry KPI row added noise in showcase | Medium |
| Navigation | “Workflows” opened empty legacy list; Studio buried | High |
| Studio | No default selection of recorded success workflow | Medium |
| Assistant | Example prompts visually flat vs flagship expectation | Low |
| Marketing | Single radial gradient; limited depth | Low |
| A11y | Activity grid used `role=row` without cells (axe critical) | High |
| A11y | Command palette / org switcher label mismatches | Medium |
| Security copy | Studio scenario text implied “recovery” after rejection | High |

## Inspection method

- Static export served at `/ATLAS` (Playwright `webServer` + `capture-screenshots.mjs`)
- Desktop 1280×800 and iPhone 13 viewports
- Not source-only: screenshots drive iteration notes above