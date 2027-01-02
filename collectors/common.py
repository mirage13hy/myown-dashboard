import hashlib
import json
import os
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import httpx

KST = timezone(timedelta(hours=9))
DATA_DIR = Path(__file__).resolve().parent.parent / "public" / "data"

_LAST_GEMINI_CALL_TS = 0.0


def gemini_throttle(min_interval: float = 7.5) -> None:
    """Gemini API 호출 간격을 강제해 RPM을 8회 이하(한도 15 대비 여유)로 유지합니다."""
    global _LAST_GEMINI_CALL_TS
    now = time.monotonic()
    wait = min_interval - (now - _LAST_GEMINI_CALL_TS)
    if wait > 0:
        time.sleep(wait)
    _LAST_GEMINI_CALL_TS = time.monotonic()

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "ko-KR,ko;q=0.9,en-US;q=0.8,en;q=0.7",
}

STOPWORDS = {
    "jpg", "jpeg", "png", "gif", "webp", "mp4", "avi", "mov",
    "속보", "단독", "레전드", "근황", "논란", "진짜", "결국", "요즘", "오늘",
    "이유", "사람", "한국", "미국", "일본", "중국", "유머", "이슈", "관련",
    "영상", "사진", "후기", "질문", "추천", "정보", "공유", "정리", "요약",
    "하는", "있는", "없는", "되는", "했다", "한다", "이다", "에서", "으로",
    "먹는", "보는", "가는", "오는", "역대급", "실시간", "대박", "충격", "현재",
    "싱갤", "펌", "스압", "주의", "만화", "짤", "링크", "뉴스", "기사",
}

NOISE_TITLE_PATTERNS = (
    "[공지]", "공지]", "공지사항", "이용 안내", "이용안내", "게시판 규정",
    "갤러리 이용", "운영 안내", "필독", "신고 게시판", "신문고",
)

NOISE_AUTHORS = {"운영자", "관리자", "디시운영자", "마갤매니저", "admin"}


def now_kst() -> datetime:
    return datetime.now(KST)


def now_kst_str() -> str:
    return now_kst().strftime("%Y-%m-%d %H:%M")


def make_post_id(source: str, url: str) -> str:
    digest = hashlib.sha1(f"{source}:{url}".encode("utf-8")).hexdigest()[:12]
    return f"{source}_{digest}"


def make_client(timeout: float = 12.0) -> httpx.Client:
    return httpx.Client(
        headers=DEFAULT_HEADERS,
        timeout=timeout,
        follow_redirects=True,
    )


