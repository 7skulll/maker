# 可选素材渠道：Google AI Pro（Google Flow + Gemini）接入指南

> **定位说明**：本文档仅作为 Maker M2 素材生产的**可选外部渠道之一**。Maker 的导演协议、V1/V2 `render_manifest.json`、`maker1` 审计与 `maker2` 硬件渲染均**不绑定** Google Pro。未来若无 Google Pro 会员、额度耗尽或功能地区受限，可随时无缝切换至其他平台、授权库存、零预算图解退路或 `maker2` Blender MCP，不影响任何既有工单与代码。

---

## 一、核心原则（零耦合、可随时替换）

1. **只替换“素材来源”，不改动 Maker 协议**：
   - 无论素材来自 Google Flow、Gemini、其他 AI 平台还是实拍/库存，最终都统一落到项目目录的 `references/`（图片库存）或 `incoming/<TASK_ID>/`（视频候选），走标准 `maker1 scan-takes` → `export-tasks --select` → `compile-video` → `audit` 闭环。
   - **不新增 Python 依赖，不改动 `render_manifest.json` 字段，不向 `maker2` 引入任何在线网页抓取逻辑。**
2. **订阅额度与付费 API 严格隔离**：
   - Google AI Pro 权益（Nano Banana 3 生图 + Flow 月度点数 + Gemini 独立额度）仅通过 **Google 网页端** 消费，**不要**误接按量计费的 Gemini / Veo API Key。
3. **合规与安全边界**：
   - 通过内置浏览器辅助操作时，**仅复用用户在浏览器窗口内本人完成的登录态**；遇到登录页（`accounts.google.com`）、二次验证或人机校验时必须暂停，由用户本人处理，严禁绕过认证或抓取 Cookie。
4. **真实性与预算纪律**：
   - Flow / Gemini 产出只能标 `generated_atmosphere`、`simulation` 或 `analogy`，**不得**冒充 `real_evidence`。
   - 原视频声音默认不进成片，统一由 Maker 主音轨（MiniMax `speech-2.8-hd` + SFX/BGM，−14 LUFS）封装。
   - `brief.json` 中可在开启 `allow_diffusion: true` 的同时，将 `cost_usd` 设为 `"0"` 或按“积分折算权重”填写，用 Maker 自带预算上限防止单一项目耗光月度 Flow 点数。

---

## 二、实测能力与边界（2026-12-28 实测）

| 入口 | 实测状态 | 成本与规格 | 在 Maker 中的推荐角色 |
| :--- | :--- | :--- | :--- |
| **Google Flow · `Nano Banana 3`** | ✅ 可全自动生成并自动下载落盘 | **`0` 点数**，`16:9 / 2K / x1`，可关闭可见水印 | **主力生图**：风格试镜母版、无字首尾帧、多参考 Ingredients、Blender 3D 概念参考图 |
| **Google Flow · `Veo 3.1 - Lite`** | ✅ 可全自动生成并自动下载落盘（已过 `maker1 audit`） | **`10` 点数/条**，`16:9 / 720p / 24 fps / 8.0 秒`（`h264 + aac`），无水印 | **主力可控视频**：对接 M2 `image` / `first_last` / `multi_reference` / `text` 任务卡 |
| **Google Flow · `Omni 1.2 Flash`** | ✅ 可用 | 约 `24` 点数/条（`x2` 显示 48 点），支持 `360p/720p` 与时长滑块 | 需要更强动态或自定义时长时的 Flow 升级档 |
| **Gemini · `制作视频`（Omni）** | 🟡 生成稳，内置浏览器下载未自动落盘 | **不扣 Flow 点数**，`16:9 / 10 秒`，实测无可见水印 | **省点备选 / 加长氛围空镜**：在 Chrome 打开同条对话历史点一次下载到 `~/Downloads/` 后归档 |
| **Gemini · `制作图片`（Nano Banana 3）** | ✅ 可用 | 独立 Pro 额度，无显式 `2K` / `16:9` 开关 | 多轮对话概念探索与风格发散；定稿关键帧仍优先在 Flow 输出 |
| **Gemini · `Deep Research`** | ✅ 可用 | 独立 Pro 额度 | M0/M1 选题资料调研辅助（产出须经人工核验后入 `brief.json`） |
| **Gemini · `制作音乐`** | ❌ 当前地区报错 `1060` | — | 暂不纳入默认音频流程（切换至支持地区节点后再实测） |

> **入口避坑**：登录完成后直接访问 **`https://flow.google.com/`** 即可复用登录态；避免重复打开 `https://labs.google/fx/tools/flow`（容易反复重定向到登录页）。

---

## 三、与 Maker M2 任务卡的精确映射

