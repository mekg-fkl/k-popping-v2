import argparse
import json
import logging
import re
from collections import Counter
from datetime import datetime, timezone
from urllib.parse import parse_qs, unquote, urljoin, urlparse

import requests
import yt_dlp
from bs4 import BeautifulSoup

from scraper import NewsScraper
from video_sample_analyzer import analyze_video_samples


logging.basicConfig(level=logging.INFO, format="%(asctime)s - %(levelname)s - %(message)s")
logger = logging.getLogger(__name__)


PLATFORM_DISCOVERY_SPECS = {
    "youtube": {
        "site_query": "site:youtube.com/watch OR site:youtube.com/shorts",
        "feature_hints": ["shorts", "news", "performance"],
    },
    "tiktok": {
        "site_query": "site:tiktok.com",
        "feature_hints": ["news", "performance", "fancam"],
    },
    "instagram": {
        "site_query": "site:instagram.com/reel OR site:instagram.com/p",
        "feature_hints": ["reel", "behind", "performance"],
    },
    "naver_tv": {
        "site_query": "site:tv.naver.com",
        "feature_hints": ["clip", "news", "stage"],
    },
}


def normalize_text(text):
    return re.sub(r"\s+", " ", str(text or "")).strip()


def safe_json_loads(raw, default):
    if raw is None:
        return default
    if isinstance(raw, (dict, list)):
        return raw
    text = str(raw).strip()
    if not text:
        return default
    try:
        return json.loads(text)
    except Exception:
        return default


def normalize_selected_news(selected_news):
    normalized = []
    for item in selected_news or []:
        if isinstance(item, str):
            title = normalize_text(item)
            if title:
                normalized.append({"title": title})
            continue
        if not isinstance(item, dict):
            continue
        title = normalize_text(
            item.get("title")
            or item.get("headline")
            or item.get("summary")
            or item.get("text")
        )
        if title:
            normalized.append({"title": title, "link": item.get("link", "")})
    return normalized


def build_context_terms(rewrite_payload, news_data):
    weighted_terms = []
    selected_news = normalize_selected_news(rewrite_payload.get("selected_news", []))

    def add_term(term, weight):
        cleaned = normalize_text(term)
        if len(cleaned) < 2:
            return
        lowered = cleaned.lower()
        if lowered in {
            "kpop", "k-pop", "news", "shorts", "video", "update",
            "breaking", "hot", "idol", "korean", "entertainment"
        }:
            return
        weighted_terms.append((cleaned, weight))

    for item in selected_news[:5]:
        add_term(item.get("title"), 4.5)

    add_term(rewrite_payload.get("headline_hook", ""), 2.4)

    voiceover = normalize_text(rewrite_payload.get("voiceover_script", ""))
    for phrase in re.findall(r"\b[A-Z][A-Za-z0-9&'.-]+(?:\s+[A-Z][A-Za-z0-9&'.-]+){0,2}\b", voiceover):
        add_term(phrase, 2.6)

    for clip in (news_data.get("candidate_clips") or [])[:6]:
        if isinstance(clip, dict):
            add_term(clip.get("title"), 3.0)

    for item in (news_data.get("ranked_items") or [])[:8]:
        if not isinstance(item, dict):
            continue
        add_term(item.get("title"), 2.8)
        for keyword in item.get("matched_keywords", []) or []:
            add_term(keyword, 2.0)

    token_counts = {}
    text_blob = " ".join([
        voiceover,
        " ".join(item.get("title", "") for item in selected_news),
        " ".join(
            normalize_text(item.get("summary", ""))
            for item in (news_data.get("ranked_items") or [])[:8]
            if isinstance(item, dict)
        ),
    ])
    for token in re.findall(r"[A-Za-z][A-Za-z0-9&'.-]{2,}", text_blob):
        lowered = token.lower()
        if lowered in {
            "with", "from", "this", "that", "will", "news", "video",
            "update", "shorts", "official", "group", "their", "about"
        }:
            continue
        token_counts[lowered] = token_counts.get(lowered, 0) + 1

    for token, count in sorted(token_counts.items(), key=lambda item: (-item[1], -len(item[0]))):
        if count < 2:
            continue
        add_term(token, 1.6 + min(count * 0.2, 0.8))
        if len(weighted_terms) >= 30:
            break

    deduped = []
    seen = set()
    for term, weight in sorted(weighted_terms, key=lambda item: (-item[1], -len(item[0]))):
        lowered = term.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        deduped.append({"term": term, "weight": round(weight, 2)})
        if len(deduped) >= 14:
            break
    return deduped


