import json
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

import feedparser
import httpx
from bs4 import BeautifulSoup

from collectors.common import (
    DATA_DIR,
    clean_text,
    gemini_throttle,
    load_previous_posts,
    make_post_id,
    merge_posts,
    now_kst_str,
    save_json,
)

KST = timezone(timedelta(hours=9))

REDDIT_HEADERS = {
    "User-Agent": "windows:myown-dashboard:v1.0 (by /u/mirage13hy)",
}

# 미국·세계 실제 사회 이슈 + 트렌드 + AI/테크 중심 서브레딧
SUBREDDITS = [
    ("OutOfTheLoop", "r/OutOfTheLoop", "미국·글로벌 트렌드", 5),
    ("news", "r/news", "미국 사회·이슈", 5),
    ("worldnews", "r/worldnews", "세계 주요 이슈", 5),
    ("technology", "r/technology", "AI·테크", 5),
    ("LocalLLaMA", "r/LocalLLaMA", "AI·테크", 5),
    ("artificial", "r/artificial", "AI·테크", 4),
]


def _load_translation_cache() -> dict[str, dict[str, str]]:
    cache: dict[str, dict[str, str]] = {}
    path = DATA_DIR / "reddit.json"
    if not path.exists():
        return cache
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        for p in old.get("posts", []):
            if p.get("id") and p.get("translated"):
                cache[p["id"]] = {
                    "title": p.get("title", ""),
                    "content": p.get("content", ""),
                }
    except Exception:
        pass
    return cache


def _translate_to_korean(title: str, body: str) -> tuple[str, str, bool]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        return title, body, False

    from google import genai

    client = genai.Client(api_key=api_key)
    snippet = body[:2500] if body else "(본문 없음 — 링크 게시물)"
    prompt = (
        "다음 레딧(Reddit) 게시글의 제목과 본문을 자연스러운 한국어로 번역해 주세요.\n"
        "반드시 아래 JSON 형식으로만 답하세요:\n"
        '{"title_ko": "한국어 제목", "body_ko": "한국어 본문"}\n\n'
        f"원문 제목: {title}\n"
        f"원문 본문:\n{snippet}"
    )

    for model_name in ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
        try:
            gemini_throttle(7.5)
            resp = client.models.generate_content(model=model_name, contents=prompt)
            raw = (resp.text or "").strip()
            m = re.search(r"\{.*\}", raw, re.S)
            if m:
                parsed = json.loads(m.group(0))
                t_ko = (parsed.get("title_ko") or "").strip()
                b_ko = (parsed.get("body_ko") or "").strip()
                if t_ko:
                    return t_ko, b_ko or body, True
        except Exception:
            time.sleep(1.0)
            continue

    return title, body, False


def _buzz_score(item: dict[str, Any]) -> int:
    score = int(item.get("score") or 0)
    cmts = int(item.get("num_comments") or 0)
    return score + cmts * 2


