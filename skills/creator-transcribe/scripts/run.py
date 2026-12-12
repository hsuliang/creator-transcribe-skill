#!/usr/bin/env python3
"""Cross-platform CLI for Creator Transcribe Skill (macOS & Windows, relative paths, dual-track)."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import sys
from pathlib import Path

# Ensure UTF-8 output on Windows consoles
if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

SCRIPTS_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPTS_DIR.parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from ai_workbench import run_assemble, run_stage1, run_stage2
from asr_engine import download_youtube_audio, extract_youtube_id, sanitize_stem, transcribe_media
from subtitles import parse_existing_text_or_srt

TEXT_EXTS = {".srt", ".vtt", ".txt", ".md"}


def load_env_file(env_path: Path) -> None:
    if not env_path.is_file():
        return
    for raw in env_path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if k and k not in os.environ:
            os.environ[k] = v


def load_json_with_fallback(primary: Path, fallback: Path) -> dict:
    if primary.is_file():
        return json.loads(primary.read_text(encoding="utf-8"))
    if fallback.is_file():
        return json.loads(fallback.read_text(encoding="utf-8"))
    return {}


def resolve_relative_path(raw_path: str, base_dir: Path = SKILL_ROOT) -> Path:
    p = Path(raw_path).expanduser()
    return p if p.is_absolute() else (base_dir / p).resolve()


def is_youtube_url(val: str) -> bool:
    s = (val or "").strip()
    return bool(extract_youtube_id(s)) and ("youtube.com" in s or "youtu.be" in s or len(s) == 11)


def resolve_stage1_state(source: str, out_root: Path, custom_stem: str = "") -> Path | None:
    p = Path(source).expanduser()
    if p.is_file() and p.name == "stage1_state.json":
        return p
    if p.is_dir() and (p / "_meta" / "stage1_state.json").is_file():
        return p / "_meta" / "stage1_state.json"
    stem = sanitize_stem(custom_stem or (p.stem if p.suffix else source))
    candidate = out_root / stem / "_meta" / "stage1_state.json"
    if candidate.is_file():
        return candidate
    return None


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Creator Transcribe Skill — 跨平台本機語音轉錄與全媒體創作戰情室 CLI"
    )
    parser.add_argument("source", help="本機影音檔、YouTube 網址、現成文稿 (.srt/.vtt/.txt/.md)，或 stage2/assemble 作品資料夾")
    parser.add_argument(
        "--stage",
        choices=["1", "2", "all", "assemble"],
        default="1",
        help="執行階段：1=轉錄產出SRT/TXT；assemble=軌道A由Agent寫完JSON後組裝戰情室；2/all=軌道B呼叫Gemini API",
    )
    parser.add_argument("--stem", default="", help="自訂輸出作品名稱（預設自動取檔名或 YT 標題）")
    parser.add_argument("--out", default="", help="自訂輸出根目錄（覆寫 config.json 的 paths.output_dir）")

    # ASR & Subtitle options
    parser.add_argument("--engine", default="", help="語音引擎：auto / mlx / faster-whisper")
    parser.add_argument("--model", default="", help="Whisper 模型：auto / large-v3 / large-v3-turbo / medium / small")
    parser.add_argument("--language", default="", help="語音語言代碼（預設 zh）")
    parser.add_argument("--terms", default="", help="額外專有名詞提示（逗號分隔）")

    # Track B (Gemini API) options
    parser.add_argument("--proofread-model", default="", help="軌道 B 字幕校對模型")
    parser.add_argument("--creative-model", default="", help="軌道 B 深度創作模型")
    parser.add_argument("--api-interval", type=int, default=0, help="API 安全請求間隔秒數")

    # Module toggles
    parser.add_argument("--only-srt", action="store_true", help="僅產出 .srt 與 .txt")
    parser.add_argument("--no-proofread", action="store_true", help="略過外部 API 字幕校對（軌道 A 預設使用）")
    parser.add_argument("--no-smart-punct", action="store_true", help="關閉自動補上智慧標點")
    parser.add_argument("--keep-fillers", action="store_true", help="保留口語贅字不過濾")
    parser.add_argument("--no-titles", action="store_true", help="略過外部 API 產標題（軌道 A 預設使用）")
    parser.add_argument("--no-blog", action="store_true", help="停用 Blog 專欄")
    parser.add_argument("--no-social", action="store_true", help="停用社群貼文")
    parser.add_argument("--no-visual", action="store_true", help="停用視覺生圖提示詞")

    # Blog / Integrations options
    parser.add_argument("--title", default="", help="指定定案標題")
    parser.add_argument("--title-index", type=int, default=0, help="在 --stage 2 時依編號 (1~9) 挑選標題")
    parser.add_argument("--series", default="", help="指定專欄系列")
    parser.add_argument("--ep", default="", help="指定集數編號（如 EP01）")
    parser.add_argument("--cta", default="", help="單次自訂 CTA 文字或 HTML")
    parser.add_argument("--yt-url", default="", help="嵌入 Blog 頂部之 YouTube 網址")
    parser.add_argument("--publish-at", default="", help="預計上架時間（格式 yyyy/mm/dd hh:mm，顯示於戰情室標題區上方）")
    parser.add_argument("--pov", default="", help="文章敘事人稱（第一人稱 / 第三人稱）")
    parser.add_argument("--length", default="", help="文章字數深度")
    parser.add_argument("--h2-style", default="", help="段落 H2 標題風格")
    parser.add_argument("--no-summary-table", action="store_true", help="不加入文末重點回顧表格")
    parser.add_argument("--enable-blogger", action="store_true", help="單次啟用 Google Blogger 推送")
    parser.add_argument("--no-blogger", action="store_true", help="單次停用 Google Blogger 推送")
    parser.add_argument("--blogger-publish", action="store_true", help="直接公開發布至 Google Blogger（預設為草稿）")
    parser.add_argument("--archive-name", default="", help="將戰情室 HTML 另存至設定的 github_archive 資料夾（選配）")
    parser.add_argument("--skip-length-check", action="store_true", help="組裝時略過 Blog 字數下限檢查（供快速測試用）")

    # Social & Visual options
    parser.add_argument("--hook-style", default="", help="社群貼文開頭鉤子風格")
    parser.add_argument("--speaker-ref", default="", help="主角參考相片 @代號（無照片填「無」）")
    parser.add_argument("--mascot-ref", default="", help="配角吉祥物參考相片 @代號")
    parser.add_argument("--logo-ref", default="", help="Logo 參考相片 @代號")
    parser.add_argument("--no-logo", action="store_true", help="視覺提示詞不包含品牌 Logo")
    parser.add_argument("--visual-style", default="", help="統一視覺藝術風格（覆寫預設）")
    parser.add_argument("--yt-style", default="", help="單獨指定 YT 封面視覺風格")
    parser.add_argument("--carousel-style", default="", help="單獨指定社群輪播圖視覺風格")
    parser.add_argument("--infographic-style", default="", help="單獨指定資訊圖表視覺風格")
    parser.add_argument("--reels-style", default="", help="單獨指定 Reels 短影音視覺風格（供接棒 reels-clipper 使用）")

    args = parser.parse_args()

    load_env_file(SKILL_ROOT / ".env")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if api_key == "your_gemini_api_key_here":
        api_key = ""

    cfg = load_json_with_fallback(SKILL_ROOT / "config.json", SKILL_ROOT / "config.example.json")
    dictionary = load_json_with_fallback(
        SKILL_ROOT / "prompts" / "dictionary.json",
        SKILL_ROOT / "prompts" / "dictionary.example.json",
    )

    brand = cfg.setdefault("brand", {})
    paths = cfg.setdefault("paths", {})
    asr_cfg = cfg.setdefault("asr", {})
    creative = cfg.setdefault("creative", {})
    integrations = cfg.setdefault("integrations", {})
    blogger_cfg = integrations.setdefault("blogger", {"enabled": False, "draft": True})

    # Apply CLI overrides
    if args.engine:
        asr_cfg["engine"] = args.engine
    if args.model:
        asr_cfg["whisper_model"] = args.model
    if args.language:
        asr_cfg["language"] = args.language
    if args.proofread_model:
        creative["proofread_model"] = args.proofread_model
    if args.creative_model:
        creative["creative_model"] = args.creative_model
    if args.api_interval > 0:
        creative["api_safe_interval_seconds"] = args.api_interval
    if args.no_proofread:
        creative["enable_ai_proofread"] = False
    if args.no_smart_punct:
        creative["smart_punctuation"] = False
    if args.keep_fillers:
        creative["remove_filler_words"] = False
    if args.no_titles:
        creative["generate_titles_and_chapters"] = False
    if args.no_blog:
        creative["generate_blog_post"] = False
    if args.no_social:
        creative["generate_social_posts"] = False
    if args.no_visual:
        creative["generate_visual_prompts"] = False
    if args.series:
        creative["blog_series_template"] = args.series
    if args.ep:
        cfg["_ep_number"] = args.ep
    if args.yt_url:
        cfg["_blog_youtube_url"] = args.yt_url
    if args.publish_at:
        cfg["_publish_at"] = args.publish_at
    if args.pov:
        creative["blog_pov"] = args.pov
    if args.length:
        creative["blog_length"] = args.length
    if args.h2_style:
        creative["blog_h2_style"] = args.h2_style
    if args.no_summary_table:
        creative["blog_include_summary_table"] = False
    if args.enable_blogger:
        blogger_cfg["enabled"] = True
    if args.no_blogger:
        blogger_cfg["enabled"] = False
    if args.blogger_publish:
        blogger_cfg["draft"] = False
    if args.hook_style:
        creative["social_hook_style"] = args.hook_style
    if args.speaker_ref:
        cfg["_speaker_ref_override"] = args.speaker_ref
    if args.mascot_ref:
        cfg["_mascot_ref_override"] = args.mascot_ref
    if args.logo_ref:
        cfg["_logo_ref_override"] = args.logo_ref
        if args.logo_ref.strip().lower() not in ("無", "none", ""):
            cfg["_include_logo_override"] = True
    if args.no_logo:
        cfg["_include_logo_override"] = False
    if args.visual_style:
        creative["visual_style_preset"] = args.visual_style
        creative.setdefault("visual_styles", {})["default"] = args.visual_style
    if args.yt_style:
        creative.setdefault("visual_styles", {})["yt_thumb"] = args.yt_style
    if args.carousel_style:
        creative.setdefault("visual_styles", {})["carousel"] = args.carousel_style
    if args.infographic_style:
        creative.setdefault("visual_styles", {})["infographic"] = args.infographic_style
    if args.reels_style:
        creative.setdefault("visual_styles", {})["reels"] = args.reels_style

    if args.terms:
        extra = [t.strip() for t in args.terms.split(",") if t.strip()]
        dictionary["positive_terms"] = list(dict.fromkeys((dictionary.get("positive_terms") or []) + extra))

    out_root = resolve_relative_path(args.out or paths.get("output_dir") or "./output")
    src_str = args.source.strip()

    # Check if Gemini API key is required for the requested stage/flags
    needs_gemini_api = (
        args.stage in ("2", "all")
        or (
            args.stage == "1"
            and (creative.get("enable_ai_proofread", True) or (creative.get("generate_titles_and_chapters", True) and not args.only_srt))
        )
    )
    if needs_gemini_api and not api_key:
        print(
            "❌ 此模式需要呼叫 Gemini API（軌道 B），但找不到 GEMINI_API_KEY。\n"
            "💡 若你想使用免 API Key 的「軌道 A（Agent 接手創作）」，請改用：\n"
            "   python scripts/run.py <source> --stage 1 --no-proofread --no-titles",
            file=sys.stderr,
        )
        return 1

    # Track A: Assemble from Agent-authored JSON (Zero external API required)
    if args.stage == "assemble":
        state_file = resolve_stage1_state(src_str, out_root, args.stem)
        if not state_file:
            print(f"❌ 找不到第一階段暫存檔 (stage1_state.json)：{src_str}", file=sys.stderr)
            return 1
        stage1_state = json.loads(state_file.read_text(encoding="utf-8"))
        creative_file = state_file.parent / "agent_creative.json"
        if not creative_file.is_file():
            legacy_file = state_file.parent / "agy_creative.json"
            if legacy_file.is_file():
                creative_file = legacy_file
            else:
                print(f"❌ 找不到 Agent 創作檔 (agent_creative.json)：{creative_file}", file=sys.stderr)
                return 1
        agent_creative = json.loads(creative_file.read_text(encoding="utf-8"))
        summary = run_assemble(
            stage1_state=stage1_state,
            agent_creative=agent_creative,
            cfg=cfg,
            archive_name=args.archive_name,
            skip_length_check=args.skip_length_check,
        )
        print("\n=== SUMMARY_JSON ===")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    # Track B Stage 2
    if args.stage == "2":
        state_file = resolve_stage1_state(src_str, out_root, args.stem)
        if not state_file:
            print(f"❌ 找不到第一階段暫存檔 (stage1_state.json)：{src_str}", file=sys.stderr)
            return 1
        stage1_state = json.loads(state_file.read_text(encoding="utf-8"))
        chosen_title = args.title.strip()
        if not chosen_title and args.title_index > 0:
            for item in stage1_state.get("parsed_titles") or []:
                if item.get("index") == args.title_index:
                    chosen_title = item.get("title", "")
                    break
        summary = run_stage2(
            stage1_state=stage1_state,
            api_key=api_key,
            cfg=cfg,
            dictionary=dictionary,
            anchored_title=chosen_title,
            custom_cta=args.cta,
            archive_name=args.archive_name,
        )
        print("\n=== SUMMARY_JSON ===")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    # Stage 1 or All: ingest source & run local ASR if needed
    work_tmp = SKILL_ROOT / "work" / "tmp_dl"
    raw_data: dict = {}

    if is_youtube_url(src_str):
        media_path, yt_stem, yt_id = download_youtube_audio(src_str, work_tmp)
        stem = sanitize_stem(args.stem or yt_stem)
        asr_res = transcribe_media(
            media_path=media_path,
            engine=asr_cfg.get("engine", "auto"),
            model_size=asr_cfg.get("whisper_model", "auto"),
            language=asr_cfg.get("language", "zh"),
            positive_terms=dictionary.get("positive_terms"),
            replace_rules=dictionary.get("replace_rules"),
            max_chars=int(asr_cfg.get("max_subtitle_chars", 22)),
            max_seconds=float(asr_cfg.get("max_subtitle_seconds", 6.0)),
            auto_split=bool(asr_cfg.get("auto_split", True)),
            auto_punctuation=bool(asr_cfg.get("auto_punctuation", False)),
            intro_music_seconds=float(asr_cfg.get("intro_music_seconds", 0)),
            subtitle_watermark=brand.get("subtitle_watermark", ""),
        )
        raw_data = {**asr_res, "stem": stem, "youtube_id": yt_id, "youtube_url": src_str, "has_real_timestamps": True}
        shutil.rmtree(work_tmp, ignore_errors=True)
    else:
        src_path = Path(src_str).expanduser().resolve()
        if not src_path.is_file():
            print(f"❌ 找不到輸入檔案：{src_path}", file=sys.stderr)
            return 1
        stem = sanitize_stem(args.stem or src_path.stem)
        if src_path.suffix.lower() in TEXT_EXTS:
            print(f"📝 偵測到現成文稿（{src_path.name}），跳過語音辨識直接進入工作台...", flush=True)
            cues_tuples, converted_segs, rule_hits, has_real_ts, duration = parse_existing_text_or_srt(
                src_path.read_text(encoding="utf-8", errors="replace"),
                ext=src_path.suffix.lower(),
                replace_rules=dictionary.get("replace_rules"),
                subtitle_watermark=brand.get("subtitle_watermark", ""),
            )
            raw_data = {
                "stem": stem,
                "youtube_id": "",
                "youtube_url": "",
                "duration": duration,
                "segments": converted_segs,
                "cues": [{"start_ms": s, "end_ms": e, "text": t} for s, e, t in cues_tuples],
                "has_real_timestamps": has_real_ts,
                "rule_hits": rule_hits,
            }
        else:
            asr_res = transcribe_media(
                media_path=src_path,
                engine=asr_cfg.get("engine", "auto"),
                model_size=asr_cfg.get("whisper_model", "auto"),
                language=asr_cfg.get("language", "zh"),
                positive_terms=dictionary.get("positive_terms"),
                replace_rules=dictionary.get("replace_rules"),
                max_chars=int(asr_cfg.get("max_subtitle_chars", 22)),
                max_seconds=float(asr_cfg.get("max_subtitle_seconds", 6.0)),
                auto_split=bool(asr_cfg.get("auto_split", True)),
                auto_punctuation=bool(asr_cfg.get("auto_punctuation", False)),
                intro_music_seconds=float(asr_cfg.get("intro_music_seconds", 0)),
                subtitle_watermark=brand.get("subtitle_watermark", ""),
            )
            raw_data = {**asr_res, "stem": stem, "youtube_id": "", "youtube_url": "", "has_real_timestamps": True}

    episode_dir = out_root / stem
    stage1_state = run_stage1(
        stem=stem,
        raw_data=raw_data,
        out_dir=episode_dir,
        api_key=api_key,
        cfg=cfg,
        dictionary=dictionary,
        only_srt=args.only_srt,
    )

    if args.only_srt:
        print(f"✅ 僅產出字幕模式完成！已儲存：{stage1_state['srt_path']} 與 {stage1_state['txt_path']}", flush=True)
        return 0

    if args.stage == "1":
        print("\n=== STAGE1_TITLES_JSON ===")
        print(
            json.dumps(
                {
                    "stem": stem,
                    "out_dir": stage1_state["out_dir"],
                    "srt_path": stage1_state["srt_path"],
                    "txt_path": stage1_state["txt_path"],
                    "parsed_titles": stage1_state["parsed_titles"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    summary = run_stage2(
        stage1_state=stage1_state,
        api_key=api_key,
        cfg=cfg,
        dictionary=dictionary,
        anchored_title=args.title,
        custom_cta=args.cta,
        archive_name=args.archive_name,
    )
    print("\n=== SUMMARY_JSON ===")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
