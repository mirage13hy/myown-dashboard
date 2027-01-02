import json
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import quote

import feedparser

KST = timezone(timedelta(hours=9))
DATA_DIR = Path(__file__).resolve().parent.parent / "public" / "data"
HEALTH_FILE = DATA_DIR / "collector_health.json"
HISTORY_FILE = DATA_DIR / "collector_history.jsonl"

FAIL_THRESHOLD_FOR_FALLBACK = 3
PROBE_DIRECT_EVERY_N_RUNS = 12
MAX_HISTORY_LINES = 100


def _now_kst() -> datetime:
    return datetime.now(KST)


def _now_kst_str() -> str:
    return _now_kst().strftime("%Y-%m-%d %H:%M")


def _parse_dt(raw: str) -> datetime | None:
    s = (raw or "").strip()
    if not s:
        return None
    m = re.search(r"(20\d{2})[-./](\d{1,2})[-./](\d{1,2})(?:[T\s](\d{1,2}):(\d{2})(?::(\d{2}))?)?", s)
    if not m:
        return None
    try:
        return datetime(
            int(m.group(1)),
            int(m.group(2)),
            int(m.group(3)),
            int(m.group(4) or 0),
            int(m.group(5) or 0),
            int(m.group(6) or 0),
            tzinfo=KST,
        )
    except ValueError:
        return None


def _compute_freshness(items: list[dict[str, Any]]) -> tuple[str, float | None]:
    now = _now_kst()
    best_dt: datetime | None = None
    best_str = ""
    for it in items:
        t_str = it.get("time", "")
        dt = _parse_dt(t_str)
        if not dt:
            continue
        # 미래 날짜는 freshness 계산에서 제외
        if dt > now + timedelta(hours=2):
            continue
        if best_dt is None or dt > best_dt:
            best_dt = dt
            best_str = t_str
    if best_dt is None:
        return "", None
    age_h = round(max(0.0, (now - best_dt).total_seconds() / 3600.0), 1)
    return best_str, age_h


def _strip_html(text: str) -> str:
    clean = re.sub(r"<[^>]+>", " ", text or "")
    clean = re.sub(r"\s+", " ", clean).strip()
    return clean


def fetch_gnews_rss(
    query: str,
    source_name: str,
    id_prefix: str,
    limit: int = 8,
    category: str = "",
    make_id_fn=None,
    is_noise_fn=None,
) -> list[dict[str, Any]]:
    """해외/GitHub Actions IP에서도 안정적으로 동작하는 Google News RSS 폴백 수집기."""
    q = quote(query)
    rss_url = f"https://news.google.com/rss/search?q={q}&hl=ko&gl=KR&ceid=KR:ko"
    feed = feedparser.parse(rss_url)
    posts: list[dict[str, Any]] = []
    seen_titles: set[str] = set()

    for entry in feed.entries:
        title = (entry.get("title") or "").strip()
        # Google News 제목 끝의 " - 매체명" 제거
        title = re.sub(r"\s+-\s+[^-]{1,30}$", "", title).strip()
        link = (entry.get("link") or "").strip()
        if not title or not link:
            continue
        t_key = re.sub(r"\s+", "", title.lower())
        if t_key in seen_titles:
            continue
        if is_noise_fn and is_noise_fn(title):
            continue

        pub_raw = entry.get("published") or entry.get("updated") or ""
        t_str = ""
        if pub_raw:
            try:
                dt = parsedate_to_datetime(pub_raw).astimezone(KST)
                t_str = dt.strftime("%Y-%m-%d %H:%M")
            except Exception:
                t_str = ""

        summary = _strip_html(entry.get("summary") or "")
        seen_titles.add(t_key)
        pid = make_id_fn(id_prefix, link) if make_id_fn else f"{id_prefix}_{abs(hash(link))}"
        item: dict[str, Any] = {
            "id": pid,
            "source": source_name,
            "title": title,
            "url": link,
            "author": "",
            "time": t_str,
            "likes": "",
            "comments": "",
            "content": summary or f"{source_name} 관련 최신 소식입니다. 상단 '원본 글 열기'에서 확인하세요.",
            "images": [],
            "via": "gnews_rss",
        }
        if category:
            item["category"] = category
        posts.append(item)
        if len(posts) >= limit:
            break

    return posts


