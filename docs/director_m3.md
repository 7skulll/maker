# M3 分镜审阅与复验

在仓库根目录运行。导演包由 maker1 direct 生成。测试示例位于 output/m3_acceptance/，分别以 cinematic_science 与 ink_archive 为风格目录。

```sh
D=output/m3_acceptance/cinematic_science/old_letter_demo/director
A=tests/fixtures/director/old_letter
.venv/bin/maker1 review-plan "$D" --assets "$A"
```

本地打开 review.html。首屏按帧数排列镜头入口。每段包含问题、待证主张与取舍，各镜列出口播、画面贡献、焦点、切镜、标注、音效和库存。review.json 是检查结果。检查有阻断项时命令返回 1，仍会写出报告。旧信为估时稿，预期出现 timing。

--assets 指向库存相对路径的根目录，提供后复查和导出都要带上。小于 2 MB 的 PNG、JPEG 直接嵌入离线页面，分享页面前核对授权。未提供时仅审库存记录。图像是否可信、未知标识是否准确仍需人工判断。gap_overlays 以从 1 开始的字符串序号关联每处 evidence_gaps 与 overlay_id。

## 退回与复验

1. 在建议旁附理由保留，或在镜头旁选择退回并写明验收条件。点击下载审阅决定。离线页面不会直接写入工程。
2. 导入下载文件并刷新页面。若导入后仍有退回项，退出码为 1。决定写入 review_history.json，旧快照的决定不能重复提交。

```sh
.venv/bin/maker1 review-plan "$D" --assets "$A" --decisions ~/Downloads/decisions.json
```

3. 按 M1 流程再次运行 direct，退回原因自动进入请求。Agent 提交修改后的响应，再运行 review-plan。对照旧镜与新镜，逐项选择复验通过并说明依据，再下载和导入。原封不动的镜头不能单靠修订号解除退回。
4. maker1 export-tasks 在发卡前重查。技术错误和未关闭的退回项阻断正式导出。--draft 只放行估时，--select 在估时模式下默认只登记候选。旧卡不代表当前版本仍可执行。

## 验收记录

- 两个题材分别套用两套风格，使用固定结构化响应和共用入口。月相去掉库存，零生成预算，以连续坐标系、地影和地球观察窗区分月相与月食。首镜完成一次浏览器退回与复验，记录在 cinematic_science/lunar_phases_demo/director/review_history.json。
- 旧信包含两张排版生成的虚构测试扫描件。转运空白对应 [135,285)，经手人未知对应 [285,435)。预计时长 435 帧，正式导出受阻。扫描件不支持推断人物或地点。
- 回归覆盖重复构图、方向变化、证据缺失、超预算、未锁音轨、过期决定、未改稿复验和 HTML 文本转义。复跑使用 .venv/bin/python -m pytest tests/test_director_review.py。
- 由 Agent 检查文字及页面交互。固定响应回放无法证明对未见题材的自主创作质量。真实人工盲评、成片与静帧审片均未完成。音轨状态依据测试元数据，未试听。
