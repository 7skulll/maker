# X4 成片与发布修订绑定

**状态为待复核。** 已取得四仓实际代码运行的离线消费回执。M7 的媒体、Windows QA、平台作品、观测、审批及撤回均为测试数据。没有真实作品发布、用户复盘审批或生产环境回执。

## 单版基线与字段约定

早期 [Reviewer 联调报告](../../reviewer/docs/cross_system_verification.md) 中的成片和发布修订都是 3。其 [映射服务](../../reviewer/mappings/service.py) 优先读导入参数，然后依次查 release_revision、published_revision、final_revision。[发布登记](../../reviewer/ingest/service.py) 在请求未指定时会把映射中的值写入 production_ref。仅看登记响应无法分辨修订来源。

[Recon R6](../../recon1/workbench/analytics/feedback.py) 用 production_ref.release_revision 匹配观测。[Draft D7](../../draft/src/planner/store/video_feedback.py) 摄入时兼容 published_revision，内部区间映射单独从 timeline_mapping 读取修订。首轮原包直传时，D7 顶层提案为 7，内部归因仍为空。当前适配器把显式核验的发布修订传入 D7 区间参数。

| 数据 | 负责方与规则 | 本轮实测 |
|---|---|---|
| script_revision | Draft 脚本在项目中的 CP 修订 | 2 |
| final_revision | Maker M7 成片 CP 修订，必须等于当前 final 清单 revision | 3 |
| release_revision | Reviewer 发布登记请求 production_ref 显式正整数，核对导入和登记回执，不能从成片推算 | 7 |
| timeline_digest | 始终引用封存 M7 时间轴。原件移除 timeline_digest 后按 CP 规范复算 | 222f6a92134a328a7ace8a2493a23bb3d15c4684b4dccf2ee4af6e8246bc972f |
| feedback_revision | Reviewer 的独立反馈链，不占用 Maker 项目编号 | 1、2 为叙事、选题测试反馈，3、4 依次撤回 |

与 Reviewer 样例逐字节对照，timeline_mapping.json 的文件 SHA-256 均为 095f41e371c259474d95b81f62644094d862022f4f3c8f09f8252c2be191a991。同一成片在两次隔离测试中绑定了不同的发布编号。

## 操作与回退

1. 保留原始 M7 包。Reviewer 导入该 CP 目录时显式指定发布修订，保留导入回执。实际发布登记由 Reviewer 负责，保存原始请求和响应。原始请求需有账号、平台、平台作品 ID、mapping_id 和显式 production_ref.release_revision。只提供 URL 或默认回填值时停在待核实。
2. 使用下述 bind-release 做本地只读校验。导入回执可用原始响应，样例只保留绑定字段，去掉机器路径及重复映射体。核对账号、项目、工单、时基、映射 ID、CP 摘要、成片修订、发布修订和时间轴。published_revision 如有提供须与 release_revision 一致。相同编号允许显式绑定。
3. Reviewer 反馈包须为 ready，核对决定、操作者、反馈摘要、证据、作品、发布和目标系统。每次使用最新有效生命周期记录，按 Reviewer 链顺序处理撤回。单包校验不能证明不存在后续撤回。Maker 不改反馈、审批、指标或画像。
4. 输出 arguments 用于本地调用。D7 对应 VideoFeedbackStore.ingest_review_feedback，R6 对应 import_reviewer_feedback，存储与观测由各自环境提供。D7 的 timeline_mapping 是调用参数，timeline_digest 指向 M7 原件。用 arguments_digest 校验整组参数，禁止将参数视图写回 CP 或重新当作 M7 原包导入。consumer_status 固定为 unconfirmed，须另查消费者回执。
5. 历史负例中同一时间轴再次请求发布第 8 版时，[旧 Reviewer 回执](../tests/fixtures/x4_offline/duplicate_import.json) 仍保留第 7 版。本次新版已按发布修订隔离。遇此冲突，Maker 返回 RELEASE_REVISION_MISMATCH，保留旧版与待处理请求，交 Reviewer 核实多次发布关系。不得覆盖原件、改摘要或借旧反馈归因。未具备明确登记与反馈时仍可独立使用 M7 技术映射。

## 复现

