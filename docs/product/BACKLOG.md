# 待开发 Issue

> 产品经理于 2026-12-03（香港时间）复审。Issue A / B 已在 GitHub 合入。下一张开发票是已开出的 #18。

## A. 周报接口不再接受调用方传入的 Webhook

状态：已合入。GitHub #7，PR #10。

HTTP 接口忽略请求体里的 `webhook_url`，只使用 `FINHUB_NOTIFY_WEBHOOK`。地址校验与运维页改动见 `docs/reports/security-audit.md`。

## B. 非本机监听必须显式打开

状态：已合入。GitHub #8，PR #11。

非回环监听必须设置 `FINHUB_ALLOW_LAN=1`，部署说明在 `docs/technical/DEPLOYMENT.md`。

## 下一张

GitHub **#18**（来自虚拟用户 #17）：`pip` 安装必须带上 `finhub/db/schema.sql`。建议标签 `ready-for-dev`。产品手册里的安装自检已写入 `docs/product/USER_GUIDE.md`（#19 / PR #20）。

仍未改的口径：`docs/technical/backtest5m.md`、`docs/technical/API_SPEC.md` 的示例还写着 `min_oos_days` 252 / 126；`docs/technical/TECHNICAL-MANUAL.md` 仍写深市过户费为 0。代码默认是 30 个交易日，沪深股票过户费单边 0.001%。这是手册修订，不进开发票。
