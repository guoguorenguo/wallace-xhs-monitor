#!/usr/bin/env python3
"""Monitor a Xiaohongshu user profile and push new notes to a DingTalk bot.

Designed for GitHub Actions. State is persisted in state.json and committed
back to the repository so it survives between scheduled runs.
"""

import base64
import hashlib
import hmac
import json
import os
import re
import time
import urllib.parse
from datetime import datetime
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

STATE_FILE = Path(__file__).resolve().parent / "state.json"
CHECK_INTERVAL = 30 * 60  # strict 30-minute interval between real checks
EARLY_TOLERANCE = 60     # tolerate firing up to 1 minute early (cron drift)
PROFILE_URL = "https://www.xiaohongshu.com/user/profile/{user_id}"


def log(message):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def load_state():
    if not STATE_FILE.exists():
        return {"last_run": 0, "seen_ids": [], "initialized": False}
    try:
        with STATE_FILE.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (json.JSONDecodeError, OSError):
        return {"last_run": 0, "seen_ids": [], "initialized": False}


def save_state(state):
    with STATE_FILE.open("w", encoding="utf-8") as fh:
        json.dump(state, fh, ensure_ascii=False, indent=2)


def parse_cookie(cookie_string):
    cookies = []
    for segment in cookie_string.split(";"):
        segment = segment.strip()
        if "=" not in segment:
            continue
        name, value = segment.split("=", 1)
        cookies.append({
            "name": name.strip(),
            "value": value.strip(),
            "domain": ".xiaohongshu.com",
            "path": "/",
        })
    return cookies


def describe_payload(payload):
    """Summarize an API response shape without dumping sensitive content."""
    if not isinstance(payload, dict):
        return f"non-dict response: {str(payload)[:120]}"
    data = payload.get("data")
    info = {
        "top_keys": list(payload.keys())[:10],
        "success": payload.get("success"),
        "msg": str(payload.get("msg", ""))[:80],
    }
    if isinstance(data, dict):
        info["data_keys"] = list(data.keys())[:10]
        notes = data.get("notes") if isinstance(data.get("notes"), list) else None
        items = data.get("items") if isinstance(data.get("items"), list) else None
        record_list = notes if notes is not None else items
        info["notes_count"] = len(notes) if notes is not None else "no-notes-field"
        info["items_count"] = len(items) if items is not None else "no-items-field"
        if record_list and isinstance(record_list[0], dict):
            first = record_list[0]
            info["first_record_keys"] = list(first.keys())[:12]
            card = first.get("note_card")
            if isinstance(card, dict):
                info["note_card_keys"] = list(card.keys())[:12]
    else:
        info["data_type"] = type(data).__name__
    return info


def extract_note_records(payload):
    """Read notes from either data.notes or data.items across API variants."""
    if not isinstance(payload, dict):
        return []
    data = payload.get("data")
    if not isinstance(data, dict):
        return []
    records = data.get("notes")
    if not isinstance(records, list):
        records = data.get("items")
    return records if isinstance(records, list) else []


def record_to_note(record):
    """Normalize a note record into {note_id, title, xsec_token}."""
    if not isinstance(record, dict):
        return None
    card = record.get("note_card") if isinstance(record.get("note_card"), dict) else {}
    note_id = record.get("note_id") or card.get("note_id") or record.get("id")
    if not note_id:
        return None
    title = (
        record.get("display_title")
        or card.get("display_title")
        or record.get("title")
        or card.get("title")
        or "无标题"
    )
    token = record.get("xsec_token") or card.get("xsec_token") or ""
    return {"note_id": str(note_id), "title": str(title), "xsec_token": token}


def fetch_notes(cookie_string, user_id, profile_url=None):
    """Visit the profile page and collect notes from the user_posted API.

    Falls back to scraping note cards from the DOM when the API returns no
    items. Returns (notes, diagnostics) so failures are actionable.
    """
    notes = []
    diagnostics = {"api_calls": 0, "api_success": 0, "api_responses": [], "dom_notes": 0}

    target_url = profile_url or PROFILE_URL.format(user_id=user_id)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, args=["--no-sandbox"])
        context = browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
            ),
            viewport={"width": 1440, "height": 900},
        )
        context.add_cookies(parse_cookie(cookie_string))
        page = context.new_page()

        def on_response(response):
            if "/api/sns/web/v1/user_posted" not in response.url:
                return
            diagnostics["api_calls"] += 1
            try:
                payload = response.json()
                diagnostics["api_responses"].append({
                    "status": response.status,
                    "shape": describe_payload(payload),
                })
                if response.status != 200:
                    return
                records = extract_note_records(payload)
                if records:
                    diagnostics["api_success"] += 1
                for record in records:
                    note = record_to_note(record)
                    if note:
                        notes.append(note)
            except Exception as exc:
                diagnostics["api_responses"].append({"parse_error": str(exc)[:120]})

        page.on("response", on_response)

        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(8000)
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(3000)
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(3000)

            diagnostics["final_url"] = page.url[:180]
            diagnostics["page_title"] = page.title()[:80]
            if page.locator("text=登录").count():
                diagnostics["login_prompt_visible"] = True

            # DOM fallback: note cards link to /explore/<id> or /discovery/item/<id>
            if not notes:
                hrefs = page.eval_on_selector_all(
                    "a[href*='/explore/'], a[href*='/discovery/item/']",
                    "els => els.map(e => e.getAttribute('href')).filter(Boolean)",
                )
                for href in hrefs:
                    match = re.search(r"/(?:explore|discovery/item)/([0-9a-f]{24})", href)
                    if not match:
                        continue
                    token_match = re.search(r"xsec_token=([^&]+)", href)
                    notes.append({
                        "note_id": match.group(1),
                        "title": "无标题",
                        "xsec_token": token_match.group(1) if token_match else "",
                    })
                diagnostics["dom_notes"] = len(notes)
        except Exception as exc:
            diagnostics["navigation_error"] = str(exc)[:200]
        finally:
            browser.close()

    unique = {}
    for note in notes:
        unique[note["note_id"]] = note
    result = list(unique.values())
    diagnostics["note_count"] = len(result)
    diagnostics["sample_titles"] = [n["title"][:30] for n in result[:3]]
    return result, diagnostics