def _fetch_subreddit_arctic(client: httpx.Client, sub: str, limit: int) -> list[dict[str, Any]]:
    now_ts = int(time.time())
    after = now_ts - 86400 * 2
    before = now_ts - 3600 * 2
    url = f"https://arctic-shift.photon-reddit.com/api/posts/search?subreddit={sub}&after={after}&before={before}&limit=100"
    resp = client.get(url)
    resp.raise_for_status()
    rows = resp.json().get("data", [])
    # 1~2일 이내 글 중 추천수 + 댓글수*2 화제성 순 정렬
    rows = sorted(rows, key=_buzz_score, reverse=True)

    items = []
    for d in rows:
        if d.get("over_18") or d.get("removed_by_category"):
            continue
        title = (d.get("title") or "").strip()
        if not title:
            continue
        permalink = f"https://www.reddit.com{d.get('permalink', '')}"
        selftext = clean_text(d.get("selftext") or "")
        if selftext in ("[removed]", "[deleted]"):
            selftext = ""
        ext_url = d.get("url") or ""
        if not selftext and ext_url and "reddit.com" not in ext_url:
            selftext = f"원문 링크: {ext_url}"
        created_utc = d.get("created_utc")
        t_str = (
            datetime.fromtimestamp(created_utc, tz=KST).strftime("%Y-%m-%d %H:%M")
            if created_utc
            else ""
        )
        imgs = []
        if any(ext_url.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
            imgs.append(ext_url)
        items.append({
            "id": make_post_id(f"reddit_{sub}", permalink),
            "title_orig": title,
            "body_orig": selftext,
            "url": permalink,
            "author": d.get("author", ""),
            "time": t_str,
            "likes": int(d.get("score") or 0),
            "comments": int(d.get("num_comments") or 0),
            "buzz": _buzz_score(d),
            "images": imgs,
        })
        if len(items) >= limit:
            break
    return items


def _fetch_subreddit_pullpush(client: httpx.Client, sub: str, limit: int) -> list[dict[str, Any]]:
    now_ts = int(time.time())
    after = now_ts - 86400 * 3
    url = f"https://api.pullpush.io/reddit/search/submission/?subreddit={sub}&after={after}&sort=desc&sort_type=score&size=50"
    resp = client.get(url)
    resp.raise_for_status()
    rows = resp.json().get("data", [])
    rows = sorted(rows, key=_buzz_score, reverse=True)

    items = []
    for d in rows:
        if d.get("over_18") or d.get("removed_by_category"):
            continue
        title = (d.get("title") or "").strip()
        if not title:
            continue
        permalink = f"https://www.reddit.com{d.get('permalink', '')}"
        selftext = clean_text(d.get("selftext") or "")
        if selftext in ("[removed]", "[deleted]"):
            selftext = ""
        ext_url = d.get("url") or ""
        if not selftext and ext_url and "reddit.com" not in ext_url:
            selftext = f"원문 링크: {ext_url}"
        created_utc = d.get("created_utc")
        t_str = (
            datetime.fromtimestamp(created_utc, tz=KST).strftime("%Y-%m-%d %H:%M")
            if created_utc
            else ""
        )
        imgs = []
        if any(ext_url.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
            imgs.append(ext_url)
        items.append({
            "id": make_post_id(f"reddit_{sub}", permalink),
            "title_orig": title,
            "body_orig": selftext,
            "url": permalink,
            "author": d.get("author", ""),
            "time": t_str,
            "likes": int(d.get("score") or 0),
            "comments": int(d.get("num_comments") or 0),
            "buzz": _buzz_score(d),
            "images": imgs,
        })
        if len(items) >= limit:
            break
    return items


def _fetch_subreddit_json(client: httpx.Client, sub: str, limit: int) -> list[dict[str, Any]]:
    url = f"https://old.reddit.com/r/{sub}/top.json?t=day&limit={limit + 6}"
    resp = client.get(url)
    resp.raise_for_status()
    data = resp.json()
    children = data.get("data", {}).get("children", [])
    items = []
    for ch in children:
        d = ch.get("data", {})
        if d.get("stickied") or d.get("over_18"):
            continue
        title = (d.get("title") or "").strip()
        if not title:
            continue
        permalink = f"https://www.reddit.com{d.get('permalink', '')}"
        selftext = clean_text(d.get("selftext") or "")
        ext_url = d.get("url_overridden_by_dest") or ""
        if not selftext and ext_url and "reddit.com" not in ext_url:
            selftext = f"원문 링크: {ext_url}"
        created_utc = d.get("created_utc")
        t_str = (
            datetime.fromtimestamp(created_utc, tz=KST).strftime("%Y-%m-%d %H:%M")
            if created_utc
            else ""
        )
        imgs = []
        thumb = d.get("url") or ""
        if any(thumb.lower().endswith(ext) for ext in (".jpg", ".jpeg", ".png", ".webp")):
            imgs.append(thumb)
        items.append({
            "id": make_post_id(f"reddit_{sub}", permalink),
            "title_orig": title,
            "body_orig": selftext,
            "url": permalink,
            "author": d.get("author", ""),
            "time": t_str,
            "likes": int(d.get("score") or 0),
            "comments": int(d.get("num_comments") or 0),
            "buzz": _buzz_score(d),
            "images": imgs,
        })
        if len(items) >= limit:
            break
    return items


def run() -> dict[str, Any]:
    trans_cache = _load_translation_cache()
    prev_by_source = load_previous_posts("reddit.json")
    by_sub: list[list[dict[str, Any]]] = []
    source_status: dict[str, str] = {}

    with httpx.Client(headers=REDDIT_HEADERS, timeout=12.0, follow_redirects=True) as client:
        for sub, label, category, limit in SUBREDDITS:
            raw_items: list[dict[str, Any]] = []
            mode = ""
            last_exc: Exception | None = None
            for m_name, fn in (
                ("arctic", _fetch_subreddit_arctic),
                ("pullpush", _fetch_subreddit_pullpush),
                ("json", _fetch_subreddit_json),
            ):
                try:
                    raw_items = fn(client, sub, limit)
                    if raw_items:
                        mode = m_name
                        break
                except Exception as exc:
                    last_exc = exc

            if not raw_items:
                cached = prev_by_source.get(label, [])
                if cached:
                    by_sub.append(cached)
                    source_status[label] = f"cached ({len(cached)}, {type(last_exc).__name__ if last_exc else 'empty'})"
                else:
                    source_status[label] = f"error: {type(last_exc).__name__ if last_exc else 'empty'}"
                continue

            built = []
            for item in raw_items:
                pid = item["id"]
                if pid in trans_cache:
                    t_ko = trans_cache[pid]["title"]
                    b_ko = trans_cache[pid]["content"]
                    translated = True
                else:
                    t_ko, b_ko, translated = _translate_to_korean(item["title_orig"], item["body_orig"])
                    if translated:
                        time.sleep(0.4)

                # 캐시된 번역에 이미 원문 제목이 포함되어 있으면 중복 방지
                if "[원문 제목]" in b_ko:
                    full_content = b_ko
                elif b_ko:
                    full_content = f"{b_ko}\n\n---\n[원문 제목] {item['title_orig']}"
                else:
                    full_content = f"[원문 제목] {item['title_orig']}"

                built.append({
                    "id": pid,
                    "source": label,
                    "category": category,
                    "title": t_ko,
                    "url": item["url"],
                    "author": item["author"],
                    "time": item["time"],
                    "likes": item["likes"],
                    "comments": item["comments"],
                    "content": full_content,
                    "images": item["images"],
                    "translated": translated,
                })
            by_sub.append(built)
            source_status[label] = f"ok ({len(built)}, {mode})"
            time.sleep(0.5)

    # 각 서브레딧의 화제성 상위 글이 골고루 보이도록 교차 배치 + 기존 15일치 누적 유지
    interleaved: list[dict[str, Any]] = []
    max_len = max((len(lst) for lst in by_sub), default=0)
    for idx in range(max_len):
        for lst in by_sub:
            if idx < len(lst):
                interleaved.append(lst[idx])

    merged = merge_posts(interleaved, prev_by_source, max_total=350)
    payload = {
        "updated_at": now_kst_str(),
        "source_status": source_status,
        "posts": merged,
    }
    save_json("reddit.json", payload)
    return payload
