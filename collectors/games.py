import time
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from collectors.common import (
    is_noise_post,
    load_previous_posts,
    make_client,
    make_post_id,
    merge_posts,
    now_kst_str,
    save_json,
)
from collectors.community_hot import _fetch_detail_with_time
from collectors.telemetry import CollectorHealthTracker, fetch_gnews_rss


def _classify_game_post(title: str, default_cat: str) -> str:
    t = title.lower()
    if any(k in t for k in ("공략", "팁", "가이드", "빌드", "설정", "세팅", "추천", "평가", "리뷰", "메타")):
        return "팁·리뷰"
    if any(k in t for k in ("ps5", "ps4", "플스", "플레이스테이션", "psn", "소니", "듀얼센스")):
        return "PlayStation"
    if any(k in t for k in ("스팀", "steam", "pc", "에픽", "gog")):
        return "PC·스팀"
    return default_cat


def _scrape_ruliweb(client, url: str, source_name: str, default_cat: str, limit: int = 12) -> list[dict[str, Any]]:
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("tr.table_body:not(.notice)"):
        a = row.select_one("a.deco")
        if not a:
            continue
        title = a.get_text(strip=True)
        if not title or is_noise_post(title):
            continue
        href = urljoin(url, a.get("href", ""))
        writer_el = row.select_one("td.writer")
        time_el = row.select_one("td.time")
        rec_el = row.select_one("td.recomd")
        author = writer_el.get_text(strip=True) if writer_el else ""
        t_str = time_el.get_text(strip=True) if time_el else ""
        likes = rec_el.get_text(strip=True) if rec_el else ""

        content, imgs, detail_t = _fetch_detail_with_time(client, href, ["div.view_content", "article.view_content"])
        posts.append({
            "id": make_post_id("ruli", href),
            "source": source_name,
            "category": _classify_game_post(title, default_cat),
            "title": title,
            "url": href,
            "author": author,
            "time": t_str or detail_t,
            "likes": likes,
            "comments": "",
            "content": content,
            "images": imgs,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.15)
    return posts


def _scrape_fm_other_game(client, limit: int = 12) -> list[dict[str, Any]]:
    url = "https://www.fmkorea.com/other_game"
    time.sleep(1.2)
    resp = client.get(url, headers={"Referer": "https://www.fmkorea.com/"})
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("table.bd_lst tbody tr"):
        if "notice" in " ".join(row.get("class", [])) or row.select_one("td.notice"):
            continue
        a = row.select_one("td.title a:not(.replyNum)")
        if not a:
            continue
        title = a.get_text(strip=True)
        if not title or is_noise_post(title):
            continue
        href = urljoin(url, a.get("href", ""))
        t_el = row.select_one("td.time, span.regdate")
        t_str = t_el.get_text(strip=True) if t_el else ""
        content, imgs, detail_t = _fetch_detail_with_time(client, href, ["div.rd_body article", "div.xe_content"])
        posts.append({
            "id": make_post_id("fm_othergame", href),
            "source": "에펨코리아 PC·콘솔",
            "category": _classify_game_post(title, "PC·스팀"),
            "title": title,
            "url": href,
            "author": "",
            "time": t_str or detail_t,
            "likes": "",
            "comments": "",
            "content": content,
            "images": imgs,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.15)
    return posts


def run(tracker: CollectorHealthTracker | None = None) -> dict[str, Any]:
    # 게임 탭: 순수 게임 뉴스·대작 정보·팁 전용 (핫딜/식품 제외)
    targets = [
        (
            "루리웹 콘솔뉴스",
            lambda c: _scrape_ruliweb(c, "https://bbs.ruliweb.com/news/board/1001", "루리웹 콘솔뉴스", "PlayStation", 12),
            "site:ruliweb.com PS5 OR 플레이스테이션 OR 닌텐도 OR 콘솔 게임",
            "ruli_console_rss",
            "PlayStation",
        ),
        (
            "루리웹 PC·스팀",
            lambda c: _scrape_ruliweb(c, "https://bbs.ruliweb.com/news/board/1003", "루리웹 PC·스팀", "PC·스팀", 12),
            "site:ruliweb.com 스팀 OR PC게임 OR 에픽게임즈",
            "ruli_pc_rss",
            "PC·스팀",
        ),
        (
            "에펨코리아 PC·콘솔",
            _scrape_fm_other_game,
            "스팀 OR PS5 OR 닌텐도 스위치 게임 뉴스 신작 출시",
            "game_news_rss",
            "PC·스팀",
        ),
    ]

    allowed_sources = {name for name, *_ in targets}
    prev_by_source = {
        k: v for k, v in load_previous_posts("games.json").items() if k in allowed_sources
    }
    fresh_posts: list[dict[str, Any]] = []
    cached_posts: list[dict[str, Any]] = []
    source_status: dict[str, str] = {}

    with make_client() as client:
        for name, fn, rss_query, rss_prefix, default_cat in targets:
            t0 = time.monotonic()
            key = f"games:{name}"
            try_direct = tracker.should_try_direct(key) if tracker else True
            direct_err = ""

            if try_direct:
                try:
                    items = fn(client)
                    if items:
                        fresh_posts.extend(items)
                        source_status[name] = f"ok ({len(items)})"
                        if tracker:
                            tracker.record("games", name, "ok", "direct", items, int((time.monotonic() - t0) * 1000))
                        continue
                    direct_err = "empty"
                except Exception as exc:
                    direct_err = type(exc).__name__

            try:
                rss_items = fetch_gnews_rss(
                    rss_query, name, rss_prefix, limit=12,
                    make_id_fn=make_post_id, is_noise_fn=is_noise_post,
                )
                for it in rss_items:
                    it["category"] = _classify_game_post(it.get("title", ""), default_cat)
                if rss_items:
                    fresh_posts.extend(rss_items)
                    tag = "auto_fb" if not try_direct else f"fb:{direct_err}"
                    source_status[name] = f"fallback ({len(rss_items)}, {tag})"
                    if tracker:
                        tracker.record(
                            "games", name, "fallback", "gnews_rss", rss_items,
                            int((time.monotonic() - t0) * 1000), error=direct_err, direct_attempted=try_direct,
                        )
                    continue
            except Exception as rss_exc:
                direct_err = f"{direct_err}|rss:{type(rss_exc).__name__}"

            cached = prev_by_source.get(name, [])
            if cached:
                cached_posts.extend(cached)
                source_status[name] = f"cached ({len(cached)}, {direct_err})"
                if tracker:
                    tracker.record(
                        "games", name, "cached", "cached", cached,
                        int((time.monotonic() - t0) * 1000), error=direct_err, direct_attempted=try_direct,
                    )
            else:
                source_status[name] = f"error: {direct_err}"
                if tracker:
                    tracker.record(
                        "games", name, "error", "none", [],
                        int((time.monotonic() - t0) * 1000), error=direct_err, direct_attempted=try_direct,
                    )

    all_posts = fresh_posts + cached_posts
    merged = merge_posts(all_posts, prev_by_source, max_total=350)
    payload = {
        "updated_at": now_kst_str(),
        "source_status": source_status,
        "posts": merged,
    }
    save_json("games.json", payload)
    return payload
