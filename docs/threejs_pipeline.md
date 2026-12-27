# Maker Three.js 3D 渲染接入与双机分工规范

> 面向 **Mac (`maker1`) 创意导演台** + **Windows (`maker2`, i7-14600KF + RTX 4060) 纯硬件 GPU 渲染节点** 的电影级 3D / 2D 融合视频管线设计。

---

## 一、核心设计原则：如何让 Three.js 视频效果达到电影级？

单纯在网页里放一个默认光照的 Three.js 立方体往往显得像廉价课件。本架构通过 **离线电影级 SDK (`MakerThree`) + 2D/3D 混合分层 + 双机画质分级** 解决画质、锐度、透明叠合与多进程一致性四大难题：

1. **PBR 真实质感 + 程序化影棚 IBL（零外部 HDR 依赖）**
   - `MakerThree.createStage()` 内置 `PMREMGenerator` + `RoomEnvironment` 生成影棚环境贴图，让金属、陶瓷、玻璃材质自带自然反射高光。
   - 默认配备经典三点电影布光（主侧光 `PCFSoftShadowMap` 软阴影 + 冷色轮廓 Rim Light + 暖色补光 + Hemisphere 环境光），天然贴合 `cinematic_science_v1` 与 `editorial_dark`。
   - 默认启用 `ACESFilmicToneMapping` + `SRGBColorSpace`，高光柔和不溢出，暗部层次清晰。
2. **RTX 4060 终片自动开启 4x MSAA + HDR UnrealBloom 后处理**
   - 不透明场景 (`opaque_html`) 在终片档位自动构建 WebGL2 `WebGLRenderTarget({ samples: 4, type: HalfFloatType })` + `EffectComposer` + `RenderPass` + `UnrealBloomPass` + `OutputPass`，消除 3D 几何锯齿并为发光轨道/核心/数据高点注入克制的电影辉光。
3. **3D 负责空间与光影，2D DOM/SVG 负责文字与引线**
   - 严禁把大段中文文字贴成低分辨率 3D 纹理！
   - 使用 `stage.project([x, y, z])` 将 3D 世界坐标实时投影为 2D 屏幕像素坐标，用原生 HTML/SVG 渲染锐利字体、数据标签与引导线——画面既具 3D 空间纵深，又具印刷级排版清晰度。
4. **实拍 / AI 视频底板 + 透明 3D 叠层（`hybrid_overlay`）**
   - 当 `transparent: true` 时，`MakerThree` 自动切换原生 `WebGLRenderer({ alpha: true, premultipliedAlpha: false })` 并关闭覆盖 Alpha 的后处理 Pass，由 Windows `maker2` 渲染为 `qtrle` 数学无损带 Alpha 中间层，精准叠合在 V1 静图或 V2 实拍/扩散视频底板上。
5. **100% 确定性帧驱动（多进程分片零闪烁）**
   - 严禁依赖 `requestAnimationFrame`、`Date.now()` 或 `Math.random()` 累加状态。
   - 所有 3D 运镜与物理状态必须由 `window.seekFrame(frame, fps, props)` 依据 `tSec = frame / fps` 与 `MakerThree.mulberry32(seed)` 纯函数计算；渲染末尾自动 `gl.finish()` 防止截帧撕裂。

---

## 二、Mac `maker1` ↔ Windows `maker2` 双机黄金分工

| 阶段 / 职责 | Mac (`maker1`：创意大脑与控制面) | Windows (`maker2`：i7-14600KF + RTX 4060 算力引擎) |
| :--- | :--- | :--- |
| **3D 场景与工单准备** | 编写/生成 3D HTML 场景、配置 3D 运镜关键帧；执行 `maker1 init-three <bundle_dir>` 注入离线 `vendor/maker-three.bundle.js`（兼容 `file://`，0 CDN 依赖） | 不改动场景代码，仅拉取自包含工单并按 SHA-256 校验全部资源与 `extra_assets` |
| **画质档位 (`__maker_quality`)** | Layer 1 审计自动注入 **`audit` 轻质档**：`shadow=512, msaa=0, bloom=false, particle=0.4` | **`preview` 预演档**：半画幅 + `shadow=1024, msaa=0, bloom=false, particle=0.6`（秒出有声动态预演）<br>**`final` 终片档**：全画幅 + `shadow=2048, msaa=4, bloom=true, particle=1.0`（RTX 4060 满血电影画质） |
| **WebGL 后端** | 自动回落（通常为 SwiftShader），**仅采 3 帧硬检 + 1 张代表静帧**，毫秒级完成，严禁在 Mac 跑长视频 3D 渲染 | `gpu_browser=True` 默认走 **`hardware`（ANGLE/D3D11 on RTX 4060）**，通过 `maker2 doctor` 实测确认真硬件 GPU 渲染 |
| **Layer 1 极速硬检** | `maker1 audit <bundle_dir>` 自动识别 3D 幕：校验 WebGL 上下文、`0 console/pageerror`、DOM 溢出、安全区、非黑屏（`non_empty_ratio`）以及**跳跃帧像素确定性** | 不重复做版式审计，直接投入像素渲染与成片质检 (`qa_report.json` + 12 宫格 + 响度) |
| **并发与显存调度** | 单线程轻算力审计 | 混合调度：2D 幕走满多核 `parallel_acts`；3D 幕受显存闸门保护（默认 `MAKER2_THREE_PARALLEL_ACTS=1`、`MAKER2_THREE_MAX_WORKERS=2`），吃满 RTX 4060 同时杜绝 8GB 显存 OOM / `CONTEXT_LOST_WEBGL` |
| **分幕增量缓存** | `compute_bundle_digest` 将 `vendor/maker-three.bundle.js` 纳入整包哈希 | `act_cache` 缓存键纳入 `html_sha` + `vendor/maker-three.bundle.js` + `extra_assets` + `webgl_backend` + `__maker_quality`，改 3D 光影/Bloom 参数自动精准失效，未改幕 100% 命中缓存 |

