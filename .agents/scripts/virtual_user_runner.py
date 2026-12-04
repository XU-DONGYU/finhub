#!/usr/bin/env python3
"""Virtual User black-box evaluator: analyzes USER_GUIDE.md + real smoke logs, deduplicates, and files user-feedback Issues."""
from __future__ import annotations

import argparse
import difflib
import json
import os
import re
import subprocess
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# 本地去重阈值：0.55 对短中文标题过于激进（「收益率为负」vs「为正」≈0.86），
# 会把真实缺陷误判成重复。0.90 只拦截近乎同名的标题，并由「数值令牌」二次护栏
# 进一步避免把不同错误码/不同数值的反馈合并。
SIMILARITY_THRESHOLD = 0.90
CLOSED_RECENT_DAYS = 7
_NUMBER_RE = re.compile(r"\d+(?:\.\d+)?")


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


def _list_recent_feedback(repo: str) -> list[dict]:
    res = subprocess.run(
        ["gh", "issue", "list", "-R", repo, "--label", "user-feedback", "--state", "all", "--limit", "40", "--json", "number,title,state,closedAt"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return []


def _normalize_issue_title(title: str) -> str:
    """去掉画像前缀与多余空白，减少格式差异对相似度的影响。"""
    return re.sub(r"\s+", " ", re.sub(r"\[VU\]\[[^\]]+\]\s*", "", str(title or ""))).strip().lower()


def _issue_in_dedup_pool(item: dict, *, now: datetime | None = None) -> bool:
    """已关闭 Issue 仅在关闭后 7 天内仍参与相似度池；open 一律参与。"""
    state = str(item.get("state") or "").strip().upper()
    if state != "CLOSED":
        return True
    raw = str(item.get("closedAt") or "").strip()
    if not raw:
        return False
    try:
        closed_at = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        return False
    if closed_at.tzinfo is None:
        closed_at = closed_at.replace(tzinfo=timezone.utc)
    reference = now or datetime.now(timezone.utc)
    if reference.tzinfo is None:
        reference = reference.replace(tzinfo=timezone.utc)
    return (reference - closed_at).days <= CLOSED_RECENT_DAYS


def _find_similar_issue(
    title: str,
    recent_issues: list[dict],
    threshold: float = SIMILARITY_THRESHOLD,
    *,
    now: datetime | None = None,
) -> int | None:
    """返回高度相似的 Issue 编号；数值不同的反馈不会被判重。

    两道门槛：
    1. 归一化标题的 ``difflib`` 相似度 >= ``threshold``（默认 0.90）；
    2. 若新旧标题都含数字（如错误码、百分比、金额），数字集合必须有交集，
       避免「-5%」与「-50%」这类仅数值不同的真实缺陷被误杀。
    """
    norm_new = _normalize_issue_title(title)
    if not norm_new:
        return None
    new_numbers = set(_NUMBER_RE.findall(norm_new))
    for item in recent_issues:
        if not _issue_in_dedup_pool(item, now=now):
            continue
        existing_title = _normalize_issue_title(item.get("title", ""))
        if not existing_title:
            continue
        existing_numbers = set(_NUMBER_RE.findall(existing_title))
        if new_numbers and existing_numbers and new_numbers.isdisjoint(existing_numbers):
            continue
        ratio = difflib.SequenceMatcher(None, norm_new, existing_title).ratio()
        if ratio >= threshold:
            return item.get("number")
    return None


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
    recent_issues = _list_recent_feedback(args.repo)

    user_prompt = (
        f"当前扮演画像：{args.persona}\n\n"
        f"## 近期已有（含已关闭）的 user-feedback Issues（请先去重，若问题已存在或高度相似则在 duplicate_of 填对应编号）：\n"
        f"{json.dumps(recent_issues, ensure_ascii=False)}\n\n"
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
        sim_num = _find_similar_issue(verdict["title"], recent_issues)
        if sim_num is not None:
            print(f"[DEDUP] 本地相似度拦截：与近期 Issue #{sim_num} 高度相似，跳过建单。")
        else:
            _create_issue(args.repo, verdict["title"], verdict["body"])
    elif verdict.get("duplicate_of"):
        print(f"[DEDUP] 问题与已有 Issue #{verdict['duplicate_of']} 重复，跳过建单。")
    else:
        print(f"[OK] 无新增 High/Medium 级阻塞问题（severity={verdict.get('severity')}），不创建冗余 Issue。")


if __name__ == "__main__":
    main()
