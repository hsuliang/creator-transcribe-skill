"""Dual-track multimedia content workbench (Track A: Agent-authored, Track B: Gemini API) with brand config."""

from __future__ import annotations

import json
import re
import shutil
import time
import urllib.error
import urllib.request
from pathlib import Path

from blogger_client import push_or_update_post_to_blogger
from subtitles import build_outputs_from_cues, clean_text_deterministic, parse_existing_text_or_srt, render, validate_and_fix_cues
from warroom_html import build_all_in_one_warroom_html, strip_md_to_plain

SKILL_ROOT = Path(__file__).resolve().parent.parent
PROMPTS_DIR = SKILL_ROOT / "prompts"


def _load_prompt(name: str) -> str:
    return (PROMPTS_DIR / name).read_text(encoding="utf-8")


def _load_json_with_example(primary: Path, fallback: Path) -> dict:
    for p in (primary, fallback):
        if p.is_file():
            return json.loads(p.read_text(encoding="utf-8"))
    return {}


def load_series_cta() -> dict:
    return _load_json_with_example(
        PROMPTS_DIR / "series_cta.json",
        PROMPTS_DIR / "series_cta.example.json",
    )


def _render_prompt(name: str, **kwargs: str) -> str:
    """Safely substitute {key} placeholders without breaking literal JSON braces."""
    text = _load_prompt(name)
    for k, v in kwargs.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def _format_mmss(ms: int) -> str:
    total_sec = max(0, int(ms // 1000))
    hh, rem = divmod(total_sec, 3600)
    mm, ss = divmod(rem, 60)
    if hh > 0:
        return f"{hh:02d}:{mm:02d}:{ss:02d}"
    return f"{mm:02d}:{ss:02d}"


def _resolve_model_candidates(requested_model: str) -> list[str]:
    if "flash-lite" in requested_model:
        ladder = [
            requested_model,
            "gemini-2.5-flash-lite",
            "gemini-2.0-flash-lite",
            "gemini-flash-lite-latest",
            "gemini-2.5-flash",
            "gemini-2.0-flash",
        ]
    else:
        ladder = [
            requested_model,
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.0-flash",
            "gemini-2.0-flash-lite",
        ]
    seen = []
    for m in ladder:
        if m and m not in seen:
            seen.append(m)
    return seen


class GeminiCaller:
    """Rate-limited Gemini REST caller with automatic model downgrade ladder (Track B only)."""

    def __init__(self, api_key: str, safe_interval: int = 6):
        self.api_key = api_key
        self.safe_interval = max(4, int(safe_interval))
        self._last_call_ts = 0.0
        self._resolved_cache: dict[str, str] = {}

    def call(
        self,
        prompt: str,
        system_instruction: str,
        requested_model: str,
        max_tokens: int = 16384,
    ) -> tuple[str, str]:
        if not self.api_key:
            raise RuntimeError("需要有效的 GEMINI_API_KEY 才能執行軌道 B（API 模式）。")

        if requested_model in self._resolved_cache:
            cached = self._resolved_cache[requested_model]
            candidates = [cached] + [m for m in _resolve_model_candidates(requested_model) if m != cached]
        else:
            candidates = _resolve_model_candidates(requested_model)

        for m_idx, model_name in enumerate(candidates):
            curr_max_tokens = max_tokens
            payload = {
                "systemInstruction": {"parts": [{"text": system_instruction}]},
                "contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.25, "maxOutputTokens": curr_max_tokens},
            }
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent?key={self.api_key}"

            for attempt in range(3):
                elapsed = time.time() - self._last_call_ts
                if self._last_call_ts > 0 and elapsed < self.safe_interval:
                    time.sleep(self.safe_interval - elapsed)

                self._last_call_ts = time.time()
                req = urllib.request.Request(
                    url, data=body, headers={"Content-Type": "application/json"}, method="POST"
                )
                try:
                    with urllib.request.urlopen(req, timeout=150) as resp:
                        resp_data = json.loads(resp.read().decode("utf-8"))
                        cands = resp_data.get("candidates") or []
                        if not cands:
                            raise RuntimeError("Gemini API 未回傳候選內容。")
                        parts = (cands[0].get("content") or {}).get("parts") or []
                        text_out = "".join(p.get("text", "") for p in parts).strip()
                        if self._resolved_cache.get(requested_model) != model_name:
                            if model_name != requested_model:
                                print(f"🔄 自動降階並綁定可用模型：[{requested_model}] ➔ [{model_name}]", flush=True)
                            self._resolved_cache[requested_model] = model_name
                        return text_out, model_name
                except urllib.error.HTTPError as err:
                    err_body = ""
                    try:
                        err_body = err.read().decode("utf-8", errors="replace")
                    except Exception:
                        pass
                    if "API_KEY_INVALID" in err_body or "API key not valid" in err_body:
                        raise RuntimeError("❌ GEMINI_API_KEY 無效，請檢查 .env 或環境變數。") from err
                    if err.code == 400 and "maxOutputTokens" in err_body and curr_max_tokens > 8192:
                        curr_max_tokens = 8192
                        payload["generationConfig"]["maxOutputTokens"] = 8192
                        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
                        continue
                    has_next = m_idx < len(candidates) - 1
                    is_zero_quota = err.code == 429 and ("limit: 0" in err_body or "Quota exceeded" in err_body)
                    if err.code in (400, 403, 404) or (is_zero_quota and has_next):
                        if has_next:
                            next_m = candidates[m_idx + 1]
                            print(f"🔄 模型 [{model_name}] 不可用（HTTP {err.code}），自動降階至 [{next_m}]...", flush=True)
                            break
                        raise RuntimeError(f"Gemini API 失敗（[{model_name}] HTTP {err.code}）：{err_body[:250]}") from err
                    elif err.code in (429, 500, 502, 503, 504):
                        if has_next and attempt >= 1:
                            next_m = candidates[m_idx + 1]
                            print(f"🔄 模型 [{model_name}] 忙碌（HTTP {err.code}），自動降階至 [{next_m}]...", flush=True)
                            break
                        if attempt < 2:
                            cooldown = 25 * (attempt + 1)
                            print(f"🛡️ API 觸發冷卻（HTTP {err.code}），等待 {cooldown} 秒後重試...", flush=True)
                            time.sleep(cooldown)
                            continue
                        raise RuntimeError(f"🛡️ API 熔斷保護（HTTP {err.code}），請稍後再試。") from err
                    else:
                        raise RuntimeError(f"Gemini API 失敗（[{model_name}] HTTP {err.code}）：{err_body[:250]}") from err
                except Exception as err:
                    if attempt < 2:
                        time.sleep(12)
                        continue
                    raise RuntimeError(f"網路或 API 連線異常：{err}") from err

        raise RuntimeError(f"找不到可用的 Gemini 模型（嘗試清單：{candidates}）。")


def _get_brand(cfg: dict) -> dict:
    return cfg.get("brand") or {}


def _get_creative(cfg: dict) -> dict:
    return cfg.get("creative") or {}


def _get_integrations(cfg: dict) -> dict:
    return cfg.get("integrations") or {}


def _detect_series_and_cta(
    series_choice: str,
    stem_name: str,
    transcript_text: str,
    cfg: dict,
    caller: GeminiCaller | None = None,
    model_name: str = "gemini-2.5-flash-lite",
    custom_cta_override: str = "",
) -> tuple[str, list[str], str, str]:
    """Resolve series & CTA HTML from override, series_cta.json, or brand default."""
    brand = _get_brand(cfg)
    brand_name = brand.get("brand_name") or "創作者專欄"
    default_tags = [brand_name] if brand_name else ["精選筆記"]
    default_cta_html = brand.get("default_cta_html") or (
        f"<h2>📌 喜歡今天的分享嗎？</h2>\n<p>歡迎持續關注 {brand_name}，一起探索更多實用內容！</p>"
    )

    if custom_cta_override.strip():
        raw_cta = custom_cta_override.strip()
        cta_html = raw_cta if "<" in raw_cta else f"<h2>📌 延伸閱讀與行動呼籲</h2>\n<p>{raw_cta}</p>"
        return cta_html, default_tags, "", "自訂 CTA"

    series_cfg = load_series_cta()

    if series_choice and not series_choice.startswith("自動偵測"):
        for k, info in series_cfg.items():
            if k in series_choice or info.get("series_name", "") in series_choice:
                return (
                    info.get("cta_html") or default_cta_html,
                    list(info.get("base_tags") or default_tags),
                    info.get("series_prefix", ""),
                    info.get("series_name", k),
                )

    for k, info in series_cfg.items():
        keywords = info.get("match_keywords") or [k]
        if any(kw and kw in stem_name for kw in keywords):
            return (
                info.get("cta_html") or default_cta_html,
                list(info.get("base_tags") or default_tags),
                info.get("series_prefix", ""),
                info.get("series_name", k),
            )

    if caller and series_cfg:
        series_desc = "\n".join(
            f"- {k}：{info.get('description', info.get('series_name', k))}"
            for k, info in series_cfg.items()
        )
        excerpt = (
            transcript_text[:3500] + "\n\n...（中略）...\n\n" + transcript_text[-3000:]
            if len(transcript_text) > 7000
            else transcript_text
        )
        sys_prompt = (
            "你是一位內容分類與行銷顧問。請根據逐字稿判斷這集屬於哪個已知系列，或回傳「其他」。\n"
            f"已知系列：\n{series_desc}\n"
            "請嚴格只回傳合法 JSON：\n"
            '{"series": "系列代號或「其他」", "reason": "簡短判斷依據", "custom_tags": ["2~4個標籤"]}'
        )
        try:
            resp, _ = caller.call(
                prompt=f"檔案名稱：{stem_name}\n\n【逐字稿片段】\n{excerpt}",
                system_instruction=sys_prompt,
                requested_model=model_name,
                max_tokens=512,
            )
            clean_json = re.sub(r"^```json\s*|\s*```$", "", resp.strip(), flags=re.I).strip()
            parsed = json.loads(clean_json)
            matched = str(parsed.get("series") or "").strip()
            if matched in series_cfg:
                info = series_cfg[matched]
                return (
                    info.get("cta_html") or default_cta_html,
                    list(info.get("base_tags") or default_tags),
                    info.get("series_prefix", ""),
                    info.get("series_name", matched),
                )
        except Exception as exc:
            print(f"⚠️ 智慧系列判斷略過，改用預設品牌 CTA：{exc}", flush=True)

    return default_cta_html, default_tags, "", "預設品牌 CTA"


def parse_9_titles(raw_titles_text: str) -> list[dict]:
    choices = []
    for ln in (raw_titles_text or "").splitlines():
        ln_s = ln.strip()
        if any(k in ln_s for k in ("推薦首選標題", "正選", "備選")) and ("：" in ln_s or ":" in ln_s):
            label, val = re.split(r"[：:]", ln_s, maxsplit=1)
            val_clean = re.sub(r"[（(]\s*設計概念[：:].*$", "", val.strip()).strip()
            if val_clean and len(val_clean) >= 5:
                choices.append({"index": len(choices) + 1, "label": label.strip(), "title": val_clean})
    return choices


def _extract_recommended_title(raw_titles_text: str, fallback_stem: str) -> str:
    choices = parse_9_titles(raw_titles_text)
    return choices[0]["title"] if choices else fallback_stem


def _format_blog_post_title(base_title: str, series_prefix: str, ep_override: str = "") -> str:
    t = (base_title or "").strip()
    if not t or not series_prefix:
        return t
    prefix = series_prefix
    if "{ep}" in prefix:
        ep_clean = (ep_override or "").strip()
        if ep_clean and ep_clean.isdigit():
            ep_clean = f"EP{ep_clean}"
        prefix = prefix.replace("{ep}", ep_clean).replace("  ", " ")
    if t.startswith(prefix.strip()):
        return t
    return f"{prefix}{t}"


def _resolve_fb_brand_meta(cfg: dict, detected_series_name: str) -> tuple[str, str, str, str]:
    brand = _get_brand(cfg)
    brand_name = brand.get("brand_name") or "創作者筆記"
    series_label = (
        detected_series_name
        if detected_series_name and detected_series_name not in ("預設品牌 CTA", "自訂 CTA", "智慧量身 CTA")
        else brand_name
    )
    default_hash = (brand.get("default_hashtag") or f"#{re.sub(r'\\s+', '', brand_name)}").strip()
    if not default_hash.startswith("#"):
        default_hash = f"#{default_hash}"
    header_tmpl = brand.get("fb_header_template") or "【{series_label}】精華筆記來囉～"
    header_line = header_tmpl.replace("{series_label}", series_label).replace("{brand_name}", brand_name)
    engagement_line = (brand.get("fb_engagement_line") or "").strip()
    cta_line = (brand.get("fb_cta_line") or f"👉 歡迎閱讀「{brand_name}」完整專欄文章！").strip()
    return header_line, engagement_line, cta_line, default_hash


def _normalize_publish_at(raw: str) -> str:
    """Normalize publish datetime string into yyyy/mm/dd hh:mm (24-hour)."""
    s = (raw or "").strip()
    if not s:
        return ""
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})[T\s]+(\d{1,2}):(\d{2})(?::\d{2})?$", s)
    if m:
        y, mo, d, hh, mm = (int(x) for x in m.groups())
        return f"{y:04d}/{mo:02d}/{d:02d} {hh:02d}:{mm:02d}"
    return s


