# 《AI 算力的钱从哪来？》F01 终片工单

用户在本项目确认“已带声看完，12 镜全部通过，按原版推送终片”。[P01 审片记录](../../../output/prj_ai_compute_funding_001/r004/final_v1/preview_review.json)保存同版工单哈希、状态、QA 和逐镜决定。依据为用户在 Windows 实听实看。预演 MP4 未同步到 Mac，文件摘要留空。

[终片工单](https://gitee.com/guanyue-li/makerjobs/tree/master/jobs/compute_funding_r004_f01) · [审计](../../../output/prj_ai_compute_funding_001/r004/final_v1/audit/layer1_audit.json) · [静帧](../../../output/prj_ai_compute_funding_001/r004/final_v1/stills.jpg)

- 版本为 Draft r004、分镜 V1、预演 d5a4e1ae。F01 独立生成 12 幕，按全局原始帧还原分幕，沿用同一图解逻辑、音轨及 35 条字幕。1920×1080，30 fps，2250 帧，75 秒。纯 HTML V1，无额外媒体同步。
- 终片提交 5576640，7036a76 补齐 Windows 字节及排序设置，触发器与内容未改。工单 SHA-256 为 `ca55aa2435db1cffa5455d3e6e9e74a41688cc5ad2e23a343c6e481b2a55518d`。已核对远端提交及本地文件。Mac 审计 36 个采样点，另验 24 个首尾帧定位。无溢出、安全区违规、缺失字体或绝对路径。
- 等待 Windows 回传 results/compute_funding_r004_f01/ 的终片 QA、状态、封面、宫格、SRT 及切点复核。实际视频路径以 rendered_state.json 为准。要求另报 MP4 文件 SHA-256。
- 当前只完成工单交接。未完成终片复审或 M7 封存。现有 M7 封存器按 video_clips 校验，此项目为纯 HTML，后续封存前须校验对应 HTML 及镜头映射。不得用工单哈希冒充 MP4 摘要或凭空填写发布修订。
