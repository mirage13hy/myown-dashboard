import argparse
import json
from dotenv import load_dotenv

from collectors import community_ai, community_hot, deals, economy_briefing, games, reddit
from collectors.telemetry import CollectorHealthTracker


def main() -> None:
    load_dotenv()
    parser = argparse.ArgumentParser(description="MyOwn 대시보드 데이터 수집기")
    parser.add_argument(
        "--only",
        choices=["hot", "ai", "deals", "games", "reddit", "economy", "all"],
        default="all",
        help="실행할 수집 모듈 선택",
    )
    args = parser.parse_args()

    tracker = CollectorHealthTracker()
    summary = {}
    if args.only in ("hot", "all"):
        res = community_hot.run(tracker=tracker)
        summary["community_hot"] = res.get("source_status", {})

    if args.only in ("ai", "all"):
        res = community_ai.run(tracker=tracker)
        summary["community_ai"] = res.get("source_status", {})

    if args.only in ("deals", "all"):
        res = deals.run(tracker=tracker)
        summary["deals"] = res.get("source_status", {})

    if args.only in ("games", "all"):
        res = games.run(tracker=tracker)
        summary["games"] = res.get("source_status", {})

    if args.only in ("reddit", "all"):
        res = reddit.run()
        summary["reddit"] = res.get("source_status", {})

    if args.only in ("economy", "all"):
        res = economy_briefing.run()
        summary["economy_briefing"] = {
            "markets": len(res.get("markets", [])),
            "videos": len(res.get("videos", [])),
        }

    health = tracker.save()
    summary["collector_health"] = health.get("summary", {})
    if health.get("self_improvement_notes"):
        summary["self_improvement_notes"] = health["self_improvement_notes"]

    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