def build_queries(rewrite_payload, news_data, max_queries=10):
    context_terms = build_context_terms(rewrite_payload, news_data)
    selected_news = normalize_selected_news(rewrite_payload.get("selected_news", []))

    queries = []

    def add_query(value):
        cleaned = normalize_text(value)
        if not cleaned:
            return
        lowered = cleaned.lower()
        if lowered not in [item.lower() for item in queries]:
            queries.append(cleaned)

    for item in selected_news[:2]:
        add_query(f"{item.get('title', '')} shorts")
        add_query(f"{item.get('title', '')} news")
        add_query(f"{item.get('title', '')} performance")
        add_query(f"{item.get('title', '')} interview")

    top_terms = [item["term"] for item in context_terms[:6]]
    if top_terms:
        add_query(f"{' '.join(top_terms[:2])} shorts")
        add_query(f"{' '.join(top_terms[:3])} update")
        add_query(f"{top_terms[0]} kpop news")
        add_query(f"{top_terms[0]} performance")
        add_query(f"{top_terms[0]} official")

    add_query("kpop news shorts")
    return queries[:max_queries], context_terms


def build_discovery_plan(queries, context_terms, max_tasks=10):
    plan = []
    seen = set()
    top_terms = [item["term"] for item in context_terms[:5]]

    def add_task(query, platform, feature_hint="", account_type="general"):
        cleaned = normalize_text(query)
        if not cleaned:
            return
        key = (cleaned.lower(), platform, feature_hint, account_type)
        if key in seen:
            return
        seen.add(key)
        plan.append({
            "query": cleaned,
            "platform": platform,
            "feature_hint": feature_hint,
            "account_type": account_type,
        })

    for query in queries[:3]:
        add_task(query, "youtube", "shorts", "news_media")
        add_task(query, "tiktok", "news", "news_media")
        add_task(query, "instagram", "reel", "official_artist")
        add_task(query, "naver_tv", "clip", "broadcast_media")

    if top_terms:
        pivot = top_terms[0]
        add_task(f"{pivot} breaking update", "youtube", "news", "news_media")
        add_task(f"{pivot} performance clip", "tiktok", "performance", "fan_creator")
        add_task(f"{pivot} backstage", "instagram", "behind", "official_artist")
        add_task(f"{pivot} stage clip", "naver_tv", "stage", "broadcast_media")

    return plan[:max_tasks]


def is_placeholder_title(title):
    lowered = normalize_text(title).lower()
    return any(keyword in lowered for keyword in [
        "page not found",
        "not found",
        "页面不见了",
        "页面不存在",
        "error",
        "404"
    ])


def score_dynamic_candidate(entry, context_terms):
    title = normalize_text(entry.get("title", "")).lower()
    description = normalize_text(entry.get("description", "")).lower()
    channel = normalize_text(entry.get("uploader", "") or entry.get("channel", "")).lower()
    text = " ".join([title, description, channel])

    score = 0.0
    matched_terms = []
    for term_info in context_terms:
        lowered = term_info["term"].lower()
        if lowered and lowered in text:
            score += 0.08 * min(term_info["weight"], 3.5)
            matched_terms.append(term_info["term"])

    duration = entry.get("duration")
    if isinstance(duration, (int, float)):
        if 15 <= duration <= 120:
            score += 0.18
        elif duration <= 240:
            score += 0.1
        elif duration > 900:
            score -= 0.08

    if any(keyword in text for keyword in ["shorts", "news", "update", "breaking", "fancam", "performance"]):
        score += 0.08

    view_count = entry.get("view_count")
    if isinstance(view_count, (int, float)):
        if view_count >= 1000000:
            score += 0.14
        elif view_count >= 100000:
            score += 0.08
        elif view_count >= 10000:
            score += 0.04

    if any(keyword in channel for keyword in ["news", "official", "entertainment", "music", "kpop"]):
        score += 0.05

    return round(max(0.0, min(score, 0.98)), 3), matched_terms[:6]


