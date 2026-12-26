import json
import os
import re
import time
from calendar import timegm
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import quote

import feedparser
import httpx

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


def _translate_batch_to_korean(items: list[dict[str, Any]]) -> dict[str, tuple[str, str]]:
    """서브레딧 내 미번역 글들을 1회 호출로 묶어 번역해 속도와 RPM을 모두 최적화합니다."""
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or not items:
        return {}

    from google import genai

    client = genai.Client(api_key=api_key)
    payload_lines = [
        f'{{"id": {json.dumps(it["id"])}, "title": {json.dumps(it["title_orig"], ensure_ascii=False)}, "body": {json.dumps((it["body_orig"] or "")[:800], ensure_ascii=False)}}}'
        for it in items
    ]
    prompt = (
        "다음 레딧(Reddit) 게시글 목록의 제목(title)과 본문(body)을 자연스러운 한국어로 번역해 주세요.\n"
        "반드시 아래 JSON 배열 형식으로만 답하세요:\n"
        '[{"id": "...", "title_ko": "한국어 제목", "body_ko": "한국어 본문(없으면 빈 문자열)"}]\n\n'
        "[\n" + ",\n".join(payload_lines) + "\n]"
    )

    for model_name in ("gemini-3.1-flash-lite", "gemini-3.5-flash-lite"):
        try:
            gemini_throttle(7.5)
            resp = client.models.generate_content(model=model_name, contents=prompt)
            raw = (resp.text or "").strip()
            m = re.search(r"\[.*\]", raw, re.S)
            if not m:
                continue
            arr = json.loads(m.group(0))
            out: dict[str, tuple[str, str]] = {}
            for row in arr:
                rid = row.get("id")
                t_ko = (row.get("title_ko") or "").strip()
                b_ko = (row.get("body_ko") or "").strip()
                if rid and t_ko:
                    out[rid] = (t_ko, b_ko)
            if out:
                return out
        except Exception:
            time.sleep(1.5)
    return {}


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
            "images": imgs,
        })
        if len(items) >= limit:
            break
    return items


def _fetch_subreddit_gnews_rss(client: httpx.Client, sub: str, limit: int) -> list[dict[str, Any]]:
    """Reddit/아카이브 서버가 차단·장애일 때도 100% 안정적으로 동작하는 Google News site:reddit.com RSS."""
    q = quote(f"site:reddit.com/r/{sub} when:3d")
    url = f"https://news.google.com/rss/search?q={q}&hl=en-US&gl=US&ceid=US:en"
    resp = client.get(url)
    resp.raise_for_status()
    feed = feedparser.parse(resp.content)
    items = []
    seen_titles: set[str] = set()
    for entry in feed.entries:
        raw_title = (entry.get("title") or "").strip()
        title = re.sub(r"\s*-\s*Reddit$", "", raw_title, flags=re.I).strip()
        if not title or title.lower() in seen_titles:
            continue
        seen_titles.add(title.lower())
        link = entry.get("link", "")
        t_str = ""
        if entry.get("published_parsed"):
            ts = timegm(entry.published_parsed)
            t_str = datetime.fromtimestamp(ts, tz=KST).strftime("%Y-%m-%d %H:%M")
        items.append({
            "id": make_post_id(f"reddit_{sub}", title),
            "title_orig": title,
            "body_orig": "",
            "url": link,
            "author": f"r/{sub}",
            "time": t_str,
            "likes": None,
            "comments": None,
            "images": [],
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
                ("gnews_rss", _fetch_subreddit_gnews_rss),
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

            to_translate = [it for it in raw_items if it["id"] not in trans_cache]
            translated_map = _translate_batch_to_korean(to_translate) if to_translate else {}

            built = []
            for item in raw_items:
                pid = item["id"]
                if pid in trans_cache:
                    t_ko = trans_cache[pid]["title"]
                    b_ko = trans_cache[pid]["content"]
                    translated = True
                elif pid in translated_map:
                    t_ko, b_ko = translated_map[pid]
                    translated = True
                else:
                    t_ko = item["title_orig"]
                    b_ko = item["body_orig"]
                    translated = False

                if "[원문 제목]" in b_ko:
                    full_content = b_ko
                elif b_ko:
                    full_content = f"{b_ko}\n\n---\n[원문 제목] {item['title_orig']}"
                else:
                    full_content = f"[원문 제목] {item['title_orig']}\n\n상단의 '원본 글 열기'를 눌러 레딧 원문과 댓글을 확인하세요."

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
