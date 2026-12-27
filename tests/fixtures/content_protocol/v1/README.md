# CP/1.0 母版与跨仓联调记录

Maker 维护此目录。对照 [实施书](../../../../docs/maker_architecture_upgrade.md) 和 [Draft X3、X4](../../../../../draft/docs/draft_architecture_upgrade.md)。[project.schema.json](project.schema.json) 与 [decision.schema.json](decision.schema.json) 定义结构。[SHA256SUMS](SHA256SUMS) 固定原始字节。修改前先在此登记兼容策略，获各仓确认后按摘要同步。尚未发布共享 libs 协议。

## 字段矩阵

| 生产 → 消费 | 字段和口径 | 缺失或冲突 |
|---|---|---|
| 全部 → M1 | schema_version=1.0，project_id、profile_id、stage、status、revision、parent_sha256、artifacts、decisions、gaps | 首版空父，其后用上一版 project.json 原始字节摘要。未知版本、占位、阻断缺口与 ready 冲突均拒绝 |
| 全部 → M1 | artifact 的 id、kind、path、sha256、depends_on。旧对象原样保留，新增对象新 ID 和路径。决定与缺口结构见 Schema | 拒绝绝对路径、越界、软链接、大小写碰撞、环、缺件和错哈希。禁止修改封存目录 |
| Recon → D5、M2 | research.claims 的 claim_id、version，evidence_links 的 claim_version、source_id、source_content_sha256、relation、verified，sources 的 content_sha256 | 缺证或版本失配退回补证。同 URL 换原文重新核验。最新 research_revision 采用完整快照 |
| D5 → M2 | script.sentences 的 sentence_id、kind、text、claim_refs、pronunciation、locked。joiner 拼接与 full_text、tts_text、script_full.md 标记正文、director_input.script 严格一致 | 发音映射独立。冲突报告各版本。多份脚本使用 Maker 可选 active_director_input_id 指定同目录视图，缺选择报告歧义 |
| D5 → M2 | beats 的 beat_id、sentence_ids、depends_on、payoff_for，visual_brief.beat_visuals，director_input 的 project_slug、title、brief、audience、estimated_duration_ms、evidence_gaps。风格预算只用已确认值 | 单独 director_input 可估时，未提供测量和用户依据不得锁音。兼容 maker_plan、质量报告与修订差异保留在原包 |
| Maker → M2 | 独立 --verification 文件含 input_sha256、decision_sha256、evidence_ref、listened、subtitles_checked、audio 对象。audio 内含 audio_path、subtitle_path、audio_sha256、subtitle_sha256、audio_duration_ms，路径相对该核验文件 | 由操作者核实真实记录后提供。定稿绑定 script.json，音频时长用 ffprobe，字幕时间与正文核验。文件字段不能独立证明观察者身份 |
| M2 → M3 | response.content_links 按 shot_id 指向 beat_ids、可选 sentence_ids、depends_on 镜号。缺具体句默认覆盖引用段落全句。storyboard.lineage 保存父边、摘要、镜头时段 | 缺镜、漏句、漏段和失效锁定阻断。cp impact 可读取已有决定数组，node 取 sentence:S1 等，或按 scope 和 subject_id 定位。只分类保留与待审，不签发决定 |
| M3 → M7 | content_map 含 project_id、account_id（取 profile_id）、script_revision、script_project_sha256、job_slug、fps、total_frames、audio_sha256、content_digest、shots。每镜含帧、毫秒半开区间、引用、act_id、media_path、source_in_ms、render_sha256 | 终片逐镜 approved 并提供导演目录 review_record.json，含 scope=preview、decision=approved、actor、time_utc、evidence_ref、watched_with_audio、按序 shot_ids、content_digest、bundle_sha256、observed_artifact_sha256。另核实预演工单和实际视频原件 |
| M7 → Reviewer、R6、D7 | kind=timeline_mapping，新增 final_revision、bundle_sha256、qa_sha256、state_sha256、timeline_digest。去掉 timeline_digest 后排序键、紧凑 UTF-8 JSON、不转义中文，取 SHA-256 | final_revision 与发布登记的 release_revision 各自保存。Reviewer 关联真实发布，不将技术记录当作发布、效果或审批。D7/R6 已验证隔离样例，参见 [X4 绑定和回执](../../../../docs/x4_release_binding.md) |
| M1 → M8 | resume 请求含 revision_sha256、step、input_digest、config、tool_version、external、estimate_micros。settle 传 key（领取返回的 request_key）、token、state、output、cost_micros、evidence、input_tokens、output_tokens | 金额按美元百万分之一计。运行中先查进程或供应商，unknown 不重发。核账后 succeeded 复用或 retryable 再领取。局部摘要需包含引用、上下文、提示词、画像、模型和预算策略。不得包含密钥 |

## 本仓回归

从 Maker 根目录执行。当前虚拟环境的 maker1 启动脚本需设置 PYTHONPATH。以下命令只产生离线记录。

```bash
export PYTHONPATH=.
F=tests/fixtures/content_protocol/v1
M=.venv/bin/maker1
T=$(mktemp -d ./output/cp.XXXXXX)
(cd "$F" && shasum -a 256 -c SHA256SUMS)
.venv/bin/python -m pytest -o addopts= -q tests/test_content_protocol.py tests/test_director_{contracts,core,review,routing}.py
"$M" cp publish "$T/store" "$F/fixture_signal_r1"
"$M" cp publish "$T/store" "$F/d5_export"
"$M" cp publish "$T/store" "$F/d5_export"
"$M" cp rebuild "$T/store" fixture_signal
"$M" cp inspect "$F/d5_export" > "$T/intake.json"
"$M" direct "$F/d5_export" --output "$T"
"$M" cp impact "$F/script_branch_1" "$F/shots.json" > "$T/a.json"
"$M" cp impact "$F/script_branch_2" "$F/shots.json" --previous "$T/a.json" > "$T/b.json"
# 同一父版的另一候选，预期 STALE_PARENT
"$M" cp publish "$T/store" "$F/fixture_signal_r2_c2_updated"
```

