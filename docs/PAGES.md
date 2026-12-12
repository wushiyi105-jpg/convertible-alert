# 页面清单

- 批次：`next40-20261210`；任务：`next40-03-convertible-alert-20261210`
- 版本 0.4.0；模板 `convertible_alert/templates/`，静态资源 `convertible_alert/static/`
- 共同外壳 `base.html`：顶部导航（工作台 / 预警单库 / 模型对照 / 模型设置 / 帮助）、页脚版本与模型状态。

| # | 路由 | 模板 | 作用 | 关键内容 |
| --- | --- | --- | --- | --- |
| 1 | `/` | `landing.html` | 落地页 | 任务定位、四能力说明、能力落位表、边界 |
| 2 | `/app` | `app_home.html` | 工作台 | 4 个 KPI、案例 JSON、只复算硬事实、运行先查后定、结果区、确认/下载 |
| 3 | `/cases` | `cases.html` | 预警单库 | 最近确认列表、案例编号直查 |
| 4 | `/cases/{case_id}` | `case_detail.html` | 详情 | 已确认预警单完整回看、下载 JSON/Markdown |
| 5 | `/assistant` | `assistant.html` | 模型对照 | 同一案例运行先查后定，展示工具轨迹、四能力台账、预警事项 |
| 6 | `/settings/ai` | `settings_ai.html` | BYOK | 状态表、地址/模型/Key 表单、探测、清除、掩码说明 |
| 7 | `/help` | `help.html` | 帮助 | 先查后定协议、失败语义、合规边界、CLI 用法 |

## 交互约定

- 所有写操作都显式：只复算、运行模型、确认保存、保存设置、探测、清除 Key。
- 模型未配置时工作台和模型对照都会收到 503，页面显示原因，不显示假成功。
- 预警单确认后才出现在 `/cases`；重复确认同一输入只命中已有记录。
- BYOK 页面只显示末四位掩码；保存空 Key 表示保留现有 Key，清除只清 Key 不清地址与模型名。
- 窄屏 640px 以下表格切换为 `table.stack` 键值卡片，硬事实与条款不横向截断；900px 以下双栏改单栏，控件高度不小于 44px。

## 截图

`docs/screenshots/` 共 7 张（CDP 固定视口，`innerWidth == scrollWidth`）：

- `desktop-landing-1280.png`、`desktop-workbench-1280.png`、`desktop-detail-1280.png`、
  `desktop-assistant-1280.png`、`desktop-settings-1280.png`
- `mobile-workbench-390.png`、`mobile-detail-390.png`
