import argparse
import json

from deepseek_client import (
    build_session,
    read_env_file,
    request_with_retry,
    resolve_base_url,
    resolve_env_value,
)


DEFAULT_ENV_FILE = "/home/node/app/.env"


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
    directory = file_path.rsplit("/", 1)[0] if "/" in file_path else ""
    if "\\" in file_path:
        directory = file_path.rsplit("\\", 1)[0]
    if directory:
        import os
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


def build_ranked_lookup(ranked_items):
    lookup = {"by_id": {}, "by_link": {}, "by_title": {}}
    for item in ranked_items:
        news_id = normalize_text(item.get("news_id") or item.get("id"))
        link = normalize_text(item.get("link") or item.get("url"))
        title = normalize_text(item.get("title") or item.get("headline")).lower()
        if news_id:
            lookup["by_id"][news_id] = item
        if link:
            lookup["by_link"][link] = item
        if title:
            lookup["by_title"][title] = item
    return lookup


def match_ranked_item(entry, lookup, ranked_items):
    if not isinstance(entry, dict):
        return None

    news_id = normalize_text(entry.get("news_id") or entry.get("id"))
    link = normalize_text(entry.get("link") or entry.get("url"))
    title = normalize_text(entry.get("title") or entry.get("headline"))

    if news_id and news_id in lookup["by_id"]:
        return lookup["by_id"][news_id]
    if link and link in lookup["by_link"]:
        return lookup["by_link"][link]
    if title:
        lowered = title.lower()
        if lowered in lookup["by_title"]:
            return lookup["by_title"][lowered]
        for item in ranked_items:
            candidate_title = normalize_text(item.get("title") or item.get("headline")).lower()
            if candidate_title and (lowered in candidate_title or candidate_title in lowered):
                return item
    return None


def normalize_selected_news_entry(item, entry=None, fallback_reason="按权重评分与时效性回退选择"):
    entry = entry if isinstance(entry, dict) else {}
    title = normalize_text(item.get("title") or item.get("headline") or "K-pop 新闻")
    summary = normalize_text(
        entry.get("voiceover_segment")
        or item.get("douyin_script")
        or item.get("summary")
        or title
    )
    return {
        "news_id": normalize_text(item.get("news_id") or item.get("id")),
        "title": title,
        "link": normalize_text(item.get("link") or item.get("url")),
        "selection_reason": normalize_text(entry.get("selection_reason")) or fallback_reason,
        "voiceover_segment": summary,
        "score": normalize_int(item.get("score"), 0),
    }


def filter_candidate_clips(candidate_clips, allowed_news_ids):
    if not isinstance(candidate_clips, list):
        return []
    if not allowed_news_ids:
        return []

    allowed = set(filter(None, allowed_news_ids))
    filtered = []
    for clip in candidate_clips:
        if not isinstance(clip, dict):
            continue
        clip_news_ids = clip.get("source_news_ids", [])
        if not isinstance(clip_news_ids, list):
            clip_news_ids = []
        clip_id = normalize_text(clip.get("id"))
        if clip_id in allowed or any(normalize_text(news_id) in allowed for news_id in clip_news_ids):
            filtered.append(clip)
    return filtered


def extract_api_content(result):
    content = result.get("choices", [{}])[0].get("message", {}).get("content", "{}")
    if isinstance(content, list):
        text_parts = []
        for item in content:
            if isinstance(item, dict) and item.get("text"):
                text_parts.append(str(item["text"]))
            elif isinstance(item, str):
                text_parts.append(item)
        content = "\n".join(text_parts)
    return safe_json_loads(content, {})


def build_selected_news_fallback(news_data, limit=3):
    ranked_items = get_eligible_ranked_items(news_data)
    selected_news = []
    for item in ranked_items[: max(limit, 1)]:
        if isinstance(item, dict):
            selected_news.append(normalize_selected_news_entry(item))
    return selected_news


