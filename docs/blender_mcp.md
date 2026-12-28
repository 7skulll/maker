# Blender 官方 MCP 接入（maker2）

本接入层把 Blender Lab 官方 [`blender_mcp`](https://projects.blender.org/lab/blender_mcp) 作为 maker2 的本地 3D 镜头创作与检查工具。它用于用 Blender 制作复杂物体、写实人物、绑定动画、镜头和灯光，再把确认后的场景交给 maker2 渲染与合成。

人物、衣服、环境和纹理候选见 [Blender 免费人物资产与素材库](blender_asset_library.md)。大型第三方文件保存在本机忽略目录 `maker2_assets/`，不进入 Git。

## 给 maker1 的双机变更说明（2026-12-28）

- 标准 `maker1 → maker2` V1/V2 视频工单、审计、推拉工单和成片合成不变；maker1 不需要安装 Blender 或 Blender MCP。
- `maker1 jianying` 继续使用同一 STDIO MCP 客户端。通用 JSON-RPC/STDIO 实现从 `jianying_mcp.py` 抽到 `mcp_stdio.py`，原有导入路径和剪映行为保持兼容。
- 当前 `maker2 blender doctor/tools/call` 是 maker2 本机的 3D 创作接入层。maker1 不通过局域网调用 maker2 的 Blender MCP，也不向 maker2 发送任意 Blender Python。
- 需要 3D 镜头时，maker1 传递镜头需求、人物/动作资产和使用位置；maker2 本地用 MCP 制作并预览，确认后冻结 `.blend` 与依赖素材，再走后台 Blender 正式渲染。
- 把 Blender 镜头作为正式 maker2 工单类型、自动输出透明层并进入现有合成器，属于下一阶段；当前提交先提供本机 MCP 操作、诊断、测试和一个可复现数字人实例。

当前阶段提供 `maker2 blender` 命令组：

- `doctor`：检查 Blender 可执行文件、插件 TCP 桥和官方 MCP 服务；
- `tools`：列出官方服务提供的工具；
- `call`：通过官方 STDIO 服务调用任一 Blender MCP 工具。

该层不改变现有 V1/V2 渲染工单，也不把任意 Blender Python 暴露到 maker2 HTTP 服务。场景冻结、后台渲染工单和成片合成属于后续生产模式。

## 安装官方组件

Blender MCP 由两个官方组件构成：

1. Blender 5.1 或更高版本中的 **MCP 扩展**；
2. maker2 虚拟环境中的 `blender-mcp` Python 服务。

在 Windows 的 maker2 虚拟环境中安装官方服务：

```powershell
.\.venv\Scripts\python.exe -m pip install "git+https://projects.blender.org/lab/blender_mcp.git#subdirectory=mcp"
```

当前适配器按官方服务 1.0.2 和扩展 1.0.0 的接口实现。

在 Blender 中打开 **偏好设置 → 获取扩展**，添加 Blender Lab 扩展仓库：

```text
https://lab.blender.org/
```

搜索并安装 **MCP** 扩展，启用后在扩展偏好设置中启动桥接服务。默认地址为 `localhost:9876`。如果只用官方 MCP 的 `*_for_cli` 后台文件检查工具，可以由官方服务启动 `blender --background`，但仍需保证 `BLENDER_PATH` 正确。

正常打开 Blender 图形界面后，官方扩展默认会自动启动桥接。后台模式不会执行界面自动启动计时器，需要显式运行：

```powershell
.\blender.exe --background --command blender_mcp
```

后台模式适合代码建模、检查和渲染，截图、窗口布局与界面导航工具只能在图形界面模式中使用。

## 配置

maker2 会自动在 PATH 和自身虚拟环境的 `Scripts` 目录查找 `blender-mcp`。建议在 maker2 的项目 `.env` 中显式指定 Blender：

```dotenv
MAKER_BLENDER_MCP_BLENDER_PATH=D:\SteamLibrary\steamapps\common\Blender\blender.exe
```

也可以临时通过命令行传入 `--blender-path`。支持的配置如下：

| 环境变量 | 默认值 | 作用 |
| --- | --- | --- |
| `MAKER_BLENDER_MCP_COMMAND` | 自动查找 `blender-mcp` | 官方 MCP STDIO 可执行文件 |
| `MAKER_BLENDER_MCP_ARGS_JSON` | 空 | 覆盖或追加官方服务启动参数，值必须是 JSON 字符串数组 |
| `MAKER_BLENDER_MCP_BLENDER_PATH` | `BLENDER_PATH` 或 PATH 中的 `blender` | 传给官方服务作为 `BLENDER_PATH` |
| `MAKER_BLENDER_MCP_HOST` | `localhost` | Blender 扩展 TCP 桥主机 |
| `MAKER_BLENDER_MCP_PORT` | `9876` | Blender 扩展 TCP 桥端口 |
| `MAKER_BLENDER_MCP_TIMEOUT_SEC` | `300` | 单次 MCP 请求超时秒数 |

## 检查和调用

先做本地诊断和 MCP 握手：

```powershell
.\.venv\Scripts\maker2.exe blender doctor --connect
```

重点检查：

- `blender.launch_ok=true`；
- `blender.version_ok=true`，即版本不低于 5.1；
- `mcp_connected=true`；
- `bridge.reachable=true`，表示 Blender 中的 MCP 扩展已启动并监听端口。

列出官方工具：

```powershell
.\.venv\Scripts\maker2.exe blender tools
```

查看当前场景对象：

```powershell
.\.venv\Scripts\maker2.exe blender call get_objects_summary
```

执行 Blender Python。代码必须把可 JSON 序列化的字典赋给 `result`：

```powershell
$toolArgs = @{
  code = "import bpy`nresult = {'objects': len(bpy.data.objects), 'scene': bpy.context.scene.name}"
} | ConvertTo-Json -Compress

