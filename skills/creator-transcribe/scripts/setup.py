#!/usr/bin/env python3
"""Cross-platform setup & health-check helper for Creator Transcribe Skill (macOS & Windows)."""

from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import venv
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
VENV_DIR = SKILL_ROOT / ".venv"


def is_windows() -> bool:
    return platform.system().lower() == "windows"


def is_apple_silicon() -> bool:
    return platform.system() == "Darwin" and platform.machine().lower() in ("arm64", "aarch64")


def get_venv_python(venv_dir: Path = VENV_DIR) -> Path:
    if is_windows():
        return venv_dir / "Scripts" / "python.exe"
    return venv_dir / "bin" / "python"


def detect_preferred_engine(override: str = "auto") -> str:
    val = (override or "auto").strip().lower()
    if val in ("mlx", "mlx-whisper", "mlx_whisper"):
        return "mlx"
    if val in ("faster", "faster-whisper", "faster_whisper", "cross"):
        return "faster-whisper"
    return "mlx" if is_apple_silicon() else "faster-whisper"


def check_system_ffmpeg() -> str | None:
    found = shutil.which("ffmpeg")
    if found:
        return found
    if platform.system() == "Darwin":
        for prefix in ("/opt/homebrew/bin", "/usr/local/bin"):
            cand = Path(prefix) / "ffmpeg"
            if cand.is_file():
                return str(cand)
    return None


def probe_venv_packages(venv_python: Path) -> dict:
    if not venv_python.is_file():
        return {"exists": False}
    probe_code = (
        "import importlib.util, json\n"
        "def has(mod): return importlib.util.find_spec(mod) is not None\n"
        "ff_bundled = ''\n"
        "if has('imageio_ffmpeg'):\n"
        "    try:\n"
        "        import imageio_ffmpeg\n"
        "        ff_bundled = imageio_ffmpeg.get_ffmpeg_exe() or ''\n"
        "    except Exception:\n"
        "        ff_bundled = ''\n"
        "print(json.dumps({\n"
        "    'exists': True,\n"
        "    'mlx_whisper': has('mlx_whisper'),\n"
        "    'faster_whisper': has('faster_whisper'),\n"
        "    'opencc': has('opencc'),\n"
        "    'yt_dlp': has('yt_dlp'),\n"
        "    'imageio_ffmpeg': ff_bundled,\n"
        "}))\n"
    )
    try:
        res = subprocess.run(
            [str(venv_python), "-c", probe_code],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            check=True,
        )
        return json.loads((res.stdout or "{}").strip())
    except Exception as exc:
        return {"exists": True, "error": str(exc)}


def init_example_files(overwrite: bool = False) -> list[str]:
    created: list[str] = []
    pairs = [
        (SKILL_ROOT / "config.example.json", SKILL_ROOT / "config.json"),
        (SKILL_ROOT / "prompts" / "dictionary.example.json", SKILL_ROOT / "prompts" / "dictionary.json"),
        (SKILL_ROOT / "prompts" / "series_cta.example.json", SKILL_ROOT / "prompts" / "series_cta.json"),
    ]
    for src, dst in pairs:
        if src.is_file() and (overwrite or not dst.is_file()):
            shutil.copy2(src, dst)
            created.append(str(dst.relative_to(SKILL_ROOT)))
    return created


