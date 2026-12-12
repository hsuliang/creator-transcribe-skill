#!/usr/bin/env python3
"""Lightweight stdlib-only linter for GitHub Actions workflows to prevent Windows PowerShell pitfalls.

Checks every step in `.github/workflows/*.yml` (and `*.yaml`) that does NOT explicitly set `shell: bash`:
- Disallows inline `python -c` (or `${{ matrix.venv_python }} -c`)
- Disallows backslash-escaped double quotes (`\\"`)
- Disallows POSIX `/dev/null`
- Disallows POSIX heredocs (`<<EOF`, `<<'EOF'`, etc.)
- Disallows POSIX shell chaining (`&&`, `||`) in un-shelled cross-platform steps
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_WORKFLOWS_DIR = REPO_ROOT / ".github" / "workflows"

RULES: list[tuple[str, re.Pattern[str], str]] = [
    (
        "inline-python-c",
        re.compile(r"(?:\b(?:python3?|py|python\.exe)\b|venv_python\s*\}\})\s+(?:[^\n]*?\s)?-c\b"),
        "禁止在未指定 shell: bash 的 step 使用 inline `python -c`（請抽成 .py 腳本再呼叫）",
    ),
    (
        "backslash-quote",
        re.compile(r'\\"'),
        '禁止在未指定 shell: bash 的 step 使用 `\\"` 跳脫（PowerShell 不認 `\\"`，會切碎參數）',
    ),
    (
        "posix-dev-null",
        re.compile(r"/dev/null"),
        "禁止在未指定 shell: bash 的 step 使用 POSIX `/dev/null`（Windows 不存在此路徑）",
    ),
    (
        "posix-heredoc",
        re.compile(r"<<-?\s*['\"]?[A-Za-z_][A-Za-z0-9_]*['\"]?"),
        "禁止在未指定 shell: bash 的 step 使用 POSIX heredoc (`<<EOF`)",
    ),
    (
        "shell-chaining",
        re.compile(r"(?:&&|\|\|)"),
        "避免在未指定 shell: bash 的 step 使用 `&&` / `||`（請拆成多行或抽進 .py 腳本）",
    ),
]


def _parse_steps(lines: list[str]) -> list[dict]:
    """Minimal indentation-aware parser extracting workflow steps (name, shell, run, line_no)."""
    steps: list[dict] = []
    cur: dict | None = None
    in_run_block = False
    run_block_indent = 0
    step_indent = -1

    for idx, raw in enumerate(lines, 1):
        stripped = raw.strip()
        indent = len(raw) - len(raw.lstrip(" "))

        if in_run_block:
            if not stripped:
                if cur is not None:
                    cur["run_lines"].append((idx, ""))
                continue
            if indent > run_block_indent:
                if cur is not None:
                    cur["run_lines"].append((idx, raw))
                continue
            in_run_block = False

        if not stripped or stripped.startswith("#"):
            continue

        # Detect start of a new step item (`- name:`, `- uses:`, `- run:`, `- id:`)
        m_step = re.match(r"^(\s*)-\s+(name|uses|run|id|if|shell)\s*:\s*(.*)$", raw)
        if m_step and (step_indent == -1 or indent == step_indent):
            if step_indent == -1 and m_step.group(2) in ("name", "uses", "run"):
                step_indent = indent
            if indent == step_indent:
                if cur is not None:
                    steps.append(cur)
                cur = {"name": f"(unnamed step at L{idx})", "shell": "", "run_lines": [], "line_no": idx}
                key, val = m_step.group(2), m_step.group(3).strip()
                if key == "name":
                    cur["name"] = val.strip("'\"")
                elif key == "shell":
                    cur["shell"] = val.strip("'\"").lower()
                elif key == "run":
                    if val in ("|", "|-", "|+", ">", ">-", ">+"):
                        in_run_block = True
                        run_block_indent = indent
                    elif val:
                        cur["run_lines"].append((idx, val))
                continue

        # Reset step_indent if we dedent out of steps: block
        if step_indent != -1 and indent < step_indent:
            if cur is not None:
                steps.append(cur)
                cur = None
            step_indent = -1
            continue

        if cur is not None and indent > step_indent:
            m_kv = re.match(r"^\s*(name|shell|run)\s*:\s*(.*)$", raw)
            if m_kv:
                key, val = m_kv.group(1), m_kv.group(2).strip()
                if key == "name":
                    cur["name"] = val.strip("'\"")
                elif key == "shell":
                    cur["shell"] = val.strip("'\"").lower()
                elif key == "run":
                    if val in ("|", "|-", "|+", ">", ">-", ">+"):
                        in_run_block = True
                        run_block_indent = indent
                    elif val:
                        cur["run_lines"].append((idx, val))

    if cur is not None:
        steps.append(cur)
    return steps


def lint_workflow_file(path: Path) -> list[str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    steps = _parse_steps(lines)
    violations: list[str] = []

    for st in steps:
        if not st["run_lines"]:
            continue
        if st["shell"] == "bash":
            continue
        for line_no, text in st["run_lines"]:
            for rule_id, pattern, msg in RULES:
                if pattern.search(text):
                    violations.append(
                        f"❌ {path.name}:{line_no} [step: {st['name']}] ({rule_id}): {msg}\n"
                        f"   ↳ {text.strip()[:140]}"
                    )
    return violations


def main() -> int:
    parser = argparse.ArgumentParser(description="Lint GitHub Actions workflows for Windows PowerShell pitfalls.")
    parser.add_argument(
        "paths",
        nargs="*",
        help="Workflow file(s) or directory to scan (default: .github/workflows)",
    )
    args = parser.parse_args()

    targets: list[Path] = []
    if args.paths:
        for raw in args.paths:
            p = Path(raw).expanduser().resolve()
            if p.is_dir():
                targets.extend(sorted(list(p.glob("*.yml")) + list(p.glob("*.yaml"))))
            elif p.is_file():
                targets.append(p)
    else:
        if DEFAULT_WORKFLOWS_DIR.is_dir():
            targets.extend(sorted(list(DEFAULT_WORKFLOWS_DIR.glob("*.yml")) + list(DEFAULT_WORKFLOWS_DIR.glob("*.yaml"))))

    if not targets:
        print("⚠️ 找不到任何 workflow YAML 檔案。", file=sys.stderr)
        return 1

    all_violations: list[str] = []
    for wf in targets:
        all_violations.extend(lint_workflow_file(wf))

    if all_violations:
        print(f"🚨 Workflow Lint 失敗！共發現 {len(all_violations)} 處跨平台地雷：", file=sys.stderr)
        for v in all_violations:
            print(v, file=sys.stderr)
        return 1

    print(f"✅ Workflow Lint 通過（已檢查 {len(targets)} 個 workflow 檔，0 處 Windows/PowerShell 地雷）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
