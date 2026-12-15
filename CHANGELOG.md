# Changelog

## 0.4.2 - 2026-12-15

### 修复 L3 预演发现的行情来源绑定缺口

- `EV_PUTBACK` 的 `source_id` 改为读取 `facts.market.source_id`，不再硬编码 `S2`；当行情来源配置为其他来源时，回售事件与对应证据现在能绑定到真实来源。
- gap 候选补齐 `missing_element_labels`，Markdown 与 Web 的“缺口要素”不再为空。
- 新增回归测试 `test_putback_event_uses_configured_market_source`，并扩展 gap 要素标签断言；覆盖行情来源改为 `S1` 且移除 `S2` 的场景。
- 版本统一为 0.4.2；0.4.1 已发布内容不移动。

## 0.4.1 - 2026-12-14

### 修复 Codex CA-R1 / CA-R2 / CA-R3

- 确认时要求 `input_case`，重算输入 SHA、来源与硬事实；严格校验 stage/schema、agent plan、逐工具重放 observation/SHA、连续步序、真实步数≤5、tools_used、规划消息摘要和 final 输出归属；base 路径不能靠改 stage 绕过。
- 模型调用每次实时解析有效配置：应用数据库保存/清除立即生效，外部 `LLM_*` 环境变量按字段优先且不写入环境；设置页标注来源，保存 A→B 后仅 B 的端点/模型/Bearer 被使用。
- 正式产物按 `(case_id,input_sha256,output_sha256)` 幂等保存，允许同一固定输入的两份不同合法 final 形成不同记录；CI 归档原始请求/回复、工具反馈、计划、确认 JSON、实际 Markdown 与 manifest 字节 hash，并附工具失败改选恢复证据。
- 版本一致性：`__version__` 与 `pyproject.toml` 统一为 0.4.1；0.4.0 已发布内容不移动。

## 0.4.0 - 2026-12-12

- 阶段 C：新增 6 个只读工具与「先查后定」规划协议（final 前必须成功调用工具，最多 5 步）。
- 新增 `convertible_alert agent`、`POST /api/agent`，产出 `stage=agent`、`schema_version=0.3` 的预警单，含 `plan.trace` 与四能力台账。
- 多页 UI：落地、工作台、预警单库、详情、模型对照、BYOK 设置、帮助；窄屏表格键值堆叠。
- BYOK：设置加密存储（`v1:nonce:ct`）、只回末四位掩码、保存/探测/清除、进程环境注入。
- 可靠性：未知工具/缺参/多参/非字符串参数显式失败；先 final 后查、超步、确认时轨迹不一致均拒绝。
- 新增 `tests/test_agent.py`、`docs/PAGES.md`、`docs/SELF_CHECK.md`、7 张真实截图。

## 0.3.0 - 2026-12-10

- 命名规范化：仓库 `kezhuanzhai` 改为 `convertible-alert`，Python 包改为 `convertible_alert`，命令行入口、环境变量前缀与样例文件名同步更新。
- 仅重命名与版本号变更，业务规则、模型门禁与导出格式未改。

## 0.2.0 - 2026-12-10

- 阶段 B 基础闭环：触发事件硬事实、公告条款池、待补条款与风险候选。
- 接入运行时 OpenAI 兼容模型，模型选择条款映射、缺口与核实事项。
- 增加模型输出门禁、显式确认、SQLite 幂等保存、JSON/Markdown 导出。
- CLI/Web 独立任务闭环、合成 HTTP 测试、wheel 安装与业务启动 CI。

## 0.1.0 - 2026-12-10

- 阶段 A 原创骨架、输入样例、契约测试与基础 CI。