def _build_seo_geo_jsonld(
    *,
    post_title: str,
    seo_data: dict,
    author_name: str = "",
    publisher_name: str = "",
    publisher_url: str = "",
) -> str:
    """Build valid Schema.org Article + FAQPage JSON-LD script tag for SEO & GEO."""
    seo = seo_data or {}
    desc = (seo.get("meta_description") or seo.get("tldr_summary") or "").strip()
    keywords_raw = (seo.get("core_keywords") or []) + (seo.get("long_tail_keywords") or []) + (seo.get("labels") or [])
    keywords = list(dict.fromkeys(str(k).strip() for k in keywords_raw if str(k).strip()))

    article_obj: dict = {
        "@type": "Article",
        "headline": post_title or seo.get("seo_title") or "",
        "description": desc,
        "inLanguage": "zh-TW",
        "author": {"@type": "Person", "name": author_name or publisher_name or "Creator"},
        "publisher": {"@type": "Organization", "name": publisher_name or author_name or "Blog"},
    }
    if publisher_url and publisher_url != "https://example.com":
        article_obj["publisher"]["url"] = publisher_url
    if keywords:
        article_obj["keywords"] = ", ".join(keywords[:12])

    graph: list[dict] = [article_obj]

    faq_items = seo.get("faq_items") or []
    main_entity = []
    for item in faq_items:
        if isinstance(item, dict):
            q = str(item.get("q") or item.get("question") or "").strip()
            a = str(item.get("a") or item.get("answer") or "").strip()
            if q and a:
                main_entity.append({
                    "@type": "Question",
                    "name": q,
                    "acceptedAnswer": {"@type": "Answer", "text": a},
                })
    if main_entity:
        graph.append({
            "@type": "FAQPage",
            "mainEntity": main_entity,
        })

    payload = {"@context": "https://schema.org", "@graph": graph}
    json_str = json.dumps(payload, ensure_ascii=False, indent=2)
    return f'<script type="application/ld+json">\n{json_str}\n</script>'


def _linkify_blog_timestamps(html_str: str, yt_id: str) -> str:
    """Upgrade MM:SS / HH:MM:SS items inside the '影片時間軸快速跳轉' <ul> into clickable YouTube links."""
    if not html_str or not yt_id:
        return html_str

    def _to_seconds(ts_str: str) -> int:
        parts = [int(p) for p in ts_str.split(":")]
        if len(parts) == 3:
            return parts[0] * 3600 + parts[1] * 60 + parts[2]
        return parts[0] * 60 + parts[1]

    def _replace_ul(match: re.Match) -> str:
        prefix, ul_body, suffix = match.group(1), match.group(2), match.group(3)

        def _replace_li(li_m: re.Match) -> str:
            open_li, ts_str, rest = li_m.group(1), li_m.group(2), li_m.group(3)
            sec = _to_seconds(ts_str)
            link = (
                f'<a href="https://youtu.be/{yt_id}?t={sec}" target="_blank" '
                f'rel="noopener noreferrer" style="color:#00796b; font-weight:bold; text-decoration:none;">'
                f"{ts_str}</a>"
            )
            return f"{open_li}{link}{rest}"

        new_ul_body = re.sub(
            r"(<li[^>]*>\s*)(?!<a\b)(\d{1,2}:\d{2}(?::\d{2})?)(\s+)",
            _replace_li,
            ul_body,
        )
        return f"{prefix}{new_ul_body}{suffix}"

    return re.sub(
        r"(影片時間軸快速跳轉\s*</b>\s*<ul[^>]*>)(.*?)(</ul>)",
        _replace_ul,
        html_str,
        count=1,
        flags=re.S,
    )


