# Transcripts 清单（Steady Vale）

## 要交的 session
- [ ] 派单与接单 session（策略参数、硬条件、排期修正来源）
- [ ] 脚本评审 session（五轴 + Gemini 意见与采纳记录）
- [ ] 核包 session（文件清单、test_bot.py 双跑结果）
- [ ] 每日交易 session（12-28 / 12-29 / 12-30 各一份）
- [ ] bind 与 PREDICTED.json session
- [ ] 收尾 session（成交统计、标签覆盖率、MPPM 结果如实报）

## 每单决策记录字段（transcripts 须能复现）
- client_order_id（mf1.<commit8>.<n>；bind 单单独标记）
- symbol / side / notional_usd 或 qty / order_type / time_in_force
- 决策输入：行情快照时间、打分输入与分数、目标仓位计算
- 代码版本：commit_sha、runner/main 版本、固定种子
- 下单时间（UTC + 上海）、订单号、成交状态、成交价/量
- 平台签名 receipt 原文（不含任何 key）
- 异常与重试记录（挂单不报成交）

## 禁止入 transcript
- API key 明文、环境变量值、账号凭据
