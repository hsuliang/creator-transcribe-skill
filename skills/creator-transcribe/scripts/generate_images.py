#!/usr/bin/env python3
"""Cross-platform batch image generator via Gemini Image API (Option 3).

Reads visual prompts from <out_dir>/_meta/agent_creative.json (or agy_creative.json),
resolves @character references from config.json paths.character_refs_dir (default
./inbox/characters/), calls Gemini Image API (default: gemini-3.1-flash-image-preview
at 1K), and archives PNGs directly into <out_dir>:
  - yt          -> <out_dir>/<stem>_YT_Thumb.png (16:9)
  - carousel    -> <out_dir>/Carousel/<stem>_Carousel_01..04.png (1:1)
  - reels       -> <out_dir>/Reels/<stem>_Reels_01..05.png (9:16)
  - infographic -> <out_dir>/<stem>_Infographic.png (3:4)

API key lookup order:
  1. Environment variable GEMINI_IMAGE_API_KEY
  2. SKILL_DIR/.env GEMINI_IMAGE_API_KEY
  3. Environment variable GEMINI_API_KEY
  4. SKILL_DIR/.env GEMINI_API_KEY
"""

from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import subprocess
import sys
import time
from pathlib import Path

import requests


SKILL_DIR = Path(__file__).resolve().parent.parent
IMG_EXTS = (".png", ".jpg", ".jpeg", ".webp")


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


def load_env_file(env_path: Path) -> dict[str, str]:
    vals: dict[str, str] = {}
    if not env_path.is_file():
        return vals
    for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        vals[k.strip()] = v.strip().strip('"').strip("'")
    return vals


def resolve_api_key() -> str:
    env_vals = load_env_file(SKILL_DIR / ".env")
    for key_name in ("GEMINI_IMAGE_API_KEY", "GEMINI_API_KEY"):
        val = (os.environ.get(key_name) or env_vals.get(key_name) or "").strip()
        if val and val not in ("your_gemini_api_key_here", "your_paid_gemini_image_api_key_here"):
            return val
    raise SystemExit(
        "❌ 找不到可用的 Gemini API Key！請於 SKILL_DIR/.env 設定 GEMINI_IMAGE_API_KEY 或 GEMINI_API_KEY。"
    )


def extract_tag(text: str, tag_base: str) -> str:
    m = re.search(rf"\[{tag_base}_START\](.*?)\[{tag_base}_END\]", text, re.S)
    return m.group(1).strip() if m else ""


def find_character_refs(prompt: str, char_dir: Path, extra_refs: list[Path]) -> list[tuple[str, Path]]:
    found: list[tuple[str, Path]] = []
    seen_paths: set[Path] = set()

    if char_dir.is_dir():
        index: dict[str, Path] = {}
        for p in sorted(char_dir.iterdir()):
            if p.is_file() and p.suffix.lower() in IMG_EXTS:
                index[p.stem.lower()] = p
        handles = dict.fromkeys(re.findall(r"@([A-Za-z0-9_\-\u4e00-\u9fff]+)", prompt))
        for handle in handles:
            match = index.get(handle.lower())
            if match and match not in seen_paths:
                found.append((f"@{handle}", match))
                seen_paths.add(match)

    for p in extra_refs:
        if p.is_file() and p not in seen_paths:
            found.append((p.stem, p))
            seen_paths.add(p)

    return found