def extract_search_result_url(href):
    absolute_href = urljoin("https://duckduckgo.com", href or "")
    parsed = urlparse(absolute_href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        redirected = parse_qs(parsed.query).get("uddg", [""])[0]
        if redirected:
            return unquote(redirected)
    return absolute_href


def parse_search_results(html, engine_name):
    soup = BeautifulSoup(html, "lxml")
    results = []
    if engine_name == "duckduckgo":
        for node in soup.select(".result"):
            link_tag = node.select_one(".result__a")
            if not link_tag:
                continue
            snippet_tag = node.select_one(".result__snippet")
            results.append({
                "url": extract_search_result_url(link_tag.get("href", "")),
                "title": normalize_text(link_tag.get_text(" ", strip=True)),
                "snippet": normalize_text(snippet_tag.get_text(" ", strip=True)) if snippet_tag else "",
            })
    elif engine_name == "bing":
        for node in soup.select("li.b_algo"):
            link_tag = node.select_one("h2 a")
            if not link_tag:
                continue
            snippet_tag = node.select_one(".b_caption p")
            results.append({
                "url": link_tag.get("href", ""),
                "title": normalize_text(link_tag.get_text(" ", strip=True)),
                "snippet": normalize_text(snippet_tag.get_text(" ", strip=True)) if snippet_tag else "",
            })
    return results


def matches_platform_result(url, platform_key):
    parsed = urlparse(url or "")
    netloc = parsed.netloc.lower()
    path = (parsed.path or "").lower()
    if platform_key == "youtube":
        return "youtube.com" in netloc and (path.startswith("/watch") or path.startswith("/shorts/"))
    if platform_key == "tiktok":
        return "tiktok.com" in netloc and (re.search(r"/@[^/]+/(video|photo)/", path) is not None or path.startswith("/t/"))
    if platform_key == "instagram":
        return "instagram.com" in netloc and any(path.startswith(prefix) for prefix in ("/reel/", "/p/", "/tv/"))
    if platform_key == "naver_tv":
        return "tv.naver.com" in netloc and ("/v/" in path or "/embed/" in path)
    return False


def infer_account_type(text, preferred="general"):
    lowered = normalize_text(text).lower()
    if any(keyword in lowered for keyword in ["official", "entertainment", "labels", "music", "records"]):
        return "official_artist"
    if any(keyword in lowered for keyword in ["news", "dispatch", "media", "tv", "breaking"]):
        return "news_media"
    if any(keyword in lowered for keyword in ["fan", "fancam", "edit", "archive"]):
        return "fan_creator"
    if any(keyword in lowered for keyword in ["broadcast", "showcase", "mnet", "kbs", "sbs"]):
        return "broadcast_media"
    return preferred or "general"


def extract_content_signals(text):
    lowered = normalize_text(text).lower()
    signals = []
    signal_map = {
        "short_form": ["shorts", "reel", "tiktok"],
        "news": ["news", "update", "breaking", "headline"],
        "performance": ["performance", "stage", "dance practice", "live clip"],
        "behind": ["behind", "backstage", "making"],
        "fancam": ["fancam", "focus cam"],
        "interview": ["interview", "press", "showcase"],
    }
    for label, keywords in signal_map.items():
        if any(keyword in lowered for keyword in keywords):
            signals.append(label)
    return signals[:6]


def score_public_sample(metadata, context_terms, platform, account_type="", feature_hint=""):
    title = normalize_text(metadata.get("title", "")).lower()
    description = normalize_text(metadata.get("description", "")).lower()
    author = normalize_text(metadata.get("author", "") or metadata.get("creator", "")).lower()
    text = " ".join([title, description, author, feature_hint.lower()])
    score = 0.0
    matched_terms = []

    for term_info in context_terms:
        lowered = term_info["term"].lower()
        if lowered and lowered in text:
            score += 0.08 * min(term_info["weight"], 3.5)
            matched_terms.append(term_info["term"])

    duration_ms = metadata.get("duration_ms")
    if isinstance(duration_ms, (int, float)):
        if 10000 <= duration_ms <= 120000:
            score += 0.18
        elif duration_ms <= 300000:
            score += 0.1

    if feature_hint and feature_hint.lower() in text:
        score += 0.06
    if any(keyword in text for keyword in ["shorts", "reel", "news", "update", "performance", "clip"]):
        score += 0.08
    if platform in {"tiktok", "instagram"}:
        score += 0.03
    if account_type in {"official_artist", "news_media", "broadcast_media"}:
        score += 0.05

    return round(max(0.0, min(score, 0.98)), 3), matched_terms[:6]


def to_public_sample(metadata, discovery_task, relevance_score, matched_terms):
    text_blob = " ".join([
        metadata.get("title", ""),
        metadata.get("description", ""),
        metadata.get("author", ""),
        metadata.get("creator", ""),
    ])
    account_type = infer_account_type(text_blob, discovery_task.get("account_type", "general"))
    content_signals = extract_content_signals(text_blob)
    return {
        "status": "success",
        "platform": discovery_task.get("platform", metadata.get("platform", "")),
        "label": "dynamic_discovery",
        "url": metadata.get("url", ""),
        "title": normalize_text(metadata.get("title", "")),
        "description": normalize_text(metadata.get("description", "")),
        "author": normalize_text(metadata.get("author", "")),
        "creator": normalize_text(metadata.get("creator", metadata.get("author", ""))),
        "hashtags": metadata.get("hashtags", [])[:8],
        "thumbnail_url": metadata.get("thumbnail_url", ""),
        "duration_ms": metadata.get("duration_ms"),
        "fetched_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sample_source": "platform_search",
        "discovery_query": discovery_task.get("query", ""),
        "discovery_platform": discovery_task.get("platform", ""),
        "account_type": account_type,
        "feature_hint": discovery_task.get("feature_hint", ""),
        "relevance_score": relevance_score,
        "matched_terms": matched_terms,
        "content_signals": content_signals,
    }


def to_dynamic_sample(entry, query, relevance_score, matched_terms):
    duration = entry.get("duration")
    duration_ms = int(duration * 1000) if isinstance(duration, (int, float)) else None
    hashtags = [tag.strip("#") for tag in re.findall(r"#([^\s#]+)", entry.get("description", "") or "")]
    return {
        "status": "success",
        "platform": "youtube",
        "label": "dynamic_discovery",
        "url": entry.get("webpage_url") or entry.get("url", ""),
        "title": normalize_text(entry.get("title", "")),
        "description": normalize_text(entry.get("description", "")),
        "author": normalize_text(entry.get("uploader", "") or entry.get("channel", "")),
        "creator": normalize_text(entry.get("uploader", "") or entry.get("channel", "")),
        "hashtags": hashtags[:8],
        "thumbnail_url": entry.get("thumbnail", ""),
        "duration_ms": duration_ms,
        "fetched_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "sample_source": "dynamic_search",
        "discovery_query": query,
        "discovery_platform": "youtube",
        "account_type": infer_account_type(
            " ".join([
                entry.get("title", ""),
                entry.get("description", ""),
                entry.get("uploader", "") or entry.get("channel", ""),
            ]),
            "news_media",
        ),
        "relevance_score": relevance_score,
        "matched_terms": matched_terms,
        "content_signals": extract_content_signals(
            " ".join([
                entry.get("title", ""),
                entry.get("description", ""),
                entry.get("uploader", "") or entry.get("channel", ""),
            ])
        ),
        "view_count": entry.get("view_count"),
    }


def search_dynamic_samples(queries, context_terms, max_results_per_query=5, max_samples=8):
    if not queries:
        return []

    try:
        requests.get("https://www.youtube.com", timeout=3)
    except Exception as exc:
        logger.warning("Skipping direct YouTube search because connectivity probe failed: %s", exc)
        return []

    ydl_opts = {
        "quiet": True,
        "no_warnings": True,
        "skip_download": True,
        "ignoreerrors": True,
        "noplaylist": True,
    }

    samples = []
    seen_urls = set()

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            for query in queries:
                logger.info("Searching dynamic viral samples for query: %s", query)
                try:
                    result = ydl.extract_info(f"ytsearch{max_results_per_query}:{query}", download=False)
                except Exception as exc:
                    logger.warning("Dynamic search failed for '%s': %s", query, exc)
                    continue

                for entry in result.get("entries", []) or []:
                    if not entry:
                        continue
                    url = entry.get("webpage_url") or entry.get("url")
                    if url and url.startswith("/watch"):
                        url = f"https://www.youtube.com{url}"
                    if not url or url in seen_urls:
                        continue

                    relevance_score, matched_terms = score_dynamic_candidate(entry, context_terms)
                    if relevance_score < 0.2:
                        continue

                    seen_urls.add(url)
                    entry["webpage_url"] = url
                    samples.append(to_dynamic_sample(entry, query, relevance_score, matched_terms))
                    if len(samples) >= max_samples:
                        return samples
    except Exception as exc:
        logger.warning("Dynamic search bootstrap failed: %s", exc)

    return samples


def search_platform_dynamic_samples(discovery_plan, context_terms, scraper, max_results_per_query=4, max_samples=10):
    if not discovery_plan:
        return []

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/123.0.0.0 Safari/537.36",
        "Accept-Language": "en-US,en;q=0.9",
    }
    search_engines = [
        ("bing", "https://www.bing.com/search"),
        ("duckduckgo", "https://html.duckduckgo.com/html/"),
    ]
    samples = []
    seen_urls = set()

    for task in discovery_plan:
        spec = PLATFORM_DISCOVERY_SPECS.get(task["platform"])
        if not spec:
            continue

        query_variants = [task["query"]]
        if task.get("feature_hint"):
            variant = f"{task['query']} {task['feature_hint']}"
            if variant.lower() not in [item.lower() for item in query_variants]:
                query_variants.append(variant)

        for query_variant in query_variants:
            search_query = f"{query_variant} {spec['site_query']}"
            task_added = 0
            for engine_name, engine_url in search_engines:
                try:
                    response = requests.get(
                        engine_url,
                        params={"q": search_query},
                        headers=headers,
                        timeout=5,
                        verify=False,
                    )
                    response.raise_for_status()
                except Exception as exc:
                    logger.warning("Platform sample search failed on %s for '%s': %s", engine_name, query_variant, exc)
                    continue

                for result in parse_search_results(response.text, engine_name):
                    url = result.get("url", "")
                    if not url or url in seen_urls or not matches_platform_result(url, task["platform"]):
                        continue

                    metadata = scraper.fetch_public_video_metadata(url, platform=task["platform"], label="dynamic_discovery")
                    if metadata.get("status") != "success":
                        continue
                    metadata["title"] = metadata.get("title") or result.get("title", "")
                    metadata["description"] = metadata.get("description") or result.get("snippet", "")
                    metadata["platform"] = task["platform"]

                    relevance_score, matched_terms = score_public_sample(
                        metadata,
                        context_terms,
                        platform=task["platform"],
                        account_type=task.get("account_type", ""),
                        feature_hint=task.get("feature_hint", ""),
                    )
                    if relevance_score < 0.18:
                        continue

                    seen_urls.add(url)
                    samples.append(to_public_sample(metadata, task, relevance_score, matched_terms))
                    task_added += 1
                    if len(samples) >= max_samples:
                        return samples
                    if task_added >= max_results_per_query:
                        break
                if task_added >= max_results_per_query:
                    break
                if len(samples) >= max_samples:
                    return samples
    return samples


