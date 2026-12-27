# 剪映官方 MCP 并存接入指南（`@capcut/jianying-mcp`）

本接口将**剪映官方 MCP（STDIO）**作为可插拔剪辑后端接入 Maker，与既有 `maker1` / `maker2` 的 V1/V2 确定性渲染管线**完全并存、互不污染**：

- **零破坏**：`maker1 compile-video` 默认仍是 `--backend maker2`，输出 0 绝对路径的便携 V2 工单（`bundles/<job_slug>/`）。
- **路径隔离**：剪映 MCP 所需的本机绝对路径计划与 `.srt` 字幕全部写入独立目录 `jianying_mcp/<job_slug>/`，不写入 `bundles/`，不影响 Layer 1 审计、SHA-256 摘要或 Windows 分幕缓存。
- **双端一致**：`maker1 jianying ...`（macOS）与 `maker2 jianying ...`（Windows）挂载同一套子命令，均按当前执行端解析本机素材绝对路径。

---

## 一、前置要求（Mac / Windows 通用）

1. 本机已安装 **Node.js ≥ 18.17**（提供 `node` / `npx`）。
2. 本机已安装并登录官方渠道 **剪映专业版 ≥ 11.9.1**（`submit` / `export` 时需运行或可由连接器唤起）。
3. 默认使用官方固定版本连接器：
   ```text
   npx --yes --package=@capcut/jianying-mcp@0.8.120 --registry=https://registry.npmjs.org/ jianying-mcp
   ```

可选环境变量（写入 `.env` 或 shell，支持 Mac/Windows）：

| 环境变量 | 默认值 | 说明 |
| :--- | :--- | :--- |
| `MAKER_JIANYING_MCP_PACKAGE_VERSION` | `0.8.120` | 官方 npm 包版本（升级时覆盖） |
| `MAKER_JIANYING_MCP_REGISTRY` | `https://registry.npmjs.org/` | npm 源 |
| `MAKER_JIANYING_MCP_COMMAND` | 自动检测 `npx` / `npx.cmd` | 自定义可执行文件 |
| `MAKER_JIANYING_MCP_ARGS_JSON` | 空 | 自定义参数 JSON 数组（接本地/测试 MCP） |
| `MAKER_JIANYING_MCP_DEFAULT_KIND` | `editor` | 默认工作区：`editor`（多轨）或 `hub`（画布） |
| `MAKER_JIANYING_MCP_NODE_PATH` | 空 | 透传给官方连接器的 `JIANYING_MCP_NODE` |
| `MAKER_JIANYING_MCP_SHARED_STATE_DIR` | 空 | 透传给官方连接器的 `HUB_MCP_SHARED_STATE` |
| `MAKER_JIANYING_MCP_TIMEOUT_SEC` | `60.0` | 单次 MCP RPC 超时秒数 |

---

## 二、与现有剪辑功能并存的 3 种用法

### 1. 同一个 `edit.json` 切换或双轨编译

```bash
# ① 原有默认行为：仅生成便携 V2 工单给 Windows maker2（100% 兼容）
.venv/bin/maker1 compile-video output/my_project/director

# ② 仅生成剪映官方 MCP 任务计划（不生成 V2 bundle，不消耗积分）
.venv/bin/maker1 compile-video output/my_project/director --backend jianying

# ③ 两者并存：同时产出 V2 bundle 与剪映 MCP 计划
.venv/bin/maker1 compile-video output/my_project/director --backend both
```

### 2. Mac / Windows 端直接操作官方剪映 MCP

以下命令在 Mac 用 `.venv/bin/maker1 jianying ...`，在 Windows 用 `.\.venv\Scripts\maker2.exe jianying ...`：

