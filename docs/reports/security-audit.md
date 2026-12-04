# finhub 安全审计

审计日：2026-12-03（香港时间，复审）
基线：`main` @ `dc44b28`（PR #20 合入之后）
执行：Cursor 本地安全审计（`wt-security`）。未跑测试，未做依赖 CVE 数据库扫描。CodeQL 与 Secret Scanning 的在线结果这次没有取到。

上一份报告写于 `d940bea`。当时的 High（周报地址由调用方指定）与 Medium（非回环监听没有显式开关）已经合入，发布禁令解除。默认仍只听回环地址。

## 已关闭

### High：周报地址由调用方指定 — 已修复（PR #10，Closes #7）

`POST /api/v1/ops/notify/send` 现在只读环境变量 `FINHUB_NOTIFY_WEBHOOK`，请求体里的 `webhook_url` 不参与选址。`send_webhook` 经 `check_webhook_url`：只接受 `https`，拒绝账号、本机名、`.local` / `.internal`，并用 `getaddrinfo` 拒绝回环、链路本地、私网、保留地址、共享地址空间和云元数据网段。`allow_redirects=False`。运维页不再提交自由填写的地址。

### Medium：应用层没有身份 — 缓解已合入（PR #11，Closes #8）

全站 API 仍然没有登录。接受条件不变：默认只听回环地址，对外路径继续走 nginx `auth_request`。`ensure_bind_allowed` 在监听地址不是 `127.0.0.1`、`localhost` 或 `::1` 时拒绝启动，除非 `FINHUB_ALLOW_LAN=1`。不要把该变量设成习惯配置。

## 复审：Low，不阻塞

校验和真正的 `requests.post` 是两次独立解析。环境变量里的主机名若在两次解析之间改指私网，检查挡不住。调用方已经不能通过 HTTP 传入地址，只影响本机操作者配置的那个主机名。不新开开发票。

`pyproject.toml` 未把 `schema.sql` 打进安装包（#18）。这是安装失败，不扩大信任边界。

## 已核对，不单独立项

- `src/finhub/services/jobs.py` 的 `request_job` 用参数数组启动 `finhub.cli`，任务名先经过 `JOBS` 白名单。日志路径限制在日志目录内。
- `src/finhub/db/repositories.py` 的筛选排序走 `SORT_COLUMNS` 白名单；净值列只允许 `nav` 与 `close`。`connection.py` 的 `counts()` 表名是常量。删除语句的 `IN` 使用占位符。
- `src/finhub/backtest5m/router.py` 的 `download_report` 校验文件名并限制在报告目录内。
- iFinD 与 fuyao 密钥只从环境变量读取，`Settings` 里对应字段 `repr=False`。抽查源码没有写死的密钥。
- `app.py` 的未处理异常返回固定的「服务内部错误」，不把堆栈给客户端。
- 前端资源缺失时，首页会带上本机路径。只影响装坏了的本机实例。