def _normalize_blog_blockquotes(html_str: str) -> str:
    """Force all <blockquote> elements to be left-aligned, non-italic, and bold."""
    if not html_str:
        return html_str
    default_bq_style = (
        "background:#fff8e1; border-left:5px solid #ffb300; padding:14px 18px; margin:18px 0; "
        "border-radius:6px; color:#4e342e; font-size:16px; font-weight:bold; text-align:left; font-style:normal;"
    )

    def _fix_tag(m: re.Match) -> str:
        attrs = m.group(1) or ""
        sm = re.search(r'style=(["\'])(.*?)\1', attrs, flags=re.I | re.S)
        if sm:
            style_val = sm.group(2)
            style_val = re.sub(r"\b(?:text-align|font-style|font-weight)\s*:[^;]+;?", "", style_val, flags=re.I).strip()
            if style_val and not style_val.endswith(";"):
                style_val += ";"
            new_style = f"{style_val} font-weight:bold; text-align:left; font-style:normal;".strip()
            new_attrs = attrs[:sm.start(2)] + new_style + attrs[sm.end(2):]
            return f"<blockquote{new_attrs}>"
        return f'<blockquote{attrs} style="{default_bq_style}">'

    return re.sub(r"<blockquote([^>]*)>", _fix_tag, html_str, flags=re.I)


def _ensure_fb_hashtag_blank_line(social_md: str) -> str:
    """Ensure at least one blank line separates the last hashtag line from the preceding line in FB post."""
    if not social_md:
        return social_md
    m = re.search(r"(\[FB_POST_START\])([\s\S]*?)(\[FB_POST_END\])", social_md, re.I)
    if not m:
        return social_md
    body = m.group(2).strip("\r\n")
    lines = [ln.rstrip() for ln in body.splitlines()]
    while lines and not lines[-1].strip():
        lines.pop()
    if len(lines) >= 2 and lines[-1].lstrip().startswith("#") and lines[-2].strip() != "":
        lines.insert(-1, "")
    new_body = "\n".join(lines)
    return social_md[: m.start(2)] + "\n" + new_body + "\n" + social_md[m.end(2) :]


def _archive_warroom_if_enabled(warroom_path: Path, cfg: dict, archive_name: str = "") -> str | None:
    """Optional GitHub archive copy configured under integrations.github_archive."""
    gh_cfg = (_get_integrations(cfg).get("github_archive") or {})
    if not gh_cfg.get("enabled", False) and not archive_name:
        return None
    raw_dir = gh_cfg.get("archive_dir") or "./archive"
    arch_dir = Path(raw_dir).expanduser()
    if not arch_dir.is_absolute():
        arch_dir = (SKILL_ROOT / arch_dir).resolve()
    arch_dir.mkdir(parents=True, exist_ok=True)
    target_stem = (archive_name or warroom_path.stem).strip()
    if not target_stem.lower().endswith(".html"):
        target_stem += ".html"
    dst = arch_dir / target_stem
    shutil.copy2(warroom_path, dst)
    print(f"📦 已歸檔戰情室至：{dst}", flush=True)
    return str(dst)


def run_stage1(
    stem: str,
    raw_data: dict,
    out_dir: Path,
    api_key: str,
    cfg: dict,
    dictionary: dict,
    only_srt: bool = False,
) -> dict:
    """Stage 1: Build SRT/TXT and optionally run Track B Gemini proofreading & 9 titles."""
    out_dir.mkdir(parents=True, exist_ok=True)
    meta_dir = out_dir / "_meta"
    meta_dir.mkdir(parents=True, exist_ok=True)

    raw_cues = raw_data.get("cues") or []
    if not raw_cues:
        raise RuntimeError("沒有字幕 cues 可供處理。")

    brand = _get_brand(cfg)
    creative = _get_creative(cfg)
    asr_cfg = cfg.get("asr") or {}

    pos_terms = dictionary.get("positive_terms") or []
    neg_terms = dictionary.get("negative_terms") or []
    replace_rules = dictionary.get("replace_rules") or []

    pos_str = "、".join(pos_terms) if pos_terms else "依逐字稿原文與臺灣慣用繁體中文"
    neg_str = ("；請避免出現以下常見誤聽詞並予以修正：" + "、".join(neg_terms)) if neg_terms else ""
    rep_str = "、".join(f"{r['original']}->{r['replacement']}" for r in replace_rules if r.get("original"))
    rep_clause = f"強制替換規則：【{rep_str}】。" if rep_str else ""

    enable_proofread = bool(creative.get("enable_ai_proofread", True))
    gen_titles = bool(creative.get("generate_titles_and_chapters", True)) and not only_srt
    needs_api = enable_proofread or gen_titles
    caller = GeminiCaller(api_key=api_key, safe_interval=creative.get("api_safe_interval_seconds", 6)) if needs_api else None

    proofread_model = creative.get("proofread_model", "gemini-2.5-flash-lite")
    creative_model = creative.get("creative_model", "gemini-2.5-flash")

    proofread_texts: dict[int, str] = {}
    used_proof_model = proofread_model if enable_proofread else "local-only"
    total_cues = len(raw_cues)
    batch_size = 400

    if enable_proofread and caller:
        filler_rule = (
            "請自然過濾無意義的口語贅字、發語詞或口吃重複（如「呃、嗯、啊、那個那個、就是說」），保持語氣自然且不改變原意；若該句只有語助詞，請保留簡短字詞以免出現空行。"
            if creative.get("remove_filler_words", True)
            else "請保留講者原本的口語語助詞，僅修正錯別字與同音字。"
        )
        punct_rule = (
            "請在句子內部適當補上自然的繁體中文標點符號（如逗號、頓號、問號），單行短字幕結尾可不加句號。"
            if creative.get("smart_punctuation", True)
            else "維持原有的標點與斷句格式。"
        )
        sys_prompt_cues = _render_prompt(
            "proofread_cues.txt",
            filler_rule=filler_rule,
            punct_rule=punct_rule,
            pos_str=pos_str,
            neg_str=neg_str,
            rep_clause=rep_clause,
        )
        num_batches = (total_cues + batch_size - 1) // batch_size
        for b_idx in range(num_batches):
            start_i = b_idx * batch_size
            end_i = min(total_cues, start_i + batch_size)
            print(f"✍️ [模組 A] 字幕校對中 ({b_idx + 1}/{num_batches})：第 {start_i}~{end_i - 1} 句...", flush=True)
            batch_lines = [f"{i}|{raw_cues[i]['text']}" for i in range(start_i, end_i)]
            resp_text, used_proof_model = caller.call(
                prompt=f"請校對以下第 {start_i} 至 {end_i - 1} 號字幕，嚴格以「編號|修正後文字」格式逐行回傳：\n" + "\n".join(batch_lines),
                system_instruction=sys_prompt_cues,
                requested_model=proofread_model,
            )
            for raw_line in resp_text.splitlines():
                line = raw_line.strip()
                if not line or "|" not in line:
                    continue
                line = line.lstrip("-*` ")
                id_part, text_part = line.split("|", 1)
                id_part = id_part.strip()
                if id_part.isdigit():
                    idx = int(id_part)
                    cleaned, _ = clean_text_deterministic(text_part.strip(), replace_rules=replace_rules)
                    if cleaned and start_i <= idx < end_i:
                        proofread_texts[idx] = cleaned

    final_cues = []
    changed_count = 0
    for i, c in enumerate(raw_cues):
        orig_t = c["text"]
        new_t = proofread_texts.get(i, orig_t)
        final_cues.append((c["start_ms"], c["end_ms"], new_t))
        if new_t != orig_t:
            changed_count += 1

    intro_seconds = float(asr_cfg.get("intro_music_seconds", 0))
    converted_segments = raw_data.get("segments") or []
    proofread_txt_lines = [t for _, _, t in final_cues]

    new_outputs = build_outputs_from_cues(
        final_cues,
        converted_segments,
        intro_music_seconds=intro_seconds,
        txt_lines=proofread_txt_lines,
        subtitle_watermark=brand.get("subtitle_watermark", ""),
    )
    srt_path = out_dir / f"{stem}.srt"
    txt_path = out_dir / f"{stem}.txt"
    srt_path.write_text(new_outputs["transcript.srt"], encoding="utf-8")
    srt_audit = new_outputs.get("srt_audit") or {}
    if srt_audit.get("summary_line"):
        print(f"🔎 [SRT 健檢] {srt_audit['summary_line']}", flush=True)

    readable_full_txt = "\n".join(proofread_txt_lines)
    if enable_proofread and not only_srt and caller:
        manuscript_chunk_size = 180
        num_chunks = (len(final_cues) + manuscript_chunk_size - 1) // manuscript_chunk_size
        sys_prompt_manuscript = _render_prompt("manuscript.txt", pos_str=pos_str)
        manuscript_parts = []
        for m_idx in range(num_chunks):
            m_start = m_idx * manuscript_chunk_size
            m_end = min(len(final_cues), m_start + manuscript_chunk_size)
            print(f"📄 [模組 A+] 整理全本順稿 ({m_idx + 1}/{num_chunks})...", flush=True)
            chunk_text = "\n".join(
                f"[{_format_mmss(final_cues[k][0])}] {final_cues[k][2]}"
                if (k == m_start or (k - m_start) % 25 == 0)
                else final_cues[k][2]
                for k in range(m_start, m_end)
            )
            part_label = f"（第 {m_idx + 1}/{num_chunks} 部分，請直接輸出順稿正文，不要加開場白）"
            m_resp, used_proof_model = caller.call(
                prompt=f"請將以下逐字稿段落整理為高可讀性完整順稿文稿{part_label}：\n" + chunk_text,
                system_instruction=sys_prompt_manuscript,
                requested_model=proofread_model,
            )
            manuscript_parts.append(strip_md_to_plain(m_resp))
        joined = "\n\n".join(p for p in manuscript_parts if p).strip()
        if joined:
            readable_full_txt = f"《{stem}》完整順稿文稿\n" + ("=" * 40) + "\n\n" + joined + "\n"

    txt_path.write_text(readable_full_txt, encoding="utf-8")

    titles_only_raw = ""
    parsed_titles: list[dict] = []
    used_creative_model = creative_model if gen_titles else "agent-track"
    if gen_titles and caller:
        print("🔥 [模組 B1] 發想 9 組爆款主副標題...", flush=True)
        sys_prompt_titles = _render_prompt(
            "titles.txt",
            target_audience=brand.get("target_audience", "目標讀者與觀眾"),
        )
        t_raw, used_creative_model = caller.call(
            prompt="請根據以下內容發想 3 大方案共 9 組爆款主副標題：\n" + "\n".join(proofread_txt_lines)[:35000],
            system_instruction=sys_prompt_titles,
            requested_model=creative_model,
        )
        titles_only_raw = strip_md_to_plain(t_raw)
        parsed_titles = parse_9_titles(titles_only_raw)

    stage1_state = {
        "stem": stem,
        "out_dir": str(out_dir),
        "srt_path": str(srt_path),
        "txt_path": str(txt_path),
        "youtube_id": raw_data.get("youtube_id") or "",
        "youtube_url": raw_data.get("youtube_url") or "",
        "has_real_timestamps": raw_data.get("has_real_timestamps", True),
        "changed_count": changed_count,
        "proofread_model": used_proof_model,
        "creative_model": used_creative_model,
        "final_cues": [[s, e, t] for s, e, t in final_cues],
        "readable_full_txt": readable_full_txt,
        "srt_text": new_outputs["transcript.srt"],
        "srt_audit": srt_audit,
        "titles_only_raw": titles_only_raw,
        "parsed_titles": parsed_titles,
    }
    state_path = meta_dir / "stage1_state.json"
    state_path.write_text(json.dumps(stage1_state, ensure_ascii=False, indent=2), encoding="utf-8")
    return stage1_state


