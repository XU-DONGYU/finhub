# finhub Product Roadmap

> 本文件由 **产品经理 Agent (`pm.md`)** 根据 `user-feedback` Issue 持续更新。

## Sprint 0 (多 Agent 架构冷启动)
- [x] 将源码迁移至 `src/finhub/`，对齐 Docs-as-Code 目录规范
- [x] 接入 `AGENTS.md`、`.agents/` 并发工作流与 `.github/` 门禁
- [x] 修复基线测试中的已知漂移项（PR #4，2026-12-03 合入；`min_oos_days=30`，沪深股票过户费单边 0.001%）
- [x] 启动首次虚拟用户黑盒验收（2026-12-03 21:38 香港时间，反馈 #17）

## Sprint 1 (安全边界，先于新功能)
- [x] 周报 HTTP 接口只使用 `FINHUB_NOTIFY_WEBHOOK`，页面不再接受任意地址（PR #10）
- [x] 非回环监听必须显式设置 `FINHUB_ALLOW_LAN=1`（PR #11）
- [ ] 技术手册中的 `min_oos_days` 示例与深市过户费口径改成与代码一致
- [x] pip 安装必须带上 `finhub/db/schema.sql`（#18，PR #26）

## Sprint 2 (空库不要装成筛选结果)
- [x] 手册写明：空库不是「无合格标的」，5 分钟回测不会自动下载，也没有批量入口（#29）
- [x] 周报在没有筛选运行时写「尚未执行筛选」，不要写「暂无通过筛选的标的」（#30，PR #32）
- [x] 写明可以并行发单代码回测，应用不排队；nginx 约每秒 10 次（#39）
- [x] 参数校验失败不再把 pydantic 原文返回给客户端（#40，PR #42）
- [x] 手册补充 `FINHUB_INTRADAY_CACHE` 缓存结构、串行预热脚本、应用层并发边界与 nginx 429 退避策略，并清理过时 #40 提示（#54，#57）
- [ ] `GET /api/v1/backtest5m/options` 空缓存时在 `message` 中给出可复制的补齐命令与路径示例（#54，#58）
