# Recruiting Pipeline Agent — AEP Demo

An HR recruiting pipeline demo that triggers all AEP action-item rules across three candidate scenarios.

## What it demonstrates

| Agent class | Feature tag | Agent tag | Rule triggered |
|---|---|---|---|
| `RoleProfileAgent` | `job-scoping` | `requirements-builder` | `prompt_compress` |
| `ResumeScreenAgent` | `resume-screening` | `cv-parser` | `model_downgrade` |
| `SkillAssessmentAgent` | `skill-matching` | `competency-grader` | `model_downgrade` |
| `CandidateFAQAgent` | `candidate-faq` | `recruiter-bot` | `enable_cache` |
| `InterviewPackAgent` | `interview-prep` | `question-generator` | `batch_candidate` |
| `ComplianceScreenAgent` | `legal-compliance` | `eeoc-checker` | `batch_candidate` + `governance_gap` |
| `CompensationBenchmarkAgent` | `comp-benchmarking` | `pay-analyst` | `runaway_risk` |
| `HiringDecisionAgent` | `hiring-summary` | `offer-drafter` | normal (fully attributed) |
| `_untagged_background_check` | — | — | `untagged_spend` |
| `_untagged_reference_pull` | — | — | `untagged_spend` |

## User segments

- `campus-hire` — 1 compensation benchmark pass
- `experienced-hire` — 2 passes
- `executive-hire` — 4 passes → tail risk trigger

## Usage

```bash
cd examples/recruiting-pipeline-agent-openai
uv run python run_demo.py
```

Set `RULE_EVAL_INTERVAL_SECONDS=30` in your environment to trigger action items quickly after the demo completes.