def _build_visual_vars(cfg: dict) -> dict[str, str]:
    brand = _get_brand(cfg)
    speaker_raw = (cfg.get("_speaker_ref_override") or brand.get("default_speaker_ref") or "").strip()
    if speaker_raw and speaker_raw.lower() not in ("無", "無照片", "none"):
        speaker_handle = speaker_raw if speaker_raw.startswith("@") else f"@{speaker_raw}"
        speaker_clause = f"使用參考圖片 {speaker_handle}（本集主角，保留五官、髮型及個人辨識特徵）"
        speaker_short = speaker_handle
    else:
        speaker_clause = "本集主講者／來賓（無參考照片，請依內容以文字具體描述主角的形象、服裝與親切專業氣質）"
        speaker_short = "本集主講者／來賓（依文字描述呈現形象）"

    mascot_raw = (cfg.get("_mascot_ref_override") or brand.get("mascot_ref") or "").strip()
    mascot_desc = (brand.get("mascot_desc") or "品牌吉祥物配角，在畫面中陪伴主角互動或協助導讀").strip()
    if mascot_raw and mascot_raw.lower() not in ("無", "none"):
        mascot_handle = mascot_raw if mascot_raw.startswith("@") else f"@{mascot_raw}"
        mascot_clause = f"{mascot_handle}（{mascot_desc}）"
        mascot_block = f"配角：{mascot_handle}\n保留角色母版外型與辨識特徵，{mascot_desc}。"
    else:
        mascot_handle = "無配角"
        mascot_clause = "無固定吉祥物配角，畫面聚焦主角與主題元素。"
        mascot_block = "（本品牌未設定固定配角，畫面聚焦主角與主題視覺道具即可）"

    include_logo = bool(cfg.get("_include_logo_override", brand.get("include_logo_by_default", False)))
    logo_raw = (cfg.get("_logo_ref_override") or brand.get("logo_ref") or "").strip()
    logo_handle = ""
    if include_logo and logo_raw and logo_raw.lower() not in ("無", "none"):
        logo_handle = logo_raw if logo_raw.startswith("@") else f"@{logo_raw}"

    if logo_handle:
        logo_rule = f"並在畫面適當角落包含品牌 Logo 參考圖 {logo_handle}。"
        logo_inline_hint = f"（並在畫面適當角落呈現品牌 Logo {logo_handle}）"
        logo_restriction_line = f"禁止拼貼、分割畫面、多格漫畫，並於指定角落呈現品牌 Logo {logo_handle}。"
        yt_logo_hint = f"適當角落包含品牌 Logo {logo_handle}。"
    else:
        logo_rule = "不包含品牌 Logo 圖示。"
        logo_inline_hint = ""
        logo_restriction_line = "禁止拼貼、分割畫面、多格漫畫及額外品牌 Logo。"
        yt_logo_hint = ""

    return {
        "speaker_clause": speaker_clause,
        "speaker_short": speaker_short,
        "mascot_clause": mascot_clause,
        "mascot_handle": mascot_handle,
        "mascot_block": mascot_block,
        "logo_rule": logo_rule,
        "logo_inline_hint": logo_inline_hint,
        "logo_restriction_line": logo_restriction_line,
        "yt_logo_hint": yt_logo_hint,
    }


