#!/usr/bin/env python3
"""Monitor a Xiaohongshu user profile and push new notes to a DingTalk bot.

Designed for GitHub Actions. State is persisted in state.json and committed
back to the repository so it survives between scheduled runs.
"""

import json
import os
import time
from datetime import datetime
from pathlib import Path

import requests
from playwright.sync_api import sync_playwright

STATE_FILE = Path(__file__).resolve().parent / "state.json"
CHECK_INTERVAL = 45 * 60  # strict 45-minute interval between real checks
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


def fetch_notes(cookie_string, user_id):
    """Visit the profile page and collect notes from the user_posted API."""
    notes = []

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
            try:
                payload = response.json()
                for item in payload.get("data", {}).get("items", []):
                    note_id = item.get("note_id")
                    if not note_id:
                        continue
                    notes.append({
                        "note_id": note_id,
                        "title": item.get("display_title") or "无标题",
                        "xsec_token": item.get("xsec_token", ""),
                    })
            except Exception as exc:
                log(f"WARN could not parse user_posted response: {exc}")

        page.on("response", on_response)

        try:
            page.goto(PROFILE_URL.format(user_id=user_id), wait_until="domcontentloaded", timeout=60000)
            page.wait_for_timeout(8000)
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(4000)
        except Exception as exc:
            log(f"WARN navigation issue: {exc}")
        finally:
            browser.close()

    # Deduplicate in case the API was captured more than once.
    unique = {}
    for note in notes:
        unique[note["note_id"]] = note
    return list(unique.values())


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


def push_dingtalk(webhook, text):
    payload = {
        "msgtype": "markdown",
        "markdown": {
            "title": "华莱士总部小红书更新提醒",
            "text": text,
        },
    }
    response = requests.post(webhook, json=payload, timeout=20)
    response.raise_for_status()
    result = response.json()
    if result.get("errcode") != 0:
        raise RuntimeError(f"DingTalk error: {result}")
    log("pushed message to DingTalk")


def main():
    cookie = os.environ.get("XHS_COOKIE", "").strip()
    user_id = os.environ.get("XHS_USER_ID", "").strip()
    webhook = os.environ.get("DINGTALK_WEBHOOK", "").strip()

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
    notes = fetch_notes(cookie, user_id)

    if not notes:
        push_dingtalk(webhook, "### 华莱士总部小红书更新提醒\n\n抓取失败：未读到笔记，可能是 Cookie 已过期，请更新 XHS_COOKIE。")
        raise SystemExit("no notes fetched; cookie likely expired")

    seen = set(state.get("seen_ids", []))
    fresh = [note for note in notes if note["note_id"] not in seen]

    if not state["initialized"]:
        state.update({"last_run": now, "seen_ids": [n["note_id"] for n in notes], "initialized": True})
        save_state(state)
        push_dingtalk(webhook, "### 华莱士总部小红书更新提醒\n\n监控已启动，后续检测到新笔记会自动推送。")
        log(f"initialized with {len(notes)} existing notes")
        return

    if fresh:
        push_dingtalk(webhook, build_message(fresh, user_id))
        log(f"found {len(fresh)} new note(s)")
    else:
        log("no new notes")

    state["last_run"] = now
    state["seen_ids"] = list({n["note_id"] for n in notes})[:100]
    save_state(state)


if __name__ == "__main__":
    main()
