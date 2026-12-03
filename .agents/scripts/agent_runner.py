#!/usr/bin/env python3
"""Zero-dependency DeepSeek API runner for GitHub Actions async multi-agent workflows."""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path


def call_deepseek(system_prompt: str, user_prompt: str, model: str) -> str:
    api_key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        print("[SKIP] 未配置 DEEPSEEK_API_KEY Secret，跳过云端模型推理。")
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


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an async agent role via DeepSeek API")
    parser.add_argument("--role", required=True, help="Prompt file stem under .agents/prompts/")
    parser.add_argument("--model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-chat"))
    parser.add_argument("--context-file", required=True, help="Path to task context text/markdown")
    parser.add_argument("--out-file", required=True, help="Path to write agent response")
    args = parser.parse_args()

    prompt_path = Path(".agents/prompts") / f"{args.role}.md"
    system_prompt = prompt_path.read_text(encoding="utf-8")
    user_prompt = Path(args.context_file).read_text(encoding="utf-8")

    result = call_deepseek(system_prompt, user_prompt, args.model)
    out = Path(args.out_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(result, encoding="utf-8")
    print(f"[OK] {args.role} 输出已写入 {out}")


if __name__ == "__main__":
    main()