def score_rss_item(item, context_terms):
    text = " ".join([
        normalize_text(item.get("title", "")).lower(),
        normalize_text(item.get("summary", "")).lower(),
        normalize_text(item.get("source", "")).lower(),
    ])
    score = 0.0
    matched_terms = []
    for term_info in context_terms:
        lowered = term_info["term"].lower()
        if lowered and lowered in text:
            score += 0.08 * min(term_info["weight"], 3.5)
            matched_terms.append(term_info["term"])
    if "youtube" in text or "mv" in text or "teaser" in text:
        score += 0.06
    return round(max(0.0, min(score, 0.9)), 3), matched_terms[:6]


def search_official_rss_samples(scraper, context_terms, max_samples=6):
    samples = []
    seen_urls = set()
    try:
        rss_items = scraper._fetch_youtube_rss()
    except Exception as exc:
        logger.warning("Official RSS discovery failed: %s", exc)
        return []

    ranked_items = []
    fallback_ranked_items = []
    for item in rss_items or []:
        if not isinstance(item, dict):
            continue
        score, matched_terms = score_rss_item(item, context_terms)
        if score >= 0.08:
            ranked_items.append((score, matched_terms, item))
        fallback_ranked_items.append((score, matched_terms, item))

    source_ranked_items = ranked_items or sorted(fallback_ranked_items, key=lambda entry: entry[0], reverse=True)[:max_samples]
    for score, matched_terms, item in sorted(source_ranked_items, key=lambda entry: entry[0], reverse=True):
        url = item.get("link")
        title = normalize_text(item.get("title", ""))
        if not url or not title or is_placeholder_title(title) or url in seen_urls:
            continue
        seen_urls.add(url)
        samples.append({
            "status": "success",
            "platform": "youtube",
            "label": item.get("source", "YouTube"),
            "url": url,
            "title": title,
            "description": normalize_text(item.get("summary", "")),
            "author": normalize_text(item.get("source", "")),
            "creator": normalize_text(item.get("source", "")),
            "hashtags": [tag.strip("#") for tag in re.findall(r"#([^\s#]+)", item.get("summary", "") or "")][:8],
            "thumbnail_url": item.get("image_url", ""),
            "duration_ms": None,
            "fetched_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
            "sample_source": "official_rss_discovery",
            "discovery_query": "",
            "relevance_score": score,
            "matched_terms": matched_terms,
        })
        if len(samples) >= max_samples:
            break
    return samples


