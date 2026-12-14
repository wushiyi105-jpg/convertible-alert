# 构建状态

- 阶段：C 自检完成（四能力、7 页 UI、BYOK、可靠性、文档）
- 版本：0.4.1（CA-R1/CA-R2/CA-R3 第 3 轮修复；同 SHA CI 与 JUnit 以 `reviews/next40-20261210/codex-review/convertible-alert/DOUBAO_FIX_REPORT.md` 为准）
- 建仓时间：2026-12-10T01:10:34+08:00
- 基础闭环：`intake` 硬事实、`warn` 单轮模型预警、`confirm` 幂等保存与导出、`show` 回读
- 阶段 C：`agent` 先查后定（6 个只读工具、5 步上限、轨迹 SHA）、`/api/agent`、7 页路由、
  BYOK 加密设置与掩码、失败语义（503/502/422）、`docs/PAGES.md`、`docs/SELF_CHECK.md`
- 最终 SHA/CI 与评分证据：`reviews/next40-20261210/reports/convertible-alert-REPORT.md`
