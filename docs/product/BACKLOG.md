# 待开发 Issue

> 产品经理于 2026-12-03（香港时间）写入。GitHub 上尚无 `ready-for-dev` 标签，也没有可用的写权限，因此先落在这里。标签建好后按原文建 Issue，并打上 `ready-for-dev`。

## A. 周报接口不再接受调用方传入的 Webhook

标签：`ready-for-dev` `user-facing`

背景：运维页可以把任意地址交给 `POST /api/v1/ops/notify/send`，服务端会把持仓摘要 POST 出去。安全评级 High，见 `docs/reports/security-audit.md`。

功能：HTTP 接口忽略请求体里的 `webhook_url`，只使用环境变量 `FINHUB_NOTIFY_WEBHOOK`。`send_webhook` 只接受 `https`，并拒绝解析到回环、链路本地、私网和云元数据网段的地址。运维页去掉自由填写的 URL 输入，只显示环境变量是否已配置。命令行 `--webhook` 保留给本机操作者，走同一套地址校验。

验收：

- 请求体里的 URL 不会被请求。
- 未配置环境变量时返回校验错误。
- 私网地址和明文 `http` 被拒绝。
- 公网 `https` 的飞书、企业微信、钉钉地址仍可发送。
- `docs/product/USER_GUIDE.md` 第 6 节与 `docs/technical/` 同步。

影响用户手册：是。

范围：`src/finhub/services/notify.py`、`src/finhub/api/routers/ops.py`，以及对应测试。前端只改运维页的 URL 输入。

## B. 非本机监听必须显式打开

标签：`ready-for-dev`

背景：应用本身没有登录。信任边界是 `FINHUB_HOST` 默认 `127.0.0.1`，以及 nginx 上 `/hub/` 的 `auth_request`。

功能：启动时若监听地址不是回环地址，且没有 `FINHUB_ALLOW_LAN=1`，进程拒绝启动并写明原因。

验收：

- 默认配置能在 127.0.0.1 启动。
- `FINHUB_HOST=0.0.0.0` 且未设置该变量时启动失败。
- 设为 `1` 后可以启动。
- `docs/technical/DEPLOYMENT.md` 写上这个开关。

影响用户手册：否。

范围：`src/finhub/config.py` 与启动入口，加一个测试。