def normalize_time_str(raw: str) -> str:
    """상대 시간('1 시간 전')이나 HH:MM만 있는 경우 정확한 KST 날짜+시간(YYYY-MM-DD HH:MM)으로 통일합니다."""
    s = (raw or "").strip()
    if not s:
        return ""
    now = now_kst()
    today = now.strftime("%Y-%m-%d")
    year = now.strftime("%Y")

    # 상대 시간: "1 시간 전", "25분 전", "방금 전"
    if "방금" in s:
        return now.strftime("%Y-%m-%d %H:%M")
    m_min = re.search(r"(\d+)\s*분\s*전", s)
    if m_min:
        return (now - timedelta(minutes=int(m_min.group(1)))).strftime("%Y-%m-%d %H:%M")
    m_hr = re.search(r"(\d+)\s*시간\s*전", s)
    if m_hr:
        return (now - timedelta(hours=int(m_hr.group(1)))).strftime("%Y-%m-%d %H:%M")
    m_day = re.search(r"(\d+)\s*일\s*전", s)
    if m_day:
        return (now - timedelta(days=int(m_day.group(1)))).strftime("%Y-%m-%d %H:%M")

    # 이미 YYYY-MM-DD HH:MM 형태 (잘못된 미래 연도 자동 보정 포함)
    m_full = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})\s+(\d{1,2}:\d{2})", s)
    if m_full:
        y, mo, d = int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3))
        hhmm = m_full.group(4)
        try:
            dt = datetime(y, mo, d, tzinfo=KST)
            if dt > now + timedelta(days=2):
                y -= 1
        except ValueError:
            pass
        return f"{y}-{mo:02d}-{d:02d} {hhmm}"

    # 이미 YYYY-MM-DD 만 있는 형태 (과거 버그로 저장된 2027-12-31 같은 미래 날짜 자동 보정)
    m_ymd = re.match(r"^(20\d{2})[-./](\d{1,2})[-./](\d{1,2})$", s)
    if m_ymd:
        y, mo, d = int(m_ymd.group(1)), int(m_ymd.group(2)), int(m_ymd.group(3))
        try:
            dt = datetime(y, mo, d, tzinfo=KST)
            if dt > now + timedelta(days=2):
                y -= 1
        except ValueError:
            pass
        return f"{y}-{mo:02d}-{d:02d}"

    # YY/MM/DD 또는 YY.MM.DD HH:MM
    m_short_dt = re.search(r"^(\d{2})[-./](\d{1,2})[-./](\d{1,2})(?:\s+(\d{1,2}:\d{2}))?", s)
    if m_short_dt:
        y = 2000 + int(m_short_dt.group(1))
        mo, d = int(m_short_dt.group(2)), int(m_short_dt.group(3))
        try:
            dt = datetime(y, mo, d, tzinfo=KST)
            if dt > now + timedelta(days=2):
                y -= 1
        except ValueError:
            pass
        base = f"{y}-{mo:02d}-{d:02d}"
        return f"{base} {m_short_dt.group(4)}" if m_short_dt.group(4) else base

    # HH:MM 또는 HH:MM:SS 만 있는 경우 -> 오늘 날짜 붙이기
    m_time_only = re.match(r"^(\d{1,2}:\d{2})(?::\d{2})?$", s)
    if m_time_only:
        hh, mm = m_time_only.group(1).split(":")
        return f"{today} {int(hh):02d}:{mm}"

    # MM-DD 또는 MM/DD 또는 MM.DD 만 있는 경우 (연초에 12/31이 미래로 잡히는 버그 방지)
    m_md = re.match(r"^(\d{1,2})[-./](\d{1,2})$", s)
    if m_md:
        y = int(year)
        mo, d = int(m_md.group(1)), int(m_md.group(2))
        try:
            dt = datetime(y, mo, d, tzinfo=KST)
            if dt > now + timedelta(days=2):
                y -= 1
        except ValueError:
            pass
        return f"{y}-{mo:02d}-{d:02d}"

    return s


def is_post_expired(post: dict[str, Any], max_age_hours: int = 36) -> bool:
    """수집된 지 max_age_hours 이상 지난 묵은 캐시 글을 걸러냅니다."""
    now = now_kst()
    # 1) collected_at 기준 검사
    c_at = post.get("collected_at", "")
    if c_at:
        try:
            dt = datetime.fromisoformat(c_at)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=KST)
            if (now - dt).total_seconds() > max_age_hours * 3600:
                return True
        except ValueError:
            pass

    # 2) time 문자열에 YYYY-MM-DD가 있으면 검사
    t_str = post.get("time", "")
    m = re.search(r"(20\d{2})[.-/](\d{1,2})[.-/](\d{1,2})(?:\s+(\d{1,2}):(\d{2}))?", t_str)
    if m:
        try:
            hh = int(m.group(4)) if m.group(4) else 0
            mm = int(m.group(5)) if m.group(5) else 0
            dt = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), hh, mm, tzinfo=KST)
            if (now - dt).total_seconds() > max_age_hours * 3600:
                return True
        except ValueError:
            pass

    # 3) 과거에 '1 시간 전' 같은 상대시간 그대로 얼어붙어 있고 collected_at도 없는 레거시 캐시는 만료 처리
    if not c_at and ("전" in t_str):
        return True
    return False


