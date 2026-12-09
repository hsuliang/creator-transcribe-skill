#!/usr/bin/env python3
"""Cross-platform 9:16 Reels renderer (FFmpeg + optional voiceover + synced subtitles).

Features:
- Works on both macOS and Windows (auto-discovers system ffmpeg or imageio-ffmpeg).
- Reads prompts & optional reels_audio_clips from <out_dir>/_meta/agent_creative.json
  (or agy_creative.json).
- Voiceover + Synced Subtitles Mode (when reels_audio_clips + source audio are present):
  - Merges contiguous audio segments with zero cuts, normalizes loudness (EBU R128),
    locks slide durations to voice segments, optionally mixes soft BGM (-24dB), and
    burns crisp CJK subtitles in the lower safe zone (68%~78%) via Pillow PNG overlays.
- Silent / BGM-only Fallback Mode (when no reels_audio_clips or --no-voice).
- 9:16 aspect-ratio guard with blur-padded fit for off-ratio images.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


SKILL_DIR = Path(__file__).resolve().parent.parent
IMG_EXTS = {".png", ".jpg", ".jpeg", ".webp"}
AUDIO_EXTS = {".mp3", ".m4a", ".wav", ".aac", ".flac", ".ogg"}
MEDIA_EXTS = AUDIO_EXTS | {".mp4", ".mov", ".mkv", ".webm"}
DEFAULT_DURS = [4.0, 6.0, 6.5, 6.5, 5.0]
TRANSITIONS = ["zoomin", "smoothleft", "smoothleft", "fadeblack"]

FONT_CANDIDATES = [
    # macOS
    "/System/Library/Fonts/STHeiti Medium.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "/System/Library/Fonts/Supplemental/Arial Unicode.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    # Windows
    "C:/Windows/Fonts/msjhbd.ttc",
    "C:/Windows/Fonts/msjh.ttc",
    "C:/Windows/Fonts/NotoSansTC-Bold.otf",
    # Linux
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
    "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
]


def load_skill_config() -> dict:
    for name in ("config.json", "config.example.json"):
        p = SKILL_DIR / name
        if p.is_file():
            try:
                return json.loads(p.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
    return {}


def resolve_path(raw: str, fallback: str) -> Path:
    val = (raw or fallback).strip()
    p = Path(val).expanduser()
    return p if p.is_absolute() else (SKILL_DIR / p).resolve()


def get_ffmpeg_bin() -> str:
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    try:
        import imageio_ffmpeg  # type: ignore

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        raise SystemExit("❌ 找不到 ffmpeg！請安裝系統版 ffmpeg 或確認已安裝 imageio-ffmpeg。")


def get_image_size(path: Path) -> tuple[int, int]:
    from PIL import Image

    with Image.open(path) as im:
        return im.size


def find_creative_file(out_dir: Path) -> Path | None:
    for name in ("agent_creative.json", "agy_creative.json"):
        p = out_dir / "_meta" / name
        if p.is_file():
            return p
    return None


def find_reels_images(out_dir: Path) -> list[Path]:
    reels_dir = out_dir / "Reels"
    candidates: list[Path] = []
    if reels_dir.is_dir():
        candidates = sorted(
            p for p in reels_dir.iterdir() if p.is_file() and p.suffix.lower() in IMG_EXTS
        )
    if len(candidates) < 5:
        root_imgs = sorted(
            p
            for p in out_dir.iterdir()
            if p.is_file()
            and p.suffix.lower() in IMG_EXTS
            and (re.match(r"^\d+", p.stem) or re.search(r"[-_]\d+$", p.stem))
        )
        vertical = [p for p in root_imgs if get_image_size(p)[1] > get_image_size(p)[0]]
        if len(vertical) >= 5:
            candidates = vertical[:5]

    if len(candidates) != 5:
        raise SystemExit(
            f"❌ 找不到剛好 5 張 Reels 圖卡（目前在 {reels_dir} / {out_dir} 找到 {len(candidates)} 張）。"
        )
    return candidates


def read_durations(out_dir: Path) -> list[float]:
    html_files = list(out_dir.glob("*_全媒體創作戰情室.html"))
    if html_files:
        txt = html_files[0].read_text(encoding="utf-8", errors="ignore")
        matches = re.findall(r"第\s*([1-5])\s*張[^→\n]{0,20}→\s*([0-9]+(?:\.[0-9]+)?)s", txt)
        if len(matches) >= 5:
            dur_map = {int(idx): float(sec) for idx, sec in matches[:5]}
            if all(i in dur_map for i in range(1, 6)):
                return [dur_map[i] for i in range(1, 6)]

    creative_file = find_creative_file(out_dir)
    if creative_file:
        data = json.loads(creative_file.read_text(encoding="utf-8"))
        v = data.get("visual_md") or ""
        durs: list[float] = []
        for i in range(1, 6):
            m = re.search(rf"\[REELS_{i}_START\](.*?)\[REELS_{i}_END\]", v, re.S)
            if not m:
                return DEFAULT_DURS
            chars = sum(len(q) for q in re.findall(r"「([^」]+)」", m.group(1)))
            sec = round(max(3.5, min(7.0, 2.2 + chars * 0.16)) * 2) / 2
            durs.append(sec)
        return durs

    return DEFAULT_DURS


def find_source_media(out_dir: Path, declared_path: str | None, inbox_dir: Path) -> Path | None:
    if declared_path:
        p = Path(declared_path).expanduser()
        if p.is_file():
            return p
    stem = out_dir.name
    for folder in (inbox_dir, out_dir):
        if folder.is_dir():
            for p in sorted(folder.iterdir()):
                if p.is_file() and p.suffix.lower() in MEDIA_EXTS and p.stem == stem:
                    return p
    return None


def find_default_bgm(explicit_bgm: Path | None, bgm_dir: Path) -> Path | None:
    if explicit_bgm and explicit_bgm.is_file():
        return explicit_bgm
    if bgm_dir.is_dir():
        for p in sorted(bgm_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in AUDIO_EXTS:
                return p
    return None


def load_voice_plan(
    out_dir: Path,
    inbox_dir: Path,
    override_audio: Path | None = None,
) -> tuple[Path, list[dict]] | None:
    creative_file = find_creative_file(out_dir)
    if not creative_file:
        return None
    data = json.loads(creative_file.read_text(encoding="utf-8"))
    plan = data.get("reels_audio_clips")
    if not isinstance(plan, dict):
        return None
    clips = plan.get("clips")
    if not isinstance(clips, list) or len(clips) != 5:
        return None
    src = override_audio or find_source_media(out_dir, plan.get("source_media"), inbox_dir)
    if not src:
        print("⚠️ 含 reels_audio_clips 但找不到原始音檔，改以無聲版渲染。")
        return None
    return src, clips


def build_voiceover_and_subtitles(
    ffmpeg_bin: str,
    out_dir: Path,
    source_media: Path,
    clips: list[dict],
    tmp_dir: Path,
    td: float = 0.4,
) -> tuple[Path, list[float], list[tuple[float, float, str]]]:
    groups: list[list[dict]] = []
    for c in clips:
        s_ms, e_ms = int(c["start_ms"]), int(c["end_ms"])
        if e_ms <= s_ms:
            raise SystemExit(f"❌ reels_audio_clips 時間區間無效：{c}")
        if groups and abs(s_ms - int(groups[-1][-1]["end_ms"])) <= 300:
            groups[-1].append(c)
        else:
            groups.append([c])

    seg_wavs: list[Path] = []
    for gi, grp in enumerate(groups):
        g_start = int(grp[0]["start_ms"]) / 1000.0
        g_end = int(grp[-1]["end_ms"]) / 1000.0
        g_dur = max(0.2, g_end - g_start)
        seg_wav = tmp_dir / f"seg_{gi}.wav"
        fade_d = min(0.08, g_dur / 4.0)
        af = f"afade=t=in:st=0:d={fade_d:.3f},afade=t=out:st={max(0.0, g_dur - fade_d):.3f}:d={fade_d:.3f}"
        subprocess.run(
            [
                ffmpeg_bin, "-y", "-ss", f"{g_start:.3f}", "-to", f"{g_end:.3f}",
                "-i", str(source_media), "-vn", "-ac", "2", "-ar", "48000", "-af", af, str(seg_wav),
            ],
            capture_output=True,
            check=True,
        )
        seg_wavs.append(seg_wav)

    tail_pad = float(clips[-1].get("tail_pad_s", 1.5))
    voice_wav = tmp_dir / "voice_master.wav"
    concat_inputs: list[str] = []
    for w in seg_wavs:
        concat_inputs += ["-i", str(w)]

    if len(seg_wavs) == 1:
        af_chain = f"[0:a]loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur={tail_pad:.2f}[aout]"
    else:
        in_lbls = "".join(f"[{i}:a]" for i in range(len(seg_wavs)))
        af_chain = (
            f"{in_lbls}concat=n={len(seg_wavs)}:v=0:a=1[cat];"
            f"[cat]loudnorm=I=-16:TP=-1.5:LRA=11,apad=pad_dur={tail_pad:.2f}[aout]"
        )

    subprocess.run(
        [
            ffmpeg_bin, "-y", *concat_inputs, "-filter_complex", af_chain,
            "-map", "[aout]", "-ac", "2", "-ar", "48000", str(voice_wav),
        ],
        capture_output=True,
        check=True,
    )

    durs: list[float] = []
    clip_offsets: list[tuple[int, int, float]] = []
    cursor_s = 0.0
    for idx, c in enumerate(clips):
        s_ms, e_ms = int(c["start_ms"]), int(c["end_ms"])
        seg_s = (e_ms - s_ms) / 1000.0
        clip_offsets.append((s_ms, e_ms, cursor_s))
        cursor_s += seg_s
        durs.append(round(seg_s + (td if idx < 4 else tail_pad), 3))

    subs: list[tuple[float, float, str]] = []
    state_file = out_dir / "_meta" / "stage1_state.json"
    if state_file.is_file():
        cues = json.loads(state_file.read_text(encoding="utf-8")).get("final_cues") or []
        for s_ms, e_ms, rel_base in clip_offsets:
            for cs, ce, text in cues:
                ov_s, ov_e = max(cs, s_ms), min(ce, e_ms)
                if ov_e - ov_s >= 200 and text.strip():
                    rs = round(rel_base + (ov_s - s_ms) / 1000.0, 3)
                    re_ = round(rel_base + (ov_e - s_ms) / 1000.0, 3)
                    subs.append((rs, re_, text.strip()))

    if subs:
        def fmt_ts(sec: float) -> str:
            ms = int(round(sec * 1000))
            h, ms = divmod(ms, 3600000)
            m, ms = divmod(ms, 60000)
            s, ms = divmod(ms, 1000)
            return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"

        srt_lines = [
            f"{i}\n{fmt_ts(rs)} --> {fmt_ts(re_)}\n{txt}\n"
            for i, (rs, re_, txt) in enumerate(subs, 1)
        ]
        (out_dir / "_meta" / f"{out_dir.name}_Reels.srt").write_text("\n".join(srt_lines), encoding="utf-8")

    return voice_wav, durs, subs


def wrap_cjk(text: str, max_chars: int = 15) -> list[str]:
    text = text.strip()
    if len(text) <= max_chars:
        return [text]
    mid = (len(text) + 1) // 2
    if len(text) <= max_chars * 2:
        return [text[:mid], text[mid:]]
    return [text[:max_chars], text[max_chars : max_chars * 2]]


def render_subtitle_pngs(
    subs: list[tuple[float, float, str]],
    tmp_dir: Path,
    width: int = 1080,
    height: int = 1920,
) -> list[tuple[float, float, Path]]:
    try:
        from PIL import Image, ImageDraw, ImageFont
    except ImportError:
        print("⚠️ 未安裝 Pillow，略過同步字幕燒錄。")
        return []

    font_path = next((p for p in FONT_CANDIDATES if Path(p).is_file()), None)
    if not font_path:
        print("⚠️ 找不到系統中文字體，略過同步字幕燒錄。")
        return []

    font = ImageFont.truetype(font_path, 48)
    overlays: list[tuple[float, float, Path]] = []
    center_y = int(height * 0.735)

    for idx, (rs, re_, txt) in enumerate(subs):
        lines = wrap_cjk(txt, max_chars=15)
        img = Image.new("RGBA", (width, height), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)

        line_boxes = [draw.textbbox((0, 0), ln, font=font) for ln in lines]
        line_ws = [b[2] - b[0] for b in line_boxes]
        line_hs = [b[3] - b[1] for b in line_boxes]
        line_gap = 12
        total_h = sum(line_hs) + line_gap * (len(lines) - 1)
        box_w = max(line_ws) + 56
        box_h = total_h + 32

        x0 = (width - box_w) // 2
        y0 = center_y - box_h // 2
        draw.rounded_rectangle(
            [x0, y0, x0 + box_w, y0 + box_h],
            radius=20,
            fill=(15, 23, 42, 205),
            outline=(255, 255, 255, 70),
            width=2,
        )

        cur_y = y0 + 16
        for ln, lw, lh, bb in zip(lines, line_ws, line_hs, line_boxes):
            tx = (width - lw) // 2 - bb[0]
            ty = cur_y - bb[1]
            draw.text((tx + 2, ty + 2), ln, font=font, fill=(0, 0, 0, 180))
            draw.text((tx, ty), ln, font=font, fill=(255, 255, 255, 255))
            cur_y += lh + line_gap

        png_path = tmp_dir / f"sub_{idx:03d}.png"
        img.save(png_path, "PNG")
        overlays.append((rs, re_, png_path))

    return overlays


def render_reels(
    out_dir: Path,
    durs: list[float],
    td: float = 0.4,
    fps: int = 30,
    bgm: Path | None = None,
    use_voice: bool = True,
    burn_subs: bool = True,
    override_audio: Path | None = None,
) -> Path:
    cfg = load_skill_config()
    paths_cfg = cfg.get("paths") or {}
    inbox_dir = resolve_path(paths_cfg.get("inbox_dir", ""), "./inbox")
    bgm_dir = resolve_path(paths_cfg.get("bgm_dir", ""), "./inbox/bgm")

    ffmpeg_bin = get_ffmpeg_bin()
    imgs = find_reels_images(out_dir)
    stem = out_dir.name
    out_mp4 = out_dir / f"{stem}_Reels.mp4"

    with tempfile.TemporaryDirectory(prefix="creator_reels_") as tmp:
        tmp_dir = Path(tmp)
        voice_wav: Path | None = None
        sub_overlays: list[tuple[float, float, Path]] = []

        if use_voice:
            plan = load_voice_plan(out_dir, inbox_dir=inbox_dir, override_audio=override_audio)
            if plan:
                src_media, clips = plan
                voice_wav, durs, subs = build_voiceover_and_subtitles(
                    ffmpeg_bin=ffmpeg_bin,
                    out_dir=out_dir,
                    source_media=src_media,
                    clips=clips,
                    tmp_dir=tmp_dir,
                    td=td,
                )
                print(f"🎙️ 已擷取講者原音配音（來源：{src_media.name}，共 {len(subs)} 句同步字幕）")
                if burn_subs and subs:
                    sub_overlays = render_subtitle_pngs(subs, tmp_dir)

        resolved_bgm = find_default_bgm(bgm, bgm_dir) if (bgm or voice_wav) else None

        cmd = [ffmpeg_bin, "-y"]
        for img in imgs:
            cmd += ["-i", str(img)]

        voice_idx: int | None = None
        bgm_idx: int | None = None
        next_idx = len(imgs)

        if voice_wav:
            cmd += ["-i", str(voice_wav)]
            voice_idx = next_idx
            next_idx += 1

        if resolved_bgm:
            cmd += ["-stream_loop", "-1", "-i", str(resolved_bgm)]
            bgm_idx = next_idx
            next_idx += 1

        sub_start_idx = next_idx
        for _, _, spng in sub_overlays:
            cmd += ["-i", str(spng)]
            next_idx += 1

        target_ratio = 9.0 / 16.0
        filters: list[str] = []
        warnings: list[str] = []

        for i, (img, d) in enumerate(zip(imgs, durs)):
            w, h = get_image_size(img)
            ratio = w / h
            frames = int(round(d * fps))
            if abs(ratio - target_ratio) / target_ratio > 0.12:
                warnings.append(
                    f"⚠️ 第 {i+1} 張 ({img.name}) 尺寸 {w}x{h} 偏離 9:16，已自動改用不裁切毛玻璃補邊！"
                )
                filters.append(
                    f"[{i}:v]split=2[bg{i}][fg{i}];"
                    f"[bg{i}]scale=2160:3840:force_original_aspect_ratio=increase,crop=2160:3840,gblur=sigma=40[bgb{i}];"
                    f"[fg{i}]scale=2160:3840:force_original_aspect_ratio=decrease[fgb{i}];"
                    f"[bgb{i}][fgb{i}]overlay=(W-w)/2:(H-h)/2,setsar=1,"
                    f"zoompan=z='1+0.02*(on/{frames})':d={frames}:"
                    f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps},"
                    f"fps={fps},settb=AVTB,format=yuv420p[v{i}]"
                )
            else:
                filters.append(
                    f"[{i}:v]scale=2160:3840:force_original_aspect_ratio=increase,"
                    f"crop=2160:3840,setsar=1,"
                    f"zoompan=z='1+0.02*(on/{frames})':d={frames}:"
                    f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s=1080x1920:fps={fps},"
                    f"fps={fps},settb=AVTB,format=yuv420p[v{i}]"
                )

        offset = 0.0
        prev = "v0"
        for i, tr in enumerate(TRANSITIONS):
            offset = round(offset + durs[i] - td, 3)
            nxt = f"v{i+1}"
            out_lbl = f"xf{i+1}" if i < len(TRANSITIONS) - 1 else "vbase"
            filters.append(
                f"[{prev}][{nxt}]xfade=transition={tr}:duration={td}:offset={offset}[{out_lbl}]"
            )
            prev = out_lbl

        v_final = "vbase"
        for si, (rs, re_, _) in enumerate(sub_overlays):
            in_sub = sub_start_idx + si
            nxt_v = f"vs{si}" if si < len(sub_overlays) - 1 else "vout"
            filters.append(
                f"[{v_final}][{in_sub}:v]overlay=0:0:enable='between(t,{rs:.3f},{re_:.3f})'[{nxt_v}]"
            )
            v_final = nxt_v

        total_est = round(sum(durs) - td * len(TRANSITIONS), 2)

        audio_map: str | None = None
        if voice_idx is not None and bgm_idx is not None:
            fade_st = max(0.0, total_est - 1.5)
            filters.append(
                f"[{bgm_idx}:a]atrim=0:{total_est:.3f},volume=-24dB,"
                f"afade=t=in:st=0:d=0.8,afade=t=out:st={fade_st:.3f}:d=1.5[bgma];"
                f"[{voice_idx}:a][bgma]amix=inputs=2:duration=first:dropout_transition=2:normalize=0[aout]"
            )
            audio_map = "[aout]"
            print(f"🎵 自動混入柔和 BGM（{resolved_bgm.name}，-24dB）")
        elif voice_idx is not None:
            audio_map = f"{voice_idx}:a"
        elif bgm_idx is not None:
            fade_st = max(0.0, total_est - 1.5)
            filters.append(
                f"[{bgm_idx}:a]atrim=0:{total_est:.3f},afade=t=out:st={fade_st:.3f}:d=1.5[aout]"
            )
            audio_map = "[aout]"

        print(f"🎬 開始渲染 {out_mp4.name}（秒數：{durs}，預估總長：{total_est}s，字幕疊加：{len(sub_overlays)} 句）")
        for warn in warnings:
            print(warn)

        cmd += ["-filter_complex", ";".join(filters), "-map", f"[{v_final}]"]
        if audio_map:
            cmd += ["-map", audio_map, "-c:a", "aac", "-b:a", "160k", "-shortest"]
        else:
            cmd += ["-an"]

        cmd += [
            "-c:v", "libx264", "-preset", "medium", "-crf", "18",
            "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(out_mp4),
        ]

        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            print("❌ FFmpeg 錯誤：\n", res.stderr[-2500:], file=sys.stderr)
            raise SystemExit(res.returncode)

    print(f"✅ 渲染完成：{out_mp4}（{out_mp4.stat().st_size / (1024 * 1024):.1f} MB）")
    return out_mp4


def main() -> None:
    ap = argparse.ArgumentParser(description="Creator Transcribe — Reels 9:16 自動剪片工具")
    ap.add_argument("out_dir", help="該集產出資料夾路徑（內含 Reels/ 5 張圖卡）")
    ap.add_argument("--durs", help="自訂 5 張秒數，逗號分隔（例如 4.0,6.5,6.5,6.5,5.0）")
    ap.add_argument("--bgm", help="選配：背景音樂檔案路徑")
    ap.add_argument("--audio", help="選配：手動指定原始音訊／影片檔路徑")
    ap.add_argument("--no-voice", action="store_true", help="強制輸出無原音版本")
    ap.add_argument("--no-subs", action="store_true", help="有原音時不自動燒錄同步字幕")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).expanduser().resolve()
    if not out_dir.is_dir():
        raise SystemExit(f"❌ 找不到資料夾：{out_dir}")

    if args.durs:
        durs = [float(x.strip()) for x in args.durs.split(",")]
        if len(durs) != 5:
            raise SystemExit("❌ --durs 必須提供剛好 5 個秒數")
    else:
        durs = read_durations(out_dir)

    bgm = Path(args.bgm).expanduser().resolve() if args.bgm else None
    override_audio = Path(args.audio).expanduser().resolve() if args.audio else None
    render_reels(
        out_dir=out_dir,
        durs=durs,
        bgm=bgm,
        use_voice=not args.no_voice,
        burn_subs=not args.no_subs,
        override_audio=override_audio,
    )


if __name__ == "__main__":
    main()
