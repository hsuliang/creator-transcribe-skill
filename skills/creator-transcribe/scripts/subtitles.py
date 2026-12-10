"""Subtitle formatting, Traditional Chinese conversion, SRT/VTT/TXT parser, deterministic cleaning, and SRT quality gate."""

from __future__ import annotations

import math
import re
import sys
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

try:
    from opencc import OpenCC
    _OPENCC_INSTANCE = OpenCC("s2twp")
except Exception:
    _OPENCC_INSTANCE = None

MIN_GAP_MS = 40
MIN_DUR_MS = 400
MAX_SAFE_CPS = 15.0

_PUNCT_ONLY_RE = re.compile(r"^[。，、！？；：…,.!?;:\s]+$")
_STANDALONE_SHORT_RE = re.compile(r"^(?:對|嗯|好|是|喔|哦|啊|哇|欸|唉|嘿|嗯哼|是的|對啊|好啊|沒錯|謝謝)[。！？，,.!?]?$")


def to_trad_tw(text: str) -> str:
    if not text:
        return ""
    if _OPENCC_INSTANCE is not None:
        try:
            return _OPENCC_INSTANCE.convert(text)
        except Exception:
            return text
    return text


_HALLUCINATION_RE = re.compile(
    r"^(?:字幕由\s*Amara\.org\s*社群提供|Subtitles\s+by\s+the\s+Amara\.org\s+community|請不吝點[贊讚]\s*訂閱\s*轉發.*|感謝觀看.*|謝謝大家觀看.*)$",
    re.I,
)


def clean_text_deterministic(text: str, replace_rules: list[dict] | None = None) -> tuple[str, int]:
    if not text:
        return "", 0
    s = to_trad_tw(text.strip())
    if _HALLUCINATION_RE.match(s):
        return "", 0
    s = re.sub(r"^[\[\(【（]?\s*(?:音樂|music|Music|MUSIC|♪+|♫+)\s*[\]\)】）]?$", "【音樂】", s)
    s = re.sub(r"\b([A-Z])(?:\s+([A-Z]))+\b", lambda m: re.sub(r"\s+", "", m.group(0)), s)
    applied_count = 0
    for rule in (replace_rules or []):
        orig = rule.get("original", "")
        repl = rule.get("replacement", "")
        if orig and orig in s:
            applied_count += s.count(orig)
            s = s.replace(orig, repl)
    return s.strip(), applied_count


def parse_timestamp_to_ms(ts_str: str) -> int:
    s = (ts_str or "").strip().replace(",", ".")
    parts = s.split(":")
    try:
        if len(parts) == 3:
            hh = int(parts[0])
            mm = int(parts[1])
            sec_f = float(parts[2])
        elif len(parts) == 2:
            hh = 0
            mm = int(parts[0])
            sec_f = float(parts[1])
        else:
            return 0
        return max(0, int(round((hh * 3600 + mm * 60 + sec_f) * 1000)))
    except Exception:
        return 0


