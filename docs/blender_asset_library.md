# Blender 免费人物资产与素材库

本文记录 maker2 为 Blender MCP 镜头筛选过的免费资产来源、许可和实测结果。大型第三方资产保存在本机 `maker2_assets/`，不提交进 Git；仓库只保存来源、许可与选型说明。

## 当前推荐组合

| 用途 | 首选 | 原因 |
| --- | --- | --- |
| 完整可控、需要绑定和换装的人物 | MPFB 2.0 + MakeHuman system assets | 直接在 Blender 内参数化生成身体、脸、皮肤、衣服和带权重骨架；资产包 CC0，输出可商用 |
| 立刻能用的写实人物与走路/跑步镜头 | Grab3D Rigged People | 每个 `.blend` 自包含 2K PBR 贴图、骨架和 `walk`/`run` 动作，无需登录，CC0 |
| 高质量写实头、手、身体雕刻底模 | Blender Human Base Meshes v1.4.1 | Blender 官方维护、CC0、拓扑干净；不带骨架和动作 |
| 写实扫描人物备选 | Renderpeople Free People | 扫描质量高、免费商用；官网有浏览器人机验证，且禁止把原始 3D 文件再分发或用于 AI 训练 |
| 环境、道具和摄影棚灯光 | Poly Haven | 模型、材质和 HDRI 均为 CC0，可直接商用 |

## 已下载并验证

### 1. Human Base Meshes v1.4.1

