# Convertible Bond Clause Warning

Single-bond clause-to-event mapping, gap detection, and trigger-risk verification. Not portfolio research, and not a generic chat wrapper.

## Stage

Stage C is implemented: deterministic price thresholds, trading-day counts, remaining maturity, clause pools, missing-clause candidates, verification-risk candidates, six read-only tools, and a tool-then-final agent protocol. A runtime OpenAI-compatible model selects clause mappings, gaps, and verification items, then supplies priority, reasoning, checks, and next actions. A user must explicitly confirm before the sheet is stored idempotently and exported as JSON/Markdown. CLI and Web can both accept a task, execute it, and return a result; missing configuration, transport failures, invalid output, and tampered plans fail explicitly instead of creating a formal sheet.

The multi-page UI, BYOK settings, synthetic HTTP self-check, and 85-point batch self-check are documented in `docs/PAGES.md` and `docs/SELF_CHECK.md`. This repository is a batch deliverable awaiting unified review; it is not an L3 acceptance result.

## Core model task

> Map announcement clauses to trigger events, identify missing clauses and trigger risks that need verification.

Formal artifact: Clause Event Warning Sheet (JSON/Markdown).

The model selects from rule-generated issues, maps clauses from each issue's `clause_pool`, identifies gaps and verification risks, and explains next actions. Thresholds, trading-day counts, maturity days, required clause elements, and candidate issues are computed by code and cannot be changed by the model.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m convertible_alert intake --input examples/convertible-alert-case.json --out facts.json
python -m convertible_alert warn --input examples/convertible-alert-case.json --out warning.json
python -m convertible_alert confirm --review warning.json --out-dir artifacts
uvicorn convertible_alert.iface.web:app --reload
```

Configure `LLM_BASE_URL`, `LLM_MODEL`, optional `LLM_API_KEY`/`LLM_TIMEOUT` before calling the model. The endpoint must implement OpenAI-compatible `POST /chat/completions`.

## Failure semantics

- Missing model configuration: CLI exit 3, Web HTTP 503; no formal object.
- Endpoint non-2xx or unreachable: explicit failure; input and hard facts are kept.
- Invalid JSON, unknown issue, clause outside the pool, clause supplied for gap/risk, unknown source/evidence, source-evidence mismatch, uncovered user focus, or unsupported number: rejected and not saved.
- Modified model output or hard facts before confirmation: rejected; duplicate confirmation for the same `(case_id, input_sha256)` takes effect once.

## Boundaries

Synthetic fixtures are not real issuers, live market data, or exchange rules. Formal use requires the official prospectus, applicable exchange rules, a dated source, and professional review. This tool is not investment, trading, or legal advice.

## Author

Nathaniel Brooks · GitHub @wushiyi105-jpg · MiltonWouters@outlook.com