def filter_fallback_samples(samples):
    filtered = []
    seen_urls = set()
    for sample in samples or []:
        if not isinstance(sample, dict):
            continue
        if sample.get("status") != "success":
            continue
        url = sample.get("url")
        title = normalize_text(sample.get("title", ""))
        if not url or not title or is_placeholder_title(title) or url in seen_urls:
            continue
        seen_urls.add(url)
        sample["sample_source"] = "static_seed_fallback"
        filtered.append(sample)
    return filtered


def discover_samples(rewrite_payload, news_data, seeds_file, max_samples=8):
    scraper = NewsScraper()
    queries, context_terms = build_queries(rewrite_payload, news_data)
    discovery_plan = build_discovery_plan(queries, context_terms)
    dynamic_samples = search_dynamic_samples(queries, context_terms, max_samples=max_samples)
    platform_samples = search_platform_dynamic_samples(discovery_plan, context_terms, scraper, max_samples=max_samples)
    rss_samples = []
    if len(dynamic_samples) + len(platform_samples) < max_samples:
        rss_samples = search_official_rss_samples(scraper, context_terms, max_samples=max_samples)

    fallback_samples = []
    if len(dynamic_samples) + len(platform_samples) + len(rss_samples) < max_samples:
        fallback_output = scraper.collect_viral_video_samples(seeds_file)
        fallback_samples = filter_fallback_samples(fallback_output.get("samples", []))

    merged_samples = []
    seen_urls = set()
    dynamic_count = 0
    platform_count = 0
    rss_count = 0
    fallback_count = 0

    for sample in dynamic_samples + platform_samples + rss_samples + fallback_samples:
        url = sample.get("url")
        if not url or url in seen_urls:
            continue
        seen_urls.add(url)
        merged_samples.append(sample)
        if sample.get("sample_source") == "dynamic_search":
            dynamic_count += 1
        elif sample.get("sample_source") == "platform_search":
            platform_count += 1
        elif sample.get("sample_source") == "official_rss_discovery":
            rss_count += 1
        else:
            fallback_count += 1
        if len(merged_samples) >= max_samples:
            break

    if (dynamic_count or platform_count) and (rss_count or fallback_count):
        mode = "dynamic_with_fallback"
    elif dynamic_count and platform_count:
        mode = "multi_platform_dynamic"
    elif rss_count and fallback_count:
        mode = "rss_with_fallback"
    elif dynamic_count or platform_count:
        mode = "dynamic_only"
    elif rss_count:
        mode = "rss_only"
    elif fallback_count:
        mode = "fallback_only"
    else:
        mode = "empty"

    platform_counter = Counter(sample.get("platform", "unknown") for sample in merged_samples)
    analysis_payload = analyze_video_samples(merged_samples, max_analysis_count=min(max_samples, 4))
    analyzed_samples = analysis_payload.get("samples", merged_samples)
    analysis_summary = analysis_payload.get("summary", {})
    analysis_tools = analysis_payload.get("tools", {})

    return {
        "status": "success",
        "mode": mode,
        "seed_count": len(fallback_samples),
        "dynamic_query_count": len(queries),
        "dynamic_sample_count": dynamic_count,
        "platform_search_sample_count": platform_count,
        "rss_sample_count": rss_count,
        "fallback_sample_count": fallback_count,
        "sample_count": len(merged_samples),
        "discovery_queries": queries,
        "discovery_terms": context_terms[:8],
        "discovery_plan": discovery_plan,
        "platform_sample_distribution": dict(platform_counter),
        "video_analysis_summary": analysis_summary,
        "video_analysis_tools": analysis_tools,
        "samples": analyzed_samples,
    }