- 来源：[Blender 官方 Demo Files / Asset Bundles](https://www.blender.org/download/demo-files/#assets)
- 下载：[human-base-meshes-bundle-v1.4.1.zip](https://download.blender.org/demo/asset-bundles/human-base-meshes/human-base-meshes-bundle-v1.4.1.zip)
- 许可：CC0
- 大小：50,643,039 bytes
- SHA-256：`811f43accbb31a88266d932f8f5563b2d13586fca0ba2693aad1f5fe582b3515`
- 本地：`maker2_assets/blender/human-base-meshes-v1.4.1/`
- 实测：Blender 5.3.1 可打开；文件含 407 个对象、12 个显式资产对象，覆盖写实/风格化身体、头、手、脚、眼、下颌和颅骨。没有骨架和动作。
- 注意：打开整个集合时，风格化变体的一些腿部/手臂遮罩 driver 在 5.3 报无效；实际要 append 的单个底模仍需按镜头检查。

适合作为写实人物雕刻和后续绑定母版，不适合直接当成完成角色使用。

### 2. MPFB 2.0.18 + MakeHuman System Assets

- 扩展：[Blender Extensions / MPFB](https://extensions.blender.org/add-ons/mpfb/)
- 代码许可：GPL；系统资产包及生成的角色按页面说明可商用，资产包为 CC0
- 资产包：[MakeHuman system assets](https://static.makehumancommunity.org/assets/assetpacks/makehuman_system_assets.html)
- 本地压缩包：`maker2_assets/blender/mpfb/makehuman_system_assets_cc0.zip`
- 大小：280,737,770 bytes
- SHA-256：`b542127a8e25547c7c29c19f2d1d2adb9a664c80396ecd694095dbc8028a0107`
- 当前环境：MPFB 扩展已安装启用，资产包已安装到 Blender 5.3 用户扩展数据目录，共 421 个文件，含皮肤、眼睛、眉毛、睫毛、牙齿、头发、衣服、鞋、姿势和表情资产。
- 实测：Blender 5.3.1 后台成功生成 19,158 顶点、18,486 面的基础人物，并添加 53 根骨骼的 `game_engine` 骨架。

MPFB 不是照片扫描库里的人，而是参数化角色生成器。它的优势是保留源模型、可调年龄/体型/脸型、换装、自动权重和导出；适合需要反复修改的自有数字人。

### 3. Grab3D Rigged People

- 许可与来源：[Grab3D CC0 License](https://grab3d.com/license/)、[模型制作流程披露](https://grab3d.com/how-we-make-models/)
- 许可：CC0 1.0，无需署名或登录
- 来源说明：高细节人物是 AI 生成初稿，再在 Blender 中清理、绑定并添加动画；不是真人扫描，也不是全手工建模。
- 本地文件与实测：

| 模型 | 页面 | 本地文件 | 实测内容 |
| --- | --- | --- | --- |
| Man in T-Shirt and Jeans | [模型页](https://grab3d.com/models/characters/man-in-t-shirt/) | `maker2_assets/blender/grab3d/man-in-t-shirt/man-in-t-shirt-rigged.blend` | 300,000 三角面、24 骨骼、`walk` 0–24 / `run` 0–15、3 张已打包 2K PBR 贴图 |
| Woman Base Character | [模型页](https://grab3d.com/models/characters/woman-base-character/) | `maker2_assets/blender/grab3d/woman-base-character/woman-base-character-rigged.blend` | 300,000 三角面、24 骨骼、`walk`/`run`、3 张已打包 2K PBR 贴图 |
| Construction Worker | [模型页](https://grab3d.com/models/characters/construction-worker/) | `maker2_assets/blender/grab3d/construction-worker/construction-worker-rigged.blend` | 300,000 三角面、24 骨骼、`walk`/`run`、3 张已打包 2K PBR 贴图 |

三个文件均已在 Blender 5.3.1 中打开并渲染 `walk` 姿态，贴图已打包，无外部 `.blend` 库依赖。预览位于 `output/blender_asset_previews/grab3d/`。

适用范围：写实背景人物、街上行人、施工人员、视频补充镜头和后续换装底模。限制是骨架只有 24 根骨骼，没有手指和面部控制，现成动作只有 walk/run；不适合作为需要精细手势或对白的特写主角。

## 已核对但未自动下载

### 4. Renderpeople Free 3D People

- 页面：[Free 3D People Downloads](https://renderpeople.com/free-3d-people/)
- 内容：Posed People、Rigged People、Animated People、4D People 免费样例。
- 许可：[FAQ](https://renderpeople.com/faq/) 与 [General Terms](https://renderpeople.com/general-terms-and-conditions/) 明确允许商业静帧、动画、视频、广告和电影；免费数据适用相同条款。
- 限制：不得把原始 3D 数据或其修改版作为单文件向第三方提供、转售或再分发；未经书面许可不得用于 Computer Vision / AI 数据集、神经网络训练等研究。
- 格式：Rigged/Animated 免费入口提供 FBX，不是原生 Blender rig；Posed Classic 入口提供 Blender 2.79 格式。
- 当前状态：主页下载在提交浏览器人机验证后才开始，因此没有绕过验证自动抓取。可以在 Windows 图形浏览器中人工下载 FBX，放入本机私有资产目录。

这是目前最接近照片级真人的免费扫描路线，适合最终写实特写和商业镜头；使用前必须检查模型自身的许可和项目是否涉及 AI 训练。

### 5. Blender Studio Einar

- 页面：[Einar Character Rig](https://studio.blender.org/characters/einar/v1/)
- 文件：页面提供约 553 MB 的官方 ZIP 直接下载。
- 许可：CC-BY。署名必须包含：`Einar Rig (CC-BY) Blender Foundation | studio.blender.org`。
- 定位：Blender Studio 首个写实角色，带完整角色 rig。
- 风险：为 Blender 3.5 制作，官方页面警告不能保证其他版本；后续评论也提到骨骼集合与旧版驱动问题。当前 Blender 5.3.1 使用前必须先做兼容性测试，因此暂未作为默认资产。

### 6. Poly Haven

- 页面：[Poly Haven](https://polyhaven.com/)
- 许可：[FAQ](https://docs.polyhaven.com/en/faq) 说明所有资产为 CC0，可商用。
- 内容：HDRI 环境光、材质、模型和摄影棚环境，适合为 Grab3D/MPFB 人物提供自然反射、背景和灯光。
- 接入：可用 Poly Haven API 按镜头下载 1K/2K 资源；不必一次下载完整 8K/16K 包。

### 7. Blender Studio Storm / Rain（表情与动画学习备选）

- [Storm](https://studio.blender.org/characters/storm/v1/)：CC-BY、要求 Blender 5.0+，带较新的身体与表情 rig；风格偏动画电影角色，下载页面要求登录/订阅流程。
- [Rain v3](https://studio.blender.org/characters/rain/v3/)：CC-BY、Blender 4.1+，有面部和身体控制，适合动画练习；同样是偏动画风格的角色，而不是真人扫描。

需要夸张表情、手指动作和长时间表演时，这两类角色比 Grab3D 的 24 骨骼人物更合适；写实纪录片/新闻类镜头仍优先考虑 Renderpeople 或带授权的人物扫描资产。

## 制作建议

1. 需要完全原创且后续会大改：使用 MPFB 生成，保存 `.mhm`/生成脚本，再在 Blender 中绑定、加衣和动作。
2. 需要快速完成街景、旁景或群演：优先 Grab3D 的 walk/run 角色，先测试手脚穿模和材质。
3. 需要人物脸部特写：准备 Renderpeople 免费扫描 FBX 或采购授权扫描资产；24 骨骼人物不要承担近景主角。
4. 需要夸张表情和手势：使用 Blender Studio 较新的角色 rig，或把 MPFB 人物送到支持面部/手指的动作系统。
5. 正式进入 maker2 前，把允许分发的素材和受限素材分开保存；尤其不要把 Renderpeople 原始文件提交到 Git、网盘公开目录或放进对外下载的工单。
