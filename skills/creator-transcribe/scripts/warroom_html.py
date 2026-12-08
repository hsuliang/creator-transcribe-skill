"""White-label standalone interactive HTML Warroom builder."""

from __future__ import annotations

import base64
import re


def strip_md_to_plain(text: str) -> str:
    """Remove Markdown syntax (**, ###, `, ---) while keeping clean plain-text layout."""
    if not text:
        return ""
    s = text.replace("\r\n", "\n")
    s = re.sub(r"^\s*```[a-zA-Z]*\s*$", "", s, flags=re.M)
    s = re.sub(r"^\s*#{1,6}\s+", "", s, flags=re.M)
    s = re.sub(r"\*\*(.+?)\*\*", r"\1", s)
    s = re.sub(r"__(.+?)__", r"\1", s)
    s = re.sub(r"`([^`]+)`", r"\1", s)
    s = re.sub(r"^(\s*)[\-\*]\s+", r"\1▸ ", s, flags=re.M)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def extract_between_tags(raw_text: str, start_tag: str, end_tag: str) -> str:
    m = re.search(re.escape(start_tag) + r"([\s\S]*?)" + re.escape(end_tag), raw_text or "", re.I)
    return m.group(1).strip() if m else ""


def html_escape(s: str) -> str:
    return (s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def build_copy_btn_html(text_to_copy: str, label: str = "📋 一鍵複製", bg: str = "#00796b", small: bool = False) -> str:
    b64 = base64.b64encode((text_to_copy or "").encode("utf-8")).decode("ascii")
    pad = "4px 10px" if small else "7px 14px"
    fs = "12px" if small else "13px"
    js = (
        "const b=this.getAttribute('data-b64');"
        "const bytes=Uint8Array.from(atob(b),c=>c.charCodeAt(0));"
        "const txt=new TextDecoder('utf-8').decode(bytes);"
        "navigator.clipboard.writeText(txt).then(()=>{"
        "const orig=this.innerHTML;const obg=this.style.background;"
        "this.innerHTML='✅ 已複製！';this.style.background='#2e7d32';"
        "setTimeout(()=>{this.innerHTML=orig;this.style.background=obg;},2000);});"
    )
    return (
        f'<button data-b64="{b64}" onclick="{js}" '
        f'style="background:{bg}; color:#ffffff; border:none; border-radius:6px; padding:{pad}; font-size:{fs}; font-weight:bold; cursor:pointer; box-shadow:0 1px 3px rgba(0,0,0,0.16); white-space:nowrap;">'
        f"{label}</button>"
    )


def _extract_reels_overlay_text(card_txt: str) -> str:
    if not card_txt:
        return ""
    sec_match = re.search(
        r"(?:\[文字與排版\]|【圖片文字與排版】)([\s\S]*?)(?:\n(?:\[[^\]]+\]|【[^】]+】)|$)",
        card_txt,
    )
    if sec_match:
        section = sec_match.group(1).strip()
        quoted = re.findall(r"[「『\"]([^」』\"]+)[」』\"]", section)
        if quoted:
            return "".join(quoted)
        cleaned = re.sub(r"[（(][^）)]*[）)]", "", section)
        return cleaned.strip()

    leg_match = re.search(
        r"(主標與副標：[\s\S]*?)(?:\nLogo 處理：|\n安全區與留白限制：|$)",
        card_txt,
    )
    if leg_match:
        block = leg_match.group(1)
        block = re.sub(r"[（(][^）)]*[）)]", "", block)
        block = re.sub(r"(?:主標與副標：|主標：|副標：|重點最多\s*\d+\s*點：|CTA：\s*無|CTA：|\b\d+\.\s*)", "", block)
        return block.strip()

    return ""


def _split_legacy_reels_all(reels_all_raw: str) -> list[tuple[int, str, str]]:
    if not reels_all_raw:
        return []
    parts = re.split(r"(?=\[第\s*\d+\s*張\])", reels_all_raw)
    labels = {1: "封面／Hook", 2: "問題背景", 3: "方法一／重點一", 4: "方法二／重點二", 5: "結論／CTA"}
    cards: list[tuple[int, str, str]] = []
    for part in parts:
        m = re.match(r"\[第\s*(\d+)\s*張\]", part.strip())
        if m:
            idx = int(m.group(1))
            cards.append((idx, labels.get(idx, f"第 {idx} 張"), part.strip()))
    return cards


def _calc_reels_duration(char_count: int) -> float:
    """Calculate reading duration: round_to_0.5(chars / 5 + 1.5), clamped to [2.5, 8.5]."""
    raw = (char_count / 5.0) + 1.5
    rounded = round(raw * 2.0) / 2.0
    return max(2.5, min(8.5, rounded))


def _build_reels_ffmpeg_section(
    reels_cards: list[tuple[int, str, str]],
    stem: str = "",
    out_dir: str = "",
) -> str:
    """Build Section 6: AI Agent FFmpeg Reels editing prompts with auto-calculated durations."""
    active = [(idx, lbl, txt) for idx, lbl, txt in reels_cards if txt]
    if not active:
        return ""

    timings: list[tuple[int, str, int, float]] = []
    for idx, lbl, txt in active:
        overlay = _extract_reels_overlay_text(txt)
        chars = len(re.sub(r"\s+", "", overlay))
        secs = _calc_reels_duration(chars)
        timings.append((idx, lbl, chars, secs))

    total_raw = sum(s for _, _, _, s in timings)
    xfade_sec = 0.4
    total_est = max(0.0, total_raw - xfade_sec * max(0, len(timings) - 1))

    dur_lines = "\n".join(f"- 第 {idx} 張（{lbl}）：{secs:.1f} 秒" for idx, lbl, _, secs in timings)
    summary_chips = " ".join(
        f'<span style="background:#fff3e0; color:#e65100; border:1px solid #ffcc80; padding:3px 9px; border-radius:99px; font-size:12px; font-weight:bold;">'
        f"第{idx}張 {chars}字 → {secs:.1f}s</span>"
        for idx, _, chars, secs in timings
    )

    transitions_adv = [
        ("zoomin", "推進放大，帶出正文"),
        ("smoothleft", "柔順左滑，延續閱讀"),
        ("smoothleft", "柔順左滑，延續閱讀"),
        ("fadeblack", "黑場過渡，聚焦結尾呼籲"),
    ]
    trans_lines = []
    for i in range(len(timings) - 1):
        code, desc = transitions_adv[i] if i < len(transitions_adv) else ("smoothleft", "柔順左滑")
        trans_lines.append(f"   - 第 {timings[i][0]} 張 切到 第 {timings[i + 1][0]} 張：使用 {code}（{desc}）")
    trans_block = "\n".join(trans_lines)

    target_folder = out_dir.strip() if out_dir else "目前輸出資料夾"
    output_mp4 = f"{stem}_Reels.mp4" if stem else "output_reels.mp4"

    common_header = (
        f"請前往以下資料夾：\n"
        f"{target_folder}\n\n"
        f"掃描其中的圖片檔（支援 .png、.jpg、.jpeg、.webp），僅挑選「直式 9:16 比例（高度 > 寬度）」且檔名符合"
        f"「數字開頭（如 1_封面.png、02.jpg）」或「名稱-數字（如 XXX-1.png～XXX-5.png）」的 {len(timings)} 張 Reels 圖卡，"
        f"依檔名中的序號數字由小到大排列，並依下列各自指定的停留秒數，合成為一支無音軌的 IG Reels 直式影片，"
        f"直接輸出儲存在同一個資料夾內，檔名為：\n"
        f"{output_mp4}\n\n"
        f"各張圖片的指定停留秒數如下（依圖面字數公式精算，請依序精準設定）：\n"
        f"{dur_lines}\n\n"
        f"嚴格執行規格：\n"
        f"1. 畫布與相容性：先將每張圖片等比例縮放並補齊或置中裁切至統一 1080x1920、幀率 30fps、統一時間基準（fps=30, settb=AVTB），"
        f"使用 H.264 編碼與 yuv420p 色彩格式（確保手機與 IG 上傳不黑屏），輸出無音軌純畫面 MP4。\n"
        f"2. 保護文字安全運鏡：每張圖片在其指定的停留秒數內，以畫面正中心為基準加上極輕微的緩慢放大（從 1.00 倍平滑放大至 1.02 倍），"
        f"確保圖片四周安全區內的文字完全不被裁切。\n"
    )

    adv_prompt = (
        common_header
        + f"3. 精準轉場與分段混搭：圖片之間加上 {xfade_sec} 秒的轉場（FFmpeg xfade），請依序套用以下不同的轉場特效以提升節奏感：\n"
        + f"{trans_block}\n"
        + "   請根據每張圖片不同的停留秒數，自動精算每一段 xfade 的準確 offset 時間點，確保總片長與轉場完全對齊不跑拍。\n\n"
        + "請直接撰寫腳本並呼叫本機 FFmpeg 執行渲染輸出。"
    )

    basic_prompt = (
        common_header
        + f"3. 精準轉場偏移計算：圖片之間統一加上 {xfade_sec} 秒的平滑交叉淡入淡出（FFmpeg xfade，代碼 fade），"
        + "請根據每張圖片不同的停留秒數自動精算每一段 xfade 的準確 offset 時間點，確保總片長與轉場完全對齊不跑拍。\n\n"
        + "請直接撰寫腳本並呼叫本機 FFmpeg 執行渲染輸出。"
    )

    cards_html = ""
    for title, btn_lbl, prompt_txt in [
        ("🚀 進階版指令（推薦）：分段混搭轉場（zoomin → smoothleft → fadeblack）", "📋 複製進階版剪輯指令", adv_prompt),
        ("✨ 基礎版指令：統一柔順交叉淡化（fade，最穩重百搭）", "📋 複製基礎版剪輯指令", basic_prompt),
    ]:
        btn = build_copy_btn_html(prompt_txt, btn_lbl, bg="#e65100", small=False)
        cards_html += (
            '<div style="background:#fff8f1; border:1px solid #ffe0b2; border-radius:10px; padding:12px 14px; margin-bottom:12px;">'
            '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">'
            f'<b style="color:#bf360c; font-size:14.5px;">{html_escape(title)}</b>{btn}</div>'
            f'<pre style="margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:13.5px; color:#263238; background:#ffffff; padding:12px; border-radius:6px; border:1px solid #ffe0b2; max-height:360px; overflow:auto; line-height:1.68;">{html_escape(prompt_txt)}</pre>'
            "</div>"
        )

    return (
        '<div id="sec-reels-edit" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #e65100; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
        '<h2 style="margin:0 0 8px 0; font-size:18px; color:#bf360c;">🎬 六、Reels 圖卡轉影片：FFmpeg 自動剪輯提示詞（依字數精算秒數）</h2>'
        f'<div style="font-size:12.5px; color:#5d4037; margin-bottom:10px;">將生好的 9:16 圖卡依數字開頭或 <code>XXX-1</code> 命名放入本集產出資料夾後，複製下方任一指令貼給你的 AI Agent，即可自動合成 <code>{html_escape(output_mp4)}</code> 並存回同一資料夾。</div>'
        f'<div style="display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin-bottom:12px;">{summary_chips}'
        f'<span style="background:#fbe9e7; color:#bf360c; border:1px solid #ffab91; padding:3px 10px; border-radius:99px; font-size:12px; font-weight:bold;">⏱️ 預估總片長：約 {total_est:.1f} 秒</span></div>'
        + cards_html
        + "</div>"
    )


def build_all_in_one_warroom_html(
    stem: str,
    readable_txt: str = "",
    srt_txt: str = "",
    mod_b_raw: str = "",
    yt_desc_plain: str = "",
    yt_chapters_plain: str = "",
    blog_title: str = "",
    blog_html: str = "",
    seo_data: dict | None = None,
    social_raw: str = "",
    visual_raw: str = "",
    out_dir: str = "",
    brand_name: str = "",
) -> str:
    """Build white-label standalone interactive one-page warroom HTML with one-click copy buttons."""
    seo_data = seo_data or {}
    brand_badge = f"{brand_name}｜" if (brand_name or "").strip() else ""

    titles_sec = extract_between_tags(mod_b_raw, "[TITLES_START]", "[TITLES_END]") or mod_b_raw
    titles_plain = strip_md_to_plain(titles_sec)
    individual_titles = []
    for ln in titles_plain.splitlines():
        ln_s = ln.strip()
        if any(k in ln_s for k in ("正選", "備選", "推薦首選標題")) and ("：" in ln_s or ":" in ln_s):
            parts = re.split(r"[：:]", ln_s, maxsplit=1)
            if len(parts) == 2 and len(parts[1].strip()) >= 5:
                t_val = re.sub(r"[（(]\s*設計概念[：:].*$", "", parts[1].strip()).strip()
                if t_val:
                    individual_titles.append((parts[0].strip(), t_val))

    title_rows_html = ""
    for badge_lbl, t_val in individual_titles[:12]:
        btn_h = build_copy_btn_html(t_val, "📋 複製此標題", bg="#00897b", small=True)
        title_rows_html += (
            '<div style="display:flex; justify-content:space-between; align-items:center; gap:10px; padding:8px 12px; margin:5px 0; background:#f4fbfa; border:1px solid #b2dfdb; border-radius:8px;">'
            f'<div style="font-size:14px; color:#004d40;"><span style="background:#00796b; color:#fff; padding:2px 7px; border-radius:4px; font-size:12px; margin-right:8px;">{html_escape(badge_lbl)}</span><b>{html_escape(t_val)}</b></div>'
            f"{btn_h}</div>"
        )

    fb_plain = strip_md_to_plain(extract_between_tags(social_raw, "[FB_POST_START]", "[FB_POST_END]"))
    ig_plain = strip_md_to_plain(extract_between_tags(social_raw, "[IG_POST_START]", "[IG_POST_END]"))
    line_plain = strip_md_to_plain(extract_between_tags(social_raw, "[LINE_POST_START]", "[LINE_POST_END]"))
    if not (fb_plain or ig_plain or line_plain) and social_raw:
        fb_plain = strip_md_to_plain(social_raw)

    carousel_cards = [
        (i, lbl, extract_between_tags(visual_raw, f"[CAROUSEL_{i}_START]", f"[CAROUSEL_{i}_END]"))
        for i, lbl in [(1, "封面"), (2, "痛點／背景"), (3, "方法／步驟"), (4, "結語／呼籲")]
    ]
    reels_cards = [
        (i, lbl, extract_between_tags(visual_raw, f"[REELS_{i}_START]", f"[REELS_{i}_END]"))
        for i, lbl in [(1, "封面／Hook"), (2, "問題背景"), (3, "方法一／重點一"), (4, "方法二／重點二"), (5, "結論／CTA")]
    ]

    carousel_all_raw = extract_between_tags(visual_raw, "[CAROUSEL_ALL_START]", "[CAROUSEL_ALL_END]")
    reels_all_raw = extract_between_tags(visual_raw, "[REELS_ALL_START]", "[REELS_ALL_END]")
    reels_caption_raw = extract_between_tags(visual_raw, "[REELS_CAPTION_START]", "[REELS_CAPTION_END]")
    infographic_zh_raw = extract_between_tags(visual_raw, "[INFOGRAPHIC_ZH_START]", "[INFOGRAPHIC_ZH_END]")
    infographic_en_raw = extract_between_tags(visual_raw, "[INFOGRAPHIC_EN_START]", "[INFOGRAPHIC_EN_END]")
    yt_thumb_raw = extract_between_tags(visual_raw, "[YT_THUMB_START]", "[YT_THUMB_END]")

    visual_cards_defs = []
    if any(txt for _, _, txt in carousel_cards):
        for idx, lbl, txt in carousel_cards:
            if txt:
                visual_cards_defs.append(
                    (f"🎠 社群輪播圖 1:1【第 {idx}/4 張 — {lbl}】", f"📋 複製輪播圖第 {idx} 張", txt, False)
                )
    elif carousel_all_raw:
        visual_cards_defs.append(
            ("🎠 社群輪播圖 1:1（共 4 張獨立生圖任務）", "📋 一鍵複製輪播圖 4 張提示詞", carousel_all_raw, False)
        )

    if any(txt for _, _, txt in reels_cards):
        for idx, lbl, txt in reels_cards:
            if txt:
                visual_cards_defs.append(
                    (f"📽️ Reels 9:16 分鏡【第 {idx}/5 張 — {lbl}】", f"📋 複製 Reels 第 {idx} 張", txt, False)
                )
    elif reels_all_raw:
        visual_cards_defs.append(
            ("📽️ Reels 9:16 直式分鏡（共 5 張獨立生圖任務）", "📋 一鍵複製 Reels 5 張提示詞", reels_all_raw, False)
        )

    visual_cards_defs.extend([
        ("📝 Reels 短影音上架文案 & Hashtags", "📋 複製 Reels 上架文案", reels_caption_raw, True),
        ("📊 資訊圖表 Infographic【繁體中文生圖提示詞 + 推薦佈局】", "📋 複製資訊圖表(中文)提示詞", infographic_zh_raw, True),
        ("📊 資訊圖表 Infographic【英文生圖提示詞 (English Prompt)】", "📋 複製資訊圖表(英文)提示詞", infographic_en_raw, True),
        ("🎬 YouTube 16:9 封面六段式生圖提示詞", "📋 複製 YT 封面提示詞", yt_thumb_raw, True),
    ])
    visual_cards_html = ""
    has_split_vis = any(bool(v_txt) for _, _, v_txt, _ in visual_cards_defs)
    if has_split_vis:
        for v_title, btn_lbl, v_txt, strip_flag in visual_cards_defs:
            if not v_txt:
                continue
            v_clean = strip_md_to_plain(v_txt) if strip_flag else v_txt.strip()
            v_btn = build_copy_btn_html(v_clean, btn_lbl, bg="#6a1b9a", small=False)
            visual_cards_html += (
                '<div style="background:#faf5ff; border:1px solid #e1bee7; border-radius:10px; padding:12px 14px; margin-bottom:12px;">'
                '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:8px;">'
                f'<b style="color:#4a148c; font-size:14.5px;">{html_escape(v_title)}</b>{v_btn}</div>'
                f'<pre style="margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:13.5px; color:#263238; background:#ffffff; padding:12px; border-radius:6px; border:1px solid #f3e5f5; max-height:380px; overflow:auto; line-height:1.68;">{html_escape(v_clean)}</pre>'
                "</div>"
            )
    elif visual_raw:
        v_clean_all = strip_md_to_plain(visual_raw)
        v_btn_all = build_copy_btn_html(v_clean_all, "📋 複製全部視覺提示詞", bg="#6a1b9a")
        visual_cards_html = (
            '<div style="background:#faf5ff; border:1px solid #e1bee7; border-radius:10px; padding:12px 14px;">'
            f'<div style="margin-bottom:8px;">{v_btn_all}</div>'
            f'<pre style="margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:13.5px; color:#263238; line-height:1.65;">{html_escape(v_clean_all)}</pre>'
            "</div>"
        )

    labels_str = ", ".join(seo_data.get("labels") or [])
    meta_desc_str = seo_data.get("meta_description") or ""
    slug_str = seo_data.get("slug") or ""
    tldr_str = seo_data.get("tldr_summary") or ""
    core_kw_str = "、".join(seo_data.get("core_keywords") or [])
    long_kw_str = "、".join(seo_data.get("long_tail_keywords") or [])
    jsonld_str = seo_data.get("jsonld_script") or ""
    faq_count = len(seo_data.get("faq_items") or [])

    sections_html = []

    if titles_plain:
        sections_html.append(
            '<div id="sec-titles" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #e65100; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
            '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">'
            '<h2 style="margin:0; font-size:18px; color:#bf360c;">🔥 一、9 組爆款主題與標題建議（點右側按鈕直接複製單一標題）</h2>'
            + build_copy_btn_html(titles_plain, "📋 複製全部 9 組標題分析", bg="#e65100")
            + "</div>"
            + (f'<div style="margin-bottom:12px;">{title_rows_html}</div>' if title_rows_html else "")
            + '<details style="margin-top:8px;"><summary style="cursor:pointer; color:#bf360c; font-weight:bold; font-size:13.5px;">📂 展開檢視 3 大方案完整設計概念與分析</summary>'
            + f'<pre style="margin-top:8px; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:13.5px; background:#fff8f5; padding:12px; border-radius:8px; border:1px solid #ffccbc; line-height:1.7;">{html_escape(titles_plain)}</pre>'
            + "</details></div>"
        )

    if yt_desc_plain:
        sections_html.append(
            '<div id="sec-yt" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #d32f2f; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
            '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">'
            '<div><h2 style="margin:0; font-size:18px; color:#b71c1c;">🎬 二、YouTube / Podcast 資訊欄簡介 & 時間軸章節（純文字直貼）</h2>'
            '<div style="font-size:12.5px; color:#546e7a; margin-top:2px;">✨ 已清除 Markdown 星號與井號，複製後可直接貼入 YouTube 影片說明欄，00:00 時間軸自動生效！</div></div>'
            '<div style="display:flex; gap:8px; flex-wrap:wrap;">'
            + build_copy_btn_html(yt_desc_plain, "📋 一鍵複製完整 YT 簡介欄", bg="#d32f2f")
            + (build_copy_btn_html(yt_chapters_plain, "⏱️ 僅複製 00:00 時間軸", bg="#455a64") if yt_chapters_plain else "")
            + "</div></div>"
            + f'<pre style="margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:14px; color:#263238; background:#fffafa; padding:14px; border-radius:8px; border:1px solid #ffcdd2; line-height:1.75;">{html_escape(yt_desc_plain)}</pre>'
            + "</div>"
        )

    if blog_html:
        sections_html.append(
            '<div id="sec-blog" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #00796b; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
            '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:12px;">'
            '<h2 style="margin:0; font-size:18px; color:#004d40;">✍️ 三、深度 Blog 專欄文章 & SEO / GEO 一鍵複製</h2>'
            '<div style="display:flex; gap:6px; flex-wrap:wrap;">'
            + build_copy_btn_html(blog_title, "📋 複製文章標題", bg="#00897b", small=True)
            + (build_copy_btn_html(labels_str, "🏷️ 複製分類標籤", bg="#00897b", small=True) if labels_str else "")
            + (build_copy_btn_html(slug_str, "🔗 複製自訂永久連結", bg="#00897b", small=True) if slug_str else "")
            + (build_copy_btn_html(meta_desc_str, "🔍 複製搜尋描述 (150字)", bg="#00897b", small=True) if meta_desc_str else "")
            + (build_copy_btn_html(tldr_str, "🤖 複製 GEO 摘要", bg="#00695c", small=True) if tldr_str else "")
            + (build_copy_btn_html(jsonld_str, "🧬 複製 JSON-LD", bg="#00695c", small=True) if jsonld_str else "")
            + build_copy_btn_html(blog_html, "📋 一鍵複製完整 Blog HTML 原始碼", bg="#004d40")
            + "</div></div>"
            + '<div style="background:#f4fbfa; border:1px solid #b2dfdb; border-radius:8px; padding:10px 14px; margin-bottom:14px; font-size:13px; color:#004d40; line-height:1.75;">'
            + f"<div><b>📌 建議文章標題：</b>{html_escape(blog_title)}</div>"
            + (f"<div><b>🏷️ 分類標籤（Labels）：</b><code>{html_escape(labels_str)}</code></div>" if labels_str else "")
            + (f"<div><b>🔗 自訂永久連結（Slug）：</b><code>{html_escape(slug_str)}</code></div>" if slug_str else "")
            + (f"<div><b>🔍 Meta 搜尋描述（150字內）：</b>{html_escape(meta_desc_str)}</div>" if meta_desc_str else "")
            + (f"<div><b>🤖 GEO 一句話引用摘要（TL;DR）：</b>{html_escape(tldr_str)}</div>" if tldr_str else "")
            + (f"<div><b>🎯 核心關鍵字：</b><code>{html_escape(core_kw_str)}</code></div>" if core_kw_str else "")
            + (f"<div><b>🌱 長尾關鍵字：</b><code>{html_escape(long_kw_str)}</code></div>" if long_kw_str else "")
            + (f"<div><b>🧬 Schema.org JSON-LD：</b>已自動組裝 <code>Article</code>{(' + <code>FAQPage</code>（' + str(faq_count) + ' 題）') if faq_count else ''}（支援 Blogger / WordPress 等 HTML 平台自動生效）</div>" if jsonld_str else "")
            + "</div>"
            + '<div style="padding:18px; background:#ffffff; border:1px solid #e0e0e0; border-radius:10px;">'
            + blog_html
            + "</div></div>"
        )

    if fb_plain or ig_plain or line_plain:
        soc_cards = ""
        for p_name, p_color, p_bg, p_txt in [
            ("📘 Facebook 專頁貼文（直貼免改字）", "#1565c0", "#f0f7ff", fb_plain),
            ("📸 Instagram 貼文（含高觸及 Hashtags）", "#ad1457", "#fdf2f8", ig_plain),
            ("💬 LINE 社群／群組推播短文案", "#2e7d32", "#f2fbf4", line_plain),
        ]:
            if not p_txt:
                continue
            soc_cards += (
                f'<div style="background:{p_bg}; border:1px solid #cfd8dc; border-radius:10px; padding:12px 14px; margin-bottom:10px;">'
                '<div style="display:flex; justify-content:space-between; align-items:center; margin-bottom:8px;">'
                f'<b style="color:{p_color}; font-size:14.5px;">{p_name}</b>'
                + build_copy_btn_html(p_txt, f"📋 複製 {p_name.split()[1]} 文案", bg=p_color, small=True)
                + "</div>"
                + f'<pre style="margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:13.5px; color:#263238; background:#ffffff; padding:12px; border-radius:8px; border:1px solid #e0e0e0; line-height:1.7;">{html_escape(p_txt)}</pre>'
                + "</div>"
            )
        sections_html.append(
            '<div id="sec-social" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #1565c0; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
            '<h2 style="margin:0 0 12px 0; font-size:18px; color:#0d47a1;">📱 四、FB / IG / LINE 三平台社群貼文（一鍵複製直貼）</h2>'
            + soc_cards
            + "</div>"
        )

    if visual_cards_html:
        sections_html.append(
            '<div id="sec-visual" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #6a1b9a; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
            '<h2 style="margin:0 0 12px 0; font-size:18px; color:#4a148c;">🎨 五、四大視覺生圖提示詞大禮包（每張圖卡皆可獨立一鍵複製！）</h2>'
            + visual_cards_html
            + "</div>"
        )

    reels_for_edit = reels_cards if any(txt for _, _, txt in reels_cards) else _split_legacy_reels_all(reels_all_raw)
    reels_ffmpeg_html = _build_reels_ffmpeg_section(reels_for_edit, stem=stem, out_dir=out_dir)
    if reels_ffmpeg_html:
        sections_html.append(reels_ffmpeg_html)

    if readable_txt:
        sections_html.append(
            '<div id="sec-transcript" style="background:#ffffff; border:1px solid #cfd8dc; border-top:4px solid #37474f; border-radius:12px; padding:18px 20px; margin-bottom:18px; box-shadow:0 2px 8px rgba(0,0,0,0.04);">'
            '<div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px; margin-bottom:10px;">'
            '<div><h2 style="margin:0; font-size:18px; color:#263238;">📄 七、高可讀性全本順稿文稿（同步存為 <code>'
            + html_escape(stem)
            + ".txt</code>）</h2>"
            + '<div style="font-size:12.5px; color:#546e7a; margin-top:2px;">完整保留原音檔敘述脈絡與細節，已分段並加上標點與段落小標，適合閱讀、發講義或匯入 NotebookLM。</div></div>'
            + '<div style="display:flex; gap:8px; flex-wrap:wrap;">'
            + build_copy_btn_html(readable_txt, "📋 一鍵複製全本順稿 (.txt)", bg="#37474f")
            + (build_copy_btn_html(srt_txt, "🔤 複製修正後 SRT 字幕全文", bg="#00796b") if srt_txt else "")
            + "</div></div>"
            + f'<pre style="margin:0; white-space:pre-wrap; word-break:break-word; font-family:inherit; font-size:14px; color:#263238; background:#f8fafb; padding:16px; border-radius:8px; border:1px solid #cfd8dc; max-height:480px; overflow:auto; line-height:1.8;">{html_escape(readable_txt)}</pre>'
            + "</div>"
        )

    nav_bar = (
        '<div style="position:sticky; top:0; z-index:99; background:linear-gradient(135deg, #004d40 0%, #00796b 100%); color:#fff; padding:12px 18px; border-radius:10px; margin-bottom:16px; box-shadow:0 3px 10px rgba(0,0,0,0.15); display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:8px;">'
        f'<div style="font-size:16px; font-weight:bold;">🌟 {html_escape(brand_badge)}{html_escape(stem)} — 全媒體創作戰情室</div>'
        '<div style="display:flex; gap:6px; flex-wrap:wrap; font-size:12.5px;">'
        '<a href="#sec-titles" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">🔥 1.爆款標題</a>'
        '<a href="#sec-yt" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">🎬 2.YT簡介&時間軸</a>'
        '<a href="#sec-blog" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">✍️ 3.Blog專欄</a>'
        '<a href="#sec-social" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">📱 4.社群貼文</a>'
        '<a href="#sec-visual" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">🎨 5.生圖提示詞</a>'
        + ('<a href="#sec-reels-edit" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">🎬 6.Reels剪輯</a>' if reels_ffmpeg_html else "")
        + '<a href="#sec-transcript" style="color:#fff; background:rgba(255,255,255,0.18); padding:4px 10px; border-radius:99px; text-decoration:none;">📄 7.全本順稿</a>'
        "</div></div>"
    )

    body_combined = nav_bar + "\n".join(sections_html)
    return (
        '<!DOCTYPE html><html lang="zh-TW"><head><meta charset="utf-8">'
        f"<title>{html_escape(brand_badge)}{html_escape(stem)} - 全媒體創作戰情室</title>"
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<style>body{font-family:-apple-system,BlinkMacSystemFont,"Segoe UI","Noto Sans TC","PingFang TC","Microsoft JhengHei",sans-serif; background:#f0f4f8; margin:0; padding:20px; color:#263238;} .container{max-width:1020px; margin:0 auto;}</style>'
        f'</head><body><div class="container">{body_combined}</div></body></html>'
    )