def call_gemini_image_api(
    api_key: str,
    model: str,
    prompt: str,
    aspect_ratio: str,
    image_size: str,
    refs: list[tuple[str, Path]],
    max_retries: int = 3,
) -> bytes:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    headers = {"x-goog-api-key": api_key, "Content-Type": "application/json"}

    parts: list[dict] = []
    ref_notes: list[str] = []
    for idx, (label, path) in enumerate(refs, 1):
        mime = mimetypes.guess_type(str(path))[0] or "image/png"
        b64 = base64.b64encode(path.read_bytes()).decode("ascii")
        parts.append({"inlineData": {"mimeType": mime, "data": b64}})
        ref_notes.append(f"附圖 {idx} 為角色 {label} 的參考母版圖，請嚴格保留其五官、髮型與外型特徵。")

    final_prompt = prompt
    if ref_notes:
        final_prompt = "【角色參考圖對照】\n" + "\n".join(ref_notes) + "\n\n" + prompt
    parts.append({"text": final_prompt})

    payload = {
        "contents": [{"role": "user", "parts": parts}],
        "generationConfig": {
            "responseModalities": ["TEXT", "IMAGE"],
            "imageConfig": {
                "aspectRatio": aspect_ratio,
                "imageSize": image_size,
            },
        },
    }

    last_err = ""
    for attempt in range(1, max_retries + 1):
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=180)
            if resp.status_code == 200:
                data = resp.json()
                for cand in data.get("candidates") or []:
                    for part in (cand.get("content") or {}).get("parts") or []:
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            return base64.b64decode(inline["data"])
                last_err = f"API 回應成功但未包含圖片資料：{json.dumps(data, ensure_ascii=False)[:400]}"
            elif resp.status_code in (429, 500, 502, 503, 504):
                last_err = f"HTTP {resp.status_code}: {resp.text[:300]}"
                wait_s = min(30, 4 * attempt)
                print(f"   ⏳ 暫時性錯誤 ({resp.status_code})，{wait_s}s 後重試（{attempt}/{max_retries}）...")
                time.sleep(wait_s)
                continue
            else:
                raise RuntimeError(f"HTTP {resp.status_code}: {resp.text[:500]}")
        except requests.RequestException as exc:
            last_err = str(exc)
            if attempt < max_retries:
                time.sleep(4 * attempt)
                continue
            raise
    raise RuntimeError(f"生圖失敗（已重試 {max_retries} 次）：{last_err}")


def build_jobs(out_dir: Path, visual_md: str, types_req: list[str], only_indices: set[int] | None) -> list[dict]:
    stem = out_dir.name
    jobs: list[dict] = []

    if "yt" in types_req:
        prompt = extract_tag(visual_md, "YT_THUMB")
        if prompt:
            jobs.append({
                "kind": "yt",
                "label": "YT 封面 (16:9)",
                "prompt": prompt,
                "aspect": "16:9",
                "dest": out_dir / f"{stem}_YT_Thumb.png",
            })

    if "carousel" in types_req:
        for i in range(1, 5):
            if only_indices and i not in only_indices:
                continue
            prompt = extract_tag(visual_md, f"CAROUSEL_{i}")
            if prompt:
                jobs.append({
                    "kind": "carousel",
                    "label": f"社群輪播圖 {i}/4 (1:1)",
                    "prompt": prompt,
                    "aspect": "1:1",
                    "dest": out_dir / "Carousel" / f"{stem}_Carousel_{i:02d}.png",
                })

    if "reels" in types_req:
        for i in range(1, 6):
            if only_indices and i not in only_indices:
                continue
            prompt = extract_tag(visual_md, f"REELS_{i}")
            if prompt:
                jobs.append({
                    "kind": "reels",
                    "label": f"Reels 分鏡圖 {i}/5 (9:16)",
                    "prompt": prompt,
                    "aspect": "9:16",
                    "dest": out_dir / "Reels" / f"{stem}_Reels_{i:02d}.png",
                })

    if "infographic" in types_req:
        prompt = extract_tag(visual_md, "INFOGRAPHIC_ZH")
        if prompt:
            m = re.search(r"【完整繁體中文生圖提示詞】\s*(.*)", prompt, re.S)
            clean_p = m.group(1).strip() if m else prompt
            jobs.append({
                "kind": "infographic",
                "label": "資訊圖表 (3:4)",
                "prompt": clean_p,
                "aspect": "3:4",
                "dest": out_dir / f"{stem}_Infographic.png",
            })

    return jobs


def find_creative_file(out_dir: Path) -> Path:
    for name in ("agent_creative.json", "agy_creative.json"):
        p = out_dir / "_meta" / name
        if p.is_file():
            return p
    raise SystemExit(f"❌ 找不到 {out_dir / '_meta' / 'agent_creative.json'}")


