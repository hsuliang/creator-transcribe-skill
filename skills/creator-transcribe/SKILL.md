---
name: creator-transcribe
version: 2.4.0
description: 跨平台（macOS & Windows）本機語音轉錄、全媒體創作戰情室、四軌視覺生圖、Reels 短影音與簡報製作接棒 Agent（v2.4.0）。當使用者丟入本機影音檔（mp4/mov/mp3/m4a/wav）、YouTube 網址，或現成 SRT/VTT/TXT 字幕文稿，並要求轉錄、產出字幕、順稿、全媒體創作戰情室，或結案接續生圖、Reels 剪片與簡報製作時觸發。
---

# Creator Transcribe v2.4.0 — 跨平台語音轉錄與全媒體創作戰情室

本 Skill 採**全相對路徑**與**跨平台設計**（macOS Apple Silicon 自動使用 `mlx-whisper`；Windows / Intel Mac / Linux 自動使用 `faster-whisper`），將影音、YouTube 或文稿轉化為「黃金三檔」：
1. `{作品名稱}.srt`（鎖定時間碼的校對字幕）
2. `{作品名稱}.txt`（保留原敘述脈絡、自然分段附小標的全本順稿）
3. `{作品名稱}_全媒體創作戰情室.html`（含 9 組爆款標題、YT 簡介與時間軸、Blog 專欄、FB/IG/LINE 貼文、獨立拆卡視覺生圖提示詞、Reels FFmpeg 剪輯指令等）

> **路徑約定**：以下所有指令皆以**本 `SKILL.md` 所在的資料夾**作為工作目錄（稱為 `SKILL_DIR`），嚴禁寫死任何個人絕對路徑。

---

## 雙軌創作模式

* **軌道 A（預設 — 本機免費轉錄 ＋ 對話中的 Agent 親自創作，完全免外部 API Key）**：
  執行 `scripts/run.py "<source>" --stage 1 --no-proofread --no-titles` 僅以本機 Whisper ＋ 規則清洗完成轉錄與時間碼鎖定（**完全不呼叫任何外部 API**）。後續的字幕錯字／專有名詞校對、自然分段順稿、9 組標題與全媒體創作，一律由**對話中的 Agent 親自完成**，最後執行 `scripts/run.py "<out_dir>" --stage assemble` 組裝戰情室。
* **軌道 B（選配 — 呼叫 Gemini API 全自動產出）**：
  僅當使用者明確要求使用「軌道 B / Gemini API」且已於 `SKILL_DIR/.env` 填入 `GEMINI_API_KEY` 時，執行 `scripts/run.py "<source>" --stage 1` 與 `--stage 2`。

---

## 執行流程

### 第 1 步：環境防呆、自動安裝與品牌初始化（每次必檢）

在執行任何轉錄任務前，Agent **必須先切換至 `SKILL_DIR`** 並依序檢查以下項目：

1. **檢查 `.venv` 虛擬環境與套件（跨平台自動安裝）**：
   - macOS / Linux 虛擬環境 Python 路徑：`./.venv/bin/python`
   - Windows 虛擬環境 Python 路徑：`.\.venv\Scripts\python.exe`
   - 若 `.venv` 不存在，或執行健康檢查失敗：
     - macOS / Linux：`python3 scripts/setup.py --check`
     - Windows：`py scripts/setup.py --check`（或 `python scripts/setup.py --check`）
   - **自動安裝**：當發現缺少 `.venv` 或必要套件時，請主動告知使用者「偵測到尚未建立專屬虛擬環境，正在為你自動建立 `.venv` 並安裝對應作業系統的語音辨識套件（Apple Silicon 安裝 `mlx-whisper`，Windows／其他平台安裝 `faster-whisper`）」，並直接執行：
     - macOS / Linux：`python3 scripts/setup.py`
     - Windows：`py scripts/setup.py`（或 `python scripts/setup.py`）
   - Windows 執行任何 Python 指令前，請設定環境變數 `PYTHONUTF8=1`（或在 PowerShell 設定 `$env:PYTHONUTF8=1`），避免中文與 Emoji 編碼錯誤。