def run_check(json_only: bool = False) -> int:
    venv_py = get_venv_python()
    pkg_info = probe_venv_packages(venv_py)
    sys_ffmpeg = check_system_ffmpeg()
    bundled_ffmpeg = pkg_info.get("imageio_ffmpeg") or ""
    has_ffmpeg = bool(sys_ffmpeg or bundled_ffmpeg)
    has_asr = bool(pkg_info.get("mlx_whisper") or pkg_info.get("faster_whisper"))
    has_config = (SKILL_ROOT / "config.json").is_file()
    preferred = detect_preferred_engine("auto")

    report = {
        "os": platform.system(),
        "arch": platform.machine(),
        "python_version": platform.python_version(),
        "skill_root": str(SKILL_ROOT),
        "venv_python": str(venv_py),
        "venv_ready": bool(pkg_info.get("exists")),
        "preferred_engine": preferred,
        "installed_engines": {
            "mlx_whisper": bool(pkg_info.get("mlx_whisper")),
            "faster_whisper": bool(pkg_info.get("faster_whisper")),
        },
        "packages": {
            "opencc": bool(pkg_info.get("opencc")),
            "yt_dlp": bool(pkg_info.get("yt_dlp")),
        },
        "ffmpeg": {
            "ready": has_ffmpeg,
            "system_path": sys_ffmpeg or "",
            "bundled_path": bundled_ffmpeg,
        },
        "config_ready": has_config,
        "ready": bool(pkg_info.get("exists") and has_asr and has_ffmpeg),
    }

    if json_only:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=== Creator Transcribe Skill 環境健康檢查 ===")
        print(f"作業系統 / 架構：{report['os']} ({report['arch']}) | Python {report['python_version']}")
        print(f"Skill 根目錄：{SKILL_ROOT}")
        print(f"虛擬環境 (.venv)：{'✅ 已建立' if report['venv_ready'] else '❌ 尚未建立'} ({venv_py})")
        print(f"建議語音引擎：{preferred} | 已安裝：mlx_whisper={report['installed_engines']['mlx_whisper']}, faster_whisper={report['installed_engines']['faster_whisper']}")
        print(f"核心套件：opencc={report['packages']['opencc']}, yt-dlp={report['packages']['yt_dlp']}")
        print(f"FFmpeg 狀態：{'✅ 可用' if has_ffmpeg else '⚠️ 未偵測到'} (系統={sys_ffmpeg or '無'}, 內建備援={bundled_ffmpeg or '無'})")
        print(f"個人設定檔 (config.json)：{'✅ 已建立' if has_config else '⚠️ 尚未建立（將依 config.example.json 引導初始化）'}")
        if not sys_ffmpeg:
            tip = "brew install ffmpeg" if platform.system() == "Darwin" else "winget install Gyan.FFmpeg"
            print(f"💡 提示：若需使用進階 Reels 剪輯或系統加速，建議安裝系統版 FFmpeg：`{tip}`")
        print("\n=== HEALTH_CHECK_JSON ===")
        print(json.dumps(report, ensure_ascii=False, indent=2))

    return 0 if report["ready"] else 1


def run_install(engine_override: str = "auto", init_config: bool = False) -> int:
    engine = detect_preferred_engine(engine_override)
    venv_py = get_venv_python()

    print(f"🛠️ 開始設定 Creator Transcribe Skill 環境（{platform.system()} / {platform.machine()}）...", flush=True)
    print(f"📦 目標語音引擎：{engine}", flush=True)

    if not venv_py.is_file():
        print(f"🌱 正在建立虛擬環境：{VENV_DIR} ...", flush=True)
        builder = venv.EnvBuilder(with_pip=True)
        builder.create(str(VENV_DIR))
    else:
        print(f"✅ 偵測到既有虛擬環境：{VENV_DIR}", flush=True)

    env = os.environ.copy()
    env["PYTHONUTF8"] = "1"

    print("⬆️ 正在更新 pip...", flush=True)
    subprocess.run([str(venv_py), "-m", "pip", "install", "--upgrade", "pip"], env=env, check=True)

    base_req = SKILL_ROOT / "requirements-base.txt"
    engine_req = SKILL_ROOT / ("requirements-mac-mlx.txt" if engine == "mlx" else "requirements-cross.txt")

    print(f"📥 正在安裝共用套件（{base_req.name}）...", flush=True)
    subprocess.run([str(venv_py), "-m", "pip", "install", "-r", str(base_req)], env=env, check=True)

    print(f"🎙️ 正在安裝語音辨識引擎（{engine_req.name}）...", flush=True)
    subprocess.run([str(venv_py), "-m", "pip", "install", "-r", str(engine_req)], env=env, check=True)

    if init_config:
        created = init_example_files(overwrite=False)
        if created:
            print(f"📝 已自動複製初始設定檔：{', '.join(created)}", flush=True)

    print("\n🎉 安裝完成！執行健康檢查確認狀態...\n", flush=True)
    return run_check(json_only=False)


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Creator Transcribe Skill 跨平台環境安裝與健康檢查工具 (macOS & Windows)"
    )
    parser.add_argument("--check", action="store_true", help="僅檢查環境狀態，不安裝")
    parser.add_argument("--json", action="store_true", help="搭配 --check 僅輸出 JSON")
    parser.add_argument(
        "--engine",
        choices=["auto", "mlx", "faster-whisper"],
        default="auto",
        help="指定語音辨識引擎（預設 auto：Apple Silicon 用 mlx，Windows/其他用 faster-whisper）",
    )
    parser.add_argument("--init-config", action="store_true", help="若尚未建立 config.json 與詞庫，從範本自動複製")
    args = parser.parse_args()

    if args.check:
        return run_check(json_only=args.json)
    return run_install(engine_override=args.engine, init_config=args.init_config)


if __name__ == "__main__":
    raise SystemExit(main())