---

## 三、离线 Three.js 运行时与内置模板

### 1. 离线自包含运行时包
- 位置：`maker/renderers/vendor/maker-three.bundle.js`（由 `scripts/build_three_bundle.mjs` 构建，单文件 IIFE，~878 KB，无 `file://` ESM CORS 问题）。
- 内置导出：
  - `window.THREE`（Three.js `0.188.0`）
  - `window.MakerThree.addons`：`RoomEnvironment`、`RoundedBoxGeometry`、`GLTFLoader`、`EffectComposer`、`RenderPass`、`UnrealBloomPass`、`OutputPass`、`SMAAPass`
  - `window.MakerThree` 工具：`createStage`、`sampleCamera3D`、`projectToScreen`、`resolveQuality`、`mulberry32`、`ease`

### 2. 内置电影级 3D 模板（`maker/renderers/motion_blocks.py`）
- `three_data_stage`：不透明电影级 3D 数据/架构舞台（PBR 倒角棱柱 + 影棚反射 + 终片 MSAA/Bloom + 3D 投影 2D 锐利标注）。
- `three_hud_overlay`：透明 3D 全息叠层（专为 `hybrid_overlay` 设计，可无损叠加在实拍/AI 视频或静图底板上）。

---

## 四、标准操作流（V1 & V2 通用）

```bash
# 1. Mac 端环境与运行时自检
.venv/bin/maker1 doctor

# 2. 为工单注入离线 Three.js 运行时（生成 <bundle_dir>/vendor/maker-three.bundle.js）
.venv/bin/maker1 init-three output/my_project/bundle

# 3. Mac 端 Layer 1 极速 WebGL + DOM + 确定性审计（仅采关键帧，不跑长渲染）
.venv/bin/maker1 audit output/my_project/bundle

# 4. 推给 Windows RTX 4060 跑有声预演（自动注入 preview 轻质 3D 档位）
.venv/bin/maker1 push-git output/my_project/bundle --repo ~/Desktop/makerjobs --mode preview

# 5. Windows 端先核验 RTX 4060 硬件 WebGL2 + NVENC，再执行渲染
#    .\.venv\Scripts\maker2.exe doctor
#    .\.venv\Scripts\maker2.exe watch-git D:\render_studio\makerjobs --once

# 6. Mac 拉回 12 宫格审片确认构图与节奏后，再推 final 触发 RTX 4060 4x MSAA + Bloom 终片
.venv/bin/maker1 push-git output/my_project/bundle --repo ~/Desktop/makerjobs --mode final
```

### Manifest 字段说明（100% 向后兼容）

在 `render_manifest.json` 的 `acts[]`（或 V2 `edit.json` 的 `acts[]`）中可选配置：

```json
{
  "act_id": "act2_3d_stage",
  "mode": "opaque_html",
  "renderer": "three",
  "html_path": "scenes/act2_3d.html",
  "extra_assets": ["vendor/maker-three.bundle.js"],
  "duration_frames": 240,
  "three_quality": {
    "bloom": true,
    "bloom_strength": 0.48,
    "shadow_map_size": 2048
  }
}
```

- `renderer`: `"auto"`（默认，自动检测 HTML 是否含 `MakerThree`/`THREE`/`webgl`）| `"html2d"` | `"three"`
- `three_quality`: 可选单幕覆写参数，叠加在系统自动注入的 `audit` / `preview` / `final` 档位之上
- `extra_assets`: 该幕依赖的本地相对路径资源（如 `vendor/maker-three.bundle.js`、`assets/model.glb`），纳入缺失校验与分幕 SHA-256 缓存键
- **调色协同建议**：当 Three.js 幕已开启 `ACESFilmicToneMapping` + `Bloom` 时，全局 `color_grade` 建议保持克制（如 `contrast: 1.02`, `vignette: 0.14`, `grain: 3.0~4.5`），避免暗部死黑或高光双重压爆。