在 Maker 根目录执行。前两条 CLI 只读已冻结的夹具。运行四仓探针需要同级 reviewer、draft、recon1 和 libs、各自虚拟环境及 Reviewer 的 x4_* 测试脚本。探针用 Reviewer 的 FastAPI TestClient，在 Maker/output 内新建隔离目录。仅测试数据库使用 fixture_x4_only 模拟审批和撤回，未连接发布平台。Reviewer 的 M7 测试入口当前引用本机 Maker 夹具路径，迁移机器前须核对。

```bash
export PYTHONPATH=.
X=tests/fixtures/x4_offline
M=.venv/bin/maker1
"$M" cp bind-release "$X/m7" "$X/registration.json" "$X/publication.json" "$X/mapping_receipt.json"
"$M" cp bind-release "$X/m7" "$X/registration.json" "$X/publication.json" "$X/mapping_receipt.json" \
  --feedback "$X/reviewer/artifacts/fixture_signal/cp_feedback/rev_0001"
.venv/bin/python -B scripts/probe_x4.py
.venv/bin/python -m pytest -o addopts= -q tests/test_x4.py tests/test_content_protocol.py tests/test_director_{contracts,core,review,routing}.py
```

## 实测证据

- [源码与回执摘要](../tests/fixtures/x4_offline/receipt_index.json)、[绑定记录](../tests/fixtures/x4_offline/binding.json) 和 [四次校验记录](../tests/fixtures/x4_offline/checks.json) 可按摘要核对。时间戳、发布 ID 和反馈 ID 随独立试验变化。
- [Reviewer 归因](../tests/fixtures/x4_offline/attribution.json) 和 [Draft 回执](../tests/fixtures/x4_offline/draft_receipt.json) 均指向第 7 版。500–1500 毫秒各覆盖 H1 和 H2 500 毫秒。当前草稿第 10 版与旧片隔离。重放后仅一项提案，撤回后为零。窗口未满、零分母、错修订和错摘要分别阻断。
- [Recon 回执](../tests/fixtures/x4_offline/recon_receipt.json) 恢复 video_shadow/1.0，选题重复导入去重，叙事反馈不进入调权。D1 成熟、同一时刻的 D7 未满。最小分组 3 时单样本被拦截。测试脚本另用阈值 1 检查版本与来源，不改变正式阈值。撤回后旧消息重放被忽略，未应用权重。
- 四个反馈 CP 包均经 Maker、Draft、Recon 校验。生产放行仍需同一真实成片的 Windows 交接和用户审片依据、Reviewer 明确发布登记及获批反馈、R6 与 D7 对应作品的真实消费记录。

## 同一时间轴多次发布复验

[上版记录](../tests/fixtures/x4_multi/before.json) 和 [本版记录](../tests/fixtures/x4_multi/summary.json) 共用同一 M7 包。每个顺序在独立 Reviewer 库内登记两件作品，各自的两个版本共用消费端存储。Mac 仅调用本地测试接口。审批、平台数据与媒体均为夹具。

| 作品登记顺序 | 旧归因 | 本版归因、证据和建议范围 | 映射导入两遍 | 原始回执 |
|---|---|---|---|---|
| 7 → 8 | 7、7 | 7、8 | 新建两条，重复两条均复用 | [6 份](../tests/fixtures/x4_multi/7) |
| 8 → 7 | 8、8 | 8、7 | 新建两条，重复两条均复用 | [6 份](../tests/fixtures/x4_multi/8) |

同一作品换版另测 7 → 8。GET 返回该作品的实际历史行。仅更新元数据、仅附原 mapping_id、旧键重放、新键重放、无键重放后均保持 8。新键或无键发低版均返回 409。旧键响应仍可能缓存 7，交接前须读取当前 GET。新版窗口未成熟，未复用旧快照，留存区间只命中 H2。换版后补建旧反馈仍指向 7。

每轮下游顺序固定为批准 7、批准 8、重复批准 7、撤回 7、旧批准 7。R6 和 D7 直连有效版本均为 [7]、[7,8]、[7,8]、[8]、[8]。经 Maker 交接仅三次实际调用。每个目标各返回两次批准和一次撤回结果，Maker 逐份核验。R6 测试阈值为 1，未调整正式阈值或应用权重。D7 仅生成提案。双向顺序指 Reviewer 登记顺序。

复现命令为 `PYTHONPATH=. .venv/bin/python -B scripts/probe_x4_multi.py`。检查输出目录中两组 orders 的 blockers、deliveries 和 production_status。测试库与原始请求留在 Maker/output 内。早期样例只用于兼容性验证。生产交接和回退见 [生产候选交付](maker_3_release.md)。