[routing.py](../maker/director/routing.py) 定义的 4 种 `GenerationTask.mode` 与 Google Flow 界面控件一一对应：

| M2 `mode` | `references` 要求 | Google Flow 操作路径 | 省点与防漂移要点 |
| :--- | :--- | :--- | :--- |
| `image` | 1 张库存图片 ID | `视频` → `帧` → 将参考图挂入 **`开始`** 槽位 | 先用 Flow `Nano Banana 3`（0 点）出无字 `16:9 / 2K` 首帧，确认构图和底部字幕安全区再动起来 |
| `first_last` | 2 张（首帧、尾帧） | `视频` → `帧` → 分别挂入 **`开始`** 与 **`结束`** 槽位 | 用 Nano 同机位改图制备起止两帧，强控运动起点与终点，显著降低漂移返工 |
| `multi_reference` | ≥ 2 张参考图 | `视频` → `素材` → 按任务卡顺序通过 `+` 上传参考图 | 适合锁死跨镜头主体/道具/场景画风一致性 |
| `text` | 0 张 | Flow `视频` → `素材`（不挂参考）或 Gemini `制作视频` | 仅用于纯氛围空镜；能用首帧控图的尽量不纯文生盲抽 |

**通用默认省点参数（除非导演包明确升级）**：
- 生图：`Nano Banana 3`、`16:9`、`2K`、`x1`（0 点）、关闭账号「可见水印」；
- 生视频：`Veo 3.1 - Lite`、`16:9`、`x1`（10 点/条，8 秒 720p）；多镜可复用同一 `task_id`（在 `edit.json` 用不同 `source_in_ms` 切取，头尾各留 ≥ 0.5 秒余量）。

---

## 四、两种执行路径（均接入同一条标准入库链）

### 路径 A：内置浏览器半自动执行（适合 Flow 批量任务）
1. 用户在内置浏览器窗口中完成 Google 账号登录；
2. Agent 按 `generation/cards/<TASK_ID>.md` 打开 `https://flow.google.com/`，依次用 `Nano Banana 3` 出关键帧并在同项目挂载至 `Veo 3.1 - Lite` 生成视频；
3. 自动下载至浏览器沙箱后，复制归档到项目目录 `references/` 与 `incoming/<TASK_ID>/`。

### 路径 B：本机 Chrome 手动执行（最稳，适用于 Gemini 视频或风控拦截时）
1. 用 `maker1 export-tasks <director>` 导出任务卡 `generation/cards/<TASK_ID>.md`；
2. 用户在已登录的 Chrome 中复制到 Flow 或 Gemini 生成，挑最佳候选下载；
3. 将原件放入 `incoming/<TASK_ID>/`（或由 Agent 从 `~/Downloads/` 归档）。

### 统一入库与校验命令（两条路径完全相同）

```bash
D=output/my_project/director
PYTHONPATH=. .venv/bin/maker1 scan-takes "$D"
PYTHONPATH=. .venv/bin/maker1 export-tasks "$D" --select AI-001 --take incoming/AI-001/take01.mp4
PYTHONPATH=. .venv/bin/maker1 compile-video "$D" --mode preview
PYTHONPATH=. .venv/bin/maker1 audit "$D/bundles/<job_slug>"
```

确认 `ok=true`、`dom_overflow=False`、`safe_zone_violation=False`、`failed_fonts=[]` 与 0 绝对路径后，按 [AGENTS.md](../AGENTS.md) 同步 `media/<sha256>.<容器>` 并 `push-git` 交接给 Windows `maker2` 渲染（注意 Flow `24 fps` 原片在 `30 fps` 工单下需通过 Windows 预演动态审片核对流畅度）。

---

## 五、无 Google Pro 会员时的无缝降级方案

Google Pro 仅为加速器而非必需依赖。当账号无 Pro 会员、点数耗尽或网络受限时，按以下优先级无缝替代：

| 原 Google Pro 用途 | 无会员时的标准替代方案 |
| :--- | :--- |
| **Nano Banana 3 生图 / 首尾帧** | 其他外部生图平台 / 已授权静图库存 / 已有项目素材，同样登记到 `brief.available_assets` |
| **Flow / Gemini 扩散视频** | ① 切换至其他外部视频平台，原件同样放入 `incoming/<TASK_ID>/`；<br>② 启用导演包每段必写的**零预算 `fallback`**（静帧底板 + HTML/SVG/Three.js 透明动效）；<br>③ 涉及复杂可控 3D 或绑定人物镜头时，交接给 Windows `maker2` [Blender MCP](blender_mcp.md) 本地创作并后台渲染 |
| **Gemini `Deep Research`** | 常规网页检索、论文/财报一手原件核验 |
| **Gemini `制作音乐`** | 本地免版权曲库 / 开源或授权 BGM 素材 |