2. **檢查個人品牌設定檔 `config.json`（首次對話式設定精靈）**：
   - 檢查 `SKILL_DIR/config.json` 是否存在。
   - **若尚未建立**（只有 `config.example.json`）：
     1. 先以自然語言友善詢問使用者 5 個簡短問題：
        - 你的**品牌名稱**與**創作者稱呼**是什麼？
        - 你希望文章與貼文呈現什麼**口吻風格**？（例如：溫暖實戰、專業俐落、輕鬆幽默）
        - 產出檔案預設存放在哪裡？（預設直接存在 `./output`，或由你指定資料夾）
        - 生圖提示詞中，是否有常用的**主角／吉祥物／Logo `@代號`**？（沒有可直接跳過，預設不加 Logo）
        - 是否要啟用選配的 **Google Blogger 自動推草稿** 或 **GitHub 歸檔資料夾**？（預設皆關閉）
     2. 依使用者回覆，以 `config.example.json` 為底本建立合法的 `SKILL_DIR/config.json`（同時若 `prompts/dictionary.json`、`prompts/series_cta.json` 不存在，可從對應 `.example.json` 複製一份）。
   - 若使用者說「先用預設值直接跑」，則直接執行 `scripts/setup.py --init-config`（或複製 `config.example.json` 為 `config.json`）即可開始。

3. **讀取 `config.json`**：
   - 讀取 `brand`（口吻、品牌名、Logo／角色代號）、`paths`（`output_dir`、`inbox_dir`）、`integrations`（`blogger.enabled`、`github_archive.enabled`），作為後續創作與交付的依據。

---

### 第 2 步：解析使用者輸入與收件匣

- **輸入來源（`source`）**：本機音訊／影片檔、YouTube 網址，或現成 `.srt`/`.vtt`/`.txt`/`.md`。
- **待處理收件匣**：若使用者只提檔名或說「處理收件匣裡的檔案」，自動檢查 `config.json` 中 `paths.inbox_dir`（預設 `./inbox`）。
- **常用覆寫參數**：
  - 引擎與模型：`--engine auto|mlx|faster-whisper`、`--model auto|large-v3|large-v3-turbo|medium|small`、`--language zh`
  - 模組開關：`--only-srt`、`--no-blog`、`--no-social`、`--no-visual`
  - 視覺與品牌：`--speaker-ref`、`--mascot-ref`、`--logo-ref`、`--no-logo`、`--visual-style`（總風格）與分圖種獨立覆寫：`--yt-style`、`--carousel-style`、`--infographic-style`、`--reels-style`
  - 整合與輸出：`--yt-url`、`--publish-at`（預計上架時間 `yyyy/mm/dd hh:mm`，顯示於戰情室標題區上方）、`--series`、`--ep`、`--cta`、`--enable-blogger`、`--no-blogger`、`--blogger-publish`、`--archive-name`、`--out`

---

### 第 3 步：執行第一階段（本機轉錄 ＋ 校對順稿 ＋ 9 組標題）

- **軌道 A（預設，免 API Key）**：
  1. 執行本機轉錄：
     - macOS / Linux：`./.venv/bin/python scripts/run.py "<source>" --stage 1 --no-proofread --no-titles [參數]`
     - Windows：`.\.venv\Scripts\python.exe scripts/run.py "<source>" --stage 1 --no-proofread --no-titles [參數]`
  2. 讀取產出資料夾中的 `_meta/stage1_state.json`、`prompts/dictionary.json`（若無則讀 `dictionary.example.json`）與 `prompts/titles.txt`。
  3. 由 **Agent 親自校對字幕錯別字與專有名詞**（撰寫小腳本回寫 `.srt` 與 `stage1_state.json` 中的 `final_cues` 與 `srt_text`，**嚴格鎖定時間碼不跑位**；最終 `--stage assemble` 交付前程式會自動執行 6 項 SRT 品質健檢與自動修復：確保 0 重疊、至少 40ms 安全間距、無孤兒標點與極短閃現句，杜絕 YouTube Studio 紅框，並將健檢結果寫入成果報告）。
  4. 依 `prompts/manuscript.txt` 產出自然分段附小標的 `{作品名稱}.txt`（同步更新 `stage1_state.json` 的 `readable_full_txt`）。
  5. 依 `prompts/titles.txt` 產出 3 大方案共 9 組標題，呈現給使用者挑選。
  6. 同時簡短詢問（若使用者尚未提供，皆可簡答）：
     - 本集是否有要嵌入 Blog 的 **YouTube 網址**？（沒有可回「無」）
     - 視覺生圖提示詞是否要指定主角的 **`@代號`**？（沒有則依逐字稿特徵描述）
     - **視覺生圖風格（選填）**：沿用預設（自動智慧匹配），或本集指定風格？（可統一指定，或分開指定如：`封面寫實、輪播日系插畫、資訊圖表手繪筆記、Reels 3D風`；常用選項：自動匹配／Q版手繪插畫／現代極簡扁平／日系粉彩繪本／手繪筆記塗鴉／3D黏土公仔／電影級寫實／自訂）
     - **預計上架時間（選填）**：這集有預計上架時間嗎？（格式 `yyyy/mm/dd hh:mm`，例如 `2026/12/15 20:00`；沒有可略過。⚠️ 若使用者只講日期沒講時間，務必先追問幾點幾分再寫入 `publish_at`！）

