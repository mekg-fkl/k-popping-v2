import time
import sys
import os
import json
import logging
import argparse
import requests
from datetime import datetime
from scraper import NewsScraper
from analyzer import NewsAnalyzer
from image_generator import NewsImageGenerator

# 忽略 urllib3 的 SSL 警告（如果使用 self-signed 或 proxy）
import urllib3
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)
# 忽略 cryptography 的 DeprecationWarning (Python 3.7+ issues)
import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)

# 配置日志
log_file = os.path.join(os.path.dirname(__file__), "kpop_news_mvp.log")
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler(log_file),
        # logging.StreamHandler(sys.stdout)  # Disable stdout for n8n JSON output
        logging.StreamHandler(sys.stderr)    # Log to stderr instead
    ]
)

N8N_RESULT_MARKER = "__N8N_MAIN_RESULT__"


def write_json_file(file_path, payload):
    if not file_path:
        return
    directory = os.path.dirname(file_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(file_path, "w", encoding="utf-8") as file_obj:
        json.dump(payload, file_obj, ensure_ascii=False, indent=2)


def emit_n8n_payload(payload):
    """
    Emit a final machine-readable payload in two compatible forms:
    1) marker-prefixed JSON for the newer n8n parser
    2) a plain JSON last line for older parsers that read the final line

    This keeps the workflow resilient when different imported workflow
    versions are still active in n8n.
    """
    serialized = json.dumps(payload)
    sys.stdout.write(f"{N8N_RESULT_MARKER}{serialized}\n")
    sys.stdout.write(f"{serialized}\n")
    sys.stdout.flush()

def main():
    """
    Main entry point for the K-pop News MVP.
    Supports CLI arguments for n8n integration.
    """
    parser = argparse.ArgumentParser(description="K-pop News Scraper & Analyzer")
    parser.add_argument("--threshold", type=int, default=5, help="Minimum score threshold for important news")
    parser.add_argument("--output-file", default="", help="Optional JSON file path for downstream workflow steps")
    parser.add_argument(
        "--download",
        action="store_true",
        help="Deprecated compatibility flag. Media collection is now disabled in main.py.",
    )
    args = parser.parse_args()

    logging.info("Starting K-pop News MVP...")
    
    scraper = NewsScraper()
    analyzer = NewsAnalyzer()
    image_gen = NewsImageGenerator()

    if args.download:
        logging.info("Ignoring deprecated --download flag: main.py now only prepares news and base scripts.")
    
    # Configuration
    IMPORTANCE_THRESHOLD = args.threshold
    
    logging.info(f"Configuration: Threshold={IMPORTANCE_THRESHOLD}, Media-Collection=False")
    
    # Translation helper function
    def translate_to_chinese(text):
        if not text:
            return ""
        try:
            # Simple Google Translate API (GTX) - No Auth Required
            # Use verify=False to bypass SSL issues in this environment
            url = "https://translate.googleapis.com/translate_a/single"
            params = {
                "client": "gtx",
                "sl": "auto",
                "tl": "zh-CN",
                "dt": "t",
                "q": text
            }
            response = requests.get(url, params=params, verify=False, timeout=10)
            if response.status_code == 200:
                # Parse: [[["Translated", "Original", ...], ...], ...]
                data = response.json()
                if data and isinstance(data, list) and len(data) > 0:
                     segments = data[0]
                     translated_text = "".join([seg[0] for seg in segments if seg and len(seg) > 0])
                     return translated_text
            return text
        except Exception as e:
            logging.warning(f"Translation failed for '{text[:20]}...': {e}")
            return text

    try:
        logging.info("Initiating news fetch cycle...")
        
        # 1. Fetch
        news_items = scraper.fetch_news()
        
        if not news_items:
            logging.info("No news fetched or error occurred.")
            
            # UNIFIED OUTPUT FORMAT
            emit_n8n_payload({
                "status": "no_data",
                "msg_type": "text",
                "content": {
                    "text": "K-pop 新闻机器人提示：\n本次抓取未获得任何数据，可能是网络波动或源站无响应。"
                },
                "news_items": [],
                "ranked_items": [],
                "candidate_clips": [],
                "asset_summary": {
                    "download_enabled": args.download,
                    "news_with_video": 0,
                    "news_with_images": 0,
                    "downloaded_videos": 0,
                    "downloaded_images": 0
                }
            }) # Removed ensure_ascii=False to prevent encoding issues in n8n
            write_json_file(args.output_file, {
                "status": "no_data",
                "msg_type": "text",
                "content": {
                    "text": "K-pop 新闻机器人提示：\n本次抓取未获得任何数据，可能是网络波动或源站无响应。"
                },
                "news_items": [],
                "ranked_items": [],
                "candidate_clips": [],
                "asset_summary": {
                    "download_enabled": args.download,
                    "news_with_video": 0,
                    "news_with_images": 0,
                    "downloaded_videos": 0,
                    "downloaded_images": 0
                }
            })
            return

        # 2. Save & Deduplicate (Simulating a database check)
        # The scraper.save_news returns only *new* items
        # Use absolute path for data file
        data_file = os.path.join(os.path.dirname(__file__), "data/news_history.json")
        new_items = scraper.save_news(news_items, filepath=data_file)
        
        if not new_items:
            logging.info("No new updates found.")
            
            # UNIFIED OUTPUT FORMAT
            emit_n8n_payload({
                "status": "no_new_data",
                "msg_type": "text",
                "content": {
                    "text": "K-pop 新闻速递 (无新消息)\n\n你可以休息一下！☕️"
                },
                "news_items": [],
                "ranked_items": [],
                "candidate_clips": [],
                "asset_summary": {
                    "download_enabled": args.download,
                    "news_with_video": 0,
                    "news_with_images": 0,
                    "downloaded_videos": 0,
                    "downloaded_images": 0
                }
            }) # Removed ensure_ascii=False to prevent encoding issues in n8n
            write_json_file(args.output_file, {
                "status": "no_new_data",
                "msg_type": "text",
                "content": {
                    "text": "K-pop 新闻速递 (无新消息)\n\n你可以休息一下！☕️"
                },
                "news_items": [],
                "ranked_items": [],
                "candidate_clips": [],
                "asset_summary": {
                    "download_enabled": args.download,
                    "news_with_video": 0,
                    "news_with_images": 0,
                    "downloaded_videos": 0,
                    "downloaded_images": 0
                }
            })
            return

        logging.info(f"Found {len(new_items)} new articles. Analyzing...")
        
        # 3. Analyze
        analyzed_items = [analyzer.analyze_news(item) for item in new_items]
        
        # 4. Filter & Categorize
        # User requested categorization: 1-5, 6-10, 11-15+
        # We will NOT filter out low score news anymore, just categorize them.
        SCRIPT_GENERATION_THRESHOLD = 6
        CONTENT_FETCH_THRESHOLD = SCRIPT_GENERATION_THRESHOLD
        CANDIDATE_POOL_LIMIT = 20
        
        # Sort by score descending first
        analyzed_items.sort(key=lambda x: x['score'], reverse=True)
        
        categories = {
            "high": [],    # 11+
            "medium": [],  # 6-10
            "low": []      # 1-5
        }
        
        for index, item in enumerate(analyzed_items, start=1):
            item['news_id'] = item.get('news_id') or f"news_{index:03d}"
            score = item['score']
            
            # Translate title to Chinese for better readability and folder naming
            # Naver titles are already translated in scraper, but YouTube/RSS are not.
            if item.get('source') != 'Naver Entertain':
                item['title'] = translate_to_chinese(item['title'])
            
            # Only fetch article text for script-worthy news. Material collection is
            # intentionally handled outside main.py by downstream workflow stages.
            if score >= CONTENT_FETCH_THRESHOLD:
                 logging.info(f"Fetching content for: {item['title']}")
                 content = scraper.fetch_article_content(item['link'])
                 if content:
                     item['article_content'] = content
                     if score >= SCRIPT_GENERATION_THRESHOLD:
                         script = analyzer.generate_douyin_script(item, content)
                         item['douyin_script'] = translate_to_chinese(script)
                     else:
                         item['douyin_script'] = ""
                 else:
                     item['article_content'] = ""
                     item['douyin_script'] = "（正文抓取失败，仅含标题信息）" if score >= SCRIPT_GENERATION_THRESHOLD else ""
            
            if score >= 11:
                categories["high"].append(item)
            elif score >= 6:
                categories["medium"].append(item)
            else:
                categories["low"].append(item)
        
        # Generate plain text report for easy copy-pasting
        # This format is optimized for direct use on Xiaohongshu
        
        xhs_copy_list = []
        all_hashtags = set(["#Kpop", "#KpopNews", "#韩娱", "#韩流"])
        
        # Helper function to format a single news item for XHS
        def format_xhs_item(item):
            # Emojis based on score/keywords could be added here
            icon = "🔥" if item['score'] >= 11 else "📰"
            
            # Title is already translated to Chinese in previous loop
            title_zh = item.get('title', '')
            
            # Add item keywords to global hashtags
            if 'matched_keywords' in item:
                 for kw in item['matched_keywords']:
                     # clean up keyword for hashtag (remove spaces, etc)
                     tag = "#" + kw.replace(" ", "")
                     all_hashtags.add(tag)
            
            return f"{icon} {title_zh}"

        # Title for the XHS post
        today_str = datetime.now().strftime("%m/%d")
        xhs_copy_list.append(f"📅 {today_str} | K-pop 今日大事件一览！🔥")
        xhs_copy_list.append("")

        if categories["high"]:
            xhs_copy_list.append("【🔥 重磅新闻】")
            for item in categories["high"]:
                xhs_copy_list.append(format_xhs_item(item))
            xhs_copy_list.append("") 
            
        if categories["medium"]:
            xhs_copy_list.append("【📰 热门资讯】")
            for item in categories["medium"]:
                xhs_copy_list.append(format_xhs_item(item))
            xhs_copy_list.append("")
            
        if categories["low"]:
            xhs_copy_list.append("【🔍 日常动态】")
            # Show all low priority items, no slicing
            for item in categories["low"]:
                xhs_copy_list.append(format_xhs_item(item))
            # Removed "...more items" logic since we show all
            xhs_copy_list.append("")

        # Add hashtags at the end
        xhs_copy_list.append(" ".join(sorted(list(all_hashtags))))
            
        xhs_final_copy = "\n".join(xhs_copy_list)
        
        # 5. Generate Image
        generated_image_path = image_gen.generate_summary_card(categories)

        # 5.5. Build structured output for downstream agents
        all_items = categories["high"] + categories["medium"] + categories["low"]

        def infer_primary_platform(item):
            local_assets = item.get('local_assets') or {}
            asset_inventory = local_assets.get('asset_inventory', []) if isinstance(local_assets, dict) else []
            for record in asset_inventory:
                if record.get('type') == 'video' and record.get('platform'):
                    return record.get('platform')
            video_search = local_assets.get('video_search', {}) if isinstance(local_assets, dict) else {}
            platform_distribution = video_search.get('pool_summary', {}).get('platform_distribution', {})
            if platform_distribution:
                return max(platform_distribution.items(), key=lambda entry: entry[1])[0]
            return (item.get('source') or '').lower().replace(' ', '_') or 'unknown'

        def collect_visual_tags(item):
            local_assets = item.get('local_assets') or {}
            asset_inventory = local_assets.get('asset_inventory', []) if isinstance(local_assets, dict) else []
            tags = []
            for record in asset_inventory:
                for value in record.get('visual_tags', []) or []:
                    if value not in tags:
                        tags.append(value)
            return tags[:8]

        def compute_asset_strength(item):
            local_assets = item.get('local_assets') or {}
            video_path = local_assets.get('video')
            image_paths = local_assets.get('images', [])
            video_search = local_assets.get('video_search', {}) if isinstance(local_assets, dict) else {}
            downloaded_candidates = [
                candidate for candidate in video_search.get('candidates', [])
                if candidate.get('download_status') == 'downloaded'
            ]
            candidate_count = len(video_search.get('candidates', []))
            strength = 0.0
            if video_path:
                strength += 2.4
            if image_paths:
                strength += min(len(image_paths), 4) * 0.18
            strength += min(len(downloaded_candidates), 3) * 0.5
            strength += min(candidate_count, 6) * 0.08
            return round(strength, 3)

        def build_candidate_clip_pool(items, limit):
            prepared = []
            for item in items:
                local_assets = item.get("local_assets", {})
                video_path = local_assets.get("video")
                image_paths = local_assets.get("images", [])
                asset_inventory = local_assets.get("asset_inventory", [])
                asset_type = "video" if video_path else ("image" if image_paths else "missing")
                asset_path = video_path or (image_paths[0] if image_paths else "")
                visual_strategy = "video-first" if video_path else ("image-carousel" if image_paths else "text-only")
                primary_platform = infer_primary_platform(item)
                material_type = "mixed"
                if asset_inventory:
                    material_type = asset_inventory[0].get("material_type") or asset_inventory[0].get("type") or material_type

                prepared.append({
                    "id": item.get("news_id", ""),
                    "title": item.get("title", ""),
                    "hook": item.get("douyin_script", "")[:80],
                    "script": item.get("douyin_script", "") or item.get("summary", "") or item.get("title", ""),
                    "subtitle": item.get("douyin_script", "") or item.get("summary", "") or item.get("title", ""),
                    "source": item.get("source", ""),
                    "score": item.get("score", 0),
                    "news_value_score": item.get("score", 0),
                    "asset_strength": compute_asset_strength(item),
                    "asset_path": asset_path,
                    "asset_type": asset_type,
                    "asset_inventory": asset_inventory,
                    "cover_candidates": local_assets.get("cover_candidates", []),
                    "visual_strategy": visual_strategy,
                    "visual_tags": collect_visual_tags(item),
                    "recommended_duration_ms": 6000 if video_path else 4500,
                    "link": item.get("link", ""),
                    "source_news": {
                        "news_id": item.get("news_id", ""),
                        "title": item.get("title", ""),
                        "link": item.get("link", ""),
                        "score": item.get("score", 0),
                    },
                    "primary_platform": primary_platform,
                    "material_type": material_type,
                })

            prepared.sort(
                key=lambda clip: (
                    -(clip["news_value_score"] * 0.65 + clip["asset_strength"] * 0.35),
                    0 if clip["asset_type"] == "video" else 1,
                    clip["title"],
                )
            )

            selected = []
            platform_counts = {}
            material_counts = {}
            remaining = list(prepared)
            while remaining and len(selected) < limit:
                best_index = 0
                best_priority = None
                for idx, clip in enumerate(remaining):
                    platform = clip.get("primary_platform") or "unknown"
                    material = clip.get("material_type") or "general"
                    diversity_penalty = (
                        platform_counts.get(platform, 0) * 0.18
                        + material_counts.get(material, 0) * 0.12
                    )
                    final_priority = round(
                        clip["news_value_score"] * 0.65 + clip["asset_strength"] * 0.35 - diversity_penalty,
                        3
                    )
                    if best_priority is None or final_priority > best_priority:
                        best_priority = final_priority
                        best_index = idx

                clip = remaining.pop(best_index)
                platform = clip.get("primary_platform") or "unknown"
                material = clip.get("material_type") or "general"
                enriched_clip = dict(clip)
                enriched_clip["priority_score"] = best_priority
                enriched_clip["selection_reason"] = (
                    f"新闻价值 {clip['news_value_score']} + 素材强度 {clip['asset_strength']}"
                    f" + 平台 {platform} + 画面策略 {clip['visual_strategy']}"
                )
                selected.append(enriched_clip)
                platform_counts[platform] = platform_counts.get(platform, 0) + 1
                material_counts[material] = material_counts.get(material, 0) + 1

            return selected

        def summarize_item(item):
            local_assets = item.get('local_assets') or {}
            images = local_assets.get('images', []) if isinstance(local_assets, dict) else []
            asset_inventory = local_assets.get('asset_inventory', []) if isinstance(local_assets, dict) else []

            return {
                "news_id": item.get('news_id', ''),
                "title": item.get('title', ''),
                "original_title": item.get('original_title', ''),
                "source": item.get('source', ''),
                "summary": item.get('summary', ''),
                "article_content": item.get('article_content', ''),
                "douyin_script": item.get('douyin_script', ''),
                "score": item.get('score', 0),
                "analysis_reasons": item.get('analysis_reasons', []),
                "matched_keywords": item.get('matched_keywords', []),
                "idols": item.get('idols', []),
                "event_types": item.get('event_types', []),
                "published": item.get('published', ''),
                "link": item.get('link', ''),
                "image_url": item.get('image_url', ''),
                "video_url": item.get('video_url'),
                "local_assets": {
                    "folder_path": local_assets.get('folder_path', ''),
                    "images": images,
                    "video": local_assets.get('video'),
                    "asset_inventory": asset_inventory,
                    "cover_candidates": local_assets.get('cover_candidates', []),
                    "video_search": local_assets.get('video_search', {
                        "queries": [],
                        "keywords": [],
                        "selected_candidate_id": None,
                        "search_strategy": {},
                        "pool_summary": {},
                        "candidates": []
                    })
                }
            }

        ranked_items = [summarize_item(item) for item in all_items]
        candidate_clips = build_candidate_clip_pool(ranked_items, min(CANDIDATE_POOL_LIMIT, len(ranked_items)))

        asset_summary = {
            "download_enabled": False,
            "content_fetch_threshold": CONTENT_FETCH_THRESHOLD,
            "script_generation_threshold": SCRIPT_GENERATION_THRESHOLD,
            "candidate_pool_size": len(candidate_clips),
            "news_with_video": sum(1 for item in ranked_items if item.get("video_url")),
            "news_with_images": sum(1 for item in ranked_items if item.get("image_url")),
            "downloaded_videos": sum(1 for item in ranked_items if item.get("local_assets", {}).get("video")),
            "downloaded_images": sum(len(item.get("local_assets", {}).get("images", [])) for item in ranked_items),
            "content_fetched_news_count": sum(1 for item in ranked_items if item.get("article_content")),
            "broader_media_pool_enabled": False,
            "asset_collection_mode": "disabled_in_main",
            "news_with_video_candidates": sum(
                1 for item in ranked_items
                if item.get("local_assets", {}).get("video_search", {}).get("candidates")
            ),
            "downloaded_search_videos": sum(
                sum(
                    1 for candidate in item.get("local_assets", {}).get("video_search", {}).get("candidates", [])
                    if candidate.get("download_status") == "downloaded"
                )
                for item in ranked_items
            )
        }
        
        # 6. Output JSON for n8n
        # Generate final text output for Feishu
        plain_text_content = ""
        
        if generated_image_path:
            plain_text_content += f"🖼️ 图片已生成: {os.path.basename(generated_image_path)}\n\n"
        
        # Part 1: XHS Copy
        plain_text_content += "📋 小红书文案 (点击复制)：\n"
        plain_text_content += "------------------------------\n"
        plain_text_content += xhs_final_copy + "\n"
        plain_text_content += "------------------------------\n\n"
        
        # Part 2: Source Links (for user reference)
        plain_text_content += "🔗 原始链接 (来源参考)：\n"
        
        # Prepare a separate links string for n8n to append reliably
        links_only_content = "🔗 原始链接 (来源参考)：\n"

        # Include ALL items in source links
        for item in all_items:
            # 1. Add to plain_text_content (AI Context)
            plain_text_content += f"🔹 {item['title']}\n"
            
            # Display Extracted Entities for Timeline
            if item.get('idols') or item.get('event_types'):
                idols_str = ", ".join(item.get('idols', []))
                events_str = ", ".join(item.get('event_types', []))
                plain_text_content += f"🏷️ 实体标签: [艺人: {idols_str or '无'}] | [事件: {events_str or '无'}]\n"
            
            if 'douyin_script' in item and item['douyin_script']:
                plain_text_content += f"📜 抖音文案: {item['douyin_script'][:100]}...\n"
            
            # Add Local Assets Path
            if 'local_assets' in item and item['local_assets']:
                 plain_text_content += f"📂 本地素材: {item['local_assets']['folder_path']}\n"
                 if item['local_assets'].get('video'):
                     plain_text_content += f"   🎥 视频已下载\n"
                 plain_text_content += f"   📸 图片: {len(item['local_assets'].get('images', []))} 张\n"

            display_link = item.get('video_url') if item.get('video_url') else item.get('link')
            plain_text_content += f"🔗 链接: {display_link}\n"
            
            if item.get('image_url'):
                plain_text_content += f"🖼️ 图片: {item['image_url']}\n"
            plain_text_content += "\n"

            # 2. Add to links_only_content (Clean Output)
            links_only_content += f"🔹 {item['title']}\n"
            links_only_content += f"🔗 {display_link}\n\n"
        
        if not plain_text_content.strip():
            plain_text_content = "🚨 K-pop 新闻速递\n\n本次无更新。"
            links_only_content = ""

        # Direct Feishu Body Construction
        final_payload = {
            "status": "success",
            "msg_type": "text",
            "content": {
                "text": plain_text_content
            },
            "links": links_only_content,
            "image_path": generated_image_path, # Pass to n8n if needed
            "news_items": ranked_items,
            "ranked_items": ranked_items,
            "candidate_clips": candidate_clips,
            "asset_summary": asset_summary
        }
        
        # Output ONLY the payload needed for Feishu
        write_json_file(args.output_file, final_payload)
        emit_n8n_payload(final_payload) # Removed ensure_ascii=False
        
        # Log stats
        logging.info(f"Processed {len(new_items)} items. High: {len(categories['high'])}, Med: {len(categories['medium'])}, Low: {len(categories['low'])}")

    except Exception as e:
        logging.error(f"Unexpected error: {e}", exc_info=True)
        # UNIFIED OUTPUT FORMAT for Error
        error_payload = {
            "status": "error",
            "msg_type": "text",
            "content": {
                "text": f"K-pop 新闻机器人报错：\n程序执行中发生意外错误。\n{str(e)}"
            },
            "news_items": [],
            "ranked_items": [],
            "candidate_clips": [],
            "asset_summary": {
                "download_enabled": False,
                "news_with_video": 0,
                "news_with_images": 0,
                "downloaded_videos": 0,
                "downloaded_images": 0
            }
        }
        write_json_file(args.output_file, error_payload)
        emit_n8n_payload(error_payload) # Removed ensure_ascii=False
        # Exit with 0 so n8n continues and sends the error message to Feishu
        sys.exit(0)

if __name__ == "__main__":
    main()
