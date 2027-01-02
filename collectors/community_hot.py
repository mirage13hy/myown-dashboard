import re
import time
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from collectors.common import (
    clean_text,
    detect_cross_topics,
    is_noise_post,
    load_previous_cross_topics,
    load_previous_posts,
    make_client,
    make_post_id,
    merge_posts,
    now_kst_str,
    save_json,
)
from collectors.telemetry import CollectorHealthTracker, fetch_gnews_rss


def _extract_images(container: BeautifulSoup | None, base_url: str, limit: int = 8) -> list[str]:
    if not container:
        return []
    urls: list[str] = []
    for img in container.select("img"):
        src = img.get("data-original") or img.get("data-src") or img.get("src") or ""
        src = src.strip()
        if not src or src.startswith("data:") or "emoticon" in src or "icon" in src.lower():
            continue
        full = urljoin(base_url, src)
        if full not in urls:
            urls.append(full)
        if len(urls) >= limit:
            break
    return urls


def _extract_clien_time(row: BeautifulSoup) -> str:
    ts = row.select_one("span.timestamp")
    if not ts:
        return ""
    raw = ts.get_text(strip=True)
    m = re.search(r"(\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2})", raw)
    return m.group(1) if m else raw[:16]


def _extract_time_from_soup(soup: BeautifulSoup) -> str:
    for sel in ("div.rd_hd span.date", "div.post_author span", "div.info_data", "span.date", "div.view_info"):
        el = soup.select_one(sel)
        if el:
            txt = el.get_text(" ", strip=True)
            m = re.search(r"(20\d{2}[.-]\d{2}[.-]\d{2}\s+\d{2}:\d{2})", txt)
            if m:
                return m.group(1).replace(".", "-")
            m2 = re.search(r"(\d{2}:\d{2})", txt)
            if m2:
                return m2.group(1)
    return ""


def _fetch_detail(client, url: str, selectors: list[str]) -> tuple[str, list[str]]:
    try:
        resp = client.get(url)
        if resp.status_code != 200:
            return "", []
        soup = BeautifulSoup(resp.text, "lxml")
        for sel in selectors:
            box = soup.select_one(sel)
            if box:
                for tag in box.select("script, style"):
                    tag.decompose()
                text = clean_text(box.get_text("\n"))
                imgs = _extract_images(box, url)
                return text, imgs
    except Exception:
        pass
    return "", []


def _fetch_detail_with_time(client, url: str, selectors: list[str]) -> tuple[str, list[str], str]:
    try:
        resp = client.get(url)
        if resp.status_code != 200:
            return "", [], ""
        soup = BeautifulSoup(resp.text, "lxml")
        t_str = _extract_time_from_soup(soup)
        for sel in selectors:
            box = soup.select_one(sel)
            if box:
                for tag in box.select("script, style"):
                    tag.decompose()
                text = clean_text(box.get_text("\n"))
                imgs = _extract_images(box, url)
                return text, imgs, t_str
        return "", [], t_str
    except Exception:
        pass
    return "", [], ""