def main():
    parser = argparse.ArgumentParser(description="Discover dynamic viral video samples for K-pop news editing")
    parser.add_argument("--rewrite", default="{}", help="JSON string from AI rewrite output")
    parser.add_argument("--news-data", default="{}", help="JSON string with candidate_clips/ranked_items")
    parser.add_argument("--seeds", default="data/viral_video_seeds.json", help="Fallback seeds file path")
    parser.add_argument("--max-samples", type=int, default=8, help="Maximum samples to return")
    args = parser.parse_args()

    rewrite_payload = safe_json_loads(args.rewrite, {})
    if isinstance(rewrite_payload, str):
        rewrite_payload = safe_json_loads(rewrite_payload, {})
    if not isinstance(rewrite_payload, dict):
        rewrite_payload = {}

    news_data = safe_json_loads(args.news_data, {})
    if isinstance(news_data, str):
        news_data = safe_json_loads(news_data, {})
    if not isinstance(news_data, dict):
        news_data = {}

    try:
        result = discover_samples(rewrite_payload, news_data, args.seeds, max_samples=args.max_samples)
    except Exception as exc:
        result = {
            "status": "error",
            "mode": "error",
            "seed_count": 0,
            "dynamic_query_count": 0,
            "dynamic_sample_count": 0,
            "platform_search_sample_count": 0,
            "rss_sample_count": 0,
            "fallback_sample_count": 0,
            "sample_count": 0,
            "discovery_queries": [],
            "discovery_terms": [],
            "discovery_plan": [],
            "platform_sample_distribution": {},
            "video_analysis_summary": {},
            "video_analysis_tools": {},
            "samples": [],
            "error": str(exc),
        }

    print(json.dumps(result))


if __name__ == "__main__":
    main()
