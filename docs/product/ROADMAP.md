# finhub Product Roadmap

> 本文件由 **产品经理 Agent (`pm.md`)** 根据 `user-feedback` Issue 持续更新。

## Sprint 0 (多 Agent 架构冷启动)
- [x] 将源码迁移至 `src/finhub/`，对齐 Docs-as-Code 目录规范
- [x] 接入 `AGENTS.md`、`.agents/` 并发工作流与 `.github/` 门禁
- [x] 修复基线测试中的已知漂移项（PR #4，2026-12-03 合入；`min_oos_days=30`，沪深股票过户费单边 0.001%）
- [ ] 启动首次虚拟用户黑盒验收。在周报 Webhook 修复合入前，不对着已部署服务跑

## Sprint 1 (安全边界，先于新功能)
- [ ] 周报 HTTP 接口只使用 `FINHUB_NOTIFY_WEBHOOK`，页面不再接受任意地址
- [ ] 非回环监听必须显式设置 `FINHUB_ALLOW_LAN=1`
- [ ] 技术手册中的 `min_oos_days` 示例与深市过户费口径改成与代码一致