def parse_existing_text_or_srt(
    raw_content: str,
    ext: str = ".srt",
    replace_rules: list[dict] | None = None,
    subtitle_watermark: str = "",
    preserve_multiline: bool = False,
):
    """Parse existing .srt / .vtt / .txt / .md with deterministic cleaning."""
    text_body = (raw_content or "").lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text_body:
        raise ValueError("匯入的文稿內容為空白！")

    ts_pattern = re.compile(
        r"((?:\d{1,2}:)?\d{2}:\d{2}[\.,]\d{1,3})\s*-->\s*((?:\d{1,2}:)?\d{2}:\d{2}[\.,]\d{1,3})"
    )
    has_ts_arrows = bool(ts_pattern.search(text_body))
    cues = []
    converted_segments = []
    total_hits = 0
    wm = (subtitle_watermark or "").strip()

    if has_ts_arrows:
        blocks = re.split(r"\n\s*\n+", text_body)
        prev_end = 0
        for blk in blocks:
            lines = [ln.strip() for ln in blk.strip().splitlines() if ln.strip()]
            if not lines:
                continue
            if lines[0].upper().startswith("WEBVTT"):
                lines = lines[1:]
                if not lines:
                    continue
            m_ts = None
            ts_line_idx = -1
            for idx_l, ln in enumerate(lines[:3]):
                m = ts_pattern.search(ln)
                if m:
                    m_ts = m
                    ts_line_idx = idx_l
                    break
            if not m_ts:
                continue
            start_ms = parse_timestamp_to_ms(m_ts.group(1))
            end_ms = parse_timestamp_to_ms(m_ts.group(2))
            if end_ms <= start_ms:
                end_ms = start_ms + MIN_DUR_MS
            text_lines = lines[ts_line_idx + 1:]
            if wm:
                text_lines = [tl for tl in text_lines if tl.strip() != wm]
            joined_text = "\n".join(text_lines).strip() if preserve_multiline else " ".join(text_lines).strip()
            if not joined_text:
                continue
            cleaned_t, hits = clean_text_deterministic(joined_text, replace_rules=replace_rules)
            total_hits += hits
            if cleaned_t:
                cues.append((start_ms, end_ms, cleaned_t))
                converted_segments.append({
                    "start": round(start_ms / 1000.0, 3),
                    "end": round(end_ms / 1000.0, 3),
                    "text": joined_text,
                    "text_zh_tw": cleaned_t,
                })
                prev_end = max(prev_end, end_ms)

        if cues:
            duration_sec = max(1.0, round(prev_end / 1000.0, 2))
            return cues, converted_segments, total_hits, True, duration_sec

    raw_lines = [ln.strip() for ln in text_body.splitlines() if ln.strip()]
    sentences = []
    for ln in raw_lines:
        if len(ln) > 45:
            parts = re.split(r"(?<=[。！？；!?])", ln)
            for p in parts:
                p_s = p.strip()
                if p_s:
                    sentences.append(p_s)
        else:
            sentences.append(ln)

    curr_ms = 0
    for sent in sentences:
        if wm and sent == wm:
            continue
        cleaned_t, hits = clean_text_deterministic(sent, replace_rules=replace_rules)
        total_hits += hits
        if not cleaned_t:
            continue
        dur_ms = max(2000, min(8000, int(round(len(cleaned_t) / 4.5 * 1000))))
        start_ms = curr_ms
        end_ms = curr_ms + dur_ms
        cues.append((start_ms, end_ms, cleaned_t))
        converted_segments.append({
            "start": round(start_ms / 1000.0, 3),
            "end": round(end_ms / 1000.0, 3),
            "text": sent,
            "text_zh_tw": cleaned_t,
        })
        curr_ms = end_ms + MIN_GAP_MS

    if not cues:
        raise ValueError("未能從文稿中解析出任何有效句子！")
    duration_sec = max(1.0, round(curr_ms / 1000.0, 2))
    return cues, converted_segments, total_hits, False, duration_sec


def stamp(milliseconds: int, separator: str) -> str:
    milliseconds = max(0, int(milliseconds))
    hours, milliseconds = divmod(milliseconds, 3600000)
    minutes, milliseconds = divmod(milliseconds, 60000)
    seconds, milliseconds = divmod(milliseconds, 1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}{separator}{milliseconds:03}"