def build_asset_needs_fallback(candidate_clips, allowed_news_ids=None):
    asset_needs = []
    filtered_candidate_clips = filter_candidate_clips(candidate_clips, allowed_news_ids or [])
    if not filtered_candidate_clips:
        return asset_needs

    seen_news_ids = set()
    for clip in filtered_candidate_clips[:6]:
        news_ids = clip.get("source_news_ids", [])
        if not isinstance(news_ids, list):
            news_ids = []
        news_id = normalize_text(news_ids[0] if news_ids else "")
        if news_id and news_id in seen_news_ids:
            continue
        if news_id:
            seen_news_ids.add(news_id)
        asset_needs.append(
            {
                "news_id": news_id,
                "preferred_asset_type": normalize_text(clip.get("asset_type") or "video"),
                "visual_focus": normalize_text(clip.get("title") or "新闻相关画面"),
                "notes": "优先使用已抓取本地素材，不足时补充相关新闻画面或图片",
            }
        )
    return asset_needs


def build_fallback_rewrite(news_data):
    candidate_clips = news_data.get("candidate_clips", [])
    selected_news = build_selected_news_fallback(news_data)
    selected_news_ids = [item.get("news_id") for item in selected_news if item.get("news_id")]
    if selected_news:
        headline_hook = normalize_text(selected_news[0].get("title")) or "韩娱热点速报"
        voiceover_script = " ".join(
            item.get("voiceover_segment", "") for item in selected_news if item.get("voiceover_segment")
        ).strip()
    else:
        headline_hook = "韩娱热点速报"
        voiceover_script = ""

    return {
        "voiceover_script": voiceover_script,
        "headline_hook": headline_hook,
        "selected_news": selected_news,
        "asset_needs": build_asset_needs_fallback(candidate_clips, selected_news_ids),
    }


def call_script_model(payload, env_file, timeout, retries):
    env_values = read_env_file(env_file)
    api_key = resolve_env_value("SCRIPT_AGENT_API_KEY", env_values, fallback_env_name="DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("SCRIPT_AGENT_API_KEY is not set")

    model = (
        resolve_env_value("SCRIPT_AGENT_MODEL", env_values)
        or resolve_env_value("WRITING_AGENT_MODEL", env_values)
        or "deepseek-chat"
    )
    base_url = resolve_base_url("SCRIPT_AGENT_BASE_URL", env_values)
    session = build_session(api_key)
    request_payload = dict(payload)
    request_payload["model"] = model
    result = request_with_retry(session, base_url, request_payload, timeout, retries)
    return model, result


def build_model_payload(news_data):
    ranked_items = get_eligible_ranked_items(news_data)
    asset_summary = news_data.get("asset_summary", {})
    candidate_clips = news_data.get("candidate_clips", [])
    allowed_news_ids = [
        normalize_text(item.get("news_id") or item.get("id"))
        for item in ranked_items
        if isinstance(item, dict) and normalize_text(item.get("news_id") or item.get("id"))
    ]

    return {
        "response_format": {"type": "json_object"},
        "messages": [
            {
                "role": "system",
                "content": (
                    "你是一个专门负责 K-pop 新闻短视频口播文案的 Agent。"
                    "请基于输入新闻，筛选最适合做 45-90 秒抖音新闻视频的内容，"
                    "输出严格 JSON，必须包含字段：voiceover_script、headline_hook、selected_news、asset_needs。"
                    "selected_news 必须是对象数组，每项包含 news_id、title、link、selection_reason、voiceover_segment、score。"
                    "asset_needs 必须是对象数组，每项包含 news_id、preferred_asset_type、visual_focus、notes。"
                    "只能从 eligible_ranked_items 中选择新闻，禁止选择 score 低于阈值或未出现在允许列表中的新闻。"
                    "要求口播节奏紧凑、信息密度高、开头 1-3 秒有钩子，禁止伪造新闻链接、素材路径或事实。"
                ),
            },
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "selection_threshold": get_selection_threshold(news_data),
                        "allowed_news_ids": allowed_news_ids,
                        "eligible_ranked_items": ranked_items,
                        "asset_summary": asset_summary,
                        "candidate_clips": filter_candidate_clips(candidate_clips, allowed_news_ids)[:10],
                    },
                    ensure_ascii=False,
                ),
            },
        ],
        "temperature": 0.6,
    }


