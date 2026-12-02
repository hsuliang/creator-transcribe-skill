"""Optional Google Blogger REST v3 client with automatic OAuth token refresh and idempotent draft updates."""

from __future__ import annotations

import json
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

# Prefer IPv4 when connecting to Google APIs to avoid IPv6 timeout delays
_ORIG_GETADDRINFO = socket.getaddrinfo


def _ipv4_preferred_getaddrinfo(*args, **kwargs):
    res = _ORIG_GETADDRINFO(*args, **kwargs)
    ipv4 = [r for r in res if r[0] == socket.AF_INET]
    return ipv4 or res


socket.getaddrinfo = _ipv4_preferred_getaddrinfo

SKILL_ROOT = Path(__file__).resolve().parent.parent
AUTH_FILE = SKILL_ROOT / ".blogger_auth.json"


def load_blogger_auth() -> dict:
    if AUTH_FILE.is_file():
        try:
            data = json.loads(AUTH_FILE.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return {}


def save_blogger_auth(data: dict) -> None:
    AUTH_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def refresh_access_token_if_needed(auth_data: dict) -> str:
    refresh_tok = (auth_data.get("refresh_token") or "").strip()
    if not refresh_tok:
        return (auth_data.get("access_token") or "").strip()

    client_id = (auth_data.get("client_id") or "").strip()
    client_secret = (auth_data.get("client_secret") or "").strip()

    if client_id and client_secret:
        payload = urllib.parse.urlencode(
            {
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_tok,
                "grant_type": "refresh_token",
            }
        ).encode("utf-8")
        req = urllib.request.Request("https://oauth2.googleapis.com/token", data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=25) as resp:
            res = json.loads(resp.read().decode("utf-8"))
            new_acc = (res.get("access_token") or "").strip()
            if new_acc:
                auth_data["access_token"] = new_acc
                auth_data["updated_at"] = int(time.time())
                save_blogger_auth(auth_data)
                return new_acc
    return (auth_data.get("access_token") or "").strip()


def fetch_user_blogs(auth_data: dict) -> tuple[list[dict], str]:
    token = refresh_access_token_if_needed(auth_data)
    if not token:
        raise RuntimeError("Blogger 授權缺少 access_token 與 refresh_token。")

    url = "https://www.googleapis.com/blogger/v3/users/self/blogs"
    for attempt in range(2):
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
        try:
            with urllib.request.urlopen(req, timeout=25) as resp:
                data = json.loads(resp.read().decode("utf-8"))
                return data.get("items") or [], token
        except urllib.error.HTTPError as err:
            if err.code == 401 and attempt == 0 and auth_data.get("refresh_token"):
                token = refresh_access_token_if_needed(auth_data)
                continue
            raise
    return [], token


def push_or_update_post_to_blogger(
    meta_dir: Path,
    post_title: str,
    post_html: str,
    post_labels: list[str],
    is_draft: bool = True,
) -> dict | None:
    """Push new post/draft to Blogger, or PUT-update existing post_id if already pushed."""
    auth_data = load_blogger_auth()
    if not auth_data.get("access_token") and not auth_data.get("refresh_token"):
        print("⚠️ 尚未設定 .blogger_auth.json，略過自動推送 Blogger。", flush=True)
        return None

    try:
        blogs, valid_token = fetch_user_blogs(auth_data)
    except Exception as exc:
        print(f"⚠️ Blogger 授權驗證失敗，略過推送（{exc}）。", flush=True)
        return None

    if not blogs:
        print("⚠️ 此 Google 帳號名下找不到任何 Blogger 網誌，略過推送。", flush=True)
        return None

    selected_id = str(auth_data.get("selected_blog_id") or blogs[0]["id"])
    target_blog = next((b for b in blogs if str(b["id"]) == selected_id), blogs[0])
    blog_id = str(target_blog["id"])
    blog_name = target_blog.get("name", "")

    meta_file = meta_dir / "blogger_post_meta.json"
    existing_post_id = ""
    if meta_file.is_file():
        try:
            m = json.loads(meta_file.read_text(encoding="utf-8"))
            if str(m.get("blog_id")) == blog_id and m.get("post_id"):
                existing_post_id = str(m["post_id"])
        except Exception:
            pass

    post_payload = {
        "kind": "blogger#post",
        "blog": {"id": blog_id},
        "title": post_title,
        "content": post_html,
        "labels": (post_labels or [])[:15],
    }
    headers = {
        "Authorization": f"Bearer {valid_token}",
        "Content-Type": "application/json; charset=utf-8",
    }

    action_verb = "新建"
    post_res = None
    if existing_post_id:
        update_url = f"https://www.googleapis.com/blogger/v3/blogs/{blog_id}/posts/{existing_post_id}"
        post_payload["id"] = existing_post_id
        req_up = urllib.request.Request(
            update_url,
            data=json.dumps(post_payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="PUT",
        )
        try:
            with urllib.request.urlopen(req_up, timeout=30) as resp:
                post_res = json.loads(resp.read().decode("utf-8"))
                action_verb = "更新"
        except urllib.error.HTTPError as he_up:
            if he_up.code == 404:
                existing_post_id = ""
                post_payload.pop("id", None)
            else:
                raise

    if not existing_post_id:
        post_url = f'https://www.googleapis.com/blogger/v3/blogs/{blog_id}/posts?isDraft={"true" if is_draft else "false"}'
        req_post = urllib.request.Request(
            post_url,
            data=json.dumps(post_payload, ensure_ascii=False).encode("utf-8"),
            headers=headers,
            method="POST",
        )
        with urllib.request.urlopen(req_post, timeout=30) as resp:
            post_res = json.loads(resp.read().decode("utf-8"))

    post_id = str((post_res or {}).get("id") or "")
    post_url_out = (post_res or {}).get("url") or ""
    status_label = "草稿" if is_draft else "已發布"
    result_info = {
        "blog_id": blog_id,
        "blog_name": blog_name,
        "post_id": post_id,
        "post_url": post_url_out,
        "is_draft": is_draft,
        "action": action_verb,
    }
    meta_file.write_text(json.dumps(result_info, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"📝 Blogger {action_verb}{status_label}成功！網誌：{blog_name}（Post ID: {post_id}）", flush=True)
    return result_info


def login_with_browser() -> None:
    """Run local Desktop OAuth flow using client_id/client_secret in .blogger_auth.json."""
    import http.server
    import webbrowser

    auth_data = load_blogger_auth()
    client_id = (auth_data.get("client_id") or "").strip()
    client_secret = (auth_data.get("client_secret") or "").strip()
    if not client_id or not client_secret or "YOUR_GOOGLE_OAUTH" in client_id:
        raise RuntimeError(
            "請先將 .blogger_auth.example.json 複製為 .blogger_auth.json，並填入你的 Google OAuth client_id 與 client_secret。"
        )

    code_box: list[str] = []

    class CallbackHandler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            qs = urllib.parse.parse_qs(parsed.query)
            if "code" in qs:
                code_box.append(qs["code"][0])
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("✅ Google Blogger 授權成功！可以關閉此視窗回到終端機。".encode("utf-8"))
            else:
                self.send_response(400)
                self.end_headers()

        def log_message(self, format, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), CallbackHandler)
    port = server.server_address[1]
    redirect_uri = f"http://127.0.0.1:{port}"
    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(
        {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "response_type": "code",
            "scope": "https://www.googleapis.com/auth/blogger",
            "access_type": "offline",
            "prompt": "consent",
        }
    )
    print(f"🌐 正在開啟瀏覽器進行 Google Blogger 授權...\n若瀏覽器未自動開啟，請點此連結：\n{auth_url}", flush=True)
    webbrowser.open(auth_url)
    while not code_box:
        server.handle_request()
    server.server_close()

    token_payload = urllib.parse.urlencode(
        {
            "code": code_box[0],
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "grant_type": "authorization_code",
        }
    ).encode("utf-8")
    req = urllib.request.Request("https://oauth2.googleapis.com/token", data=token_payload, method="POST")
    with urllib.request.urlopen(req, timeout=25) as resp:
        tok_res = json.loads(resp.read().decode("utf-8"))

    auth_data["access_token"] = (tok_res.get("access_token") or "").strip()
    if tok_res.get("refresh_token"):
        auth_data["refresh_token"] = tok_res["refresh_token"].strip()
    auth_data["updated_at"] = int(time.time())
    save_blogger_auth(auth_data)
    blogs, _ = fetch_user_blogs(auth_data)
    print("✅ 授權更新完成！已連結網誌：", [(b.get("id"), b.get("name")) for b in blogs], flush=True)


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser(description="Google Blogger OAuth 授權工具（選配）")
    p.add_argument("--login", action="store_true", help="開啟瀏覽器重新授權 Google Blogger")
    args = p.parse_args()
    if args.login:
        login_with_browser()
