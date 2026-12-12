# Changelog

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
