import argparse
import json
import os

from deepseek_client import (
    build_session,
    read_env_file,
    request_with_retry,
    resolve_base_url,
    resolve_env_value,
)
from style_learning import (
    build_learning_summary,
    load_style_memory,
    save_style_memory,
    update_style_memory,
)
from viral_sample_discovery import discover_samples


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


def build_fallback_learning(discovery_result):
    summary = discovery_result.get("video_analysis_summary", {})
    blueprint = [
        f"dominant_pace={summary.get('dominant_pace', 'unknown')}",
        f"dominant_caption_density={summary.get('dominant_caption_density', 'unknown')}",
        f"median_intro_cut_count_first_3s={summary.get('median_intro_cut_count_first_3s')}",
    ]
    return {
        "hook_patterns": ["开头 1-3 秒先给结论或冲突点，再接事实背景"],
        "shot_rhythm": [f"以 {summary.get('dominant_pace', 'medium')} 节奏推进新闻段落"],
        "caption_style": [f"字幕密度倾向 {summary.get('dominant_caption_density', 'medium')}"],
        "transition_style": ["默认硬切，重点信息段允许轻缩放转场"],
        "music_style": ["使用低存在感资讯向 BGM，避免压过口播"],
        "ending_cta_style": ["结尾 2-4 秒保留互动提问或后续追更钩子"],
        "douyin_clip_blueprint": blueprint,
        "fixed_news_templates": ["hook -> facts -> reaction -> outro"],
        "variable_news_templates": ["hook_visual / evidence_insert / ending_cta"],
    }


def build_fallback_draft(rewrite_payload, material_data):
    candidate_clips = material_data.get("candidate_clips", [])
    selected_news = rewrite_payload.get("selected_news", [])
    headline_hook = normalize_text(rewrite_payload.get("headline_hook")) or "韩娱热点速报"
    voiceover_script = normalize_text(rewrite_payload.get("voiceover_script"))
    warnings = []

    if not isinstance(candidate_clips, list):
        candidate_clips = []

    if not candidate_clips:
        candidate_clips = []
        for index, item in enumerate(selected_news[:3], start=1):
            if not isinstance(item, dict):
                continue
            title = normalize_text(item.get("title") or item.get("headline") or f"新闻 {index}")
            source_news = {
                "news_id": normalize_text(item.get("news_id") or item.get("id")),
                "title": title,
                "link": normalize_text(item.get("link") or item.get("url")),
                "selection_reason": normalize_text(item.get("selection_reason")),
                "voiceover_segment": normalize_text(item.get("voiceover_segment")),
            }
            candidate_clips.append(
                {
                    "id": f"fallback_{index}",
                    "title": title,
                    "script": source_news["voiceover_segment"] or title,
                    "subtitle": source_news["voiceover_segment"] or title,
                    "asset_path": "",
                    "asset_type": "image",
                    "duration_ms": 4500,
                    "source_news": [source_news],
                    "source_news_ids": [source_news["news_id"]] if source_news["news_id"] else [],
                    "transition": {
                        "name": "hard_cut",
                        "duration_ms": 0,
                        "note": "回退方案，后续可在剪映中替换",
                    },
                }
            )
        warnings.append("素材抓取结果为空，已按 selected_news 生成无素材占位分镜")

    segments = []
    for index, clip in enumerate(candidate_clips[:6], start=1):
        title = normalize_text(clip.get("title")) or f"片段 {index}"
        script = normalize_text(clip.get("script") or clip.get("subtitle") or title)
        subtitle = normalize_text(clip.get("subtitle") or script)
        duration_ms = clip.get("duration_ms")
        if not isinstance(duration_ms, int) or duration_ms <= 0:
            duration_ms = 6000 if clip.get("asset_type") == "video" else 4500
        source_news = clip.get("source_news", [])
        if not isinstance(source_news, list):
            source_news = []

        if voiceover_script and index == 1:
            script = headline_hook + "。" + script
            subtitle = script

        segments.append(
            {
                "id": normalize_text(clip.get("id")) or f"segment_{index}",
                "title": title,
                "script": script,
                "subtitle": subtitle,
                "asset_path": clip.get("asset_path", ""),
                "asset_type": "video" if clip.get("asset_type") == "video" else "image",
                "duration_ms": duration_ms,
                "source_news": source_news,
                "source_news_ids": clip.get("source_news_ids", []),
                "transition": clip.get("transition")
                or {
                    "name": "hard_cut",
                    "duration_ms": 0,
                    "note": "回退方案默认硬切",
                },
            }
        )

    draft = {
        "draft_title": "KPOP_News_Auto_Edit",
        "cover_text": headline_hook,
        "subtitle_style": {
            "font_size": 8,
            "align": "center",
            "font_family": "Noto Sans SC",
            "font_weight": "medium",
            "text_color": "#FFFFFF",
            "stroke_color": "#000000",
            "stroke_width": 1.5,
            "safe_margin_bottom": 0.12,
        },
        "transition_style": {
            "default_transition": "hard_cut",
            "duration_ms": 0,
        },
        "audio_strategy": {
            "voiceover": "external_or_manual",
            "bgm": "light_news_bgm",
            "ducking": True,
        },
        "segments": segments,
    }
    return draft, warnings


