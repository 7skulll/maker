# 《AI算力的钱从哪来？》立项书

2026-12-27 · Maker 3.0 首件真实生产闭环 · 项目 ID `prj_ai_compute_funding_001`
**用户已带声审阅 P01 全部 12 镜并通过。[F01 终片工单](final_f01.md)已推送，待 Windows 回传和终审。** 未发布、未投递反馈、未封存 M7。
**分镜 V1 按用户“无建议，继续”保留，已获授权将 Windows 预演工单推送至 makerjobs。Windows 已回传，技术核验通过，待实际 MP4 有声审片。** 仅限预演。未启动终片、发布、反馈或生成 M7。

[本地有声动效](../../../output/prj_ai_compute_funding_001/r004/motion_v1/play.html) · [本机代表静帧](../../../output/prj_ai_compute_funding_001/r004/motion_v1/late.jpg) · [预演交接记录](preview_p01.md)

## 分镜 V1 初次送审记录

[逐镜试听与构图稿](../../../output/prj_ai_compute_funding_001/r004/index.html) · [逐镜审阅与意见导出](../../../output/prj_ai_compute_funding_001/r004/verified/prj_ai_compute_funding_001/director/review.html) · [授权记录](../../../output/prj_ai_compute_funding_001/r004/authorization.json) · [音频核验](../../../output/prj_ai_compute_funding_001/r004/verification.json) · [本轮产物索引](storyboard_r004.json)

- MiniMax speech-2.8-hd，项目男声 male-qn-jingying，主体语速 1.04。分五段合成，第七句另试两次，采用 S7b。「称」指定 cheng1，转读数字与专名，原稿与字幕正文保持一致。接口费用未独立核账。
- WAV 48 kHz / 24 bit / 双声道，75.000 秒，实测 −14.18 LUFS、−1.50 dBTP。逐段实听，用词级定位、停顿和实听校正 35 条字幕，分镜以全局 30 fps 半开区间计时。无背景音乐或音效。
- 5 段 12 镜，2250 帧。技术错误 0。K02、K03、K05、K07、K08、K10、K11 涉及主体或视线转移，切点需逐镜复核。待人工核对两项参考素材的标注和未来实际画面与声音衔接。审阅图为构图示意，未生成视频帧。
- 审阅时重点看 K07 采购生效条件与担保上限的区分、K09 多个读数是否过密、K10–K11 有无误导因果。初始分镜保留 pending 字段。收到用户继续指令后已单独记录 7 处导演取舍，未代审动态画面。

## 创作简报

面向关心 AI 商业模式、不了解机房融资的 B 站观众。用一个问题串起全片「客户已经签了算力长单，机房开工的钱从哪来？」让观众能分清签约、建设付款、交付和回款的时间差。用证据解释融资机制，不预测股价。

- B 站横屏 1920×1080，30 fps，中文口播，60–90 秒。为便于两端传同一整数，首稿按 75 秒估时，最终依真实音轨校准。
- 建议从同一张资金流图展开，交付和付款分色，可能的支持关系画虚线。图示与新闻证据分开。本版采用原创矢量示意，既有图层不直接使用。
- 候选结构为开场提问 → 订单与现金到账的时间差 → 经核验的机房案例 → 资金流与风险承担 → 回到续约、融资、交付三个观察点。若缺乏最新案例证据，改用有可靠出处的机制讲解，明示假设。无需为了保留旧版七页而塞满数字。
- 预期复盘问题为开场是否留住观众、数字段与机制图是否出现留存跌落、哪些问题引起有效讨论。只在真实发布后按同版 D1/D7 数据判断。

## 历史材料与身份边界

[来源清单](sources.json) 给出相对本目录的原件路径和只读校验摘要。只作为选题、版式和查证线索。

| 来源 | 可追溯依据 | 使用限制 |
|---|---|---|
| Recon | [原交接](../../../../recon1/data/exports/handoff_20261213_ai_debt_crack/HANDOFF_TO_DRAFT.md)，新闻记录 lead_b5f58e271363、lead_90ea77f72bdc | 重查原文、更新、撤回及口径。原交接未构成此次研究包 |
| Draft | [七页轮播稿](../../../../draft/workspace/exports/handoff_20261213_ai_debt_crack/创作Brief_小红书轮播.md)，tr_4f5052b949b44374 | tech_alpha 为小红书旧稿标识，不能推断 B 站账号或视频审稿结果 |
| Maker | [原清单](../../../output/ai_debt_crack_bilibili/release_r1/manifest.json)，[可编辑图层](../../../output/ai_debt_crack_bilibili/release_r1/ai_debt_crack_bilibili_16x9_editable.html) | prj_ai_debt_crack_20261213 及旧 release_revision 1 仅供追溯。旧片 39.60 秒，音轨静音，字幕至 42 秒，禁止沿用其时间轴或审批 |

## r004 接收记录

[核查摘要与四版哈希](intake_r004.json) · [逐字稿](../../../../draft/workspace/exports/handoff_20261227_prj_ai_compute_funding_001_r004/script_full.md) · [脚本决定](../../../../draft/workspace/exports/handoff_20261227_prj_ai_compute_funding_001_r004/decisions/decision_script_1.json)

- Recon r001 → r002 → Draft r003 → r004 逐级核验通过。r002 的 8 份原件未改。r004 共 18 件，脚本、分段和视觉简报与 r003 相同。目标为 bilibili，包内账号和画像为 knowledge_video，不据此认定实际平台账号或发布授权。
- Maker 只读检查和 ProductionPlan 校验通过。10 句、5 段、7 条事实引用的版本及来源摘要关联一致。本次未独立复核外部报道。分段 B5 回答 B1 提出的 Q1。初估 75.167 秒。以逐字稿 S1 为开头，不替换成推荐钩子。
- Draft 标记 ready，决定作用域为 script。记录绑定当前脚本，未能独立读取所引聊天原文。随后用户已在 Maker 直接确认该决定，见上方授权记录。初次核查摘要保留原状。摩根大通资管图表、SEC 文件仅供参考，资金流图原创重绘。
- 复核入口为 Maker 根目录下的 `PYTHONPATH=. .venv/bin/maker1 cp inspect ../draft/workspace/exports/handoff_20261227_prj_ai_compute_funding_001_r004`。本次未登记生产工单、未发起付费调用。

## 后续边界

分镜审阅后按用户指示修订，制作按[制作标准](../../video_production_standard.md)分阶段推进。发布前核实 B 站实际账号和旧片发布记录。正式 M7、独立发布版本、同版观测和 D7/R6 审批另行核验。