- **軌道 B（僅當使用者指定 API 模式）**：
  - 執行 `scripts/run.py "<source>" --stage 1 [參數]`，完成後列出 `STAGE1_TITLES_JSON` 的 9 組標題。

---

### 第 4 步：執行第二階段（全媒體創作 ＋ 戰情室組裝與交付）

- **軌道 A（預設）**：
  1. 讀取 `config.json`（特別是 `brand` 區塊）、`{作品名稱}.txt`、`_meta/stage1_state.json` 的帶時間碼字幕，以及 `prompts/` 下的 `yt_desc.txt`、`blog.txt`、`social.txt`、`visual.txt` 與 `series_cta.json`（或 `.example.json`）。
  2. 嚴格依照提示詞規格與 `brand` 設定產出完整內容，寫入 `{out_dir}/_meta/agent_creative.json`，包含欄位：
     - `best_title`、`blog_title`、`publish_at`（若有提供預計上架時間則填 `yyyy/mm/dd hh:mm`，無則留空）、`series_key`、`custom_cta_html`
     - `titles_only_raw`（完整 9 組標題）
     - `yt_desc_plain`（含 `【📌 本集精華簡介】`、`【✨ 本集三大核心重點】`、`【⏱️ 時間軸章節快速跳轉】` 3 大區塊，不需輸出各章節重點導覽）、`yt_chapters_plain`
     - `body_html`（深度專欄，含開頭 30 秒精華導讀卡片〔有真實時間碼時必含 `<b>⏱️ 影片時間軸快速跳轉</b>` 清單；若有提供 YT 網址，系統組裝時會自動升級為可點擊的 YouTube 時間碼超連結〕、4~6 個 `<h2>` 與 `<hr>`（每段首句採 **GEO 答案前置＋明確主詞**）、2 處齊左粗體不斜體 `<blockquote>`、文末重點回顧 `<table>`，以及 **「❓ 常見問題（FAQ）」3～5 題**）
     - `seo_data`（`seo_title`、`meta_description`、`tldr_summary`、`slug`、`labels`、`core_keywords`、`long_tail_keywords`、`faq_items`；系統會自動組裝 Schema.org `Article`＋`FAQPage` JSON-LD 並依 `blog_embed_jsonld` 設定內嵌於 Blog HTML 尾端）
     - `social_md`（須含 `[FB_POST_START]`、`[IG_POST_START]`、`[LINE_POST_START]` 拆卡標籤）
     - `visual_md`（須依序含三大視覺與 Reels 文案拆卡標籤：`[YT_THUMB_START]`、`[CAROUSEL_1_START]..[CAROUSEL_4_END]`、`[INFOGRAPHIC_ZH_START]`、`[REELS_CAPTION_START]`，不需輸出 Reels 5 張分鏡圖卡與英文資訊圖表；除非使用者指定或 `brand.include_logo_by_default` 為 `true`，預設不加 Logo）
     - `reels_audio_clips`（選配，當使用內建 `scripts/render_reels.py` 剪片時可填入 `{"source_media": "<原音路徑>", "clips": [{"slide": 1, "start_ms": ..., "end_ms": ...}, ...]}` 以啟用講者原聲配音與同步字幕）
  3. 執行組裝：
     - macOS / Linux：`./.venv/bin/python scripts/run.py "<out_dir>" --stage assemble [--yt-url "<YT網址>"] [參數]`
     - Windows：`.\.venv\Scripts\python.exe scripts/run.py "<out_dir>" --stage assemble [--yt-url "<YT網址>"] [參數]`

- **軌道 B**：
  - 執行 `scripts/run.py "<out_dir>" --stage 2 --title "<定案標題>" [參數]`。

---

### 第 5 步：結案強制輸出「完整成果報告」（每次必做）

