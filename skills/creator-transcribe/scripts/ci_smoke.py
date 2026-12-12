#!/usr/bin/env python3
"""Cross-platform end-to-end Track A smoke test for CI (macOS & Windows).

Replaces inline `python -c` blocks in `.github/workflows/ci.yml` to avoid
PowerShell vs. bash quoting and escaping incompatibilities.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS_DIR.parent


def _run(cmd: list[str]) -> None:
    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"
    print(f"▶ Running: {' '.join(cmd)}", flush=True)
    subprocess.run(cmd, cwd=str(SKILL_ROOT), env=env, check=True)


def main() -> int:
    py = sys.executable

    # 1. Stage 1 (Track A: local only, no external API)
    _run([py, "scripts/run.py", "examples/sample.srt", "--stage", "1", "--no-proofread", "--no-titles"])

    # 2. Write fixture agent_creative.json (identical to previous CI payload)
    creative = {
        "best_title": "跨平台自動化測試標題：驗證戰情室與成果報告",
        "blog_title": "跨平台自動化測試標題：驗證戰情室與成果報告",
        "titles_only_raw": "🏆 推薦首選標題：跨平台自動化測試標題：驗證戰情室與成果報告",
        "yt_desc_plain": (
            "【📌 本集精華簡介】\n測試簡介\n\n"
            "【✨ 本集三大核心重點】\n▸ 重點一\n▸ 重點二\n▸ 重點三\n\n"
            "【⏱️ 時間軸章節快速跳轉】\n00:00 開場測試"
        ),
        "yt_chapters_plain": "00:00 開場測試",
        "body_html": (
            "<div>📌 本集 30 秒精華導讀</div>"
            "<h2>一、測試段落一</h2><p>內容一</p><hr>"
            "<h2>二、測試段落二</h2><blockquote>核心金句</blockquote><hr>"
            "<h2>❓ 常見問題（FAQ）</h2><h3>Q：這套工具支援什麼系統？</h3><p>同時支援 macOS 與 Windows。</p>"
        ),
        "seo_data": {
            "seo_title": "測試標題",
            "meta_description": "測試描述",
            "tldr_summary": "一句話 GEO 測試摘要。",
            "slug": "ci-test",
            "labels": ["CI測試"],
            "core_keywords": ["語音轉錄"],
            "long_tail_keywords": ["免費本機語音轉錄工具"],
            "faq_items": [{"q": "這套工具支援什麼系統？", "a": "同時支援 macOS 與 Windows。"}],
        },
        "social_md": (
            "[FB_POST_START]\nFB 測試\n[FB_POST_END]\n"
            "[IG_POST_START]\nIG 測試\n[IG_POST_END]\n"
            "[LINE_POST_START]\nLINE 測試\n[LINE_POST_END]"
        ),
        "visual_md": "\n".join(
            ["[YT_THUMB_START]\nYT封面\n[YT_THUMB_END]"]
            + [f"[CAROUSEL_{i}_START]\n輪播{i}\n[CAROUSEL_{i}_END]" for i in range(1, 5)]
            + [
                "[INFOGRAPHIC_ZH_START]\n中文圖表\n[INFOGRAPHIC_ZH_END]",
                "[REELS_CAPTION_START]\n文案\n[REELS_CAPTION_END]",
            ]
        ),
    }
    creative_path = SKILL_ROOT / "output" / "sample" / "_meta" / "agent_creative.json"
    creative_path.write_text(json.dumps(creative, ensure_ascii=False, indent=2), encoding="utf-8")

    # 3. Stage assemble with --publish-at
    _run([
        py,
        "scripts/run.py",
        "output/sample",
        "--stage",
        "assemble",
        "--skip-length-check",
        "--publish-at",
        "2026/12/15 20:00",
    ])

    # 4. Verify visual & reels helper CLIs
    _run([py, "scripts/generate_images.py", "--help"])
    _run([py, "scripts/render_reels.py", "--help"])

    # 5. Assert all deliverables, publish-at card order, SEO/GEO JSON-LD & 6/6 completion report
    out_dir = SKILL_ROOT / "output" / "sample"
    assert (out_dir / "sample.srt").is_file(), "Missing sample.srt"
    assert (out_dir / "sample.txt").is_file(), "Missing sample.txt"

    warroom_path = out_dir / "sample_全媒體創作戰情室.html"
    assert warroom_path.is_file(), "Missing warroom HTML"
    wr = warroom_path.read_text(encoding="utf-8")
    assert "📅 預計上架時間：2026/12/15 20:00" in wr, "Missing publish-at card text"
    assert wr.index('id="sec-publish-at"') < wr.index('id="sec-titles"'), "publish-at card must appear above titles section"

    blog_h = (out_dir / "_meta" / "blog_post.html").read_text(encoding="utf-8")
    assert "application/ld+json" in blog_h and "FAQPage" in blog_h, "Missing Schema.org FAQPage JSON-LD"

    rpt = out_dir / "_meta" / "completion_report.md"
    assert rpt.is_file(), "Missing completion_report.md"
    rpt_txt = rpt.read_text(encoding="utf-8")
    assert "戰情室六大區塊完成度（6/6 完成）" in rpt_txt, "Completion report did not report 6/6"

    print("✅ All deliverables, publish-at card, SEO/GEO JSON-LD, visual CLI & completion report verified!", flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
