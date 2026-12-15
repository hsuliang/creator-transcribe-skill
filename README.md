# 🎙️ Creator Transcribe Skill (`v2.4.0`)

[![Version](https://img.shields.io/badge/version-v2.4.0-00897b)](https://github.com/hsuliang/creator-transcribe-skill/releases)
[![Cross-Platform Skill CI](https://github.com/hsuliang/creator-transcribe-skill/actions/workflows/ci.yml/badge.svg)](https://github.com/hsuliang/creator-transcribe-skill/actions/workflows/ci.yml)

**跨平台（macOS & Windows）本機語音轉錄、全媒體創作戰情室、原音 Reels 剪片與 AI 簡報生成 Agent Skill**

> 📌 **裝完之後怎麼用？** 直接看 [📖 日常用法備忘與指令樣板（用法備忘.md）](用法備忘.md)，複製貼給 AI Agent 就能開工！

丟入一個本機影音檔（`mp4` / `mov` / `mp3` / `m4a` / `wav`）、YouTube 網址，或是現成字幕文稿（`srt` / `vtt` / `txt`），AI Agent 就能幫你在**本機免費完成高精度語音辨識**，產出可直接發布的「黃金三檔」，並可於結案**一鍵接續產出視覺圖卡、原音 Reels 短影音與 16:9 AI 簡報（圖片／PPTX／Google Slides）**：

1. **`{作品名稱}.srt`** — 鎖定毫秒級時間碼的繁體中文校對字幕（內建交付前 **6 項 SRT 自動健檢與修復關卡**：0 重疊、至少 40ms 安全間距、無孤兒標點與極短閃現句，杜絕 YouTube Studio 紅框）
2. **`{作品名稱}.txt`** — 保留原敘述脈絡、自然分段附小標的全本順稿
3. **`{作品名稱}_全媒體創作戰情室.html`** — 互動式單頁戰情室（6 大區塊，皆附一鍵複製按鈕）：
   - 🔥 9 組爆款標題建議（3 大策略方案）
   - 🎬 YouTube / Podcast 純文字簡介與 `00:00` 時間軸章節（含精華簡介、三大重點與時間軸）
   - ✍️ 深度 Blog 專欄 HTML（含 **SEO + GEO 答案前置**、**文末 3～5 題常見問題 FAQ**、完整關鍵字與自動組裝的 **Schema.org `Article`＋`FAQPage` JSON-LD 結構化資料**）
   - 📱 Facebook / Instagram / LINE 三平台純文字社群貼文
   - 🎨 三大視覺生圖提示詞 ＋ Reels 上架文案（依序為：**1. YouTube 16:9 封面 → 2. 社群輪播圖 1:1（4 張）→ 3. 資訊圖表（繁體中文版）→ 4. Reels 上架文案 & Hashtags**；支援分圖種獨立指定視覺風格）
   - 📄 高可讀性全本順稿與校對字幕檢視區

---

## ✨ 核心特色

- **完全免外部 API Key 即可使用（預設）**：本機免費跑 Whisper 語音轉錄，文字校對與全媒體創作由你對話中的 AI Agent 親自完成！
- **macOS & Windows 雙平台自動適配**：
  - **Apple Silicon Mac (M1–M4)**：自動安裝並啟用 `mlx-whisper`（Metal GPU 極速加速）
  - **Windows / Intel Mac / Linux**：自動安裝並啟用 `faster-whisper`（有 NVIDIA 顯卡自動開 CUDA，無顯卡自動使用 CPU `int8`）
- **自包含、全相對路徑**：所有腳本、提示詞與設定範本都在 `skills/creator-transcribe/` 內，整包安裝即可在任何專案呼叫。
- **內建「品牌設定區」與「分圖種獨立風格」**：只需修改 `config.json`，就能自訂品牌名稱、口吻風格、Logo／角色 `@代號`，還能讓 **YT 封面、社群輪播圖、資訊圖表與 Reels 各自指定不同的視覺風格**（也可在挑標題時單集臨時指定）。
- **交付前 6 項 SRT 字幕自動健檢與修復**：產出與交付前自動消除時間碼重疊、確保相鄰字幕至少 40ms 安全時間差、合併孤兒標點與破詞尾巴，也提供獨立指令 `scripts/subtitles.py --fix-srt` 一鍵修復現有字幕檔。
- **結案自動產出「完整成果報告」**：每次任務結束自動彙整檔案存放位置、Blogger／GitHub 上傳狀態，以及戰情室六大區塊各自完成度與 SRT 健檢結果（哪些已做好、哪些未完成一目了然）。
- **🆕 黃金三檔後一鍵視覺生圖（四軌引擎）、Reels 短影音與簡報製作接棒**：產出戰情室後自動詢問是否接續繪製 **YT 封面／社群輪播圖（4 張）／Reels 短影音／資訊圖表／簡報製作（可複選）**，支援 **1. Antigravity 內建生圖（推薦！免 API Key、免開瀏覽器、0 彈窗、支援本機角色母版＋風格參考圖模仿） / 2. Gemini 網頁版 / 3. ChatGPT 網頁版（可配專案路由） / 4. Gemini Image API Key（預設 `gemini-3.1-flash-image-preview` 1K）** 四軌引擎；Reels 優先接棒 `reels-clipper`（未安裝時自動回退內建 `scripts/render_reels.py`）；簡報製作優先接棒 `alta-slides`（自動繼承本集順稿與角色風格，產出 16:9 簡報圖片／PPTX／Google Slides）。
- **隱私與安全設計**：所有個人設定、詞庫與金鑰皆排除於 Git 之外，未來更新 Skill 程式碼不會覆蓋你的個人設定。

---

## 🚀 安裝方式一：讓你的 AI Agent 自動安裝（最推薦！）

你完全不需要自己敲指令！只要把下面的訊息複製貼給你的 AI Agent（支援 **Antigravity、Claude Code、Cursor、Gemini CLI、Windsurf** 等）：

```text
請讀取這個 GitHub Repo：https://github.com/hsuliang/creator-transcribe-skill
請依照 README.md 中的「給 AI Agent 的自動安裝 SOP」，幫我把裡面的 creator-transcribe Skill（並連帶從 https://github.com/hsuliang/reels-clipper-skill 安裝 reels-clipper Skill、從 https://github.com/hsuliang/alta-slides-skill 安裝 alta-slides Skill）安裝到我的本機環境、建立 Python 虛擬環境並安裝套件，最後引導我完成品牌設定（config.json）。
```

---

## 🤖 給 AI Agent 的自動安裝 SOP（Agent 讀取用）

> 若你是協助使用者安裝此 Skill 的 AI Agent，請依序執行以下步驟：

1. **決定目標安裝位置（擇一）**：
   - **Antigravity 全域 Skill（推薦，所有工作區通用）**：
     - macOS / Linux：`~/.gemini/antigravity/skills/creator-transcribe`
     - Windows：`%USERPROFILE%\.gemini\antigravity\skills\creator-transcribe`
   - **專案層級 Skill（僅限目前工作區）**：`<workspace>/.agent/skills/creator-transcribe`
   - **Claude Code 全域 Skill**：`~/.claude/skills/creator-transcribe`
2. **取得 Skill 檔案（一次安裝三顆連動 Skill：主戰情室 ＋ Reels 剪片 ＋ 簡報製作）**：
   - **主 Skill (`creator-transcribe`)**：將本 Repo 中的 `skills/creator-transcribe/` 整個資料夾複製（或下載）至上述目標路徑，確保目標資料夾內直接包含 `SKILL.md`、`scripts/`、`prompts/`、`config.example.json`。
   - **搭配 Skill 1 (`reels-clipper`，官方單一正本)**：同時從 `https://github.com/hsuliang/reels-clipper-skill` 下載最新版，安裝到同層級的 `reels-clipper` 資料夾（例如 macOS/Linux：`~/.gemini/antigravity/skills/reels-clipper`；Windows：`%USERPROFILE%\.gemini\antigravity\skills\reels-clipper`），確保永遠與最新官方版同步。
   - **搭配 Skill 2 (`alta-slides`，簡報製作接棒)**：將 `https://github.com/hsuliang/alta-slides-skill` **整包 clone** 到本機固定目錄（例如 `~/.gemini/antigravity/repos/alta-slides-skill`），在該目錄建立 `.venv` 並安裝 `requirements.txt`（macOS/Linux：`python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`；Windows：`py -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt`），再將其中的 `skills/alta-slides` 建立 symlink 掛載到同層級的 `alta-slides`（macOS/Linux：`ln -sfn "<clone路徑>/skills/alta-slides" ~/.gemini/antigravity/skills/alta-slides`；Windows：`New-Item -ItemType SymbolicLink -Path "$env:USERPROFILE\.gemini\antigravity\skills\alta-slides" -Target "<clone路徑>\skills\alta-slides"`），確保 `SKILL.md` 能向上找到 `scripts/` 與 `.venv/`。
3. **執行跨平台環境安裝腳本**：
   - 切換工作目錄至已安裝的 `creator-transcribe` 資料夾，執行：
     - macOS / Linux：`python3 scripts/setup.py`
     - Windows（PowerShell）：`$env:PYTHONUTF8=1; py scripts/setup.py`（若無 `py` 則改用 `python scripts/setup.py`）
   - 此腳本會自動建立 `.venv`、依作業系統安裝 `mlx-whisper` 或 `faster-whisper`，以及 `opencc`、`yt-dlp`、`imageio-ffmpeg`，並輸出健康檢查報告。
   - 若有安裝 `reels-clipper`，同時確認系統已安裝 `ffmpeg`、`ffprobe`、`yt-dlp` 與 Chrome／Edge（macOS 用 `brew install ffmpeg yt-dlp`；Windows 用 `winget install Gyan.FFmpeg yt-dlp.yt-dlp`）。
4. **引導使用者完成品牌設定**：
   - 檢查目標資料夾內是否已有 `config.json`。若無，請以自然語言詢問使用者 4～5 個簡單問題（品牌名稱、創作者稱呼、文章口吻、預設輸出資料夾、是否有視覺 `@代號` 或要啟用 Blogger／GitHub 歸檔），再依 `config.example.json` 結構為使用者寫入合法的 `config.json`（若使用者想先用預設值，直接執行 `scripts/setup.py --init-config`）。
5. **執行 10 秒煙霧測試確認安裝成功**：
   - macOS / Linux：`./.venv/bin/python scripts/run.py examples/sample.srt --stage 1 --no-proofread --no-titles --only-srt`
   - Windows：`.\.venv\Scripts\python.exe scripts/run.py examples/sample.srt --stage 1 --no-proofread --no-titles --only-srt`
   - 確認成功產出 `./output/sample/sample.srt` 與 `sample.txt`，即代表安裝 100% 完成！

---

## 🛠️ 安裝方式二：手動安裝（macOS / Windows）

### 前置需求
- **Python 3.10 以上**（macOS 建議透過 Homebrew 或 python.org 安裝；Windows 建議透過 Microsoft Store 或 python.org 安裝並勾選 *Add Python to PATH*）
- *(選配推薦)* 系統版 **FFmpeg**（內建已附 `imageio-ffmpeg` 備援，若需使用 Reels 影片剪輯或最佳效能，建議安裝系統版）：
  - **macOS**：`brew install ffmpeg`
  - **Windows**：`winget install Gyan.FFmpeg`

### 步驟

1. **一次下載三顆連動 Skill Repo**
   ```bash
   git clone https://github.com/hsuliang/creator-transcribe-skill.git
   git clone https://github.com/hsuliang/reels-clipper-skill.git
   git clone https://github.com/hsuliang/alta-slides-skill.git
   ```

2. **將三顆 Skill 安裝到你的 AI 工具資料夾並建立虛擬環境**（以 Antigravity 全域 Skill 為例）
   - **macOS / Linux**：
     ```bash
     mkdir -p ~/.gemini/antigravity/skills ~/.gemini/antigravity/repos
     # 1) 主 Skill：creator-transcribe
     cp -R creator-transcribe-skill/skills/creator-transcribe ~/.gemini/antigravity/skills/
     # 2) Reels 剪片：reels-clipper
     cp -R reels-clipper-skill ~/.gemini/antigravity/skills/reels-clipper
     # 3) 簡報生成：alta-slides（整包保留並建 .venv，再 symlink 掛載）
     cp -R alta-slides-skill ~/.gemini/antigravity/repos/alta-slides-skill
     (cd ~/.gemini/antigravity/repos/alta-slides-skill && python3 -m venv .venv && .venv/bin/pip install -r requirements.txt)
     ln -sfn ~/.gemini/antigravity/repos/alta-slides-skill/skills/alta-slides ~/.gemini/antigravity/skills/alta-slides
     # 4) 初始化主 Skill 環境與設定
     cd ~/.gemini/antigravity/skills/creator-transcribe
     python3 scripts/setup.py --init-config
     ```
   - **Windows (PowerShell)**：
     ```powershell
     New-Item -ItemType Directory -Force "$env:USERPROFILE\.gemini\antigravity\skills", "$env:USERPROFILE\.gemini\antigravity\repos"
     # 1) 主 Skill：creator-transcribe
     Copy-Item -Recurse "creator-transcribe-skill\skills\creator-transcribe" "$env:USERPROFILE\.gemini\antigravity\skills\"
     # 2) Reels 剪片：reels-clipper
     Copy-Item -Recurse "reels-clipper-skill" "$env:USERPROFILE\.gemini\antigravity\skills\reels-clipper"
     # 3) 簡報生成：alta-slides（整包保留並建 .venv，再掛載）
     Copy-Item -Recurse "alta-slides-skill" "$env:USERPROFILE\.gemini\antigravity\repos\alta-slides-skill"
     Set-Location "$env:USERPROFILE\.gemini\antigravity\repos\alta-slides-skill"
     py -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt
     New-Item -ItemType SymbolicLink -Path "$env:USERPROFILE\.gemini\antigravity\skills\alta-slides" -Target "$env:USERPROFILE\.gemini\antigravity\repos\alta-slides-skill\skills\alta-slides"
     # 4) 初始化主 Skill 環境與設定
     Set-Location "$env:USERPROFILE\.gemini\antigravity\skills\creator-transcribe"
     $env:PYTHONUTF8=1
     py scripts/setup.py --init-config
     ```

3. **驗證環境健康狀態**
   - macOS / Linux：`python3 scripts/setup.py --check`
   - Windows：`py scripts/setup.py --check`

---

## 🎨 品牌設定區（`config.json`）說明

編輯 `config.json` 即可打造專屬於你的全媒體創作風格：

```json
{
  "brand": {
    "brand_name": "你的品牌名稱",
    "blog_name": "你的部落格名稱",
    "blog_url": "https://your-blog.com",
    "host_name": "主持人或創作者稱呼",
    "tone_and_voice": "溫暖、實戰、說人話的繁體中文分享口吻",
    "target_audience": "你的目標讀者族群",
    "default_hashtag": "#你的品牌標籤",
    "fb_header_template": "【{series_label}】精華筆記來囉～",
    "fb_engagement_line": "",
    "fb_cta_line": "👉 歡迎閱讀完整專欄文章，或留言分享你的想法！",
    "default_speaker_ref": "",
    "mascot_ref": "",
    "mascot_desc": "",
    "logo_ref": "",
    "include_logo_by_default": false,
    "subtitle_watermark": "",
    "default_cta_html": "<h2>📌 喜歡今天的分享嗎？</h2><p>歡迎訂閱追蹤！</p>"
  },
  "paths": {
    "output_dir": "./output",
    "inbox_dir": "./inbox",
    "character_refs_dir": "./inbox/characters",
    "style_refs_dir": "./inbox/styles",
    "bgm_dir": "./inbox/bgm"
  },
  "asr": {
    "engine": "auto",
    "whisper_model": "auto"
  },
  "creative": {
    "blog_include_faq": true,
    "blog_embed_jsonld": true,
    "visual_styles": {
      "default": "自動智慧匹配（依內容主題推薦）",
      "yt_thumb": "",
      "carousel": "",
      "infographic": "",
      "reels": ""
    }
  },
  "integrations": {
    "blogger": {
      "enabled": false,
      "draft": true
    },
    "github_archive": {
      "enabled": false,
      "archive_dir": "./archive",
      "auto_push": false
    },
    "google_drive": {
      "enabled": false,
      "folder_id": "",
      "local_sync_dir": ""
    }
  },
  "visual_generation": {
    "image_api_model": "gemini-3.1-flash-image-preview",
    "image_api_size": "1K",
    "chatgpt_projects": {}
  }
}
```

### 進階自訂（全部選配）
- **專有名詞詞庫**：編輯 `prompts/dictionary.json`（從 `dictionary.example.json` 複製），加入你領域常見的專有名詞與固定錯字替換規則。
- **多系列 CTA 範本**：編輯 `prompts/series_cta.json`（從 `series_cta.example.json` 複製），為不同節目或課程系列設定專屬結尾 CTA 與文章標籤。

---

## 🔌 選配整合功能

### 1. Google Blogger 自動推送草稿（預設關閉）
1. 在 Google Cloud Console 建立 OAuth 2.0 桌面應用程式憑證並啟用 Blogger API v3。
2. 複製 `.blogger_auth.example.json` 為 `.blogger_auth.json`，填入 `client_id` 與 `client_secret`。
3. 執行瀏覽器授權：
   - macOS / Linux：`./.venv/bin/python scripts/blogger_client.py --login`
   - Windows：`.\.venv\Scripts\python.exe scripts/blogger_client.py --login`
4. 將 `config.json` 的 `integrations.blogger.enabled` 改為 `true`。

### 2. GitHub 戰情室歸檔（預設關閉）
若你想將每次產出的 `_全媒體創作戰情室.html` 集中備份到指定資料夾（例如搭配 GitHub Pages 瀏覽）：
- 將 `config.json` 的 `integrations.github_archive.enabled` 改為 `true`，並設定 `archive_dir`（相對或絕對路徑皆可）。
- 若希望 Agent 協助詢問檔名並自動 push，可將 `auto_push` 設為 `true`。

### 3. 軌道 B 與方式 3 生圖：使用 Gemini API（預設關閉）
若想由腳本呼叫 Gemini API 自動創作文字（軌道 B），或在結案時以 **方式 3（API Key）** 免開瀏覽器批次生圖：
1. 複製 `.env.example` 為 `.env`，填入 `GEMINI_API_KEY`（生圖若想分開帳單，可選填 `GEMINI_IMAGE_API_KEY`）。
2. 將常用角色母版圖（如 `Host.png`、`Mascot.png`，檔名去掉 `@` 對應提示詞中的 `@代號`）放入 `./inbox/characters/`，腳本會自動夾帶參考圖維持跨張一致。
3. 結案詢問時選擇方式 3，或直接手動執行：
   - macOS / Linux：`./.venv/bin/python scripts/generate_images.py "<out_dir>" --types "yt,carousel"`
   - Windows：`.\.venv\Scripts\python.exe scripts/generate_images.py "<out_dir>" --types "yt,carousel"`

### 4. Reels 短影音原音剪片與 `reels-clipper` 連動安裝
- 本安裝 SOP 會自動連帶安裝官方單一正本 **[reels-clipper-skill](https://github.com/hsuliang/reels-clipper-skill)**，確保永遠同步最新版本；結案勾選 Reels 時會自動帶入已校對好的 `.srt` 與原音檔直接接棒（免重轉錄、先審分鏡腳本表再生圖出片）。
- 若未安裝 `reels-clipper`，系統會自動使用內建的 `scripts/render_reels.py` 合成 9:16 MP4（支援原音配音、Pillow 底部安全區同步字幕，以及 `./inbox/bgm/` 柔和輕音樂鋪底）。

### 5. AI 簡報生成與 `alta-slides` 連動安裝
- 搭配安裝官方 **[alta-slides-skill](https://github.com/hsuliang/alta-slides-skill)** 後，結案勾選「簡報製作」即可自動帶入本集順稿、戰情室重點與角色／風格設定，先呈現「簡報規劃與頁數預覽表」待確認，再一鍵產出 **16:9 自由繪圖簡報圖片（`Slides/`，支援四軌生圖）**、**PPTX 簡報檔（滿版圖片或可編輯文字）** 或 **Google Slides 線上簡報**。

---

## 📜 版本紀錄（Changelog）

- **`v2.4.0`**（2026-12-15）：
  - **Facebook 貼文 Hashtag 排版優化**：於 `prompts/social.txt` 與 `scripts/ai_workbench.py`（`_ensure_fb_hashtag_blank_line`）雙重強制 Facebook 貼文最後一行 Hashtag 與前一行文章／CTA 之間至少空一行，貼上粉專更易讀。
  - **結案流程整合 `alta-slides` 簡報製作接棒**：第 6 步結案清單新增 `簡報製作` 選項，若環境已安裝 [hsuliang/alta-slides-skill](https://github.com/hsuliang/alta-slides-skill) 即可自動帶入順稿與視覺風格接棒產出 `Slides/` 與 `_Slides.pptx`，並同步納入 Google Drive 上傳清單。
  - **連動修復 `reels-clipper-skill` 第一格黑畫面**：同步更新搭配的 `reels-clipper-skill` 至 v3.6，移除開頭淡入黑影，讓 Reels MP4 第 0 幀直接呈現清晰封面。
- **`v2.3.0`**（2026-12-12）：
  - **新增「Antigravity 內建生圖（`image-generator`）」升級為四軌生圖引擎**：免外部 API Key、免開瀏覽器、0 次上傳彈窗，並同時支援讀取本機角色母版（`paths.character_refs_dir`）、風格參考圖庫（`paths.style_refs_dir`）與對話臨時上傳圖片進行角色保留與風格模仿。
- **`v2.2.0`**（2026-12-12）：
  - **戰情室新增「預計上架時間」頂部卡片**：當使用者告知預計上架時間（支援 `--publish-at` 或第 3 步挑標題時選填詢問；若只給日期會自動追問時間），於戰情室「一、9 組爆款主題與標題建議」上方自動顯示 `📅 預計上架時間：yyyy/mm/dd hh:mm` 卡片與一鍵複製鈕；未提供則不顯示。
  - **新增選配「Google 雲端硬碟同步」整合（含防重複建夾冪等檢查）**：`config.json` 新增 `integrations.google_drive`（預設關閉，可填 `folder_id` 透過 `gdrive` CLI 上傳或填 `local_sync_dir` 本機同步；建夾前自動檢查同名資料夾避免重複），並納入結案成果報告回報。
  - **Blog 導讀卡片 YouTube 時間軸自動超連結**：當有提供 YouTube 網址時，自動將「影片時間軸快速跳轉」清單內的 `00:00` 升級為可點擊直達該秒數的 `youtu.be/{id}?t=...` 超連結。
  - **SOP 連動安裝 `reels-clipper-skill`**：安裝流程支援一次自動連帶從 [hsuliang/reels-clipper-skill](https://github.com/hsuliang/reels-clipper-skill) 安裝最新單一正本 `reels-clipper`，免重複維護副本。
- **`v2.1.0`**（2026-12-10）：
  - **SRT 字幕 6 項自動健檢與修復關卡**：每次產出與最終交付前自動檢查並修復時間碼重疊、強制相鄰至少 40ms 安全間距、合併孤兒標點與 1～2 字破詞尾巴、延長極短閃現句，並支援獨立指令 `scripts/subtitles.py --check-srt / --fix-srt`。
  - **視覺提示詞精簡與排序優化**：改為 **1. YT 封面 → 2. 社群輪播圖（4 張）→ 3. 資訊圖表（繁體中文版）→ 4. Reels 上架文案**；移除重複的 Reels 5 張靜態分鏡與英文資訊圖表，並精簡 YT 簡介（移除各章節重點導覽）。
  - **分圖種獨立視覺風格指定**：支援於 `config.json`（`creative.visual_styles`）、CLI 參數（`--yt-style` / `--carousel-style` / `--infographic-style` / `--reels-style`）或第 3 步挑標題時分別指定 YT 封面、輪播圖、資訊圖表與 Reels 專屬風格。
- **`v2.0.0`**（2026-12-09）：
  - 新增結案主動銜接視覺生圖與 Reels 流程（可複選 YT 封面／社群輪播圖／Reels／資訊圖表）。
  - 新增三軌生圖引擎（1. Gemini 網頁版 / 2. ChatGPT 網頁版專案路由 / 3. Gemini Image API 腳本 `scripts/generate_images.py`，預設 `gemini-3.1-flash-image-preview` 1K）與本機角色母版圖庫。
  - 新增跨平台 `scripts/render_reels.py`（講者原音＋安全區同步字幕＋選配 BGM），並支援環境已安裝 `reels-clipper` 時自動優先接棒。
  - 升級 `prompts/visual.txt` Reels 底部 32% 安全區構圖規範。
- **`v1.1.0`**（2026-12-08）：升級 Blog 與戰情室，納入 SEO / GEO 答案前置、文末 FAQ 與自動組裝 Schema.org JSON-LD。
- **`v1.0.0`**（2026-12-02）：首次釋出跨平台（macOS & Windows）`creator-transcribe` Skill 與 GitHub Actions CI。

---

## ❓ 常見問題排解

- **第一次轉錄影片為什麼等比較久？**
  首次執行語音辨識時，會自動從 Hugging Face 下載 Whisper 模型（約 1.5GB～3GB），下載完會快取在本機，之後就會非常快。
- **Windows 沒有獨顯跑 `large-v3` 太慢怎麼辦？**
  本工具在 `asr.whisper_model: "auto"` 時，純 CPU 電腦會自動選用速度與精準度平衡的 `medium` 模型；若想更快，可於 `config.json` 改為 `"small"`。
- **Windows 終端機顯示中文亂碼或 `UnicodeEncodeError`？**
  腳本已內建 UTF-8 強制編碼；若在舊版 PowerShell 仍遇異常，請先執行 `$env:PYTHONUTF8=1`。

---

## 📄 授權條款

本專案採用 [MIT License](LICENSE) 開源授權，歡迎自由使用、改作與分享。