每次任務結束後，腳本會自動產出 `{out_dir}/_meta/completion_report.md` 並在 `SUMMARY_JSON` 回傳 `completion_report`。Agent **必須依此在對話最後向使用者呈現一份清晰的「📦 任務成果報告」**，不可遺漏以下三大項目：

1. **📁 產出檔案存放位置**：
   - 明確列出輸出資料夾與「黃金三檔」（`.srt`、`.txt`、`_全媒體創作戰情室.html`）的完整路徑與檔案大小（若為 `--only-srt` 模式，則列出 `.srt` 與 `.txt` 路徑並說明未產出戰情室）。
2. **☁️ 上傳與歸檔狀態**：
   - **Google Blogger**：明確回報是「✅ 已推送草稿／已發布（附網誌名稱、Post ID 與連結）」、「未啟用（已關閉）」，還是「⚠️ 推送失敗（附原因）」。
   - **Google 雲端硬碟（選配）**：
     - 若 `config.json` 的 `integrations.google_drive.enabled` 為 `true`：將本集產出交付檔（黃金三檔與生圖／Reels／`Slides/`／`_Slides.pptx` 成品，排除 `_meta/`）複製至 `local_sync_dir/{作品名稱}/`（若有設定且存在），或透過 `gdrive` CLI 上傳至 `folder_id` 下的 `{作品名稱}` 子資料夾，並於成果報告回報同步結果。
     - **⚠️ 防重複建夾鐵律（冪等檢查）**：呼叫 `gdrive mutate mkdir` 前（包含任何錯誤重試前），**必須先執行 `gdrive readonly ls <parent_id> --json` 檢查是否已存在同名資料夾**，存在就直接沿用該 `id`，絕不盲目新建；且 `gdrive mutate mkdir` / `upload` 回傳為純文字，**不可對其輸出直接做 `json.loads()`**，以免建夾成功卻因解析失敗重試而產生重複空資料夾。上傳檔案前亦建議先比對同名檔案，已存在則改用 `gdrive mutate update <file_id> <path>` 覆蓋更新。
     - 若為 `false`（預設），簡要回報「Google 雲端硬碟同步目前為關閉狀態」。
   - **GitHub 歸檔**：
     - 若 `config.json` 的 `integrations.github_archive.enabled` 為 `true`：確認戰情室已複製到 `archive_dir`（若未指定檔名，先詢問使用者檔名）；若 `auto_push` 為 `true`，於使用者確認後執行 `git add` / `git commit` / `git push` 並回報推送結果。
     - 若為 `false`（預設），簡要回報「GitHub 歸檔目前為關閉狀態」，不執行任何 Git 操作。
3. **🧩 戰情室六大區塊完成度盤點（哪些已做好、哪些未完成）**：
   - 逐一列出戰情室 6 大區塊的狀態（✅ 已完成 / ⚠️ 未完成或已關閉）與關鍵統計：
     1. 9 組爆款標題建議（候選數量）
     2. YouTube / Podcast 簡介與時間軸（章節數）
     3. 深度 Blog 專欄與 SEO / GEO（約略字數、FAQ 題數與 JSON-LD 狀態）
     4. FB / IG / LINE 社群貼文（三個平台各自完成狀態）
     5. 三大視覺生圖提示詞 ＋ Reels 上架文案（7 張卡片完成數量：YT 封面 → 輪播 4 張 → 中文資訊圖表 → Reels 文案）
     6. 全本順稿（`.txt`）與校對字幕（`.srt` 健檢狀態）
   - 若有任何區塊未完成或被使用者關閉（如 `--no-visual`），在最後明確彙整「⚠️ 尚未完成項目」，方便使用者一眼掌握是否需要補跑。

---

### 第 6 步：結案主動銜接視覺生圖、Reels 短影音與簡報製作（v2.4.0）

完成黃金三檔與成果報告後，Agent **必須主動詢問使用者**（建議使用互動式複選清單或簡明編號選項）：

1. **是否要用這份戰情室／順稿／音檔繼續製作視覺圖卡、Reels 或簡報？（可複選）**
   - `YT 封面`（16:9，1 張）
   - `社群輪播圖`（1:1，4 張）
   - `Reels 短影音`（9:16，講者原聲配音＋同步字幕 MP4）
   - `資訊圖表`（3:4，1 張）
   - `簡報製作`（16:9 簡報圖片／PPTX／Google Slides，交棒 `alta-slides`）
   - `先不用，直接結案`