def save_json(filename: str, payload: dict[str, Any]) -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    out = DATA_DIR / filename

    # 모든 소스가 일시 실패해 0건이 된 경우 기존 글 목록을 덮어쓰지 않고 보존
    if "posts" in payload and len(payload["posts"]) == 0 and out.exists():
        try:
            old = json.loads(out.read_text(encoding="utf-8"))
            if old.get("posts"):
                payload["posts"] = old["posts"]
        except Exception:
            pass

    now_iso = now_kst().isoformat(timespec="seconds")
    for p in payload.get("posts", []):
        if p.get("time"):
            p["time"] = normalize_time_str(p["time"])
        if not p.get("collected_at"):
            p["collected_at"] = now_iso

    out.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")

    # Netlify Blobs 무배포 갱신 (토큰이 설정된 경우 자동 업로드)
    token = (os.getenv("INGEST_TOKEN") or os.getenv("DASHBOARD_PASSWORD") or "").strip()
    site_url = os.getenv("NETLIFY_SITE_URL", "https://myown-dashboard.netlify.app").rstrip("/")
    if token and site_url:
        name = Path(filename).stem
        try:
            with httpx.Client(timeout=15.0) as client:
                client.post(
                    f"{site_url}/.netlify/functions/data?name={name}",
                    headers={"x-ingest-token": token},
                    json=payload,
                )
        except Exception:
            pass

    return out


def load_previous_posts(filename: str, max_age_hours: int = 360) -> dict[str, list[dict[str, Any]]]:
    """기존 JSON을 읽어 소스별로 반환하며, max_age_hours(기본 15일=360시간) 지난 글만 정리합니다."""
    path = DATA_DIR / filename
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if not path.exists():
        return grouped
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        for p in old.get("posts", []):
            src = p.get("source")
            if src and not is_post_expired(p, max_age_hours=max_age_hours):
                grouped[src].append(p)
    except Exception:
        pass
    return grouped


def load_previous_cross_topics(filename: str = "community_hot.json") -> list[dict[str, Any]]:
    """직전 실행의 공동화제를 보존해 일시적 AI 미감지/오류 시 깜빡임을 방지합니다."""
    path = DATA_DIR / filename
    if not path.exists():
        return []
    try:
        old = json.loads(path.read_text(encoding="utf-8"))
        return old.get("cross_topics", [])
    except Exception:
        return []


def _title_dedup_key(post: dict[str, Any]) -> str:
    src = (post.get("source") or "").strip().lower()
    title = re.sub(r"\[\d+\]$", "", (post.get("title") or "").strip().lower())
    title = re.sub(r"\s+", "", title)
    return f"{src}::{title}" if title else ""


def merge_posts(
    new_posts: list[dict[str, Any]],
    prev_by_source: dict[str, list[dict[str, Any]]],
    max_total: int = 400,
) -> list[dict[str, Any]]:
    """새로 수집한 글을 맨 위에 쌓고 기존 글을 최대 15일/max_total개까지 누적 유지합니다."""
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()
    merged: list[dict[str, Any]] = []

    def _add(p: dict[str, Any], is_prev: bool = False) -> bool:
        url = (p.get("url") or "").strip()
        if not url or url in seen_urls:
            return False
        tkey = _title_dedup_key(p)
        if tkey and tkey in seen_titles:
            return False
        seen_urls.add(url)
        if tkey:
            seen_titles.add(tkey)
        if is_prev:
            p["is_cross_hot"] = False
        merged.append(p)
        return True

    for p in new_posts:
        _add(p, is_prev=False)

    for prev_list in prev_by_source.values():
        for p in prev_list:
            _add(p, is_prev=True)
            if len(merged) >= max_total:
                return merged
    return merged[:max_total]


def clean_text(text: str) -> str:
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    cleaned = "\n".join(line for line in lines if line)
    return re.sub(r"\n{3,}", "\n\n", cleaned).strip()


def is_noise_post(title: str, author: str = "", time_str: str = "", max_age_days: int = 30) -> bool:
    """공지글, 운영자 글, 너무 오래된 고정글을 걸러냅니다."""
    t_lower = title.lower().strip()
    if not t_lower:
        return True
    if any(pat in title for pat in NOISE_TITLE_PATTERNS):
        return True
    if author.strip() in NOISE_AUTHORS:
        return True

    # YYYY-MM-DD 또는 YY/MM/DD 형태 날짜가 오래된 경우 필터링
    m_full = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})", time_str)
    if m_full:
        try:
            dt = datetime(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)), tzinfo=KST)
            if (now_kst() - dt).days > max_age_days:
                return True
        except ValueError:
            pass
    return False


