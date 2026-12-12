# 阶段 C 自检

- 批次：`next40-20261210`；任务 `next40-03-convertible-alert-20261210`
- 版本 0.4.0；代码提交 `c7a02a36c842432071b1f6117ba9fd5b41e74853`（同 SHA CI run `48934394912` 全绿）
- 最终文档提交与同 SHA CI 以报告为准（报告记录最终 SHA、run 与 JUnit）
- 同 SHA CI：3.10 与 3.12 各 43 tests / 0 failures / 0 errors / 0 skipped
- 自评：**85 / 100**

## 评分

| 维度 | 得分 | 满分 | 依据 |
| --- | --- | --- | --- |
| 业务闭环 | 25 | 30 | 条款映射、缺口、风险核实、确认、幂等保存、导出均可用；合成数据边界明确 |
| 四能力 | 20 | 20 | 判断/解释/生成/规划均有字段与轨迹证据；final 前必须有成功工具调用 |
| UI | 14 | 15 | 7 页真实路由、390/1280 无横向溢出、44px 控件；截图 7 张 |
| 可靠性 | 13 | 15 | 未知工具/缺参/多参/非字符串、先 final、超步、确认篡改均显式失败；重试仅限传输层 |
| 文档 | 13 | 15 | README、AI_CAPABILITIES、PAGES、SELF_CHECK、CHANGELOG、BUILD_STATUS 齐全；缺一页架构图 |
| **合计** | **85** | **100** | |

## 本地验证（合成 HTTP，未跑项目 pytest/E2E）

- 7 个页面与 `/healthz` 均 200。
- `/api/agent`：3 步（`case_profile` → `issue_detail` → final），2 个工具，观测 SHA 64 位。
- 确认：新增 `created=true`，详情页 200，JSON/Markdown 下载 200，Markdown 8700 字节。
- BYOK：保存后掩码 `••••9999`，响应中不含明文；探测正常；清除后掩码为空。
- 失败：模型地址改为不可达后 `/api/agent` 返回 502；未配置返回 503。
- ruff 全过；`compileall` 通过。

## 已知缺陷与修复

1. 初版 `probe_model` 在异常分支引用了未赋值的 `host`，改为直接使用配置 host。
2. 详情页长 SHA 未断行，390 视口被撑到 443；`code{word-break:break-all}` 后回到 390（`scrollWidth == innerWidth`）。
3. 工作台 KPI 初始为占位符；页面加载时静默调用 `/api/intake` 填充候选与事件数。

## 未做 / 边界

- 不做组合投研、不做价格预测、不产生投资建议。
- 公告原文与交易所规则以正式版本为准；样例为合成数据。
- 批次 40 项齐备后才统一送 Codex，本仓不单独送审。
