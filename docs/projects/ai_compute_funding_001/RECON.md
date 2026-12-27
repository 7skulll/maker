请只在 /Users/macbook/Desktop/recon1 工作。为 Maker 3.0 首件《AI算力的钱从哪来？》更新事实并交付真实 R4 CP/1.0 研究包。只读立项书 /Users/macbook/Desktop/maker/docs/projects/ai_compute_funding_001/README.md 与同目录 sources.json。新 project_id=prj_ai_compute_funding_001，平台 bilibili，content_format=video，pipeline_id=short_video，duration_sec=75，hook_count=5，横屏中文机制科普。保留旧项目，禁止使用样例或测试数据。

1. 从 data/exports/handoff_20261213_ai_debt_crack/、新闻记录 lead_b5f58e271363 和 lead_90ea77f72bdc 出发，对照旧轮播稿末尾 S1–S5。实际查阅截至执行日的原始披露、研究原文、报道和后续更正。记录原文 URL、日期、采集时间与时区、具体页段、内容摘要及按协议计算的真实内容哈希。输出逐项“旧说法、证据、更新后表述、是否可用”表，区分事实、媒体转述、估算与解释。
2. 重点核查企业销售相对内部目标的差距和年化营收的区别、Monarch 项目当前状态与融资原因、合同上限与实际回款的区别、1.1 万亿美元究竟对应哪些公司、年份和指标。独立核查融资机制。不得把两条新闻串成已证实的直接因果。无法访问、冲突、已撤回或证据不足的内容显式列缺口，剔除不可靠数字与断言。保留可独立支持的机制解释。
3. 核对真实 B 站账号映射。tech_alpha 属旧轮播稿，knowledge_video 仅为画像候选。没有可信映射时先完成查证，向用户询问缺失映射，暂缓依赖账号的正式导出。不要虚构账号、机会 ID 或修改全局映射来绕过校验。
4. 以真实机会和证据调用 workbench/analytics/handoff_compiler.py 的 compile_opportunity_handoff，显式传本项目 ID 和视频参数。保持测试开关关闭。校验不可变新修订、父版本、文件哈希、来源与 claim 版本、证据关系及阻断项。交付 stage=research 的 project.json、research.json 及完整兼容七件，尤其是 draft_payload_video.json、reviewer_tracking_manifest.json 和 quality_report.json。追踪清单不得填入假发布或观测数据。
5. 请回传给我可直接转交 Draft 的摘要，含原包绝对目录、project.json 文件 SHA-256、revision、status、profile_id、account_id、平台、管线、目标时长、追踪清单路径、校验结果、可用事实与未决项。阻断时交回实际进度和修复条件，禁止声称已放行。只做研究和本地导出，不代审、不发外部消息、不启动配音、渲染、发布或反馈。
