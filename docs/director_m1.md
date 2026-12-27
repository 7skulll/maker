# M1 导演草案

在仓库根目录运行。若 maker1 来自旧安装，可用 uv pip install --offline --no-deps --reinstall . 更新本项目。

```sh
.venv/bin/maker1 direct tests/fixtures/director/lunar_phases/brief.json
```

将 output/lunar_phases_demo/director/request.json 交给创作 Agent。文件含简报、完整口播、字幕、手册、六项指令、上一版与 JSON Schema。按 instructions 输出一个符合 schema 的 JSON，原样带回 request_id，保存为 response.json。命令本身不联网。仅向获授权的 Agent 提供项目内容。

```sh
.venv/bin/maker1 direct tests/fixtures/director/lunar_phases/brief.json --response response.json
```

修订时在上述两次调用都附加相同的参数，例如 `--style ink_archive/v1 --feedback '用墨线标记视线，保留坐标'`。先生成新请求，再提交新响应。输入、上版、反馈或指令变化都会使旧请求失效。同一目录串行操作。换音轨走 M0 重排，换口播可另开项目。

- storyboard.json 是当前修订的完整记录。plan 是 M0 DirectorPlan，response 保存美术、构思和调度。rhythm 按镜列出每秒动作数与镜尾观察起点，links 列出相邻镜头变化。重复构图与方向提示仅供核对。
- 在响应中用 locked 与 lock_reason 标记保留镜头。已锁镜头或段落发生冲突时拒绝写入。成功修订会归档上版到 revisions/。
- narrative.json 和 art_direction.md 是派生阅读文件。estimated 仅供估时。audio_locked 沿用 M0 时间轴元数据，没有核验实际音频文件、原件或成片。
- tests/fixtures/director/*/creative.json 为离线响应正文，测试补入当次 request_id。用 .venv/bin/python -m pytest tests/test_director_core.py 复验。两个示例都是测试输入，旧信为虚构。不可作为史料或真实审片记录。
