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


def _list_recent_feedback(repo: str) -> list[dict]:
    res = subprocess.run(
        ["gh", "issue", "list", "-R", repo, "--label", "user-feedback", "--state", "all", "--limit", "40", "--json", "number,title,state"],
        capture_output=True, text=True, check=False,
    )
    if res.returncode != 0 or not res.stdout.strip():
        return []
    try:
        return json.loads(res.stdout)
    except json.JSONDecodeError:
        return []


def _find_similar_issue(title: str, recent_issues: list[dict], threshold: float = 0.55) -> int | None:
    norm_new = re.sub(r"\[VU\]\[[^\]]+\]\s*", "", title).strip().lower()
    if not norm_new:
        return None
    for item in recent_issues:
        existing_title = re.sub(r"\[VU\]\[[^\]]+\]\s*", "", str(item.get("title", ""))).strip().lower()
        if not existing_title:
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


_PERSONA_DEFAULT_TIER = {
    "新手用户": "L1",
    "边界探索者": "L2",
    "高并发重度用户": "L3",
    "量化组合实战员": "L4",
}
_VALID_CATEGORIES = ("bug", "ux_gap", "capability_gap")
_VALID_TIERS = ("L1", "L2", "L3", "L4")


def resolve_scenario_tier(persona: str, raw_tier: str | None) -> str:
    """把画像/显式入参归一为四级场景；非法显式值安全降级到 L1。"""
    tier = str(raw_tier or "").strip() or _PERSONA_DEFAULT_TIER.get(persona, "L1")
    return tier if tier in _VALID_TIERS else "L1"


def normalize_category(raw_category: object) -> str:
    """把模型输出的分类归一为三类；缺失或非法值按 ``bug`` 处理。"""
    category = str(raw_category or "bug").strip()
    return category if category in _VALID_CATEGORIES else "bug"


def normalize_tier(raw_tier: object, fallback: str) -> str:
    """校验模型回填的场景层级；非法值回退到本次真实执行的层级。"""
    tier = str(raw_tier or fallback).strip()
    return tier if tier in _VALID_TIERS else fallback


def build_issue_body(*, tier: str, category: str, body: str) -> str:
    """在反馈正文前写入机器可读的场景/分类元信息，便于 PM 分诊。"""
    return f"> Meta: scenario_tier=`{tier}`, category=`{category}`\n\n{body}"


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt-file", required=True)
    parser.add_argument("--guide-file", required=True)
    parser.add_argument("--smoke-log", required=True)
    parser.add_argument("--persona", required=True)
    parser.add_argument("--scenario-tier", default="")
    parser.add_argument("--repo", required=True)
    parser.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"))
    parser.add_argument("--out-file", required=True)
    args = parser.parse_args()

    scenario_tier = resolve_scenario_tier(args.persona, args.scenario_tier)

    system_prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    guide = Path(args.guide_file).read_text(encoding="utf-8")
    smoke = Path(args.smoke_log).read_text(encoding="utf-8")
    recent_issues = _list_recent_feedback(args.repo)

    user_prompt = (
        f"当前扮演画像：{args.persona}（场景层级：{scenario_tier}）\n\n"
        f"## 近期已有（含已关闭）的 user-feedback Issues（请先去重，若问题已存在或高度相似则在 duplicate_of 填对应编号）：\n"
        f"{json.dumps(recent_issues, ensure_ascii=False)}\n\n"
        f"## 用户手册 (USER_GUIDE.md)：\n{guide[:12000]}\n\n"
        f"## 本次零源码沙箱真实冒烟执行日志：\n{smoke[:12000]}\n\n"
        "请严格输出一个 JSON 对象（不要输出其他多余文字），字段如下：\n"
        '{"has_issue": true/false, "severity": "High|Medium|Low|None", '
        '"category": "bug|ux_gap|capability_gap", "scenario_tier": "' + scenario_tier + '", '
        '"duplicate_of": null或整数编号, '
        '"title": "[VU][' + args.persona + '] 简明问题标题", '
        '"body": "### 扮演画像\\n...\\n### 问题分类与场景层级\\n...\\n### 复现步骤\\n...\\n### 期望行为\\n...\\n### 实际输出\\n...\\n### 体验痛点等级\\n...", '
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
        category = normalize_category(verdict.get("category"))
        tier = normalize_tier(verdict.get("scenario_tier"), scenario_tier)
        body = build_issue_body(tier=tier, category=category, body=verdict["body"])
        sim_num = _find_similar_issue(verdict["title"], recent_issues)
        if sim_num is not None:
            print(f"[DEDUP] 本地相似度拦截：与近期 Issue #{sim_num} 高度相似，跳过建单。")
        else:
            _create_issue(args.repo, verdict["title"], body)
    elif verdict.get("duplicate_of"):
        print(f"[DEDUP] 问题与已有 Issue #{verdict['duplicate_of']} 重复，跳过建单。")
    else:
        print(f"[OK] 无新增 High/Medium 级阻塞问题（severity={verdict.get('severity')}），不创建冗余 Issue。")


if __name__ == "__main__":
    main()
