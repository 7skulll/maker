# M2 素材与人工交接

沿用 [M1](director_m1.md) 的 direct 两步流程。旧导演包也要通过 [M3 审阅](director_m3.md)。估时稿只导出草案；缺口标注未关联时先补齐 gap_overlays。新响应只有被选中的扩散镜头填写 task_id，多个镜头可引用同一任务号。其他镜头按 visual_source 与 asset_id 输出制作说明。Agent 挑选库存与方案，Python 校验引用、路径、真实性标签与预算。库存来自 brief.available_assets，文件存在性、授权适用范围、证据上下文仍需人工确认。

响应中 generation 字段示例

```json
{"generation":{"LIGHT-01":{"mode":"text","references":[],"duration_seconds":10,"cost_usd":"2.25","prompt":"固定机位，窗影从左向右缓慢移过空白桌面","avoid":"无人、无字、无历史事件复原","acceptance":"光向稳定，前后各留一秒"}}}
```

text 不带参考，image 一张，first_last 顺序为首帧、尾帧，multi_reference 至少两张。参考项为库存图片、扫描件或图解的 ID，或 task:LIGHT-01 形式的上游选片。上游使用后需人工提取参考帧。任务时长至少覆盖最长单镜，复用不同片段时由导演另核累计可用时长。

```sh
D=output/old_letter_demo/director
# 旧信夹具为估时稿，仅查看草案
.venv/bin/maker1 export-tasks "$D" --draft
# 仅当已有对应任务及实际候选时执行
.venv/bin/maker1 export-tasks "$D" --select LIGHT-01 --take incoming/LIGHT-01/take01.mp4
```

- generation/production.md 为制作说明，manifest.json 记录每镜来源与复用、证据缺口、任务和预算。仅当前清单 card_hashes 列出的 cards/*.md 可用。修订后重新导出。estimated 是估时草案，未校验配音前不作正式排期。
- ready 可并行，waiting 等待上游，selected 已人工选择，recheck 表示文件或需求变化，需重新指定候选。selections.json 按任务和需求指纹保留选择。重选同一需求覆盖当前选择，原始文件不动。只校验非空文件与 SHA-256，解码和剪辑验证留给 M4。
- estimated_spend_usd 视作任务清单以外的预留。整单估价按任务号计一次，已选片也计入。生成预算为零、禁用扩散或超预算时，暂停新卡并返回状态码 1，制作说明保留替代方案。价格为计划估算，不发起付费调用。
- 可选执行渠道：若使用 Google AI Pro 网页端（Google Flow + Gemini）执行任务卡，参数映射、实测边界与无会员降级路径见 [Google Pro 可选接入指南](google_pro_media.md)。
