# finhub 安全审计

审计日：2026-12-03（香港时间）
基线：`main` @ `d940bea`（PR #4 合入之后）
执行：Cursor 云端安全审计。未跑测试，未做依赖 CVE 数据库扫描。CodeQL 与 Secret Scanning 的在线结果这次没有取到。

发布禁令：在「周报 Webhook」修复合入之前，保持 `FINHUB_HOST=127.0.0.1`，不要把服务公开发布。

## PR #4：Low，接受合入

合入提交 `d940bea`。改动是默认整型、过户费断言、前端文案断言、开发依赖 `beautifulsoup4`、CI 安装 `optimize`，以及 `multi-agent-gate.yml` 的安装行。没有新的注入点、密钥或路径拼接。工作流文件由仓库主人合入，记为一次人工例外。这张 PR 没有对应 Issue。

## High：周报地址由调用方指定

`src/finhub/api/routers/ops.py` 的 `notify_send` 读取 JSON 字段 `webhook_url`，缺省才回落到环境变量 `FINHUB_NOTIFY_WEBHOOK`。`src/finhub/services/notify.py` 的 `send_webhook` 把周报正文 `requests.post` 到该地址。正文由 `format_digest_markdown` 生成，包含代码、名称、分数、现价和网格区间。运维页 `src/finhub/web/static/js/pages/ops.js` 的 `sendNotify` 会把输入框里的地址放进请求体。

`src/finhub/api/app.py` 的 `GET /api/v1/csrf` 向任何能访问进程的调用方签发令牌。CSRF 只保护 `/api/v1/ops` 的写请求，不验证身份。

默认监听 `127.0.0.1`（`src/finhub/config.py` 的 `host`）。`deploy/nginx-finhub.conf` 对 `/hub/` 使用 `auth_request /_kb_check`。因此现在不是已经对公网开放的 Critical。监听地址一旦放开，或知识库登录是多人共享的，周报就会发到调用方指定的地址。

最小修复：

- HTTP 接口忽略请求体里的地址，只使用 `FINHUB_NOTIFY_WEBHOOK`。
- `send_webhook` 只接受 `https`。
- 拒绝解析到回环、链路本地、私网和云元数据网段的主机。
- 运维页去掉自由填写的 URL，只显示环境变量是否已配置。

对应产品票：`docs/product/BACKLOG.md` 的 Issue A。

## Medium：应用层没有身份

全站 API 没有登录。这个状态只在两件事同时成立时接受：进程只听回环地址，对外路径继续走 nginx 的 `auth_request`。

最小修复：启动时若监听地址不是回环地址，且没有 `FINHUB_ALLOW_LAN=1`，进程拒绝启动。对应 `docs/product/BACKLOG.md` 的 Issue B。

`/api/docs` 与回测类 POST 留在同一信任边界。nginx 已有 `limit_req`，不单独立项。

## Low：`.gitignore` 的 `reports/` 挡住了审计归档

规则写的是任意路径上的 `reports/`，因此 `docs/reports/security-audit.md` 无法提交。绩效 HTML 实际写在 `data/reports/`，而 `data/` 已经忽略。本次把规则收成仓库根目录的 `/reports/`，审计报告可以入库。

## 已核对，不单独立项

- `src/finhub/services/jobs.py` 的 `request_job` 用参数数组启动 `finhub.cli`，任务名先经过 `JOBS` 白名单。日志路径限制在日志目录内。
- `src/finhub/db/repositories.py` 的筛选排序走 `SORT_COLUMNS` 白名单；净值列只允许 `nav` 与 `close`。`connection.py` 的 `counts()` 表名是常量。删除语句的 `IN` 使用占位符。
- `src/finhub/backtest5m/router.py` 的 `download_report` 校验文件名并限制在报告目录内。
- iFinD 与 fuyao 密钥只从环境变量读取，`Settings` 里对应字段 `repr=False`。抽查源码没有写死的密钥。
- `app.py` 的未处理异常返回固定的「服务内部错误」，不把堆栈给客户端。
- 前端资源缺失时，首页会带上本机路径。只影响装坏了的本机实例。