2. **靜態圖卡生圖方式（單選，勾選 YT 封面／輪播圖／資訊圖表時適用）**：
   - **1. Antigravity 內建生圖（推薦！免 API Key、免開瀏覽器、0 彈窗）**：直接呼叫內建 `image-generator` 子代理逐張生圖；自動帶入 `paths.character_refs_dir`（預設 `./inbox/characters/`）的角色母版圖與 `paths.style_refs_dir`（預設 `./inbox/styles/`）的風格參考圖，亦支援使用者於對話中直接上傳臨時參考圖；多張輪播圖時第 2～4 張可帶入第 1 張成圖維持風格與角色一致，完成後自動複製至標準歸檔路徑。
   - **2. Gemini（網頁版）**：透過內建瀏覽器操作 `gemini.google.com` 逐張生圖下載；若 `paths.character_refs_dir` 有對應角色參考圖，僅第 1 張上傳、後續文字沿用。
   - **3. ChatGPT（網頁版）**：透過內建瀏覽器操作 `chatgpt.com`；優先查詢 `config.json` 中 `visual_generation.chatgpt_projects[series_key]` 自動路由至對應專案與固定對話（未設定時先詢問使用者專案與對話名稱）。
   - **4. API Key（全自動腳本，預設 `gemini-3.1-flash-image-preview` 1K）**：讀取 `SKILL_DIR/.env` 的 `GEMINI_IMAGE_API_KEY`（未設則沿用 `GEMINI_API_KEY`），執行跨平台批次生圖腳本（自動夾帶 `character_refs_dir` 角色參考圖）：
     - macOS / Linux：`./.venv/bin/python scripts/generate_images.py "<out_dir>" --types "yt,carousel"`
     - Windows：`.\.venv\Scripts\python.exe scripts/generate_images.py "<out_dir>" --types "yt,carousel"`
3. **標準歸檔位置**（一律存於黃金三檔同一資料夾 `{out_dir}/`）：
   - YT 封面：`{作品名稱}_YT_Thumb.png`
   - 社群輪播圖：`Carousel/{作品名稱}_Carousel_01.png` ～ `_04.png`
   - 資訊圖表：`{作品名稱}_Infographic.png`
   - Reels 素材與成片：`Reels/{作品名稱}_Reels_01.png` ～ `_05.png` 與 `{作品名稱}_Reels.mp4`
   - 簡報成品（交棒 `alta-slides` 時）：`Slides/Slide_01.png` ～ `Slide_XX.png` 與 `{作品名稱}_Slides.pptx`
4. **Reels 短影音與簡報製作優先接棒規則**：
   - **Reels 短影音（`reels-clipper`）**：
     - 若執行環境已安裝 **`reels-clipper`** Skill：**優先交棒給 `reels-clipper`**（直接帶入剛校對完成的 `.srt` 與原始音檔，跳過重複轉錄，並自動帶入使用者於第 3 步或 `config.json` 的 `creative.visual_styles.reels` 指定之 Reels 專屬風格〔未指定時亦可當場單獨挑選，不影響輪播圖〕，走「精華分段提案 → 分鏡腳本表過目確認 → 樣式與生圖通路選擇 → 1.08x 原音＋粗黑體同步字幕合成」流程，成片存回 `{out_dir}/`）。
     - 若環境未安裝 `reels-clipper`：可詢問使用者是否從官方正本 `https://github.com/hsuliang/reels-clipper-skill` 連帶安裝，或直接自動回退使用內建 `scripts/render_reels.py "<out_dir>"` 合成 9:16 MP4（支援 `reels_audio_clips` 原音配音、Pillow 底部安全區同步字幕與 `paths.bgm_dir` 輕音樂鋪底）。
   - **簡報製作（`alta-slides`）**：
     - 若執行環境已安裝 **`alta-slides`** Skill：**直接交棒給 `alta-slides`**（自動帶入本集 `{out_dir}` 的 `{作品名稱}.txt`、`_meta/agent_creative.json` 與已使用的主角參考圖／視覺風格，1 輪確認文字處理模式、輸出格式〔A 簡報圖片／B PPTX／C Google Slides〕與四軌生圖引擎後，**先展示簡報規劃與頁數預覽待使用者確認**再開始生成；成品歸檔至 `{out_dir}/Slides/` 與 `{out_dir}/{作品名稱}_Slides.pptx`，並同步納入 Google Drive 上傳清單）。
     - 若環境未安裝 `alta-slides`：可提示使用者從官方正本 `https://github.com/hsuliang/alta-slides-skill` 連帶安裝後即可一鍵接棒。