def main():
    parser = argparse.ArgumentParser(description="Dedicated script agent for K-pop news short-video voiceover generation")
    parser.add_argument("--news-data", default="{}", help="JSON string containing ranked news items and optional asset summary")
    parser.add_argument("--news-data-file", default="", help="JSON file containing ranked news items and optional asset summary")
    parser.add_argument("--output-file", default="", help="Optional JSON output file path")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE, help="Environment file path")
    parser.add_argument("--timeout", type=int, default=120, help="HTTP timeout")
    parser.add_argument("--retries", type=int, default=3, help="HTTP retry count")
    args = parser.parse_args()

    news_data = read_json_arg(args.news_data, args.news_data_file, {})
    if isinstance(news_data, str):
        news_data = safe_json_loads(news_data, {})
    if not isinstance(news_data, dict):
        news_data = {}

    rewrite_payload = build_fallback_rewrite(news_data)
    eligible_ranked_items = get_eligible_ranked_items(news_data)
    warnings = []
    model_used = ""
    agent_mode = "fallback"
    raw_result = {}

    try:
        payload = build_model_payload(news_data)
        model_used, raw_result = call_script_model(payload, args.env_file, args.timeout, args.retries)
        parsed = extract_api_content(raw_result)
        if not isinstance(parsed, dict):
            raise ValueError("script agent did not return a JSON object")

        selected_news = parsed.get("selected_news", [])
        asset_needs = parsed.get("asset_needs", [])
        if not isinstance(selected_news, list):
            selected_news = []
        if not isinstance(asset_needs, list):
            asset_needs = []

        allowed_lookup = build_ranked_lookup(eligible_ranked_items)
        normalized_selected_news = []
        dropped_count = 0
        for entry in selected_news:
            matched_item = match_ranked_item(entry, allowed_lookup, eligible_ranked_items)
            if matched_item is None:
                dropped_count += 1
                continue
            normalized_selected_news.append(normalize_selected_news_entry(matched_item, entry))

        selected_news = normalized_selected_news
        if dropped_count:
            warnings.append(f"文案 Agent 返回了 {dropped_count} 条不符合 weights 阈值的新闻，已自动丢弃")

        rewrite_payload = {
            "voiceover_script": normalize_text(parsed.get("voiceover_script")),
            "headline_hook": normalize_text(parsed.get("headline_hook")) or rewrite_payload.get("headline_hook", ""),
            "selected_news": selected_news,
            "asset_needs": asset_needs,
        }

        if not rewrite_payload["selected_news"]:
            rewrite_payload["selected_news"] = build_selected_news_fallback(news_data)
        if not rewrite_payload["asset_needs"]:
            selected_news_ids = [item.get("news_id") for item in rewrite_payload["selected_news"] if item.get("news_id")]
            rewrite_payload["asset_needs"] = build_asset_needs_fallback(
                news_data.get("candidate_clips", []),
                selected_news_ids,
            )

        agent_mode = "model"
    except Exception as exc:
        warnings.append(f"文案 Agent 调用失败，已回退到本地文案整理方案: {exc}")

    if not rewrite_payload.get("selected_news"):
        warnings.append("当前没有任何新闻通过 weights.json 对应分数阈值，已跳过入稿新闻筛选")

    result = {
        "status": "success",
        "agent_mode": agent_mode,
        "model_used": model_used,
        "rewrite_payload": rewrite_payload,
        "warnings": warnings,
        "raw_api_status": raw_result.get("status", "ok") if isinstance(raw_result, dict) else "ok",
    }
    write_json_file(args.output_file, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