```bash
# 检查本机 Node/npx，并可选 --connect 与官方 MCP 握手验证工具列表和安装状态
.venv/bin/maker1 jianying doctor --connect

# 列出本机剪映专业版项目
.venv/bin/maker1 jianying projects --kind editor

# 从 director 目录或已有 V2 bundle 编译剪映计划（离线、不消耗积分）
# 在 Windows 上可传 --media-root D:\render_studio\makerjobs 或依赖 MAKER2_MEDIA_LIBRARY
.venv/bin/maker1 jianying plan output/my_project/director

# 默认 dry-run：查看将调用的官方工具、分批附件（每批自动 <=10 个）与积分说明
.venv/bin/maker1 jianying submit output/my_project/director/jianying_mcp/<job_slug>/jianying_plan.json

# 显式 --execute：实际通过 STDIO 提交到本机剪映专业版，并记录 session.json
.venv/bin/maker1 jianying submit output/my_project/director/jianying_mcp/<job_slug>/jianying_plan.json --execute

# 查询任务进度
.venv/bin/maker1 jianying task --session output/my_project/director/jianying_mcp/<job_slug>/session.json

# 导出视频（强制要求显式 --confirm）
.venv/bin/maker1 jianying export --session output/my_project/director/jianying_mcp/<job_slug>/session.json --confirm --resolution 1080P --format MP4

# 透传调用任意官方工具（30 个工具全覆盖）
.venv/bin/maker1 jianying call get_jianying_login_state --args '{}'
```

### 3. Windows `maker2` 渲染成品/分幕 → 剪映官方 MCP 二次剪辑（黄金组合）

在 Windows（i7-14600KF + RTX 4060）上，先由 `maker2` 完成 HTML / Canvas / Three.js 3D 动效的硬件渲染，再由本机剪映专业版接手做二次剪辑、加转场/花字/变速或竖屏切片：

```powershell
# ① 渲染时加上 --export-acts（保留每幕独立 MP4 + 主音轨 + acts_manifest.json，不推进 Git）
#    加上 --jianying-plan（渲染完自动在 local_outputs/<job_slug>/jianying_mcp/ 生成离线计划，不自动扣积分）
.\.venv\Scripts\maker2.exe watch-git D:\render_studio\makerjobs --once --export-acts --jianying-plan
# 或单机渲染：
.\.venv\Scripts\maker2.exe render-local D:\path\to\bundle --out D:\out\my_job --export-acts --jianying-plan

# ② 对任意已有渲染目录（无论是否开 --export-acts）或单个 MP4 直接生成剪映计划：
.\.venv\Scripts\maker2.exe jianying plan D:\render_studio\makerjobs\local_outputs\my_job
# 若同时有分幕和整片，想直接剪整片（如做抖音切片）：
.\.venv\Scripts\maker2.exe jianying plan D:\render_studio\makerjobs\local_outputs\my_job --use-final-mp4 --instruction "提取前 30 秒高光做竖屏切片并加动态字幕"

# ③ dry-run 核对后，显式 --execute 交接给 Windows 本机剪映专业版
.\.venv\Scripts\maker2.exe jianying submit D:\render_studio\makerjobs\local_outputs\my_job\jianying_mcp\jianying_plan.json --execute

# ④ 查进度与显式确认导出
.\.venv\Scripts\maker2.exe jianying task --session D:\render_studio\makerjobs\local_outputs\my_job\jianying_mcp\session.json
.\.venv\Scripts\maker2.exe jianying export --session D:\render_studio\makerjobs\local_outputs\my_job\jianying_mcp\session.json --confirm --resolution 1080P --format MP4
```

*也可以在 Windows `.env` 中设置 `MAKER2_EXPORT_ACTS=1`，让所有渲染任务默认都在本地保留分幕供剪映调用。*

---

## 三、官方约束与安全边界

1. **附件自动分批**：官方 `@capcut/jianying-mcp` 限制单次 `attachments` 最多 **10 个本地文件**；`build_jianying_plan()` 自动将超过 10 个的素材拆分为多个批次，首批调用 `create_and_submit_task`，后续批次自动使用 `open_and_submit_task` 并续接首批返回的 `projectId` / `workspaceId`。
2. **字段长度与幂等校验**：`user_request` / `context` 自动控制在 `<= 2999` 字符；`requestId` 与 `hostConversationId` 按计划内容摘要确定性生成，避免重试产生重复草稿。
3. **显式确认保护**：`submit` 默认 dry-run（须加 `--execute` 才实际提交并消耗剪映积分）；`export` 和 `cancel` 强制要求 `--confirm`。
4. **程序化图层说明**：若原项目包含 HTML / Three.js 透明叠层，计划中会记录提示（`warnings`）；剪映无法直接执行 HTML，需要叠加时可先由 Windows `maker2` 产出透明层视频再导入剪映。
5. **不回写 M7/X4 归因**：在剪映中手工改动时间线属于下游人工精修分支，不自动覆盖 `edit.json`、`storyboard.json` 或 `timeline_mapping.json`。