def audit_cues(cues, min_gap_ms: int = MIN_GAP_MS, min_dur_ms: int = 250, max_cps: float = MAX_SAFE_CPS) -> dict:
    """Audit subtitle cues for overlaps, tight gaps (<40ms), orphan punctuation, flash cues, and extreme CPS."""
    overlaps = 0
    tight_gaps = 0
    orphan_punct = 0
    invalid_dur = 0
    short_cues = 0
    high_cps_warnings: list[dict] = []

    for i, (s_ms, e_ms, text) in enumerate(cues):
        txt = (text or "").strip()
        dur = e_ms - s_ms
        if dur <= 0:
            invalid_dur += 1
        elif dur < min_dur_ms:
            short_cues += 1
        if _PUNCT_ONLY_RE.match(txt):
            orphan_punct += 1

        clean_len = len(re.sub(r"\s+", "", txt.splitlines()[0])) if txt else 0
        if dur > 0 and clean_len >= 8:
            cps = clean_len / (dur / 1000.0)
            if cps > max_cps:
                high_cps_warnings.append({
                    "index": i + 1,
                    "start": stamp(s_ms, ","),
                    "end": stamp(e_ms, ","),
                    "dur_ms": dur,
                    "chars": clean_len,
                    "cps": round(cps, 1),
                    "text": txt,
                })

        if i + 1 < len(cues):
            next_s = cues[i + 1][0]
            gap = next_s - e_ms
            if gap < 0:
                overlaps += 1
            elif gap < min_gap_ms:
                tight_gaps += 1

    passed = (overlaps == 0 and tight_gaps == 0 and orphan_punct == 0 and invalid_dur == 0)
    summary_line = (
        f"{'✅ SRT 字幕健檢通過' if passed else '⚠️ SRT 字幕健檢發現異常'}："
        f"共 {len(cues)} 句｜重疊 {overlaps}｜緊貼(<{min_gap_ms}ms) {tight_gaps}｜"
        f"孤兒標點 {orphan_punct}｜極短閃現(<{min_dur_ms}ms) {short_cues}｜高語速提醒 {len(high_cps_warnings)}"
    )
    return {
        "passed": passed,
        "total_cues": len(cues),
        "overlaps": overlaps,
        "tight_gaps": tight_gaps,
        "orphan_punct": orphan_punct,
        "invalid_dur": invalid_dur,
        "short_cues": short_cues,
        "high_cps_warnings": high_cps_warnings,
        "summary_line": summary_line,
    }


def validate_and_fix_cues(
    cues,
    max_ms: int | None = None,
    min_gap_ms: int = MIN_GAP_MS,
    min_dur_ms: int = MIN_DUR_MS,
    max_cps: float = MAX_SAFE_CPS,
) -> tuple[list[tuple[int, int, str]], dict]:
    """Run 6-point SRT quality gate and auto-fix overlaps, 0ms tight gaps, orphan punctuation, and flash cues."""
    fixes = {
        "dropped_empty": 0,
        "merged_orphan_punct": 0,
        "merged_broken_tail": 0,
        "expanded_short_cues": 0,
        "rebalanced_high_cps": 0,
        "fixed_gaps_or_overlaps": 0,
    }

    cleaned: list[list] = []
    for s_ms, e_ms, text in cues:
        txt = (text or "").strip()
        if not txt:
            fixes["dropped_empty"] += 1
            continue
        s_i = max(0, int(s_ms))
        e_i = max(s_i + 1, int(e_ms))
        if _PUNCT_ONLY_RE.match(txt) and cleaned:
            prev_txt = cleaned[-1][2]
            if "\n" in prev_txt:
                first_l, rest_l = prev_txt.split("\n", 1)
                cleaned[-1][2] = f"{first_l}{txt}\n{rest_l}"
            else:
                cleaned[-1][2] = f"{prev_txt}{txt}"
            cleaned[-1][1] = max(cleaned[-1][1], e_i)
            fixes["merged_orphan_punct"] += 1
            continue
        cleaned.append([s_i, e_i, txt])

    if not cleaned:
        raise ValueError("未產生任何有效字幕區間")

    merged: list[list] = []
    for item in cleaned:
        s_i, e_i, txt = item
        if (
            merged
            and "\n" not in txt
            and "\n" not in merged[-1][2]
            and len(txt) <= 2
            and not _STANDALONE_SHORT_RE.match(txt)
            and (s_i - merged[-1][1]) <= 150
            and (len(merged[-1][2]) + len(txt)) <= 26
        ):
            merged[-1][2] = f"{merged[-1][2]}{txt}"
            merged[-1][1] = max(merged[-1][1], e_i)
            fixes["merged_broken_tail"] += 1
            continue
        merged.append([s_i, e_i, txt])

    merged.sort(key=lambda x: (x[0], x[1]))

    n = len(merged)
    for i in range(n):
        s_i, e_i, txt = merged[i]
        dur = e_i - s_i
        clean_len = len(re.sub(r"\s+", "", txt.splitlines()[0]))
        prev_limit = (merged[i - 1][1] + min_gap_ms) if i > 0 else 0
        next_limit = (merged[i + 1][0] - min_gap_ms) if i + 1 < n else (max_ms if max_ms else e_i + 2000)

        target_dur = dur
        is_short = dur < min_dur_ms
        is_high_cps = clean_len >= 8 and dur > 0 and (clean_len / (dur / 1000.0)) > max_cps
        if is_short:
            target_dur = max(target_dur, min_dur_ms)
        if is_high_cps:
            target_dur = max(target_dur, min(4000, int(round(clean_len / 9.0 * 1000))))

        if target_dur > dur:
            need = target_dur - dur
            avail_after = max(0, next_limit - e_i)
            take_after = min(need, avail_after)
            e_i += take_after
            need -= take_after

            if need > 0:
                avail_before = max(0, s_i - prev_limit)
                take_before = min(need, avail_before)
                s_i -= take_before

            if e_i - s_i > dur:
                merged[i][0] = s_i
                merged[i][1] = e_i
                if is_high_cps:
                    fixes["rebalanced_high_cps"] += 1
                elif is_short:
                    fixes["expanded_short_cues"] += 1

    for i in range(n):
        if merged[i][1] <= merged[i][0]:
            merged[i][1] = merged[i][0] + min_dur_ms
            fixes["fixed_gaps_or_overlaps"] += 1
        if i + 1 < n:
            cur_s, cur_e, _ = merged[i]
            nxt_s, nxt_e, _ = merged[i + 1]
            if nxt_s - cur_e < min_gap_ms:
                desired_cur_e = nxt_s - min_gap_ms
                if desired_cur_e - cur_s >= 150:
                    merged[i][1] = desired_cur_e
                else:
                    new_nxt_s = cur_e + min_gap_ms
                    merged[i + 1][0] = new_nxt_s
                    if merged[i + 1][1] - new_nxt_s < 150:
                        merged[i + 1][1] = new_nxt_s + min_dur_ms
                fixes["fixed_gaps_or_overlaps"] += 1

    if max_ms is not None and merged and merged[-1][1] > max_ms:
        if max_ms - merged[-1][0] >= 150:
            merged[-1][1] = max_ms

    fixed_cues = [(int(s), int(e), t) for s, e, t in merged]
    audit = audit_cues(fixed_cues, min_gap_ms=min_gap_ms, max_cps=max_cps)
    audit["fixes_applied"] = fixes
    audit["total_fixes"] = sum(fixes.values())
    return fixed_cues, audit


