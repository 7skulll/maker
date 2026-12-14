# Maker 媒体制作系统

独立运行的本地优先媒体制作系统，支持人工（Web UI）与 Agent（REST / CLI）提交素材与制作要求，输出可预览、可局部修改、可校验、可下载的 **短视频**、**图文卡片**、**图文文章** 及 **混合交付包**。

- 固定复用 [`7skulll/libs@bf7c557`](https://github.com/7skulll/libs/commit/bf7c55756a4c0e7024a7ef448cdf177764e1dcc6)
- `libs` 复用清单与能力缺口见 [docs/libs_gaps.md](docs/libs_gaps.md)

## 快速开始

### 1. 安装依赖

```bash
uv venv .venv --python 3.13
uv pip install --python .venv/bin/python -e ".[dev]"
```

需要本机已安装 `ffmpeg` / `ffprobe`；图文卡片默认使用 Playwright Chromium（若未安装浏览器可设置 `MAKER_USE_PLAYWRIGHT_RENDERER=false` 自动回退至 Pillow 渲染）。

### 2. 启动服务与工作台

```bash
# 启动 API（含 Web UI 与内嵌后台 Worker）
.venv/bin/maker-api
# 打开 http://127.0.0.1:8000

# 或独立运行后台 Worker 进程
.venv/bin/maker-worker
```

### 3. CLI 使用示例

```bash
.venv/bin/maker create-project "手冲咖啡壶项目"
.venv/bin/maker upload prj_xxx ./product.png --role product_photo
.venv/bin/maker submit prj_xxx ./request.json --idempotency-key demo-1
.venv/bin/maker status job_xxx
.venv/bin/maker approve job_xxx --stage preview --plan-revision 1
.venv/bin/maker manifest job_xxx
```

### 4. 运行测试

```bash
.venv/bin/pytest -v
```
