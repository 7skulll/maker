# 《AI 算力的钱从哪来？》预演交接 P01

用户对分镜 V1 回复“无建议，继续”，随后明确授权“授权写入 makerjobs 并推送 Windows 预演工单”。[导演保留理由](../../../output/prj_ai_compute_funding_001/r004/motion_v1/decision.json)仅涉及分镜切点。

- [Gitee 工单](https://gitee.com/guanyue-li/makerjobs/tree/master/jobs/compute_funding_r004_p01) · compute_funding_r004_p01 · preview · b4593fe 提交，931332f 补充单工单 .gitattributes 保留字节与哈希顺序，触发器不变。
- bundle_sha256 为 `d5a4e1ae5446bad04bd212f31e228a9e37506c869322557b41aecb1cea6d858c`。已核对本地及 Git 提交内文件字节。V1 纯 HTML，12 幕，主音轨为 75 秒 AAC，无独立 V2 媒体。1920×1080 / 30 fps / 2250 帧设计时间轴。预演预期 960×540 / 15 fps / 1125 帧。分幕边界向上对齐偶数帧，镜头与字幕按全局时间定位。
- [Maker 审计](../../../output/prj_ai_compute_funding_001/r004/motion_v1/audit/layer1_audit.json)通过。12 幕每幕抽检 3 帧。修正开场机柜与片名重叠，检查末段静帧。播放器已验证音轨可播放、K11 跳转、首尾边界与 15 fps 分幕。没有在 Mac 输出视频。
- 首次交接拉取 ready=false。等待 results/compute_funding_r004_p01/ 下的状态、QA、宫格及字幕。预计 Windows 工单库根目录下 local_outputs/compute_funding_r004_p01/compute_funding_r004_p01_preview.mp4，以返回状态为准。核对同版哈希和模式再看实际有声预演。后续仍需人工审片。

## 2026-12-27 回传复核

已拉取 [a43c4c0 回传](https://gitee.com/guanyue-li/makerjobs/tree/a43c4c0/results/compute_funding_r004_p01)。工单 931332f，preview。复算 Maker 本地包及 makerjobs 工单摘要，与 Windows 状态和 QA 一致。核对 35 条字幕正文和时间，只有文件末尾空行差异。11 个内部切点帧号与分幕表相符。

Windows 报告 NVENC，21.38 秒，缓存 0/12。960×540，15 fps，1125 帧，75 秒。双声道 AAC 48 kHz，起始偏差 0，音轨短 13.333 ms。−14.1 LUFS，真峰值 −1.4 dBTP，解码通过。

已看 Windows 封面与宫格。抽帧覆盖 K02–K10 和 K12，K02、K09 各两次。可见画面未见明显叠字或黑屏。K09 的金额、渠道和公司名同屏，需用正常速度检验阅读时间。尚无 K01、K11、首尾与切点前后帧的独立回传。未取得实际有声 MP4 及其文件哈希，动态审片待办。未批准终片。

Windows 实际文件为 `C:\Users\lenovo\Desktop\makerjobs\local_outputs\compute_funding_r004_p01\compute_funding_r004_p01_preview.mp4`，报告大小 3,135,023 字节。