def subtitle_cues(segments, duration):
    if not isinstance(duration, (int, float)) or not math.isfinite(duration) or duration <= 0:
        raise ValueError("無效的音訊長度")
    max_ms = math.floor(duration * 1000)
    raw_cues = []
    sorted_segments = sorted(segments, key=lambda s: s["start"])
    for segment in sorted_segments:
        start, end = segment["start"], segment["end"]
        if not (isinstance(start, (int, float)) and isinstance(end, (int, float)) and math.isfinite(start) and math.isfinite(end)):
            continue
        start_ms = max(0, round(start * 1000))
        end_ms = min(round(end * 1000), max_ms)
        if end_ms <= start_ms:
            end_ms = min(start_ms + MIN_DUR_MS, max_ms)
        if start_ms >= end_ms:
            continue
        text = segment["text"].strip()
        if text:
            raw_cues.append((start_ms, end_ms, text))
    if not raw_cues:
        raise ValueError("未產生任何有效字幕區間")
    fixed_cues, _ = validate_and_fix_cues(raw_cues, max_ms=max_ms)
    return fixed_cues


def render(cues, kind: str) -> str:
    if kind not in ("srt", "vtt"):
        raise ValueError("不支援的字幕格式")
    separator = "," if kind == "srt" else "."
    blocks = []
    for index, (start, end, text) in enumerate(cues, 1):
        prefix = f"{index}\n" if kind == "srt" else ""
        time_part = stamp(start, separator) + " --> " + stamp(end, separator)
        blocks.append(prefix + time_part + "\n" + text)
    header = "WEBVTT\n\n" if kind == "vtt" else ""
    return header + "\n\n".join(blocks) + "\n"


def traditional_segments(segments, replace_rules=None):
    out = []
    total_replaced = 0
    for segment in segments:
        tw_text = to_trad_tw(segment["text"])
        cleaned_text, count = clean_text_deterministic(tw_text, replace_rules=replace_rules)
        total_replaced += count
        out.append({**segment, "text_zh_tw": cleaned_text})
    return out, total_replaced