def scrape_dcbest(client, limit: int = 10) -> list[dict[str, Any]]:
    url = "https://gall.dcinside.com/board/lists/?id=dcbest"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("tr.ub-content"):
        num_el = row.select_one("td.gall_num")
        if not num_el or not num_el.get_text(strip=True).isdigit():
            continue
        if row.select_one("td.gall_notice") or "notice" in " ".join(row.get("class", [])):
            continue
        a = row.select_one("td.gall_tit a")
        if not a:
            continue
        title = a.get_text(strip=True)
        href = urljoin(url, a.get("href", ""))
        author = (row.select_one("td.gall_writer") or {}).get_text(strip=True) if row.select_one("td.gall_writer") else ""
        t_el = row.select_one("td.gall_date")
        t_str = t_el.get("title") or t_el.get_text(strip=True) if t_el else ""
        if is_noise_post(title, author, t_str):
            continue
        rec_el = row.select_one("td.gall_recommend")
        likes = rec_el.get_text(strip=True) if rec_el else ""
        cmt_el = row.select_one("span.reply_num")
        cmts = re.sub(r"[\[\]]", "", cmt_el.get_text(strip=True)) if cmt_el else ""

        content, imgs = _fetch_detail(client, href, ["div.write_div"])
        posts.append({
            "id": make_post_id("dc", href),
            "source": "디시인사이드",
            "title": title,
            "url": href,
            "author": author,
            "time": t_str,
            "likes": likes,
            "comments": cmts,
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def scrape_fmkorea(client, limit: int = 10) -> list[dict[str, Any]]:
    url = "https://www.fmkorea.com/best2"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for item in soup.select("li.li_best2_pop0, div.fm_best_widget ul li, table.bd_lst tbody tr"):
        a = item.select_one("h3.title a, td.title a, a.hotdeal_var8")
        if not a:
            continue
        title = a.get_text(strip=True)
        href = urljoin(url, a.get("href", ""))
        if not title or ("/best" in href and href.endswith("/best2")) or is_noise_post(title):
            continue
        t_el = item.select_one("span.regdate, td.time, span.date")
        t_str = t_el.get_text(strip=True) if t_el else ""
        author_el = item.select_one("span.author, td.author")
        author = author_el.get_text(strip=True) if author_el else ""
        content, imgs, detail_t = _fetch_detail_with_time(client, href, ["div.rd_body article", "div.xe_content"])
        posts.append({
            "id": make_post_id("fm", href),
            "source": "에펨코리아",
            "title": title,
            "url": href,
            "author": author,
            "time": t_str or detail_t,
            "likes": "",
            "comments": "",
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def scrape_bobaedream(client, limit: int = 10) -> list[dict[str, Any]]:
    url = "https://www.bobaedream.co.kr/list?code=best"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("table#boardlist tbody tr"):
        a = row.select_one("td.pl14 a.bsubject")
        if not a:
            continue
        title = a.get_text(strip=True)
        href = urljoin(url, a.get("href", ""))
        author_el = row.select_one("td.author02")
        date_el = row.select_one("td.date")
        rec_el = row.select_one("td.recomm")
        content, imgs = _fetch_detail(client, href, ["div.bodyCont", "div#print_area2"])
        posts.append({
            "id": make_post_id("bobae", href),
            "source": "보배드림",
            "title": title,
            "url": href,
            "author": author_el.get_text(strip=True) if author_el else "",
            "time": date_el.get_text(strip=True) if date_el else "",
            "likes": rec_el.get_text(strip=True) if rec_el else "",
            "comments": "",
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def scrape_mlbpark(client, limit: int = 8) -> list[dict[str, Any]]:
    url = "https://mlbpark.donga.com/mp/b.php?b=bullpen&m=list"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("table.tbl_type01 tbody tr"):
        if row.select_one("span.notice"):
            continue
        a = row.select_one("td.t_left a.txt")
        if not a:
            continue
        title = a.get_text(strip=True)
        href = urljoin(url, a.get("href", ""))
        t_el = row.select_one("span.date")
        t_str = t_el.get_text(strip=True) if t_el else ""
        if is_noise_post(title, "", t_str):
            continue
        content, imgs = _fetch_detail(client, href, ["div#contentDetail", "div.ar_txt"])
        posts.append({
            "id": make_post_id("mp", href),
            "source": "MLB파크",
            "title": title,
            "url": href,
            "author": "",
            "time": t_str,
            "likes": "",
            "comments": "",
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def scrape_todayhumor(client, limit: int = 8) -> list[dict[str, Any]]:
    url = "https://www.todayhumor.co.kr/board/list.php?table=bestofbest"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("table.table_list tbody tr.view"):
        a = row.select_one("td.subject a")
        if not a:
            continue
        title = a.get_text(strip=True)
        href = urljoin(url, a.get("href", ""))
        author_el = row.select_one("td.name")
        date_el = row.select_one("td.date")
        ok_el = row.select_one("td.oknok")
        content, imgs = _fetch_detail(client, href, ["div.viewContent"])
        posts.append({
            "id": make_post_id("ou", href),
            "source": "오늘의유머",
            "title": title,
            "url": href,
            "author": author_el.get_text(strip=True) if author_el else "",
            "time": date_el.get_text(strip=True) if date_el else "",
            "likes": ok_el.get_text(strip=True) if ok_el else "",
            "comments": "",
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def scrape_clien(client, limit: int = 8) -> list[dict[str, Any]]:
    url = "https://www.clien.net/service/board/park"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    for row in soup.select("div.list_item.symph_row"):
        if "notice" in " ".join(row.get("class", [])):
            continue
        a = row.select_one("a.list_subject span.subject_fixed")
        link_el = row.select_one("a.list_subject")
        if not a or not link_el:
            continue
        title = a.get_text(strip=True)
        href = urljoin(url, link_el.get("href", ""))
        t_str = _extract_clien_time(row)
        like_el = row.select_one("div.list_symph span")
        cmt_el = row.select_one("span.rSymph05")
        content, imgs = _fetch_detail(client, href, ["div.post_article"])
        posts.append({
            "id": make_post_id("clien", href),
            "source": "클리앙",
            "title": title,
            "url": href,
            "author": "",
            "time": t_str,
            "likes": like_el.get_text(strip=True) if like_el else "",
            "comments": cmt_el.get_text(strip=True) if cmt_el else "",
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def scrape_ppomppu(client, limit: int = 8) -> list[dict[str, Any]]:
    url = "https://www.ppomppu.co.kr/hot.php"
    resp = client.get(url)
    resp.raise_for_status()
    soup = BeautifulSoup(resp.text, "lxml")
    posts = []
    seen_urls: set[str] = set()
    for a in soup.find_all("a", href=True):
        if "view.php" not in a["href"]:
            continue
        title = a.get_text(strip=True)
        if not title or len(title) < 2:
            continue
        href = urljoin(url, a["href"])
        if href in seen_urls:
            continue
        seen_urls.add(href)
        content, imgs, detail_t = _fetch_detail_with_time(client, href, ["td.board-contents", "div.board-contents"])
        posts.append({
            "id": make_post_id("ppomppu", href),
            "source": "뽐뿌",
            "title": title,
            "url": href,
            "author": "",
            "time": detail_t,
            "likes": "",
            "comments": "",
            "content": content,
            "images": imgs,
            "is_cross_hot": False,
        })
        if len(posts) >= limit:
            break
        time.sleep(0.2)
    return posts


def run(tracker: CollectorHealthTracker | None = None) -> dict[str, Any]:
    scrapers = [
        ("디시인사이드", scrape_dcbest, "site:dcinside.com 화제 OR 베스트 OR 이슈", "dc_rss"),
        ("에펨코리아", scrape_fmkorea, "site:fmkorea.com 포텐 OR 베스트 OR 이슈", "fm_rss"),
        ("보배드림", scrape_bobaedream, "site:bobaedream.co.kr 베스트 OR 화제", "bobae_rss"),
        ("MLB파크", scrape_mlbpark, "site:mlbpark.donga.com 불펜 OR 화제", "mp_rss"),
        ("오늘의유머", scrape_todayhumor, "site:todayhumor.co.kr 베오베 OR 유머", "ou_rss"),
        ("클리앙", scrape_clien, "site:clien.net 모두의공원", "clien_rss"),
        ("뽐뿌", scrape_ppomppu, "site:ppomppu.co.kr 화제 OR 인기", "ppom_rss"),
    ]

    prev_by_source = load_previous_posts("community_hot.json")
    fresh_posts: list[dict[str, Any]] = []
    cached_posts: list[dict[str, Any]] = []
    source_status: dict[str, str] = {}

    with make_client() as client:
        for name, fn, rss_query, rss_prefix in scrapers:
            t0 = time.monotonic()
            key = f"hot:{name}"
            try_direct = tracker.should_try_direct(key) if tracker else True
            direct_err = ""
            items: list[dict[str, Any]] = []

            if try_direct:
                try:
                    items = [
                        p for p in fn(client)
                        if not is_noise_post(p.get("title", ""), p.get("author", ""), p.get("time", ""))
                    ]
                    if items:
                        fresh_posts.extend(items)
                        source_status[name] = f"ok ({len(items)})"
                        if tracker:
                            tracker.record("hot", name, "ok", "direct", items, int((time.monotonic() - t0) * 1000))
                        continue
                    direct_err = "empty"
                except Exception as exc:
                    direct_err = type(exc).__name__

            # 직접 스크래핑 실패 또는 자동 우회(fallback) 우선 모드 → Google News RSS 폴백
            try:
                rss_items = fetch_gnews_rss(
                    rss_query, name, rss_prefix, limit=8,
                    make_id_fn=make_post_id, is_noise_fn=is_noise_post,
                )
                if rss_items:
                    fresh_posts.extend(rss_items)
                    tag = "auto_fb" if not try_direct else f"fb:{direct_err}"
                    source_status[name] = f"fallback ({len(rss_items)}, {tag})"
                    if tracker:
                        tracker.record(
                            "hot", name, "fallback", "gnews_rss", rss_items,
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
                        "hot", name, "cached", "cached", cached,
                        int((time.monotonic() - t0) * 1000), error=direct_err, direct_attempted=try_direct,
                    )
            else:
                source_status[name] = f"error: {direct_err}"
                if tracker:
                    tracker.record(
                        "hot", name, "error", "none", [],
                        int((time.monotonic() - t0) * 1000), error=direct_err, direct_attempted=try_direct,
                    )

    all_posts = fresh_posts + cached_posts
    merged_posts = merge_posts(all_posts, prev_by_source, max_total=400)
    cross_topics = detect_cross_topics(merged_posts[:80])
    if not cross_topics:
        valid_ids = {p["id"] for p in merged_posts}
        prev_topics = load_previous_cross_topics("community_hot.json")
        cross_topics = [
            t for t in prev_topics
            if any(tp.get("id") in valid_ids for tp in t.get("posts", []))
        ][:3]
    payload = {
        "updated_at": now_kst_str(),
        "source_status": source_status,
        "cross_topics": cross_topics,
        "posts": merged_posts,
    }
    save_json("community_hot.json", payload)
    return payload