def note_url(note):
    url = f"https://www.xiaohongshu.com/explore/{note['note_id']}"
    if note.get("xsec_token"):
        url += f"?xsec_token={note['xsec_token']}&xsec_source=pc_user"
    return url


def build_message(notes, user_id):
    lines = ["### 华莱士总部小红书更新提醒", ""]
    for note in notes[:8]:
        lines.append(f"- [{note['title']}]({note_url(note)})")
    if len(notes) > 8:
        lines.append(f"- 另有 {len(notes) - 8} 条更新")
    lines.extend([
        "",
        f"主页：{PROFILE_URL.format(user_id=user_id)}",
        f"检测时间：{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
    ])
    return "\n".join(lines)


def build_signed_webhook(webhook, secret):
    """Append timestamp+sign to a DingTalk webhook when '加签' security is used."""
    if not secret:
        return webhook
    timestamp = str(round(time.time() * 1000))
    string_to_sign = f"{timestamp}\n{secret}"
    hmac_code = hmac.new(secret.encode("utf-8"), string_to_sign.encode("utf-8"), digestmod=hashlib.sha256).digest()
    sign = urllib.parse.quote_plus(base64.b64encode(hmac_code).decode("utf-8"))
    separator = "&" if "?" in webhook else "?"
    return f"{webhook}{separator}timestamp={timestamp}&sign={sign}"


def push_dingtalk(webhook, text, secret=""):
    payload = {
        "msgtype": "markdown",
        "markdown": {
            "title": "华莱士总部小红书更新提醒",
            "text": text,
        },
    }
    target = build_signed_webhook(webhook, secret)
    response = requests.post(target, json=payload, timeout=20)
    response.raise_for_status()
    result = response.json()
    if result.get("errcode") != 0:
        raise RuntimeError(f"DingTalk error: {result}")
    log("pushed message to DingTalk")


def main():
    cookie = os.environ.get("XHS_COOKIE", "").strip()
    user_id = os.environ.get("XHS_USER_ID", "").strip()
    webhook = os.environ.get("DINGTALK_WEBHOOK", "").strip()
    secret = os.environ.get("DINGTALK_SECRET", "").strip()
    profile_url = os.environ.get("XHS_PROFILE_URL", "").strip()

    missing = [name for name, value in (
        ("XHS_COOKIE", cookie), ("XHS_USER_ID", user_id), ("DINGTALK_WEBHOOK", webhook)
    ) if not value]
    if missing:
        raise SystemExit(f"Missing required secrets: {', '.join(missing)}")

    state = load_state()
    now = time.time()

    elapsed = now - state.get("last_run", 0)
    if state["initialized"] and elapsed < CHECK_INTERVAL - EARLY_TOLERANCE:
        log(f"skipped, only {int(elapsed)}s since last real check")
        return

    log("starting Xiaohongshu check")
    notes, diag = fetch_notes(cookie, user_id, profile_url)
    log(f"diagnostics: {diag}")

    if not notes:
        if diag.get("login_prompt_visible"):
            reason = "Cookie 已失效，请更新 XHS_COOKIE。"
        elif diag.get("api_calls", 0) == 0:
            reason = "未捕获到笔记接口，可能是账号 ID 不正确或页面结构变化，建议配置 XHS_PROFILE_URL。"
        else:
            reason = f"接口已请求但未返回笔记，诊断：{diag}"
        push_dingtalk(webhook, f"### 华莱士总部小红书更新提醒\n\n抓取失败：{reason}", secret)
        raise SystemExit(f"no notes fetched; {reason}")

    seen = set(state.get("seen_ids", []))
    fresh = [note for note in notes if note["note_id"] not in seen]

    if not state["initialized"]:
        state.update({"last_run": now, "seen_ids": [n["note_id"] for n in notes], "initialized": True})
        save_state(state)
        push_dingtalk(webhook, "### 华莱士总部小红书更新提醒\n\n监控已启动，后续检测到新笔记会自动推送。", secret)
        log(f"initialized with {len(notes)} existing notes")
        return

    if fresh:
        push_dingtalk(webhook, build_message(fresh, user_id), secret)
        log(f"found {len(fresh)} new note(s)")
    else:
        log("no new notes")

    state["last_run"] = now
    state["seen_ids"] = list({n["note_id"] for n in notes})[:100]
    save_state(state)


if __name__ == "__main__":
    main()