def call_editing_model(payload, env_file, timeout, retries):
    env_values = read_env_file(env_file)
    api_key = resolve_env_value("EDITING_LLM_API_KEY", env_values, fallback_env_name="DEEPSEEK_API_KEY")
    if not api_key:
        raise RuntimeError("EDITING_LLM_API_KEY is not set")

    model = (
        resolve_env_value("EDITING_AGENT_MODEL", env_values)
        or resolve_env_value("EDITING_LLM_MODEL", env_values)
        or "qwen3.6-plus"
    )
    base_url = resolve_base_url("EDITING_LLM_BASE_URL", env_values)
    session = build_session(api_key)
    request_payload = dict(payload)
    request_payload["model"] = model
    result = request_with_retry(session, base_url, request_payload, timeout, retries)
    return model, result


def build_model_payload(rewrite_payload, material_data, discovery_result, style_memory):
    prompt = {
        "role": "user",
        "content": (
            "你是一个专门负责 K-pop 新闻短视频剪辑的 Agent。"
            "请学习本轮爆款视频样本的剪辑节奏、字幕密度、镜头结构，并结合已抓到的本地素材，"
            "输出严格 JSON，必须包含字段："
            "draft_title、cover_text、subtitle_style、transition_style、audio_strategy、segments、learning。"
            "segments 中每项必须包含 id、title、script、subtitle、asset_path、asset_type、duration_ms、source_news、source_news_ids、transition。"
            "source_news 必须是数组，每条至少带 news_id、title、link、selection_reason、voiceover_segment。"
            "learning 必须包含 hook_patterns、shot_rhythm、caption_style、transition_style、music_style、ending_cta_style、douyin_clip_blueprint、fixed_news_templates、variable_news_templates。"
            "优先使用已有本地视频素材；没有视频时可退回图片；禁止伪造本地文件路径。"
            "时长目标 45-90 秒，9:16 资讯向，开头 1-3 秒要有强钩子。"
            "\n\n输入数据如下：\n"
            + json.dumps(
                {
                    "rewrite_payload": rewrite_payload,
                    "material_data": {
                        "asset_summary": material_data.get("asset_summary", {}),
                        "candidate_clips": material_data.get("candidate_clips", [])[:10],
                        "selected_news_count": material_data.get("selected_news_count", 0),
                    },
                    "viral_learning": {
                        "mode": discovery_result.get("mode"),
                        "sample_count": discovery_result.get("sample_count"),
                        "platform_sample_distribution": discovery_result.get("platform_sample_distribution", {}),
                        "video_analysis_summary": discovery_result.get("video_analysis_summary", {}),
                        "samples": discovery_result.get("samples", [])[:6],
                    },
                    "historical_style_memory": style_memory,
                },
                ensure_ascii=False,
            )
        ),
    }
    return {
        "response_format": {"type": "json_object"},
        "messages": [prompt],
        "temperature": 0.25,
    }