两个 script_branch 分别基于 research r1、r2，专供比较，不串行发布。C2 从 58.0 改为 64.5，受影响节点为 C2、S2、B2、H2、S2 配音、H2 渲染、混音和整片。S1、H1 保留。测量重排时提供上一版 shots 时长、--previous 与本次 --verification。新旧稳定 cue 对齐后输出建议区间，不覆盖 edit 或锁定项。

fixture_signal_* 六个研究样例取自 Draft 同名测试目录。corrupted、placeholder_zero 预期 HASH_MISMATCH，missing_decision 预期 MISSING_DECISION，unknown_major 预期 UNKNOWN_VERSION。缺文件由原作者补齐后复验。STALE_PARENT 先取最新父版，核对 changed、incoming、overlap，依赖或决定冲突交原负责人。索引丢失执行 rebuild，封存损坏须恢复原件。脚本 scripts/cp_master.py 仅供维护时重新生成 Schema、派生样例与摘要，验收前不得刷新摘要掩盖漂移。

## X3 与 X4 证据

```bash
PYTHONPATH=../draft/src:. ../draft/.venv/bin/python -B scripts/probe_draft_export.py ../draft/tests/fixtures/content_protocol/v1/fixture_signal_r1 "$T/probe"
"$M" cp inspect "$T/probe/registry/fixture_signal/revisions/000000002"
PYTHONPATH=../draft/src ../draft/.venv/bin/python -B - <<'PY'
import json
from planner.store.video_feedback import VideoFeedbackStore
with open("tests/fixtures/content_protocol/v1/timeline_fixture.json") as f:
    print(VideoFeedbackStore.map_retention_interval_to_beats(drop_start_ms=500, drop_end_ms=1500, timeline_mapping=json.load(f)))
PY
```

- 两端分别加载各仓 .venv/lib/python3.13/site-packages/libs，实测 7skulll-libs 3.0.0。Maker 用本仓 CP 校验，Draft 用自身 D5 导出器和 D7 区间函数。Reviewer 独立环境直接启动缺少 libs，通过 PYTHONPATH 加载同级 libs 3.0.0 源码。Recon 环境待对方登记。
- D5 使用 mock 管线。原样导出冻结在 d5_export，project.json 摘要 ea1444b73571856aff866acf482cabf271d1e6a6d6447c54b710383a25c96f79，director_input.json 摘要 c053c34970b468a1138cb7c0a55453e57dd81108298fa6dec818cfeeb288c434。Maker inspect 输出含末尾换行的摘要 4663fc7b9f657f6dcf856c6708a640e1a276d31a105d9cb8f3301fff92dda665。实际 C2 在 S3。缺少定稿决定，audio_locked=false。
- 第二次独立探针中 Draft 调用 Maker 注册器两次，返回相同 revision=2，重放标志依次为 false、true，封存摘要 235ce542673a793705d41171135e73ba5d86ad65e0ae577ffc58ab59b501d485。Maker inspect 摘要 64dab9df32c25a8c3981df59c5504feb626cf62de30b35605b091edf5481c5cb。新跑的质量报告含耗时和评审差异，整包摘要允许变化。仅对同一次导出的重投验幂等。
- timeline_fixture 仅为技术夹具。Draft D7 实测 500–1500 ms 各覆盖 H1、H2 500 ms，发布修订为空。正式数据用 `maker1 cp mapping ROOT PROJECT PARENT_SHA GIT_JOB RESULTS`，传实际 Git 工单目录和 Windows 同版回传。未执行真实成片或平台登记。
- 跨仓状态待复核。放行按 R4 → D1、D5 → M2、M7 → Reviewer/R6/D7 顺序。各方提供独立环境、命令、原包与输出摘要、预期和实测、失败与回退记录。用户终审另列。已取得 Reviewer、R6、D7 隔离测试回执。实际定稿、真实发布和正式反馈仍待验。

### Reviewer 导入探针

在空的 Maker 临时目录验证同一份夹具重复导入。未建立发布记录。

```bash
PYTHONPATH=../reviewer:.. ../reviewer/.venv/bin/python -B - <<'PY'
from tempfile import TemporaryDirectory
from mappings.service import import_mapping, Storage
with TemporaryDirectory(dir="output") as root:
    db = Storage(root)
    for _ in range(2):
        r = import_mapping(db, "fixture_signal", path="tests/fixtures/content_protocol/v1/timeline_fixture.json")
        print(r["mapping_id"], r["deduplicated"], r["timeline_digest"], r["release_revision"])
PY
```

实测同一 mapping_id，deduplicated 先 false 后 true，timeline_digest 为 33a2f5d23e993eacbdd98fe5c1b2531280071c030dd0e0b4e6c80806162c0ac3。Reviewer 默认用 final_revision=3 回填 release_revision，而 D7 对同一夹具返回空发布修订。正式绑定须显式核实实际发布修订，禁止把回填值当作已发布证据。多版 CP 包中新时间轴排在旧时间轴之前，建议同时提供精确的 mapping_path。

同一成片多次发布的正反例见 [X4 双向复验](../../../../docs/x4_release_binding.md#同一时间轴多次发布复验)。映射摘要相同不能推定发布版相同。保留作品登记、当前 GET、归因证据和审批序号，撤回后旧批准不得再次投递。