class CollectorHealthTracker:
    """수집기 실행 로그와 건강도를 누적 기록하고, 실패 패턴에 따라 전략을 자동 조정합니다."""

    def __init__(self) -> None:
        self.run_started_at = _now_kst_str()
        self.run_ts = time.monotonic()
        self.state: dict[str, Any] = self._load()
        self.run_results: dict[str, dict[str, Any]] = {}
        self.notes: list[str] = []

    def _load(self) -> dict[str, Any]:
        if HEALTH_FILE.exists():
            try:
                data = json.loads(HEALTH_FILE.read_text(encoding="utf-8"))
                if isinstance(data, dict) and isinstance(data.get("sources"), dict):
                    return data
            except Exception:
                pass
        return {
            "updated_at": "",
            "total_runs": 0,
            "summary": {},
            "self_improvement_notes": [],
            "sources": {},
        }

    def _source_entry(self, key: str) -> dict[str, Any]:
        sources = self.state.setdefault("sources", {})
        if key not in sources:
            sources[key] = {
                "preferred_strategy": "direct",
                "consecutive_direct_failures": 0,
                "runs_since_direct_probe": 0,
                "total_runs": 0,
                "direct_ok_count": 0,
                "fallback_ok_count": 0,
                "cached_count": 0,
                "error_count": 0,
                "last_status": "",
                "last_strategy": "",
                "last_error": "",
                "last_ok_at": "",
                "last_items_count": 0,
                "newest_post_time": "",
                "freshness_hours": None,
                "avg_latency_ms": 0,
            }
        return sources[key]

    def should_try_direct(self, key: str) -> bool:
        """연속 실패가 임계치 이상인 소스는 즉시 우회 전략으로 건너뛰고 주기적으로만 복구 탐색합니다."""
        entry = self._source_entry(key)
        if entry.get("preferred_strategy", "direct") != "fallback":
            return True
        if entry.get("runs_since_direct_probe", 0) >= PROBE_DIRECT_EVERY_N_RUNS:
            return True
        return False

    def record(
        self,
        tab: str,
        name: str,
        status: str,  # "ok" | "fallback" | "cached" | "error"
        strategy: str,  # "direct" | "gnews_rss" | "cached" | "none"
        items: list[dict[str, Any]],
        latency_ms: int,
        error: str = "",
        direct_attempted: bool = True,
    ) -> None:
        key = f"{tab}:{name}"
        entry = self._source_entry(key)
        entry["tab"] = tab
        entry["name"] = name
        entry["total_runs"] = int(entry.get("total_runs", 0)) + 1
        entry["last_status"] = status
        entry["last_strategy"] = strategy
        entry["last_error"] = error
        entry["last_items_count"] = len(items)

        # 이동 평균 지연 시간
        prev_lat = int(entry.get("avg_latency_ms", 0))
        entry["avg_latency_ms"] = latency_ms if prev_lat == 0 else int(prev_lat * 0.7 + latency_ms * 0.3)

        newest_time, fresh_h = _compute_freshness(items)
        if newest_time:
            entry["newest_post_time"] = newest_time
            entry["freshness_hours"] = fresh_h

        if status == "ok" and strategy == "direct":
            was_fallback = entry.get("preferred_strategy") == "fallback"
            entry["direct_ok_count"] = int(entry.get("direct_ok_count", 0)) + 1
            entry["consecutive_direct_failures"] = 0
            entry["runs_since_direct_probe"] = 0
            entry["preferred_strategy"] = "direct"
            entry["last_ok_at"] = _now_kst_str()
            if was_fallback:
                self.notes.append(f"복구 감지: [{tab}/{name}] direct 정상 응답 → 기본 전략으로 자동 복귀")
        elif status == "fallback":
            entry["fallback_ok_count"] = int(entry.get("fallback_ok_count", 0)) + 1
            entry["last_ok_at"] = _now_kst_str()
            if direct_attempted:
                entry["consecutive_direct_failures"] = int(entry.get("consecutive_direct_failures", 0)) + 1
                entry["runs_since_direct_probe"] = 0
                if (
                    entry["consecutive_direct_failures"] >= FAIL_THRESHOLD_FOR_FALLBACK
                    and entry.get("preferred_strategy") != "fallback"
                ):
                    entry["preferred_strategy"] = "fallback"
                    self.notes.append(
                        f"전략 자동 전환: [{tab}/{name}] direct {entry['consecutive_direct_failures']}회 연속 실패 → gnews_rss 우선 우회 ({PROBE_DIRECT_EVERY_N_RUNS}회마다 direct 재탐색)"
                    )
            else:
                entry["runs_since_direct_probe"] = int(entry.get("runs_since_direct_probe", 0)) + 1
        elif status == "cached":
            entry["cached_count"] = int(entry.get("cached_count", 0)) + 1
            if direct_attempted:
                entry["consecutive_direct_failures"] = int(entry.get("consecutive_direct_failures", 0)) + 1
                entry["runs_since_direct_probe"] = 0
            else:
                entry["runs_since_direct_probe"] = int(entry.get("runs_since_direct_probe", 0)) + 1
        else:
            entry["error_count"] = int(entry.get("error_count", 0)) + 1
            if direct_attempted:
                entry["consecutive_direct_failures"] = int(entry.get("consecutive_direct_failures", 0)) + 1
                entry["runs_since_direct_probe"] = 0

        self.run_results[key] = {
            "tab": tab,
            "name": name,
            "status": status,
            "strategy": strategy,
            "items": len(items),
            "freshness_hours": fresh_h,
            "latency_ms": latency_ms,
            "error": error,
        }

    def save(self) -> dict[str, Any]:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        now_str = _now_kst_str()
        total_runs = int(self.state.get("total_runs", 0)) + 1

        ok_cnt = sum(1 for r in self.run_results.values() if r["status"] == "ok")
        fb_cnt = sum(1 for r in self.run_results.values() if r["status"] == "fallback")
        ca_cnt = sum(1 for r in self.run_results.values() if r["status"] == "cached")
        err_cnt = sum(1 for r in self.run_results.values() if r["status"] == "error")
        stale_sources = [
            f"{r['tab']}/{r['name']} ({r['freshness_hours']}h)"
            for r in self.run_results.values()
            if r["freshness_hours"] is not None and r["freshness_hours"] >= 48
        ]

        if stale_sources:
            self.notes.append("신선도 경고(48시간 이상 정체): " + ", ".join(stale_sources))

        auto_fallback_list = [
            f"{v.get('tab', '')}/{v.get('name', '')}"
            for v in self.state.get("sources", {}).values()
            if v.get("preferred_strategy") == "fallback"
        ]
        if auto_fallback_list:
            self.notes.append(f"현재 자동 우회(fallback) 우선 모드: {', '.join(auto_fallback_list)}")

        summary = {
            "ok_direct": ok_cnt,
            "ok_fallback": fb_cnt,
            "cached": ca_cnt,
            "error": err_cnt,
            "total_sources": len(self.run_results),
            "duration_sec": round(time.monotonic() - self.run_ts, 2),
        }

        self.state["updated_at"] = now_str
        self.state["total_runs"] = total_runs
        self.state["summary"] = summary
        self.state["self_improvement_notes"] = self.notes

        HEALTH_FILE.write_text(json.dumps(self.state, ensure_ascii=False, indent=2), encoding="utf-8")

        # 실행 기록일지(JSONL) 누적 (최근 MAX_HISTORY_LINES 유지)
        log_entry = {
            "at": now_str,
            "run": total_runs,
            "summary": summary,
            "notes": self.notes,
            "failed_or_fallback": [
                {"k": k, "st": r["status"], "strat": r["strategy"], "err": r["error"], "n": r["items"]}
                for k, r in self.run_results.items()
                if r["status"] != "ok"
            ],
        }
        lines: list[str] = []
        if HISTORY_FILE.exists():
            try:
                lines = [ln for ln in HISTORY_FILE.read_text(encoding="utf-8").splitlines() if ln.strip()]
            except Exception:
                lines = []
        lines.append(json.dumps(log_entry, ensure_ascii=False))
        lines = lines[-MAX_HISTORY_LINES:]
        HISTORY_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")

        return self.state