def main():
    parser = argparse.ArgumentParser(description="Dedicated editing agent for K-pop news video draft generation")
    parser.add_argument("--rewrite", default="{}", help="JSON string from Agent1 rewrite output")
    parser.add_argument("--materials", default="{}", help="JSON string from collect_materials.py")
    parser.add_argument("--rewrite-file", default="", help="JSON file from Agent1 rewrite output")
    parser.add_argument("--materials-file", default="", help="JSON file from collect_materials.py")
    parser.add_argument("--output-file", default="", help="Optional JSON output file path")
    parser.add_argument("--seeds", default="data/viral_video_seeds.json", help="Fallback viral seeds file")
    parser.add_argument("--memory", default="data/viral_style_memory.json", help="Style memory JSON path")
    parser.add_argument("--env-file", default=DEFAULT_ENV_FILE, help="Environment file path")
    parser.add_argument("--timeout", type=int, default=180, help="HTTP timeout")
    parser.add_argument("--retries", type=int, default=3, help="HTTP retry count")
    parser.add_argument("--max-samples", type=int, default=6, help="Maximum viral samples to inspect")
    args = parser.parse_args()

    rewrite_payload = read_json_arg(args.rewrite, args.rewrite_file, {})
    if isinstance(rewrite_payload, str):
        rewrite_payload = safe_json_loads(rewrite_payload, {})
    if isinstance(rewrite_payload, dict) and isinstance(rewrite_payload.get("rewrite_payload"), dict):
        rewrite_payload = rewrite_payload.get("rewrite_payload", {})
    if not isinstance(rewrite_payload, dict):
        rewrite_payload = {}

    material_data = read_json_arg(args.materials, args.materials_file, {})
    if isinstance(material_data, str):
        material_data = safe_json_loads(material_data, {})
    if not isinstance(material_data, dict):
        material_data = {}

    memory = load_style_memory(args.memory)
    historical_style_memory = memory.get("style_memory", {})
    discovery_news_data = {
        "candidate_clips": material_data.get("candidate_clips", []),
        "ranked_items": material_data.get("collected_news", []),
        "asset_summary": material_data.get("asset_summary", {}),
    }

    try:
        discovery_result = discover_samples(
            rewrite_payload,
            discovery_news_data,
            args.seeds,
            max_samples=args.max_samples,
        )
    except Exception as exc:
        discovery_result = {
            "status": "error",
            "mode": "error",
            "sample_count": 0,
            "platform_sample_distribution": {},
            "video_analysis_summary": {},
            "samples": [],
            "error": str(exc),
        }

    fallback_draft, fallback_warnings = build_fallback_draft(rewrite_payload, material_data)
    fallback_learning = build_fallback_learning(discovery_result)

    draft = fallback_draft
    learning_payload = fallback_learning
    agent_mode = "fallback"
    model_used = ""
    warnings = list(fallback_warnings)
    raw_result = {}

    try:
        payload = build_model_payload(
            rewrite_payload,
            material_data,
            discovery_result,
            historical_style_memory,
        )
        model_used, raw_result = call_editing_model(payload, args.env_file, args.timeout, args.retries)
        parsed = extract_api_content(raw_result)
        if not isinstance(parsed, dict) or not parsed.get("segments"):
            raise ValueError("editing agent did not return usable segments")
        draft = {
            "draft_title": parsed.get("draft_title") or fallback_draft["draft_title"],
            "cover_text": parsed.get("cover_text") or fallback_draft["cover_text"],
            "subtitle_style": parsed.get("subtitle_style") or fallback_draft["subtitle_style"],
            "transition_style": parsed.get("transition_style") or fallback_draft["transition_style"],
            "audio_strategy": parsed.get("audio_strategy") or fallback_draft["audio_strategy"],
            "segments": parsed.get("segments") or fallback_draft["segments"],
        }
        learning_payload = parsed.get("learning") or fallback_learning
        agent_mode = "model"
    except Exception as exc:
        warnings.append(f"编辑 Agent 调用失败，已回退到本地规划方案: {exc}")

    updated_memory = update_style_memory(memory, learning_payload, discovery_result.get("samples", []))
    save_style_memory(args.memory, updated_memory)

    result = {
        "status": "success",
        "agent_mode": agent_mode,
        "model_used": model_used,
        "draft": draft,
        "learning": learning_payload,
        "warnings": warnings,
        "discovery_result": {
            "status": discovery_result.get("status"),
            "mode": discovery_result.get("mode"),
            "sample_count": discovery_result.get("sample_count", 0),
            "platform_sample_distribution": discovery_result.get("platform_sample_distribution", {}),
            "video_analysis_summary": discovery_result.get("video_analysis_summary", {}),
        },
        "style_memory_summary": build_learning_summary(updated_memory),
        "total_learning_rounds": updated_memory.get("total_learning_rounds", 0),
        "total_samples_seen": updated_memory.get("total_samples_seen", 0),
        "raw_api_status": raw_result.get("status", "ok") if isinstance(raw_result, dict) else "ok",
    }
    write_json_file(args.output_file, result)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