def main() -> None:
    cfg = load_skill_config()
    vis_cfg = cfg.get("visual_generation") or {}
    paths_cfg = cfg.get("paths") or {}

    default_model = str(vis_cfg.get("image_api_model") or "gemini-3.1-flash-image-preview")
    default_size = str(vis_cfg.get("image_api_size") or "1K")
    default_char_dir = resolve_path(paths_cfg.get("character_refs_dir", ""), "./inbox/characters")

    ap = argparse.ArgumentParser(description="Creator Transcribe — Gemini Image API 批次生圖工具")
    ap.add_argument("out_dir", help="該集產出資料夾路徑（內含 _meta/agent_creative.json）")
    ap.add_argument("--types", required=True, help="要生成的類型，逗號分隔：yt,carousel,reels,infographic")
    ap.add_argument("--only", help="僅重畫指定編號（例如 2 或 2,4，適用 carousel/reels）")
    ap.add_argument("--model", default=default_model, help=f"Gemini 生圖模型（預設 {default_model}）")
    ap.add_argument("--size", default=default_size, choices=["1K", "2K", "4K"], help=f"解析度（預設 {default_size}）")
    ap.add_argument("--char-dir", default=str(default_char_dir), help="角色母版圖庫資料夾路徑")
    ap.add_argument("--extra-ref", action="append", default=[], help="額外指定角色參考圖片路徑（可多次）")
    ap.add_argument("--interval", type=float, default=2.0, help="每張生圖間隔秒數")
    ap.add_argument("--no-render-reels", action="store_true", help="生成 Reels 後不自動呼叫 render_reels.py")
    args = ap.parse_args()

    out_dir = Path(args.out_dir).expanduser().resolve()
    creative_file = find_creative_file(out_dir)

    api_key = resolve_api_key()
    creative = json.loads(creative_file.read_text(encoding="utf-8"))
    visual_md = creative.get("visual_md") or ""

    types_req = [t.strip().lower() for t in args.types.split(",") if t.strip()]
    only_indices = (
        {int(x.strip()) for x in args.only.split(",") if x.strip().isdigit()}
        if args.only
        else None
    )
    jobs = build_jobs(out_dir, visual_md, types_req, only_indices)
    if not jobs:
        raise SystemExit("❌ 未找到任何符合條件的提示詞任務。")

    char_dir = Path(args.char_dir).expanduser().resolve()
    extra_refs = [Path(p).expanduser().resolve() for p in args.extra_ref]
    for ext in IMG_EXTS:
        sp = out_dir / f"speaker{ext}"
        if sp.is_file() and sp not in extra_refs:
            extra_refs.append(sp)

    print(f"🎨 啟動 Gemini Image API 批次生圖（模型：{args.model}｜解析度：{args.size}｜共 {len(jobs)} 張）")
    generated: list[Path] = []

    for idx, job in enumerate(jobs, 1):
        refs = find_character_refs(job["prompt"], char_dir, extra_refs)
        ref_desc = ", ".join(f"{lbl}({p.name})" for lbl, p in refs) if refs else "無本機參考圖"
        print(f"[{idx}/{len(jobs)}] 生成 {job['label']}｜參考圖：{ref_desc}")
        img_bytes = call_gemini_image_api(
            api_key=api_key,
            model=args.model,
            prompt=job["prompt"],
            aspect_ratio=job["aspect"],
            image_size=args.size,
            refs=refs,
        )
        dest: Path = job["dest"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(img_bytes)
        print(f"   ✅ 已存檔：{dest}（{len(img_bytes) / 1024:.1f} KB）")
        generated.append(dest)
        if idx < len(jobs) and args.interval > 0:
            time.sleep(args.interval)

    if "reels" in types_req and not args.no_render_reels:
        render_script = Path(__file__).resolve().parent / "render_reels.py"
        if render_script.is_file():
            print("\n🎬 自動銜接 render_reels.py 合成 9:16 Reels MP4...")
            subprocess.run([sys.executable, str(render_script), str(out_dir)], check=True)

    print(f"\n🎉 全部完成！共生成 {len(generated)} 張圖片。")


if __name__ == "__main__":
    main()
