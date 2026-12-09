# 转债预警

专注单品种条款工程，非组合投研. This repository is an independent task tool for the "金融/投资" domain, not a generic chat wrapper.

## Stage

Stage A: original repository skeleton. The runtime model path is not implemented yet. The CLI and Web entry points currently validate input, summarize deterministic facts, and emit a `model_pending` draft only. Stage B will add the real model call, confirmation, persistence, and export.

## Core model task

> 把公告条款映射到触发事件，识别待补条款和需核实的触发风险

Formal artifact: 条款事件预警单

The model performs semantic judgement, evidence selection, attribution, routing, or generation. Amounts, ratios, thresholds, and eligibility are computed by code first and cannot be rewritten by the model. Missing model configuration, timeouts, invalid output, and unknown references keep an explicit failure state; they never fabricate success.

## Quick start

```bash
python -m venv .venv
. .venv/bin/activate
pip install -e ".[dev]"
python -m kezhuanzhai intake --input examples/kezhuanzhai-case.json --out draft.json
uvicorn kezhuanzhai.iface.web:app --reload
```

## Author

Luo Zhizhi · GitHub @wushiyi105-jpg · 15071889700
