import argparse
import json
import os
import signal

from media_processor import MediaCollector


def read_json_arg(raw_value, file_path, default):
    if file_path:
        try:
            with open(file_path, "r", encoding="utf-8") as file_obj:
                return json.load(file_obj)
        except Exception:
            return default
    return safe_json_loads(raw_value, default)


def write_json_file(file_path, payload):
    if not file_path:
        return
    directory = os.path.dirname(file_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(file_path, "w", encoding="utf-8") as file_obj:
        json.dump(payload, file_obj, ensure_ascii=False, indent=2)


def safe_json_loads(raw_value, default):
    if raw_value is None:
        return default
    if isinstance(raw_value, (dict, list)):
        return raw_value
    text = str(raw_value).strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def normalize_text(value):
    return " ".join(str(value or "").split()).strip()


def normalize_int(value, default):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


class MaterialCollectionTimeoutError(TimeoutError):
    pass


class item_timeout:
    def __init__(self, seconds):
        self.seconds = max(normalize_int(seconds, 0), 0)
        self.enabled = os.name != "nt" and hasattr(signal, "SIGALRM") and self.seconds > 0
        self._previous_handler = None

    def _handle_timeout(self, signum, frame):
        raise MaterialCollectionTimeoutError(f"单条新闻素材抓取超过 {self.seconds} 秒，已跳过")

    def __enter__(self):
        if not self.enabled:
            return self
        self._previous_handler = signal.getsignal(signal.SIGALRM)
        signal.signal(signal.SIGALRM, self._handle_timeout)
        signal.alarm(self.seconds)
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        if not self.enabled:
            return False
        signal.alarm(0)
        if self._previous_handler is not None:
            signal.signal(signal.SIGALRM, self._previous_handler)
        return False


def configure_collector_for_workflow(collector):
    # Keep the material step bounded so a single slow source does not stall the whole workflow.
    collector.max_search_queries = min(getattr(collector, "max_search_queries", 6), 3)
    collector.max_search_results_per_query = min(getattr(collector, "max_search_results_per_query", 6), 4)
    collector.max_platform_search_queries = min(getattr(collector, "max_platform_search_queries", 4), 2)
    collector.max_platform_results_per_query = min(getattr(collector, "max_platform_results_per_query", 3), 2)
    collector.max_video_candidates = min(getattr(collector, "max_video_candidates", 12), 8)
    collector.max_enriched_candidates = min(getattr(collector, "max_enriched_candidates", 6), 4)
    collector.max_downloaded_search_videos = min(getattr(collector, "max_downloaded_search_videos", 3), 1)
    return collector


def get_selection_threshold(news_data):
    asset_summary = news_data.get("asset_summary", {})
    if not isinstance(asset_summary, dict):
        asset_summary = {}
    threshold = asset_summary.get("script_generation_threshold", asset_summary.get("content_fetch_threshold", 6))
    return max(normalize_int(threshold, 6), 0)


def get_eligible_ranked_items(news_data):
    ranked_items = news_data.get("ranked_items", [])
    if not isinstance(ranked_items, list):
        ranked_items = []
    threshold = get_selection_threshold(news_data)
    return [
        item for item in ranked_items
        if isinstance(item, dict) and normalize_int(item.get("score"), 0) >= threshold
    ]


def build_news_lookup(ranked_items):
    lookup = {
        "by_id": {},
        "by_link": {},
        "by_title": {},
    }
    for item in ranked_items:
        if not isinstance(item, dict):
            continue
        news_id = normalize_text(item.get("news_id"))
        link = normalize_text(item.get("link"))
        title = normalize_text(item.get("title")).lower()
        if news_id:
            lookup["by_id"][news_id] = item
        if link:
            lookup["by_link"][link] = item
        if title:
            lookup["by_title"][title] = item
    return lookup


def match_news(entry, lookup, ranked_items):
    if not isinstance(entry, dict):
        return None

    news_id = normalize_text(entry.get("news_id") or entry.get("id"))
    link = normalize_text(entry.get("link") or entry.get("url"))
    title = normalize_text(
        entry.get("title")
        or entry.get("headline")
        or entry.get("summary")
        or entry.get("text")
    )

    if news_id and news_id in lookup["by_id"]:
        return lookup["by_id"][news_id]
    if link and link in lookup["by_link"]:
        return lookup["by_link"][link]
    if title:
        lowered = title.lower()
        if lowered in lookup["by_title"]:
            return lookup["by_title"][lowered]
        for candidate in ranked_items:
            candidate_title = normalize_text(candidate.get("title")).lower()
            if candidate_title and (lowered in candidate_title or candidate_title in lowered):
                return candidate
    return None


def build_source_news(entry, matched_item):
    return {
        "news_id": normalize_text(
            entry.get("news_id") or entry.get("id") or matched_item.get("news_id")
        ),
        "title": normalize_text(
            entry.get("title")
            or entry.get("headline")
            or matched_item.get("title")
        ),
        "link": normalize_text(entry.get("link") or entry.get("url") or matched_item.get("link")),
        "selection_reason": normalize_text(entry.get("selection_reason")),
        "voiceover_segment": normalize_text(
            entry.get("voiceover_segment") or entry.get("script") or matched_item.get("douyin_script")
        ),
        "score": matched_item.get("score", 0),
    }


def build_clip_candidates(collected_news):
    candidates = []
    for item in collected_news:
        source_news = item.get("source_news", {})
        inventory = item.get("local_assets", {}).get("asset_inventory", [])
        if not inventory:
            candidates.append(
                {
                    "id": source_news.get("news_id") or item.get("news_id") or item.get("title", "news"),
                    "title": item.get("title", ""),
                    "script": source_news.get("voiceover_segment") or item.get("douyin_script") or item.get("title", ""),
                    "subtitle": source_news.get("voiceover_segment") or item.get("douyin_script") or item.get("title", ""),
                    "asset_path": "",
                    "asset_type": "image",
                    "duration_ms": 4500,
                    "source_news": [source_news],
                    "source_news_ids": [source_news.get("news_id")] if source_news.get("news_id") else [],
                    "selection_reason": source_news.get("selection_reason", ""),
                    "visual_tags": [],
                    "material_type": "missing",
                    "platform": "unknown",
                }
            )
            continue

        for index, asset in enumerate(inventory, start=1):
            asset_path = asset.get("path", "")
            asset_type = asset.get("type", "image")
            duration_ms = asset.get("duration_ms")
            if not isinstance(duration_ms, int) or duration_ms <= 0:
                duration_ms = 6000 if asset_type == "video" else 4500

            candidates.append(
                {
                    "id": f"{source_news.get('news_id') or item.get('news_id') or 'news'}_{index}",
                    "title": item.get("title", ""),
                    "script": source_news.get("voiceover_segment") or item.get("douyin_script") or item.get("title", ""),
                    "subtitle": source_news.get("voiceover_segment") or item.get("douyin_script") or item.get("title", ""),
                    "asset_path": asset_path,
                    "asset_type": "video" if asset_type == "video" else "image",
                    "duration_ms": duration_ms,
                    "source_news": [source_news],
                    "source_news_ids": [source_news.get("news_id")] if source_news.get("news_id") else [],
                    "selection_reason": source_news.get("selection_reason", ""),
                    "visual_tags": asset.get("visual_tags", []),
                    "material_type": asset.get("material_type", asset_type),
                    "platform": asset.get("platform", "unknown"),
                }
            )

    candidates.sort(
        key=lambda item: (
            0 if item.get("asset_type") == "video" else 1,
            -(len(item.get("visual_tags", [])) or 0),
            -int(item.get("duration_ms", 0) or 0),
            item.get("title", ""),
        )
    )
    return candidates


def summarize_assets(collected_news):
    summary = {
        "selected_news_count": len(collected_news),
        "downloaded_video_count": 0,
        "downloaded_image_count": 0,
        "news_with_primary_video": 0,
        "news_with_any_asset": 0,
        "platform_distribution": {},
    }

    for item in collected_news:
        local_assets = item.get("local_assets", {})
        asset_inventory = local_assets.get("asset_inventory", [])
        if asset_inventory:
            summary["news_with_any_asset"] += 1
        if local_assets.get("video"):
            summary["news_with_primary_video"] += 1
        for asset in asset_inventory:
            asset_type = asset.get("type")
            if asset_type == "video":
                summary["downloaded_video_count"] += 1
            elif asset_type == "image":
                summary["downloaded_image_count"] += 1
            platform = asset.get("platform")
            if platform:
                summary["platform_distribution"][platform] = summary["platform_distribution"].get(platform, 0) + 1
    return summary


def main():
    parser = argparse.ArgumentParser(description="Collect local materials for selected K-pop news")
    parser.add_argument("--rewrite", default="{}", help="JSON string from Agent1 rewrite output")
    parser.add_argument("--news-data", default="{}", help="JSON string containing ranked news items")
    parser.add_argument("--rewrite-file", default="", help="JSON file from Agent1 rewrite output")
    parser.add_argument("--news-data-file", default="", help="JSON file containing ranked news items")
    parser.add_argument("--output-file", default="", help="Optional JSON output file path")
    parser.add_argument("--download-dir", default="", help="Directory for downloaded materials")
    parser.add_argument("--max-items", type=int, default=3, help="Maximum selected news items to collect")
    parser.add_argument(
        "--item-timeout-seconds",
        type=int,
        default=75,
        help="Hard timeout for collecting one news item's materials",
    )
    args = parser.parse_args()

    rewrite_payload = read_json_arg(args.rewrite, args.rewrite_file, {})
    if isinstance(rewrite_payload, str):
        rewrite_payload = safe_json_loads(rewrite_payload, {})
    if isinstance(rewrite_payload, dict) and isinstance(rewrite_payload.get("rewrite_payload"), dict):
        rewrite_payload = rewrite_payload.get("rewrite_payload", {})
    if not isinstance(rewrite_payload, dict):
        rewrite_payload = {}

    news_data = read_json_arg(args.news_data, args.news_data_file, {})
    if isinstance(news_data, str):
        news_data = safe_json_loads(news_data, {})
    if not isinstance(news_data, dict):
        news_data = {}

    ranked_items = get_eligible_ranked_items(news_data)

    lookup = build_news_lookup(ranked_items)
    selected_news = rewrite_payload.get("selected_news", [])
    if not isinstance(selected_news, list):
        selected_news = []

    matched_pairs = []
    warnings = []

    for entry in selected_news:
        matched_item = match_news(entry, lookup, ranked_items)
        if matched_item is None:
            title = normalize_text(entry.get("title") or entry.get("headline") or entry)
            warnings.append(f"未在 ranked_items 中匹配到入选新闻: {title}")
            continue
        matched_pairs.append((entry, matched_item))
        if len(matched_pairs) >= max(args.max_items, 1):
            break

    if not matched_pairs:
        fallback_items = [item for item in ranked_items if isinstance(item, dict)]
        for item in fallback_items[: max(args.max_items, 1)]:
            matched_pairs.append(({}, item))
        if matched_pairs:
            warnings.append("Agent1 未返回可匹配的 selected_news，已回退到通过 weights 阈值的新闻进行素材抓取")
        else:
            warnings.append("没有任何新闻通过 weights.json 对应分数阈值，已跳过素材抓取")

    download_dir = args.download_dir or (
        "/home/node/app/downloads" if os.name != "nt" else os.path.join(os.getcwd(), "downloads")
    )
    collector = configure_collector_for_workflow(MediaCollector(download_base_dir=download_dir))

    collected_news = []
    for rewrite_entry, matched_item in matched_pairs:
        news_item = dict(matched_item)
        try:
            with item_timeout(args.item_timeout_seconds):
                local_assets = collector.process_news_item(news_item)
        except MaterialCollectionTimeoutError as exc:
            local_assets = {
                "folder_path": "",
                "images": [],
                "video": None,
                "asset_inventory": [],
                "cover_candidates": [],
                "video_search": {
                    "queries": [],
                    "keywords": [],
                    "selected_candidate_id": None,
                    "search_strategy": {},
                    "pool_summary": {},
                    "candidates": [],
                },
            }
            warnings.append(f"{news_item.get('title', '未知新闻')} 素材抓取超时: {exc}")
        except Exception as exc:
            local_assets = {
                "folder_path": "",
                "images": [],
                "video": None,
                "asset_inventory": [],
                "cover_candidates": [],
                "video_search": {
                    "queries": [],
                    "keywords": [],
                    "selected_candidate_id": None,
                    "search_strategy": {},
                    "pool_summary": {},
                    "candidates": [],
                },
            }
            warnings.append(f"{news_item.get('title', '未知新闻')} 素材抓取失败: {exc}")

        collected_item = dict(news_item)
        collected_item["source_news"] = build_source_news(rewrite_entry, matched_item)
        collected_item["local_assets"] = local_assets
        collected_news.append(collected_item)

    candidate_clips = build_clip_candidates(collected_news)
    result = {
        "status": "success",
        "rewrite_payload": rewrite_payload,
        "selected_news_count": len(collected_news),
        "collected_news": collected_news,
        "candidate_clips": candidate_clips,
        "asset_summary": summarize_assets(collected_news),
        "warnings": warnings,
    }
    write_json_file(args.output_file, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