.\.venv\Scripts\maker2.exe blender call execute_blender_code --args $toolArgs
```

在当前 Blender 场景中渲染缩略图：

```powershell
$render = .\.venv\Scripts\maker2.exe blender call render_thumbnail_to_path --args '{"output_path":"preview.png"}' | ConvertFrom-Json
$render.data.result.filepath
```

官方缩略图工具会把图片写入 Blender 本次运行的 MCP 临时目录，并在 `data.result.filepath` 中返回实际文件路径。传入的 `output_path` 用于保留文件名，不能指定任意外部目录。需要长期保存的预览或生产渲染应由镜头脚本复制到工单输出目录。路径由运行 Blender 的 Windows 主机解析，因此在 maker1/maker2 协作时应使用 maker2 本机路径。

## 镜头创作约定

写实人物镜头的主要质量来自人物资产、绑定、动作、材质、灯光和镜头设计。官方 MCP 负责让 Agent 操作 Blender、反复检查和试渲染；它本身不提供写实人物资产库。

建议按两阶段使用：

1. **创作阶段**：Agent 通过本接入层调用官方 MCP，自由摆姿、调动作、做镜头和试渲染。每个镜头使用独立目录，人物、动作、贴图和扩展都保存版本。
2. **生产阶段**：确认后冻结 `.blend`、依赖素材和固定设置，再由 maker2 后台 Blender 任务输出透明 PNG 序列、阴影层或完整镜头，最后进入 maker2 合成与质检。

不要用无人值守的 Agent 对话直接承担最终成片渲染。正式输出需要固定 Blender/扩展版本、帧范围、FPS、分辨率、采样和素材哈希。

## 安全边界

`execute_blender_code` 能在 Blender 的 Python 环境中执行任意代码，官方扩展中的弱沙箱不是安全边界。当前 maker2 接入只通过本机 STDIO 启动服务，没有增加公网或局域网 HTTP 入口。

不要把官方服务的 HTTP 模式直接绑定到 `0.0.0.0`，也不要让 maker1 直接向 maker2 发送任意 Blender Python。跨机协作应传镜头需求、素材、版本化 `.blend` 和受限渲染清单。

## 常见问题

- **`blender.exe --version` 以 `0xC0000135` 退出**：表示 Windows 找不到所需 DLL。先验证或重装 Blender；程序的版本号满足要求并不等于它能启动。
- **`mcp_connected=true`，但 `bridge.reachable=false`**：官方 `blender-mcp` 进程和协议正常，但 Blender 没打开，或 MCP 扩展未启用/未启动。
- **`MAKER_BLENDER_MCP_ARGS_JSON` 报错**：该配置必须是字符串数组，例如 `["--help"]`，不能是对象。
- **多个 Blender 同时运行时连接错实例**：默认端口只有一个。后续批量镜头应为每个任务启动独立 Blender 和独立端口。
