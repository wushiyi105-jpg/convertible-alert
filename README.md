# 转债预警

做「单品种公告条款到触发事件」的映射、缺口识别和风险核实，不做组合投研。本仓从「金融/投资」场景的独立任务出发，不做通用聊天壳。

## 当前阶段

阶段 C 已实现：在原有「规则先算、模型选择」的基础上，新增 6 个只读工具与「先查后定」规划协议——运行时模型每轮只能调用一个工具或输出最终预警单，输出 final 前必须至少成功调用一次工具，最多 5 步；每步观测与最终输出都有 SHA 可审计。条款映射、缺口判断、核实说明与预警单生成仍由同一模型在一次任务中完成，用户显式确认后幂等保存并导出 JSON/Markdown。CLI 与 Web 都能独立接任务、执行并返回结果；未配置模型、超时、非法输出、未知工具/参数或先 final 后查时显式失败，不伪造成功。

多页 UI（落地/工作台/预警单库/详情/模型对照/BYOK 设置/帮助）、BYOK 加密存储与掩码、合成 HTTP 自检与 85 分评分见 `docs/PAGES.md`、`docs/SELF_CHECK.md`。

## 核心模型任务

> 把公告条款映射到触发事件，识别待补条款和需核实的触发风险

正式产物：条款事件预警单（JSON/Markdown）。

模型负责从规则候选事项中选择条款映射、判断条款缺口、解释触发风险、指出需人工核实的内容和下一步动作；价格阈值、交易日计数、剩余期限、条款必备要素与候选事项由程序先算，模型不得改写。模型只能从规则生成的候选事项中选择，条款只能来自该事项 `clause_pool`，`source_refs`/`evidence_refs` 必须能回溯到真实来源和证据。

## 硬事实与来源

- 强制赎回：30 个交易日中至少 15 日收盘价不低于转股价 130%；未满足全部条件则可能处于观察状态。
- 转股价下修：30 个交易日中至少 15 日收盘价低于转股价 80%。
- 回售：30 个交易日中至少 15 日收盘价低于转股价 70%；接近阈值时进入观察。
- 到期安排：距到期日 365 日内观察，90 日内视为进入兑付安排窗口。
- 条款必备要素按事件类型检查；缺失专用条款时生成待补条款候选，缺失关键要素时生成风险候选。
- 样例为合成数据，只用于契约与流程测试，不代表真实发行人、实时行情或交易所规则；正式使用须标注适用地区、截止日期、版本和来源。

## 快速开始

```bash
python -m venv .venv
. .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m convertible_alert intake --input examples/convertible-alert-case.json --out facts.json
python -m convertible_alert warn --input examples/convertible-alert-case.json --out warning.json
python -m convertible_alert agent --input examples/convertible-alert-case.json --out agent-warning.json
python -m convertible_alert confirm --review agent-warning.json --out-dir artifacts
python -m convertible_alert show --case-id convertible-alert-synthetic-001
uvicorn convertible_alert.iface.web:app --reload
```

运行模型前按 `.env.example` 配置 `LLM_BASE_URL`、`LLM_MODEL`，可选 `LLM_API_KEY`、`LLM_TIMEOUT`。模型接口须兼容 OpenAI `POST /chat/completions`。`CONVERTIBLE_ALERT_DB` 与 `CONVERTIBLE_ALERT_ARTIFACT_DIR` 可覆盖默认存储位置。

- CLI：`intake` 只算硬事实与候选事项；`warn` 单轮调模型并写 `model_warned` 草稿；`agent` 先查后定（工具轨迹入库）；`confirm` 显式确认并幂等保存/导出；`show` 回读已确认预警单。
- Web：`/` 落地；`/app` 工作台；`/cases` 预警单库；`/cases/{case_id}` 详情；`/assistant` 模型对照；`/settings/ai` BYOK 设置；`/help` 帮助。API：`POST /api/intake`、`/api/warn`、`/api/agent`、`/api/confirm`；`GET /api/warnings/{case_id}`、`/api/cases`、`/api/stats`、`/api/settings`；`POST /api/settings`、`/api/settings/probe`、`/api/settings/clear`；`/download/{id}.json|md`；`GET /healthz`。
- 退出码：输入错误 2；模型未配置/端点失败/输出非法 3；确认失败 4。

## 输入样例

`examples/convertible-alert-case.json` 为合成契约样例。核心字段：

- `user_focus`：`redemption`/`revision`/`putback`/`maturity`/`gap`/`verification` 或对应中文；
- `facts.bond`：转债代码、名称、存量规模、转股价、正股价、到期日；
- `facts.market`：数据截止日、30 日窗口内的阈值命中天数、行情来源；
- `facts.clauses[]`：条款 id、标题、原文摘录、适用事件标签、已具备要素、来源；
- `sources[]`：唯一 `id`、名称、版本，供证据回溯。

## 失败语义

- 无模型配置：CLI 退出 3，Web 返回 503；不写正式对象。
- 模型端点非 2xx/不可达：显式失败，不重试伪造；保留输入与硬事实草稿。
- 模型输出非法 JSON、未知事项、映射条款超出条款池、gap/risk 携带条款、未知来源/证据、来源与证据不一致、未覆盖用户关注点、文本含未经硬事实支持的数字：拒绝，不保存。
- 确认前模型输出或硬事实被修改：拒绝保存；同一 `(case_id, input_sha256)` 重复确认只生效一次。

## 目录

```text
convertible_alert/
  domain/       硬事实、模型调用与门禁、SQLite、Markdown 导出、业务编排
  iface/        Typer CLI / FastAPI Web
  templates/    可操作 Web 工作台
examples/       合成输入
docs/           商用标准、AI 能力边界、构建状态
tests/          契约、模型门禁、CLI/Web 流程测试
```

## 开发边界

- Python 3.10+；依赖用途与运行/开发区分见 `pyproject.toml`，锁文件 `uv.lock`。
- 不在仓库内提交真实 Key；`.env.example` 仅列变量名。
- CI 使用合成 OpenAI 兼容 HTTP 端点，不使用真实 Key；真实模型效果另行记录。
- 公告条款与触发规则需以正式募集说明书、交易所规则和专业复核为准；本工具不构成投资建议、交易建议或法律意见。
- 商用标准全文见 `docs/PRODUCT_STANDARD.md`，能力边界见 `docs/AI_CAPABILITIES.md`。

## 作者

Nathaniel Brooks · GitHub @wuNathaniel Brooks105-jpg · MiltonWouters@outlook.com