def run_stage2(
    stage1_state: dict,
    api_key: str,
    cfg: dict,
    dictionary: dict,
    anchored_title: str = "",
    custom_cta: str = "",
    archive_name: str = "",
) -> dict:
    """Track B Stage 2: Generate YT/Blog/Social/Visual/Warroom via Gemini API."""
    brand = _get_brand(cfg)
    creative = _get_creative(cfg)
    integrations = _get_integrations(cfg)

    stem = stage1_state["stem"]
    out_dir = Path(stage1_state["out_dir"])
    meta_dir = out_dir / "_meta"
    meta_dir.mkdir(parents=True, exist_ok=True)

    final_cues = [tuple(x) for x in stage1_state["final_cues"]]
    proofread_txt_lines = [t for _, _, t in final_cues]
    readable_full_txt = stage1_state["readable_full_txt"]
    srt_path_file = Path(stage1_state["srt_path"])
    srt_raw_current = srt_path_file.read_text(encoding="utf-8", errors="replace") if srt_path_file.is_file() else stage1_state["srt_text"]
    parsed_cues_final, _, _, _, _ = parse_existing_text_or_srt(srt_raw_current, ext=".srt", preserve_multiline=True)
    fixed_cues_final, srt_audit_final = validate_and_fix_cues(parsed_cues_final)
    srt_text = render(fixed_cues_final, "srt")
    if srt_path_file.is_file():
        srt_path_file.write_text(srt_text, encoding="utf-8")
    cfg["_srt_audit_final"] = srt_audit_final
    print(f"🔎 [交付前 SRT 健檢] {srt_audit_final['summary_line']}", flush=True)
    titles_only_raw = stage1_state.get("titles_only_raw") or ""
    has_real_ts = stage1_state.get("has_real_timestamps", True)
    job_yt_id = stage1_state.get("youtube_id") or ""
    if cfg.get("_blog_youtube_url"):
        m_yt = re.search(r"(?:v=|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})", cfg["_blog_youtube_url"])
        if m_yt:
            job_yt_id = m_yt.group(1)

    pos_terms = dictionary.get("positive_terms") or []
    pos_str = "、".join(pos_terms) if pos_terms else "依逐字稿原文與臺灣慣用繁體中文"

    caller = GeminiCaller(api_key=api_key, safe_interval=creative.get("api_safe_interval_seconds", 6))
    proofread_model = creative.get("proofread_model", "gemini-2.5-flash-lite")
    creative_model = creative.get("creative_model", "gemini-2.5-flash")
    used_creative_model = stage1_state.get("creative_model") or creative_model

    best_title = anchored_title.strip() or _extract_recommended_title(titles_only_raw, stem)

    timed_lines = []
    last_marked_sec = -20
    for s_ms, _, t_str in final_cues:
        curr_sec = s_ms // 1000
        if curr_sec - last_marked_sec >= 15 or last_marked_sec < 0:
            timed_lines.append(f"[{_format_mmss(s_ms)}] {t_str}")
            last_marked_sec = curr_sec
        else:
            timed_lines.append(t_str)
    timed_transcript_text = "\n".join(timed_lines)
    clean_full_text = "\n".join(proofread_txt_lines)

    yt_desc_plain = ""
    yt_chapters_plain = ""
    chapters_quick_list: list[str] = []
    titles_and_chapters_md = ""
    if creative.get("generate_titles_and_chapters", True):
        print(f"🎬 [模組 B2] 以標題「{best_title}」產出 YouTube 簡介欄與時間軸...", flush=True)
        sys_prompt_yt = _render_prompt(
            "yt_desc.txt",
            best_title=best_title,
            pos_str=pos_str,
            tone_and_voice=brand.get("tone_and_voice", "溫暖、實戰、說人話的繁體中文口吻"),
        )
        yt_raw, used_creative_model = caller.call(
            prompt=f"請圍繞定案標題「{best_title}」與以下逐字稿產出 YouTube 資訊欄純文字簡介與時間軸：\n" + timed_transcript_text[:45000],
            system_instruction=sys_prompt_yt,
            requested_model=creative_model,
        )
        yt_desc_plain = strip_md_to_plain(yt_raw)
        for line in yt_desc_plain.splitlines():
            line_s = line.strip()
            if re.match(r"^\d{1,2}:\d{2}(?::\d{2})?\s+[^▸]+$", line_s):
                chapters_quick_list.append(line_s)
        yt_chapters_plain = "\n".join(chapters_quick_list)
        titles_and_chapters_md = (
            f"[TITLES_START]\n{titles_only_raw}\n[TITLES_END]\n\n"
            f"[YT_DESC_START]\n{yt_desc_plain}\n[YT_DESC_END]"
        )

    blog_html_final = ""
    seo_data: dict = {}
    final_post_title = best_title
    detected_series_name = ""

    if creative.get("generate_blog_post", True):
        cta_html, base_tags, series_prefix, detected_series_name = _detect_series_and_cta(
            series_choice=creative.get("blog_series_template", "自動偵測"),
            stem_name=stem,
            transcript_text=clean_full_text,
            cfg=cfg,
            caller=caller,
            model_name=proofread_model,
            custom_cta_override=custom_cta,
        )
        print("✍️ [模組 C] 撰寫深度 Blog 專欄文章與 SEO...", flush=True)
        blog_pov = creative.get("blog_pov", "第一人稱")
        pov_rule = (
            "請化身為本集主講者／來賓的「第一人稱（我）」視角娓娓道來，保留講者的溫暖口吻與實戰故事感。"
            if "第一人稱" in blog_pov
            else "請以專業專欄主編的「第三人稱」視角撰寫，生動側寫講者的核心觀點與實戰分享。"
        )
        h2_style = creative.get("blog_h2_style", "")
        if "疑問句" in h2_style:
            h2_rule = "每個 `<h2>` 段落標題請採用「引發讀者好奇與反思的疑問句」形式。"
        elif "Emoji" in h2_style:
            h2_rule = "每個 `<h2>` 段落標題開頭請加上一個貼切的 Emoji，語氣活潑有感染力。"
        else:
            h2_rule = "每個 `<h2>` 段落標題請採用「主題背景：核心亮點」的雙段式簡潔有力標題。"

        table_rule = (
            '在文章最後一個段落結束後，請生成一個排版清晰的 HTML 重點回顧表格（`<table style="width:100%; border-collapse:collapse; margin:20px 0; font-size:15px;">`，表頭使用 `<th style="background:#00897b; color:#ffffff; padding:10px; border:1px solid #cfd8dc; text-align:left;">`，儲存格使用 `<td style="padding:10px; border:1px solid #cfd8dc; color:#263238;">`），彙整本集 3~5 個關鍵概念或實戰步驟。'
            if creative.get("blog_include_summary_table", True)
            else "不需生成 HTML 表格。"
        )
        chapters_intro_clause = (
            "，以及 `<b>⏱️ 影片時間軸快速跳轉</b>`（放入真實 `00:00` 時間軸章節清單）"
            if (chapters_quick_list and has_real_ts)
            else ""
        )
        sys_prompt_blog = _render_prompt(
            "blog.txt",
            brand_name=brand.get("brand_name", "創作者品牌"),
            blog_name=brand.get("blog_name", "個人部落格"),
            tone_and_voice=brand.get("tone_and_voice", "溫暖、實戰、說人話的繁體中文口吻"),
            pov_rule=pov_rule,
            blog_length=creative.get("blog_length", "約 2500 字（深度完整專欄）"),
            chapters_intro_clause=chapters_intro_clause,
            h2_rule=h2_rule,
            table_rule=table_rule,
            pos_str=pos_str,
        )
        chapters_ref = (
            "\n【本集真實時間軸章節參考】\n" + "\n".join(chapters_quick_list[:12]) + "\n"
            if (chapters_quick_list and has_real_ts)
            else ""
        )
        blog_raw_resp, used_creative_model = caller.call(
            prompt=f"請根據以下內容撰寫深度 Blog 專欄文章（核心定案標題：{best_title}）："
            + chapters_ref
            + "\n【完整文稿】\n"
            + clean_full_text[:45000],
            system_instruction=sys_prompt_blog,
            requested_model=creative_model,
        )
        m_html = re.search(r"\[BLOG_HTML_START\](.*?)\[BLOG_HTML_END\]", blog_raw_resp, re.S)
        m_seo = re.search(r"\[SEO_JSON_START\](.*?)\[SEO_JSON_END\]", blog_raw_resp, re.S)
        body_html = (
            m_html.group(1).strip()
            if m_html
            else blog_raw_resp.split("[SEO_JSON_START]")[0].replace("[BLOG_HTML_START]", "").strip()
        )
        body_html = re.sub(r"^```html\s*|\s*```$", "", body_html, flags=re.I).strip()
        body_html = _normalize_blog_blockquotes(body_html)
        body_html = _linkify_blog_timestamps(body_html, job_yt_id)

        seo_data = {
            "post_title": best_title,
            "seo_title": best_title,
            "meta_description": "",
            "slug": "creator-post",
            "labels": list(base_tags),
            "core_keywords": [],
            "long_tail_keywords": [],
        }
        if m_seo:
            try:
                seo_raw = re.sub(r"^```json\s*|\s*```$", "", m_seo.group(1).strip(), flags=re.I).strip()
                parsed_seo = json.loads(seo_raw)
                if isinstance(parsed_seo, dict):
                    seo_data.update(parsed_seo)
            except Exception:
                pass
        merged_labels = list(dict.fromkeys(base_tags + (seo_data.get("labels") or [])))
        seo_data["labels"] = merged_labels
        final_post_title = _format_blog_post_title(best_title, series_prefix, cfg.get("_ep_number", ""))

        yt_iframe_html = (
            f'<iframe src="https://www.youtube.com/embed/{job_yt_id}" style="width: 100%; aspect-ratio: 16/9;" title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen="allowfullscreen"></iframe>\n\n'
            if job_yt_id
            else ""
        )
        jsonld_script = _build_seo_geo_jsonld(
            post_title=final_post_title,
            seo_data=seo_data,
            author_name=brand.get("host_name") or brand.get("brand_name") or "",
            publisher_name=brand.get("blog_name") or brand.get("brand_name") or "",
            publisher_url=brand.get("blog_url") or "",
        )
        seo_data["jsonld_script"] = jsonld_script
        embed_jsonld = bool(_get_creative(cfg).get("blog_embed_jsonld", True))
        jsonld_tail = f"\n{jsonld_script}\n" if embed_jsonld else ""
        blog_html_final = f"{yt_iframe_html}{body_html}\n<hr>\n{cta_html}\n{jsonld_tail}"
        (meta_dir / "blog_post.html").write_text(blog_html_final, encoding="utf-8")
        (meta_dir / "blog_seo_meta.json").write_text(
            json.dumps({"post_title": final_post_title, "labels": merged_labels, "seo_data": seo_data}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    downstream_source = blog_html_final if blog_html_final else clean_full_text[:35000]

    social_md = ""
    if creative.get("generate_social_posts", True):
        print("📱 [模組 D] 撰寫 FB / IG / LINE 三平台純文字社群貼文...", flush=True)
        fb_header_line, fb_engagement_line, fb_cta_line, fb_brand_hashtag = _resolve_fb_brand_meta(cfg, detected_series_name)
        sys_prompt_social = _render_prompt(
            "social.txt",
            brand_name=brand.get("brand_name", "創作者品牌"),
            tone_and_voice=brand.get("tone_and_voice", "溫暖、實戰、說人話的繁體中文口吻"),
            social_hook_style=creative.get("social_hook_style", "自動選擇最適鉤子"),
            fb_header_line=fb_header_line,
            fb_engagement_line=fb_engagement_line or "（無固定互動口號，可直接進正文）",
            fb_cta_line=fb_cta_line,
            fb_brand_hashtag=fb_brand_hashtag,
            pos_str=pos_str,
        )
        social_md, used_creative_model = caller.call(
            prompt=f"請根據以下內容（推薦標題：{best_title}）撰寫 FB / IG / LINE 三平台純文字社群貼文：\n" + downstream_source[:35000],
            system_instruction=sys_prompt_social,
            requested_model=creative_model,
        )
        social_md = _ensure_fb_hashtag_blank_line(social_md)

    visual_md = ""
    if creative.get("generate_visual_prompts", True):
        print("🎨 [模組 E] 設計三大視覺生圖提示詞 ＋ Reels 上架文案...", flush=True)
        vis_vars = _build_visual_vars(cfg)
        v_styles = creative.get("visual_styles") or {}
        default_style = (v_styles.get("default") or creative.get("visual_style_preset") or "自動智慧匹配（依內容主題推薦）").strip()
        yt_style = (v_styles.get("yt_thumb") or default_style).strip()
        carousel_style = (v_styles.get("carousel") or default_style).strip()
        infographic_style = (v_styles.get("infographic") or default_style).strip()

        sys_prompt_visual = _render_prompt(
            "visual.txt",
            visual_style_preset=default_style,
            yt_style=yt_style,
            carousel_style=carousel_style,
            infographic_style=infographic_style,
            best_title=best_title,
            **vis_vars,
        )
        visual_md, used_creative_model = caller.call(
            prompt="請根據以下內容產出標籤化的【四大視覺生圖提示詞大禮包】：\n" + downstream_source[:35000],
            system_instruction=sys_prompt_visual,
            requested_model=creative_model,
        )

    publish_at_norm = _normalize_publish_at(cfg.get("_publish_at") or "")
    warroom_html = build_all_in_one_warroom_html(
        stem=stem,
        readable_txt=readable_full_txt,
        srt_txt=srt_text,
        mod_b_raw=titles_and_chapters_md,
        yt_desc_plain=yt_desc_plain,
        yt_chapters_plain=yt_chapters_plain,
        blog_title=final_post_title,
        blog_html=blog_html_final,
        seo_data=seo_data,
        social_raw=social_md,
        visual_raw=visual_md,
        out_dir=str(out_dir),
        brand_name=brand.get("brand_name", ""),
        publish_at=publish_at_norm,
    )
    warroom_path = out_dir / f"{stem}_全媒體創作戰情室.html"
    warroom_path.write_text(warroom_html, encoding="utf-8")

    blogger_cfg = integrations.get("blogger") or {}
    blogger_result = None
    if blog_html_final and blogger_cfg.get("enabled", False):
        blogger_result = push_or_update_post_to_blogger(
            meta_dir=meta_dir,
            post_title=final_post_title,
            post_html=blog_html_final,
            post_labels=seo_data.get("labels") or [],
            is_draft=bool(blogger_cfg.get("draft", True)),
        )

    archived_path = _archive_warroom_if_enabled(warroom_path, cfg, archive_name=archive_name)

    report = _build_completion_report(
        stem=stem,
        out_dir=out_dir,
        srt_path=Path(stage1_state["srt_path"]),
        txt_path=Path(stage1_state["txt_path"]),
        warroom_path=warroom_path,
        titles_only_raw=titles_only_raw,
        yt_desc_plain=yt_desc_plain,
        yt_chapters_plain=yt_chapters_plain,
        blog_html=blog_html_final,
        seo_data=seo_data,
        social_raw=social_md,
        visual_raw=visual_md,
        readable_txt=readable_full_txt,
        srt_txt=srt_text,
        cfg=cfg,
        blogger_result=blogger_result,
        archived_path=archived_path,
    )
    report_path = meta_dir / "completion_report.md"
    report_path.write_text(report["report_markdown"], encoding="utf-8")

    print(f"🎉 全媒體創作完成！黃金三檔已儲存至：{out_dir}", flush=True)
    return {
        "stem": stem,
        "best_title": best_title,
        "detected_series": detected_series_name,
        "out_dir": str(out_dir),
        "srt_path": stage1_state["srt_path"],
        "txt_path": stage1_state["txt_path"],
        "warroom_path": str(warroom_path),
        "archived_path": archived_path,
        "blogger_post": blogger_result,
        "changed_count": stage1_state["changed_count"],
        "proofread_model": stage1_state["proofread_model"],
        "creative_model": used_creative_model,
        "completion_report_path": str(report_path),
        "completion_report": report,
    }


def _file_status_entry(path: Path | None) -> dict:
    if not path or not path.is_file():
        return {"exists": False, "path": str(path) if path else "", "size_kb": 0.0}
    return {
        "exists": True,
        "path": str(path),
        "size_kb": round(path.stat().st_size / 1024.0, 1),
    }


def _build_completion_report(
    *,
    stem: str,
    out_dir: Path,
    srt_path: Path,
    txt_path: Path,
    warroom_path: Path,
    titles_only_raw: str,
    yt_desc_plain: str,
    yt_chapters_plain: str,
    blog_html: str,
    seo_data: dict,
    social_raw: str,
    visual_raw: str,
    readable_txt: str,
    srt_txt: str,
    cfg: dict,
    blogger_result: dict | None,
    archived_path: str | None,
) -> dict:
    """Inspect all deliverables, uploads, and all 7 warroom sections to generate a structured completion report."""
    from warroom_html import extract_between_tags

    files = {
        "out_dir": str(out_dir),
        "srt": _file_status_entry(srt_path),
        "txt": _file_status_entry(txt_path),
        "warroom_html": _file_status_entry(warroom_path),
        "archived_html": _file_status_entry(Path(archived_path)) if archived_path else {"exists": False, "path": "", "size_kb": 0.0},
    }

    # 1. Titles
    title_count = len(parse_9_titles(titles_only_raw))
    sec_titles = {
        "name": "一、9 組爆款標題建議",
        "done": bool(titles_only_raw.strip()),
        "detail": f"已產出 {title_count} 組候選標題" if title_count else ("已產出標題文字" if titles_only_raw.strip() else "未產出或已關閉"),
    }

    # 2. YT Description & Chapters
    chap_count = len([ln for ln in (yt_chapters_plain or "").splitlines() if ln.strip()])
    sec_yt = {
        "name": "二、YouTube / Podcast 簡介與時間軸",
        "done": bool((yt_desc_plain or "").strip()),
        "detail": f"已完成簡介與 {chap_count} 個時間軸章節" if (yt_desc_plain or "").strip() else "未產出或已關閉",
    }

    # 3. Blog & SEO / GEO
    blog_plain_len = len(re.sub(r"<[^>]+>", "", blog_html or "").strip())
    seo_ok = all(bool((seo_data or {}).get(k)) for k in ("seo_title", "meta_description", "slug", "labels"))
    has_faq = ("常見問題" in (blog_html or "")) or ("FAQ" in (blog_html or "").upper()) or bool((seo_data or {}).get("faq_items"))
    has_jsonld = bool((seo_data or {}).get("jsonld_script"))
    faq_cnt = len((seo_data or {}).get("faq_items") or [])
    geo_note = f"FAQ：{'✅ ' + str(faq_cnt) + ' 題' if faq_cnt else ('✅ 有' if has_faq else '⚠️ 未含')}｜JSON-LD：{'✅' if has_jsonld else '⚠️'}"
    sec_blog = {
        "name": "三、深度 Blog 專欄與 SEO / GEO",
        "done": bool(blog_plain_len > 0),
        "detail": (
            f"已完成專欄（純文字約 {blog_plain_len} 字）｜SEO 欄位：{'完整' if seo_ok else '部分缺少'}｜{geo_note}"
            if blog_plain_len > 0
            else "未產出或已關閉"
        ),
    }

    # 4. Social Posts (FB / IG / LINE)
    fb_ok = bool(extract_between_tags(social_raw, "[FB_POST_START]", "[FB_POST_END]"))
    ig_ok = bool(extract_between_tags(social_raw, "[IG_POST_START]", "[IG_POST_END]"))
    line_ok = bool(extract_between_tags(social_raw, "[LINE_POST_START]", "[LINE_POST_END]"))
    soc_done = [n for n, ok in [("FB", fb_ok), ("IG", ig_ok), ("LINE", line_ok)] if ok]
    soc_miss = [n for n, ok in [("FB", fb_ok), ("IG", ig_ok), ("LINE", line_ok)] if not ok]
    sec_social = {
        "name": "四、FB / IG / LINE 社群貼文",
        "done": len(soc_done) == 3,
        "detail": (
            "FB / IG / LINE 三平台全數完成"
            if len(soc_done) == 3
            else (f"已完成：{'、'.join(soc_done)}；缺少：{'、'.join(soc_miss)}" if soc_done else "未產出或已關閉")
        ),
    }

    # 5. Visual Prompts (YT Thumb + 4 Carousel + Infographic ZH + Reels Caption = 7 cards)
    vis_checks = [
        ("YT 封面", 1 if extract_between_tags(visual_raw, "[YT_THUMB_START]", "[YT_THUMB_END]") else 0, 1),
        ("輪播圖 4 張", sum(1 for i in range(1, 5) if extract_between_tags(visual_raw, f"[CAROUSEL_{i}_START]", f"[CAROUSEL_{i}_END]")), 4),
        ("資訊圖表(中文)", 1 if extract_between_tags(visual_raw, "[INFOGRAPHIC_ZH_START]", "[INFOGRAPHIC_ZH_END]") else 0, 1),
        ("Reels 上架文案", 1 if extract_between_tags(visual_raw, "[REELS_CAPTION_START]", "[REELS_CAPTION_END]") else 0, 1),
    ]
    vis_total_done = sum(c for _, c, _ in vis_checks)
    vis_total_expected = sum(t for _, _, t in vis_checks)
    vis_missing = [f"{lbl}({c}/{t})" for lbl, c, t in vis_checks if c < t]
    sec_visual = {
        "name": "五、三大視覺生圖提示詞 ＋ Reels 上架文案",
        "done": vis_total_done == vis_total_expected,
        "detail": (
            f"{vis_total_expected}/{vis_total_expected} 張卡片全數完成（YT 封面 → 輪播 4 張 → 中文資訊圖表 → Reels 文案）"
            if vis_total_done == vis_total_expected
            else (f"完成 {vis_total_done}/{vis_total_expected} 張；未完成：{'、'.join(vis_missing)}" if vis_total_done > 0 else "未產出或已關閉")
        ),
    }

    # 6. Transcript (.txt & .srt) + SRT Quality Gate
    srt_audit = cfg.get("_srt_audit_final") or {}
    srt_note = srt_audit.get("summary_line") or "SRT 字幕已內嵌並同步存檔"
    sec_transcript = {
        "name": "六、全本順稿 (.txt) 與字幕 (.srt)",
        "done": bool((readable_txt or "").strip() and (srt_txt or "").strip()) and srt_audit.get("passed", True),
        "detail": f"順稿約 {len((readable_txt or '').strip())} 字｜{srt_note}",
    }

    warroom_sections = [sec_titles, sec_yt, sec_blog, sec_social, sec_visual, sec_transcript]
    completed_sections = [s["name"] for s in warroom_sections if s["done"]]
    incomplete_sections = [f"{s['name']}（{s['detail']}）" for s in warroom_sections if not s["done"]]

    # Uploads & Integrations status
    integrations = _get_integrations(cfg)
    blogger_cfg = integrations.get("blogger") or {}
    gh_cfg = integrations.get("github_archive") or {}

    if not blogger_cfg.get("enabled", False):
        blogger_status = {"enabled": False, "uploaded": False, "summary": "未啟用（config.json 中 integrations.blogger.enabled = false）"}
    elif blogger_result:
        mode_lbl = "草稿" if blogger_result.get("is_draft", True) else "已公開發布"
        url_part = f"｜連結：{blogger_result.get('post_url')}" if blogger_result.get("post_url") else ""
        blogger_status = {
            "enabled": True,
            "uploaded": True,
            "summary": f"✅ 已{blogger_result.get('action', '推送')}至「{blogger_result.get('blog_name', '')}」（{mode_lbl}，Post ID: {blogger_result.get('post_id', '')}）{url_part}",
            "detail": blogger_result,
        }
    else:
        blogger_status = {"enabled": True, "uploaded": False, "summary": "⚠️ 已啟用但未成功推送（請確認 .blogger_auth.json 授權或 Blog 正文是否已產生）"}

    if archived_path:
        push_note = "（已設 auto_push=true，待確認後推送 GitHub）" if gh_cfg.get("auto_push") else "（auto_push=false，僅本機歸檔未推送遠端）"
        github_status = {"enabled": True, "archived": True, "summary": f"✅ 已複製歸檔至 `{archived_path}` {push_note}"}
    elif gh_cfg.get("enabled", False):
        github_status = {"enabled": True, "archived": False, "summary": "⚠️ 已啟用但尚未複製歸檔"}
    else:
        github_status = {"enabled": False, "archived": False, "summary": "未啟用（config.json 中 integrations.github_archive.enabled = false）"}

    gd_cfg = integrations.get("google_drive") or {}
    if gd_cfg.get("enabled", False):
        gd_target = gd_cfg.get("local_sync_dir") or gd_cfg.get("folder_id") or "（尚未填寫目標資料夾）"
        gdrive_status = {"enabled": True, "summary": f"已啟用（目標：`{gd_target}`，交由 Agent 完成雲端硬碟同步並回報結果）"}
    else:
        gdrive_status = {"enabled": False, "summary": "未啟用（config.json 中 integrations.google_drive.enabled = false）"}

    uploads = {"blogger": blogger_status, "github_archive": github_status, "google_drive": gdrive_status}

    # Render Markdown report
    md_lines = [
        f"# 📦 任務成果報告：{stem}",
        "",
        "## 1. 📁 產出檔案存放位置",
        f"- **輸出資料夾**：`{files['out_dir']}`",
        f"- **校對字幕 (.srt)**：{'✅' if files['srt']['exists'] else '❌'} `{files['srt']['path']}`（{files['srt']['size_kb']} KB）",
        f"- **全本順稿 (.txt)**：{'✅' if files['txt']['exists'] else '❌'} `{files['txt']['path']}`（{files['txt']['size_kb']} KB）",
        f"- **全媒體戰情室 (.html)**：{'✅' if files['warroom_html']['exists'] else '❌'} `{files['warroom_html']['path']}`（{files['warroom_html']['size_kb']} KB）",
    ]
    if archived_path:
        md_lines.append(f"- **歸檔副本 (.html)**：✅ `{archived_path}`（{files['archived_html']['size_kb']} KB）")

    md_lines.extend([
        "",
        "## 2. ☁️ 上傳與整合同步狀態",
        f"- **Google Blogger**：{blogger_status['summary']}",
        f"- **GitHub 歸檔**：{github_status['summary']}",
        f"- **Google 雲端硬碟**：{gdrive_status['summary']}",
        "",
        f"## 3. 🧩 戰情室六大區塊完成度（{len(completed_sections)}/{len(warroom_sections)} 完成）",
    ])
    for s in warroom_sections:
        icon = "✅" if s["done"] else "⚠️"
        md_lines.append(f"- {icon} **{s['name']}**：{s['detail']}")

    if incomplete_sections:
        md_lines.extend([
            "",
            "### ⚠️ 尚未完成項目彙整",
            *[f"- {item}" for item in incomplete_sections],
        ])
    else:
        md_lines.extend(["", "✨ **戰情室六大區塊已全數完成！**"])

    return {
        "files": files,
        "uploads": uploads,
        "warroom_sections": warroom_sections,
        "completed_count": len(completed_sections),
        "total_sections": len(warroom_sections),
        "incomplete_sections": incomplete_sections,
        "report_markdown": "\n".join(md_lines) + "\n",
    }


def _validate_agent_creative(agent_creative: dict, strict_length: bool = True) -> None:
    """Validate Track A agent_creative.json before assembling the warroom HTML."""
    errors = []
    body_html = _normalize_blog_blockquotes((agent_creative.get("body_html") or "").strip())
    if not body_html:
        errors.append("缺少 body_html（Blog 正文）")
    else:
        plain_len = len(re.sub(r"<[^>]+>", "", body_html).strip())
        if strict_length and plain_len < 800:
            errors.append(f"Blog 正文純文字長度僅 {plain_len} 字，建議至少 800 字以上（深度專欄目標 2000~3500 字）")
        if "精華導讀" not in body_html:
            errors.append("Blog 缺少開頭『📌 本集 30 秒精華導讀』HTML 卡片")
        if body_html.count("<h2") < 2:
            errors.append("Blog 至少需有 2 個以上 <h2> 主題段落")
        if "<blockquote" not in body_html:
            errors.append("Blog 缺少核心金句 <blockquote>")

    seo = agent_creative.get("seo_data") or {}
    for k in ("seo_title", "meta_description", "slug", "labels"):
        if not seo.get(k):
            errors.append(f"seo_data 缺少欄位：{k}")

    yt_desc = (agent_creative.get("yt_desc_plain") or "").strip()
    for sec in ("【📌 本集精華簡介】", "【✨ 本集三大核心重點】", "【⏱️ 時間軸章節快速跳轉】"):
        if sec not in yt_desc:
            errors.append(f"yt_desc_plain 缺少必要區塊：{sec}")

    social_md = (agent_creative.get("social_md") or "").strip()
    for tag in ("[FB_POST_START]", "[IG_POST_START]", "[LINE_POST_START]"):
        if tag not in social_md:
            errors.append(f"social_md 缺少拆卡標籤：{tag}")

    visual_md = (agent_creative.get("visual_md") or "").strip()
    required_vis_tags = (
        ["[YT_THUMB_START]"]
        + [f"[CAROUSEL_{i}_START]" for i in range(1, 5)]
        + ["[INFOGRAPHIC_ZH_START]", "[REELS_CAPTION_START]"]
    )
    missing_vis = [t for t in required_vis_tags if t not in visual_md]
    if missing_vis:
        errors.append(f"visual_md 缺少拆卡標籤：{', '.join(missing_vis)}")

    if errors:
        raise ValueError("❌ Track A (agent_creative.json) 品質／格式防呆檢查未通過：\n- " + "\n- ".join(errors))


def run_assemble(
    stage1_state: dict,
    agent_creative: dict,
    cfg: dict,
    archive_name: str = "",
    skip_length_check: bool = False,
) -> dict:
    """Track A: Assemble warroom HTML & optional Blogger push from Agent-authored JSON."""
    _validate_agent_creative(agent_creative, strict_length=not skip_length_check)
    brand = _get_brand(cfg)
    integrations = _get_integrations(cfg)

    stem = stage1_state["stem"]
    out_dir = Path(stage1_state["out_dir"])
    meta_dir = out_dir / "_meta"
    meta_dir.mkdir(parents=True, exist_ok=True)

    readable_full_txt = stage1_state["readable_full_txt"]
    srt_path_file = Path(stage1_state["srt_path"])
    srt_raw_current = srt_path_file.read_text(encoding="utf-8", errors="replace") if srt_path_file.is_file() else stage1_state["srt_text"]
    parsed_cues_final, _, _, _, _ = parse_existing_text_or_srt(srt_raw_current, ext=".srt", preserve_multiline=True)
    fixed_cues_final, srt_audit_final = validate_and_fix_cues(parsed_cues_final)
    srt_text = render(fixed_cues_final, "srt")
    if srt_path_file.is_file():
        srt_path_file.write_text(srt_text, encoding="utf-8")
    cfg["_srt_audit_final"] = srt_audit_final
    print(f"🔎 [交付前 SRT 健檢] {srt_audit_final['summary_line']}", flush=True)
    job_yt_id = stage1_state.get("youtube_id") or ""
    if cfg.get("_blog_youtube_url"):
        m_yt = re.search(r"(?:v=|youtu\.be/|/embed/)([A-Za-z0-9_-]{11})", cfg["_blog_youtube_url"])
        if m_yt:
            job_yt_id = m_yt.group(1)

    best_title = (agent_creative.get("best_title") or stem).strip()
    series_key = (agent_creative.get("series_key") or "").strip()
    series_cfg = load_series_cta()

    brand_name = brand.get("brand_name") or "創作者專欄"
    default_cta_html = brand.get("default_cta_html") or (
        f"<h2>📌 喜歡今天的分享嗎？</h2>\n<p>歡迎持續關注 {brand_name}，一起探索更多精彩內容！</p>"
    )

    if series_key and series_key in series_cfg:
        info = series_cfg[series_key]
        cta_html = info.get("cta_html") or default_cta_html
        base_tags = list(info.get("base_tags") or [brand_name])
        series_prefix = info.get("series_prefix", "")
        detected_series_name = info.get("series_name", series_key)
    else:
        cta_html = (agent_creative.get("custom_cta_html") or "").strip() or default_cta_html
        base_tags = list(agent_creative.get("custom_tags") or [brand_name])
        series_prefix = ""
        detected_series_name = agent_creative.get("detected_series") or "預設品牌 CTA"

    seo_data = dict(agent_creative.get("seo_data") or {})
    merged_labels = list(dict.fromkeys(base_tags + (seo_data.get("labels") or [])))
    seo_data["labels"] = merged_labels
    raw_blog_t = (agent_creative.get("blog_title") or best_title).strip()
    final_post_title = _format_blog_post_title(raw_blog_t, series_prefix, cfg.get("_ep_number", ""))

    body_html = _normalize_blog_blockquotes((agent_creative.get("body_html") or "").strip())
    body_html = _linkify_blog_timestamps(body_html, job_yt_id)
    blog_html_final = ""
    if body_html:
        yt_iframe_html = (
            f'<iframe src="https://www.youtube.com/embed/{job_yt_id}" style="width: 100%; aspect-ratio: 16/9;" title="YouTube video player" frameborder="0" allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" allowfullscreen="allowfullscreen"></iframe>\n\n'
            if job_yt_id
            else ""
        )
        jsonld_script = _build_seo_geo_jsonld(
            post_title=final_post_title,
            seo_data=seo_data,
            author_name=brand.get("host_name") or brand.get("brand_name") or "",
            publisher_name=brand.get("blog_name") or brand.get("brand_name") or "",
            publisher_url=brand.get("blog_url") or "",
        )
        seo_data["jsonld_script"] = jsonld_script
        embed_jsonld = bool(_get_creative(cfg).get("blog_embed_jsonld", True))
        jsonld_tail = f"\n{jsonld_script}\n" if embed_jsonld else ""
        blog_html_final = f"{yt_iframe_html}{body_html}\n<hr>\n{cta_html}\n{jsonld_tail}"
        (meta_dir / "blog_post.html").write_text(blog_html_final, encoding="utf-8")
        (meta_dir / "blog_seo_meta.json").write_text(
            json.dumps({"post_title": final_post_title, "labels": merged_labels, "seo_data": seo_data}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    yt_desc_plain = strip_md_to_plain(agent_creative.get("yt_desc_plain") or "")
    yt_chapters_plain = (agent_creative.get("yt_chapters_plain") or "").strip()
    titles_only_raw = strip_md_to_plain(agent_creative.get("titles_only_raw") or "")
    titles_and_chapters_md = (
        f"[TITLES_START]\n{titles_only_raw}\n[TITLES_END]\n\n"
        f"[YT_DESC_START]\n{yt_desc_plain}\n[YT_DESC_END]"
    )

    publish_at_norm = _normalize_publish_at(cfg.get("_publish_at") or agent_creative.get("publish_at") or "")
    warroom_html = build_all_in_one_warroom_html(
        stem=stem,
        readable_txt=readable_full_txt,
        srt_txt=srt_text,
        mod_b_raw=titles_and_chapters_md,
        yt_desc_plain=yt_desc_plain,
        yt_chapters_plain=yt_chapters_plain,
        blog_title=final_post_title,
        blog_html=blog_html_final,
        seo_data=seo_data,
        social_raw=_ensure_fb_hashtag_blank_line(agent_creative.get("social_md") or ""),
        visual_raw=agent_creative.get("visual_md") or "",
        out_dir=str(out_dir),
        brand_name=brand_name,
        publish_at=publish_at_norm,
    )
    warroom_path = out_dir / f"{stem}_全媒體創作戰情室.html"
    warroom_path.write_text(warroom_html, encoding="utf-8")

    blogger_cfg = integrations.get("blogger") or {}
    blogger_result = None
    if blog_html_final and blogger_cfg.get("enabled", False):
        blogger_result = push_or_update_post_to_blogger(
            meta_dir=meta_dir,
            post_title=final_post_title,
            post_html=blog_html_final,
            post_labels=merged_labels,
            is_draft=bool(blogger_cfg.get("draft", True)),
        )

    archived_path = _archive_warroom_if_enabled(warroom_path, cfg, archive_name=archive_name)

    report = _build_completion_report(
        stem=stem,
        out_dir=out_dir,
        srt_path=Path(stage1_state["srt_path"]),
        txt_path=Path(stage1_state["txt_path"]),
        warroom_path=warroom_path,
        titles_only_raw=titles_only_raw,
        yt_desc_plain=yt_desc_plain,
        yt_chapters_plain=yt_chapters_plain,
        blog_html=blog_html_final,
        seo_data=seo_data,
        social_raw=_ensure_fb_hashtag_blank_line(agent_creative.get("social_md") or ""),
        visual_raw=agent_creative.get("visual_md") or "",
        readable_txt=readable_full_txt,
        srt_txt=srt_text,
        cfg=cfg,
        blogger_result=blogger_result,
        archived_path=archived_path,
    )
    report_path = meta_dir / "completion_report.md"
    report_path.write_text(report["report_markdown"], encoding="utf-8")

    print(f"🎉 [軌道 A：Agent 接手創作] 組裝完成！黃金三檔已儲存至：{out_dir}", flush=True)
    return {
        "stem": stem,
        "best_title": best_title,
        "detected_series": detected_series_name,
        "out_dir": str(out_dir),
        "srt_path": stage1_state["srt_path"],
        "txt_path": stage1_state["txt_path"],
        "warroom_path": str(warroom_path),
        "archived_path": archived_path,
        "blogger_post": blogger_result,
        "changed_count": stage1_state["changed_count"],
        "proofread_model": stage1_state["proofread_model"],
        "creative_model": "Agent (Track A)",
        "completion_report_path": str(report_path),
        "completion_report": report,
    }
