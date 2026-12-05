# Pull Request 自检清单

- 关联 Issue：`Closes #`

## 变更类型
- [ ] 功能开发 (`feat`) / 缺陷修复 (`fix`)
- [ ] 架构演进 / RFC (`rfc`)
- [ ] 面向用户的行为变更 (`user-facing`)
- [ ] 测试与质量报告 (`test`)
- [ ] 安全审计 (`security`)

## 强制门禁自检
- [ ] 已在本地通过 `python -m compileall -q src tests` 与 `python -m pytest -q`
- [ ] 若修改了 `src/`，已同步更新 `docs/technical/`（`ARCHITECTURE.md` / `API_SPEC.md`）
- [ ] 若属于 `user-facing` 变更，已同步更新 `docs/product/USER_GUIDE.md`
- [ ] 未修改 `.github/workflows/`、`.github/CODEOWNERS` 或降低测试覆盖率阈值
- [ ] 无硬编码 API Key、Token 或本地绝对路径