def _timed_chars(segment):
    text = segment["text"]
    words = segment.get("words") or []
    words_clean = re.sub(r"\s+", "", "".join(w["word"] for w in words))
    text_clean = re.sub(r"\s+", "", text)
    seg_span = max(0.01, segment["end"] - segment["start"])

    if words_clean == text_clean and len(words) > 0 and all(
        isinstance(w.get("start"), (int, float)) and isinstance(w.get("end"), (int, float))
        and math.isfinite(w["start"]) and math.isfinite(w["end"])
        and segment["start"] <= w["start"] < w["end"] <= segment["end"]
        for w in words
    ):
        result = []
        for word in words:
            value = word["word"].strip()
            if not value:
                continue
            span = word["end"] - word["start"]
            for i, ch in enumerate(value):
                c_start = word["start"] + span * (i / len(value))
                c_end = word["start"] + span * ((i + 1) / len(value))
                result.append((ch, c_start, c_end))
        if result:
            word_span = max(0.01, result[-1][2] - result[0][1])
            word_cps = len(result) / word_span
            seg_cps = len(result) / seg_span
            if not (len(result) >= 6 and word_cps > MAX_SAFE_CPS and seg_cps < word_cps * 0.75):
                return result, "word_timestamps"

    return [
        (ch, segment["start"] + seg_span * i / len(text), segment["start"] + seg_span * (i + 1) / len(text))
        for i, ch in enumerate(text)
    ], "segment_interpolated"


def build_outputs_from_cues(
    cues,
    converted_segments,
    intro_music_seconds: float = 0,
    txt_lines=None,
    subtitle_watermark: str = "",
):
    validated_cues, audit_report = validate_and_fix_cues(cues)
    srt_cues = list(validated_cues)
    vtt_cues = list(validated_cues)
    wm = (subtitle_watermark or "").strip()

    first_start, first_end, first_text = srt_cues[0]
    if intro_music_seconds > 0:
        music_ms = round(intro_music_seconds * 1000)
        if music_ms + MIN_GAP_MS <= first_start:
            music_label = f"【音樂】\n{wm}" if wm else "【音樂】"
            srt_cues.insert(0, (0, music_ms, music_label))
            vtt_cues.insert(0, (0, music_ms, "【音樂】"))
        elif wm and wm not in first_text:
            srt_cues[0] = (first_start, first_end, f"{first_text}\n{wm}")
    elif wm and wm not in first_text:
        srt_cues[0] = (first_start, first_end, f"{first_text}\n{wm}")

    if txt_lines is None:
        txt_lines = [row["text_zh_tw"] for row in converted_segments]

    return {
        "transcript.txt": "\n".join(txt_lines) + "\n",
        "transcript.srt": render(srt_cues, "srt"),
        "transcript.vtt": render(vtt_cues, "vtt"),
        "srt_audit": audit_report,
    }


