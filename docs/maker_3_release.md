# Maker 3.0 生产候选交付

**建议先用一件已获授权的作品试运行。正式生产联调待验。** 本轮只改 Maker。Reviewer 的映射和历史隔离修复来自其最新代码。Maker 负责校验、交接去重、失败恢复、回执核对与复验。

## 升级前后

对照 [上版](../tests/fixtures/x4_multi/before.json) 和 [本版](../tests/fixtures/x4_multi/summary.json)，两者的成片修订均为 3，时间轴摘要均以 222f6a92 开头。

| 可观察结果 | 上版 | 本版 |
|---|---|---|
| 两种登记顺序中正确的归因及证据 | 2/4 | 4/4 |
| 同一库内第二件作品正确绑定 | 0/2 | 2/2 |
| 同作品 5 类旧请求后仍为新版 | 2/5 | 5/5 |
| 新版留存、观测与旧复盘 | 混入旧镜头与快照，旧反馈转指新版 | 只命中 H2，无旧快照，旧反馈保留 7 |
| 上版发现的不同阻断类型 | 10 类 | 本轮复验未复现 |
| 下游证据 | 两个独立库各取首个有效绑定 | 两种顺序均在同库验证，收到 12 份隔离回执 |
| 断点恢复 | 每次手工提供全历史 | 本地项目账本，四路并发只发一份，丢失交接可按原 ID 重试 |

[分镜依赖测试](../tests/test_content_protocol.py) 中改第二句保留第一句和第一镜两项审批，仅第二镜需重渲。第一句配音由 30 帧延长至 45 帧时，第二镜区间从 [30,60) 移至 [45,75)，锁定冲突单列。只改混音时仅音频母带和总输出失效。Draft D5 实际导出、Maker M2 读取及重复提交均复验，重投仍为修订 2。上述为技术样例，未测真实工时、费用、画质与盲评结果。

## 一件作品的交接

1. 沿用 Audio-First、Windows 动态预演、用户审片、重新编译终片、终片 QA 和复审。保留同版哈希和用户依据。Reviewer 提供真实登记请求和响应、映射响应、当前 GET、获批反馈 CP 目录。每次处理最新状态，按审批序号交接。来源可信度和 GET 时效由经办方确认。
2. 在 Maker 根目录执行。使用持久本地项目目录，测试和生产目录分开。event.json 为单个对象，文件相对该对象所在目录。撤回使用原版登记，可省略当前 GET。

```json
{
  "registration": "registration.json",
  "publication": "publication.json",
  "mapping_receipt": "mapping_receipt.json",
  "current_publication": "current_get.json",
  "feedback": "reviewer_feedback_cp"
}
```

```bash
export PYTHONPATH=.
M=.venv/bin/maker1
"$M" cp prepare-feedback "$REGISTRY" "$M7_PACKAGE" "$EVENT" > "$REQUEST"
"$M" cp feedback-status "$REGISTRY" "$PROJECT_ID"
```

3. 仅在退出码为零、plan 为 deliver 或 retract 且含 arguments 时交给对应目标。返回 duplicate 或 stale 时不发送。D7 传给 VideoFeedbackStore.ingest_review_feedback，R6 传给 import_reviewer_feedback。目标方提供本地存储、草稿版本或观测上下文。原样回传 delivery_id、arguments_digest、target 及原生函数返回值 result。见 [D7 样例](../tests/fixtures/x4_multi/7/draft_7_approved.receipt.json) 和 [R6 样例](../tests/fixtures/x4_multi/7/recon_8_approved.receipt.json)。

```bash
"$M" cp ack-feedback "$REGISTRY" "$PROJECT_ID" "$RECEIPT"
"$M" cp feedback-status "$REGISTRY" "$PROJECT_ID"
```

4. pending 表示未取得有效回执。先向消费方按 ID 查原结果。确认遗失后刷新 GET、核对 Reviewer 最新决定，原 prepare-feedback 命令附 --retry。不得并发强制重试。已撤回旧批准不能恢复。重复提交相同回执幂等，冲突保留首份并停查。recorded 只表示原始返回已入账。系统不会自动联网、正式放行或替用户批准。
5. 停用时停止新交接，保留原 CP、请求、回执和项目目录下 feedback.sqlite。停写后一起备份。重建项目索引不会恢复丢失的交接账本。发现缺失时先恢复备份并与目标方对账，禁止从空库重发。已消费的反馈按 Reviewer 正式撤回流程处理。

## 可直接转发给各项目 Agent 的提示词

先给 Reviewer，收到材料并经 Maker 核验后再给 D7 和 R6。三个项目均保留原有权限和审批边界。没有真实作品、审批或目标环境时，列出缺口并停止，不使用测试包代替。

**Reviewer**

> 仅在 Reviewer 处理本次 Maker 生产验收。选用已获授权、已发布且有真实审片记录的同一件作品，核对 Maker M7 包和显式 release_revision。请交回原始映射导入响应、登记请求与响应、带采集时间的当前 GET、版本历史、同版归因证据，以及用户已批准且观测成熟的 D7 叙事和 R6 选题反馈 CP 包。若已有多版，核验旧版隔离。不要为测试重发作品、覆盖登记、伪造审批或撤回真实反馈。缺材料时列出缺口。

**Draft D7**

> 仅在 Draft 消费 Maker 交给你的真实 D7 请求。核对项目、账号、当前发布与获批反馈，按 arguments 调用 VideoFeedbackStore.ingest_review_feedback，提供实际草稿版本。返回 JSON，原样保留 delivery_id、arguments_digest、target，以 result 装入完整原生返回值，另附同版命中镜头和提案记录。不要自动改写草稿、画像或全局提示词。无法验证的项目请停止并说明。

**Recon R6**

> 仅在 Recon 消费 Maker 交给你的真实 R6 请求。核实 tracking_manifest、同作品同发布版观测和窗口成熟度，按 arguments 调用 import_reviewer_feedback。返回 JSON，原样保留 delivery_id、arguments_digest、target，以 result 装入完整原生返回值，另附观测与候选记录。保持正式阈值，不自动应用权重。无法验证的项目请停止并说明。

## 复验范围

```bash
PYTHONPATH=. .venv/bin/python -B scripts/probe_x4.py
PYTHONPATH=. .venv/bin/python -B scripts/probe_x4_multi.py
.venv/bin/python -m pytest -o addopts= -q tests/test_x4.py tests/test_content_protocol.py tests/test_director_{contracts,core,review,routing}.py tests/test_video_handoff.py tests/test_contracts.py tests/test_concurrency_and_revisions.py
```

本轮 127 项针对性回归通过。FastAPI TestClient 发出一条依赖弃用警告。未执行 Windows 像素计算、付费合成、平台发布或用户代审。正式结论须另核验真实生产来源、审批和对应消费记录。