def _tokenize_title(title: str) -> set[str]:
    stripped = re.sub(r"\.(jpg|jpeg|png|gif|webp|mp4)\b", " ", title, flags=re.I)
    stripped = re.sub(r"\[[^\]]*\]|\([^)]*\)", " ", stripped)
    tokens = re.findall(r"[가-힣A-Za-z0-9]{2,}", stripped.lower())
    return {t for t in tokens if t not in STOPWORDS and not t.isdigit()}


def _detect_cross_topics_ai(posts: list[dict[str, Any]], max_topics: int = 5) -> list[dict[str, Any]] | None:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key or len(posts) < 4:
        return None
    from google import genai

    items_text = "\n".join(
        f"{p['id']} | {p['source']} | {p['title']}" for p in posts[:80]
    )
    prompt = (
        "다음은 여러 한국 커뮤니티의 최신 인기글 목록입니다 (형식: ID | 출처 | 제목).\n"
        "서로 다른 2개 이상의 커뮤니티에서 **실제로 같은 사건, 인물, 뉴스, 사회/연예/스포츠/IT 이슈**를 다루고 있는 글들을 묶어 주세요.\n"
        "단순히 'jpg', '먹는', '역대급', '레전드' 같은 일반 단어나 파일 확장자가 겹치는 것은 묶지 마세요.\n"
        f"최대 {max_topics}개 그룹을 JSON 배열로 반환하세요. 없으면 빈 배열 []을 반환하세요.\n"
        'JSON 형식: [{"topic": "핵심 이슈명(짧게)", "post_ids": ["id1", "id2"]}]\n\n'
        f"{items_text}"
    )
    client = genai.Client(api_key=api_key)
    post_map = {p["id"]: p for p in posts}

    for model_name in ("gemini-3.5-flash-lite", "gemini-3.1-flash-lite"):
        try:
            gemini_throttle(7.5)
            resp = client.models.generate_content(
                model=model_name,
                contents=prompt,
            )
            raw = (resp.text or "").strip()
            m = re.search(r"\[.*\]", raw, re.S)
            if not m:
                continue
            groups = json.loads(m.group(0))
            clusters = []
            for g in groups:
                pids = [pid for pid in g.get("post_ids", []) if pid in post_map]
                picked = [post_map[pid] for pid in pids]
                sources = list(dict.fromkeys(p["source"] for p in picked))
                if len(sources) < 2:
                    continue
                for p in picked:
                    p["is_cross_hot"] = True
                clusters.append({
                    "topic": g.get("topic", "공동 화제"),
                    "sources": sources,
                    "posts": [{"id": p["id"], "source": p["source"], "title": p["title"]} for p in picked],
                })
            return clusters[:max_topics]
        except Exception:
            continue
    return None


def detect_cross_topics(posts: list[dict[str, Any]], max_topics: int = 5) -> list[dict[str, Any]]:
    """여러 커뮤니티에서 동시에 언급되는 실제 공동 화제 이슈를 탐지합니다."""
    ai_clusters = _detect_cross_topics_ai(posts, max_topics=max_topics)
    if ai_clusters is not None:
        return ai_clusters

    # AI 키가 없을 때의 폴백: 2개 이상의 핵심 키워드가 동시에 겹치는 글만 매칭
    post_tokens = {p["id"]: _tokenize_title(p.get("title", "")) for p in posts}
    clusters: list[dict[str, Any]] = []
    used_ids: set[str] = set()

    for i, p1 in enumerate(posts):
        if p1["id"] in used_ids or len(post_tokens[p1["id"]]) < 2:
            continue
        group = [p1]
        common_words: set[str] = set()
        for p2 in posts[i + 1 :]:
            if p2["id"] in used_ids or p2["source"] == p1["source"]:
                continue
            overlap = post_tokens[p1["id"]] & post_tokens[p2["id"]]
            if len(overlap) >= 2:
                group.append(p2)
                common_words |= overlap

        sources = list(dict.fromkeys(p["source"] for p in group))
        if len(sources) >= 2:
            for p in group:
                p["is_cross_hot"] = True
                used_ids.add(p["id"])
            topic_label = " · ".join(sorted(common_words)[:2])
            clusters.append({
                "topic": topic_label,
                "sources": sources,
                "posts": [{"id": p["id"], "source": p["source"], "title": p["title"]} for p in group],
            })
            if len(clusters) >= max_topics:
                break

    return clusters