def friendly_exports(
    segments,
    duration,
    split: bool = True,
    punctuation: bool = False,
    max_chars: int = 22,
    max_seconds: float = 6.0,
    intro_music_seconds: float = 0,
    replace_rules=None,
    subtitle_watermark: str = "",
):
    if max_chars < 4 or max_seconds <= 0:
        raise ValueError("無效的字幕長度設定")
    display = []
    timing_methods = set()
    total_rule_hits = 0
    for index, segment in enumerate(segments):
        raw_text = segment["text"].strip()
        if not raw_text:
            continue
        chars, method = _timed_chars(segment)
        if segment["end"] > duration and segment["start"] < duration:
            scale = (duration - segment["start"]) / (segment["end"] - segment["start"])
            chars = [
                (char, segment["start"] + (start - segment["start"]) * scale, segment["start"] + (end - segment["start"]) * scale)
                for char, start, end in chars
            ]
            method = "segment_end_adjusted"
        timing_methods.add(method)
        start = 0
        while start < len(chars):
            end = start + 1
            limit_break = False
            while end < len(chars):
                candidate = "".join(c[0] for c in chars[start:end + 1])
                if split and (len(to_trad_tw(candidate)) > max_chars or chars[end][2] - chars[start][1] > max_seconds):
                    limit_break = True
                    break
                if split and chars[end - 1][0] in "。！？；!?;":
                    break
                if split and punctuation and chars[end][1] - chars[end - 1][2] >= 0.65:
                    break
                end += 1

            while end < len(chars) and chars[end][0] in "。！？；，、：,.!?;:」』）)":
                end += 1

            remaining = len(chars) - end
            if limit_break and 0 < remaining <= 3:
                if len(to_trad_tw("".join(c[0] for c in chars[start:]))) <= max_chars + 3 and (chars[-1][2] - chars[start][1]) <= max_seconds + 1.5:
                    end = len(chars)
                    limit_break = False

            if limit_break and end - start > 8:
                best_break = -1
                for k in range(end - 1, max(start + 6, end - 8), -1):
                    if chars[k - 1][0] in "，、；：, " or (chars[k][1] - chars[k - 1][2] >= 0.25):
                        best_break = k
                        break
                if best_break > start:
                    end = best_break

            text = to_trad_tw("".join(c[0] for c in chars[start:end])).strip()
            text, hits = clean_text_deterministic(text, replace_rules=replace_rules)
            total_rule_hits += hits
            if text:
                last_chunk = end == len(chars)
                next_start = segments[index + 1]["start"] if index + 1 < len(segments) else duration
                gap = next_start - segment["end"] if last_chunk else chars[end][1] - chars[end - 1][2]
                if punctuation and gap >= 0.65 and text[-1] not in "，。！？；：、,.!?;:":
                    text += "。"
                cue_start, cue_end = chars[start][1], chars[end - 1][2]
                display.append({"start": cue_start, "end": cue_end, "text": text})
            start = end

    cues = subtitle_cues(display, duration)
    converted, seg_hits = traditional_segments(segments, replace_rules=replace_rules)
    outputs = build_outputs_from_cues(
        cues,
        converted,
        intro_music_seconds=intro_music_seconds,
        txt_lines=[t for _, _, t in cues],
        subtitle_watermark=subtitle_watermark,
    )
    return converted, outputs, sorted(timing_methods), cues, max(total_rule_hits, seg_hits)


def fix_srt_file(src_path: Path, dst_path: Path | None = None) -> dict:
    """Validate and auto-fix an existing SRT file on disk, returning before/after audit reports."""
    raw = src_path.read_text(encoding="utf-8", errors="replace")
    cues_raw, _, _, _, _ = parse_existing_text_or_srt(raw, ext=".srt", preserve_multiline=True)
    before = audit_cues(cues_raw)
    fixed_cues, after = validate_and_fix_cues(cues_raw)
    out_path = dst_path or src_path
    out_path.write_text(render(fixed_cues, "srt"), encoding="utf-8")
    return {"source": str(src_path), "output": str(out_path), "before": before, "after": after}


if __name__ == "__main__":
    import argparse
    import json

    parser = argparse.ArgumentParser(description="SRT 字幕品質健檢與自動修復工具")
    parser.add_argument("--check-srt", default="", help="僅健檢指定 SRT 檔，不修改")
    parser.add_argument("--fix-srt", default="", help="健檢並自動修復指定 SRT 檔")
    parser.add_argument("--out", default="", help="搭配 --fix-srt 指定輸出路徑（不填則直接覆寫原檔）")
    args = parser.parse_args()

    if args.check_srt:
        p = Path(args.check_srt).expanduser().resolve()
        cues_in, _, _, _, _ = parse_existing_text_or_srt(p.read_text(encoding="utf-8", errors="replace"), preserve_multiline=True)
        rep = audit_cues(cues_in)
        print(rep["summary_line"])
        print(json.dumps(rep, ensure_ascii=False, indent=2))
        raise SystemExit(0 if rep["passed"] else 1)

    if args.fix_srt:
        src = Path(args.fix_srt).expanduser().resolve()
        dst = Path(args.out).expanduser().resolve() if args.out else src
        res = fix_srt_file(src, dst)
        print(f"修復前：{res['before']['summary_line']}")
        print(f"修復後：{res['after']['summary_line']}")
        print(f"已寫入：{res['output']}（共自動修復 {res['after']['total_fixes']} 處）")
        raise SystemExit(0 if res["after"]["passed"] else 1)
