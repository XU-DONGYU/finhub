#!/usr/bin/env python3
"""Virtual User black-box evaluator: analyzes USER_GUIDE.md + real smoke logs, deduplicates, and files user-feedback Issues."""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path


def _call_deepseek(system_prompt: str, user_prompt: str, model: str) -> str:
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        print("[SKIP] 未配置 DEEPSEEK_API_KEY / DEEPSEEK Secret，跳过云端模型推理。")
        sys.exit(0)

    base_url = os.environ.get("DEEPSEEK_BASE_URL", "https://api.deepseek.com").rstrip("/")
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        f"{base_url}/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")
        print(f"[ERROR] DeepSeek API HTTP {exc.code}: {body}", file=sys.stderr)
        sys.exit(1)

    return data["choices"][0]["message"]["content"]


def _extract_json(raw: str) -> dict:
    cleaned = raw.strip()
    m = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", cleaned, flags=re.DOTALL)
    if m:
        cleaned = m.group(1)
    return json.loads(cleaned)


def _list_open_feedback(repo: str) -> list[dict]:
    res = subprocess.run(
        ["gh", "issue", "list", "-R", repo, "--label", "user-feedback", "--state", "open", "--limit", "30", "--json", "number,title"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return []


def _create_issue(repo: str, title: str, body: str) -> None:
    subprocess.run(
        ["gh", "label", "create", "user-feedback", "-R", repo, "--color", "d93f0b", "--description", "Virtual user black-box feedback"],
        capture_output=True, text=True, check=False,
    )
    res = subprocess.run(
        ["gh", "issue", "create", "-R", repo, "--title", title, "--body", body, "--label", "user-feedback"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode == 0:
        print(f"[OK] 已自动创建 user-feedback Issue: {res.stdout.strip()}")
    else:
        print(f"[WARN] 创建 Issue 失败: {res.stderr.strip()}", file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt-file", required=True)
    parser.add_argument("--guide-file", required=True)
    parser.add_argument("--smoke-log", required=True)
    parser.add_argument("--persona", required=True)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"))
    parser.add_argument("--out-file", required=True)
    args = parser.parse_args()

    system_prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    guide = Path(args.guide_file).read_text(encoding="utf-8")
    smoke = Path(args.smoke_log).read_text(encoding="utf-8")
    open_issues = _list_open_feedback(args.repo)

    user_prompt = (
        f"当前扮演画像：{args.persona}\n\n"
        f"## 已有未关闭的 user-feedback Issues（请先去重，若问题已存在则在 duplicate_of 填对应编号）：\n"
        f"{json.dumps(open_issues, ensure_ascii=False)}\n\n"
        f"## 用户手册 (USER_GUIDE.md)：\n{guide[:12000]}\n\n"
        f"## 本次零源码沙箱真实冒烟执行日志：\n{smoke[:8000]}\n\n"
        "请严格输出一个 JSON 对象（不要输出其他多余文字），字段如下：\n"
        '{"has_issue": true/false, "severity": "High|Medium|Low|None", "duplicate_of": null或整数编号, '
        '"title": "[VU][' + args.persona + '] 简明问题标题", '
        '"body": "### 扮演画像\\n...\\n### 复现步骤\\n...\\n### 期望行为\\n...\\n### 实际输出\\n...\\n### 体验痛点等级\\n...", '
        '"summary": "一句话总结本次黑盒验收结论"}'
    )

    raw = _call_deepseek(system_prompt, user_prompt, args.model)
    Path(args.out_file).write_text(raw, encoding="utf-8")

    try:
        verdict = _extract_json(raw)
    except Exception as exc:
        print(f"[WARN] 无法解析结构化 JSON 输出（{exc}），保留原始报告。")
        return

    print(f"[OK] 验收结论: {verdict.get('summary', '')}")
    if (
        verdict.get("has_issue")
        and verdict.get("severity") in ("High", "Medium")
        and not verdict.get("duplicate_of")
        and verdict.get("title")
        and verdict.get("body")
    ):
        _create_issue(args.repo, verdict["title"], verdict["body"])
    elif verdict.get("duplicate_of"):
        print(f"[DEDUP] 问题与已有 Issue #{verdict['duplicate_of']} 重复，跳过建单。")
    else:
        print(f"[OK] 无新增 High/Medium 级阻塞问题（severity={verdict.get('severity')}），不创建冗余 Issue。")


if __name__ == "__main__":
    main()
