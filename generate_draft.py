import argparse
import ast
import json
import os
import shutil
import time
import uuid
from pathlib import Path


def new_id():
    return str(uuid.uuid4()).upper()


def safe_text(value, fallback=""):
    return value if isinstance(value, str) else fallback


def ensure_list(value):
    if isinstance(value, list):
        return value
    if value in (None, "", {}):
        return []
    return [value]


def safe_dict(value):
    return value if isinstance(value, dict) else {}


def normalize_source_news(item):
    source_news = []

    for entry in ensure_list(item.get("source_news")):
        if isinstance(entry, dict):
            source_news.append(
                {
                    "news_id": safe_text(entry.get("news_id")) or safe_text(entry.get("id")),
                    "title": safe_text(entry.get("title")) or safe_text(entry.get("headline")) or safe_text(item.get("title")),
                    "link": safe_text(entry.get("link")) or safe_text(entry.get("url")),
                    "selection_reason": safe_text(entry.get("selection_reason")),
                    "voiceover_segment": safe_text(entry.get("voiceover_segment")) or safe_text(entry.get("script")),
                }
            )

    if not source_news:
        fallback_ids = ensure_list(item.get("source_news_ids"))
        fallback_titles = ensure_list(item.get("source_news_titles"))
        fallback_links = ensure_list(item.get("source_news_links"))
        max_length = max(len(fallback_ids), len(fallback_titles), len(fallback_links), 1)
        for index in range(max_length):
            source_news.append(
                {
                    "news_id": safe_text(fallback_ids[index]) if index < len(fallback_ids) else "",
                    "title": (
                        safe_text(fallback_titles[index]) if index < len(fallback_titles) else safe_text(item.get("title"))
                    ),
                    "link": safe_text(fallback_links[index]) if index < len(fallback_links) else "",
                    "selection_reason": "",
                    "voiceover_segment": "",
                }
            )

    if not source_news and any(item.get(key) for key in ("news_id", "link", "title")):
        source_news.append(
            {
                "news_id": safe_text(item.get("news_id")),
                "title": safe_text(item.get("title")),
                "link": safe_text(item.get("link")),
                "selection_reason": safe_text(item.get("selection_reason")),
                "voiceover_segment": safe_text(item.get("voiceover_segment")) or safe_text(item.get("script")),
            }
        )

    cleaned = []
    seen = set()
    for entry in source_news:
        key = (
            safe_text(entry.get("news_id")),
            safe_text(entry.get("title")),
            safe_text(entry.get("link")),
        )
        if key in seen:
            continue
        seen.add(key)
        cleaned.append(entry)
    return cleaned


def parse_payload_input(raw_text):
    """Best-effort parser for LLM output that may include code fences or Python-style dicts."""
    if not isinstance(raw_text, str):
        return raw_text

    text = raw_text.strip()
    if not text:
        raise ValueError("Empty draft payload")

    candidates = [text]

    if text.startswith("```"):
        lines = text.splitlines()
        if len(lines) >= 3:
            fenced = "\n".join(lines[1:-1]).strip()
            if fenced:
                candidates.append(fenced)

    start_positions = [idx for idx in (text.find("{"), text.find("[")) if idx != -1]
    end_positions = [idx for idx in (text.rfind("}"), text.rfind("]")) if idx != -1]
    if start_positions and end_positions:
        start = min(start_positions)
        end = max(end_positions)
        if end > start:
            embedded = text[start : end + 1].strip()
            if embedded and embedded not in candidates:
                candidates.append(embedded)

    last_error = None
    for candidate in candidates:
        try:
            return json.loads(candidate)
        except Exception as exc:
            last_error = exc

    for candidate in candidates:
        try:
            return ast.literal_eval(candidate)
        except Exception as exc:
            last_error = exc

    raise ValueError(f"Invalid draft payload: {last_error}")


def normalize_segment(item, index):
    """Normalizes mixed upstream payloads into clip segments."""
    script = (
        safe_text(item.get("script"))
        or safe_text(item.get("text"))
        or safe_text(item.get("subtitle"))
        or safe_text(item.get("title"))
        or f"第 {index + 1} 段素材"
    )
    subtitle = safe_text(item.get("subtitle")) or script
    asset_path = safe_text(item.get("asset_path"))
    asset_type = safe_text(item.get("asset_type"))
    if not asset_type:
        asset_type = "video" if asset_path.lower().endswith((".mp4", ".mov", ".m4v")) else "image"

    duration_ms = item.get("duration_ms")
    try:
        duration_ms = int(duration_ms)
    except (TypeError, ValueError):
        duration_ms = 6000 if asset_type == "video" else 4500

    if duration_ms <= 0:
        duration_ms = 4500

    transition = safe_dict(item.get("transition")) or {
        "name": "hard_cut",
        "duration_ms": 0,
        "note": "默认硬切，可在剪映内替换为更强节奏转场",
    }
    subtitle_style = safe_dict(item.get("subtitle_style"))
    source_news = normalize_source_news(item)

    return {
        "id": safe_text(item.get("id")) or f"segment_{index + 1}",
        "title": safe_text(item.get("title")) or f"片段 {index + 1}",
        "script": script,
        "subtitle": subtitle,
        "asset_path": asset_path,
        "asset_type": asset_type if asset_type in {"video", "image"} else "image",
        "duration_ms": duration_ms,
        "transition": transition,
        "subtitle_style": subtitle_style,
        "source_news": source_news,
        "source_news_ids": [entry.get("news_id", "") for entry in source_news if entry.get("news_id")],
    }


def normalize_input(payload):
    """Accepts either the new segment schema or the legacy news schema."""
    if isinstance(payload, dict) and isinstance(payload.get("segments"), list):
        segments = [normalize_segment(item, idx) for idx, item in enumerate(payload["segments"])]
        draft_title = safe_text(payload.get("draft_title")) or f"KPOP_News_{time.strftime('%Y%m%d_%H%M%S')}"
        return {
            "draft_title": draft_title,
            "cover_text": safe_text(payload.get("cover_text")) or draft_title,
            "subtitle_style": safe_dict(payload.get("subtitle_style")) or {
                "font_size": 8,
                "align": "center",
                "font_family": "Noto Sans SC",
                "font_weight": "medium",
                "text_color": "#FFFFFF",
                "stroke_color": "#000000",
                "stroke_width": 1.5,
                "safe_margin_bottom": 0.12,
            },
            "transition_style": safe_dict(payload.get("transition_style")) or {
                "default_transition": "hard_cut",
                "duration_ms": 0,
            },
            "audio_strategy": safe_dict(payload.get("audio_strategy")) or {
                "voiceover": "external_or_manual",
                "bgm": "placeholder_only",
                "ducking": True,
            },
            "segments": segments,
        }

    legacy_news = []
    if isinstance(payload, dict):
        legacy_news = payload.get("news", [])
    elif isinstance(payload, list):
        legacy_news = payload

    segments = []
    for idx, item in enumerate(legacy_news):
        asset_path = safe_text(item.get("asset_path"))
        asset_type = safe_text(item.get("asset_type"))
        if not asset_path:
            local_assets = item.get("local_assets") or {}
            asset_path = safe_text(local_assets.get("video"))
            if not asset_path:
                images = local_assets.get("images", [])
                asset_path = images[0] if images else ""
            if not asset_type:
                asset_type = "video" if local_assets.get("video") else "image"

        segments.append(
            normalize_segment(
                {
                    "id": item.get("id") or f"segment_{idx + 1}",
                    "news_id": item.get("news_id"),
                    "title": item.get("title"),
                    "script": item.get("text") or item.get("script") or item.get("title"),
                    "subtitle": item.get("subtitle") or item.get("text") or item.get("title"),
                    "asset_path": asset_path,
                    "asset_type": asset_type,
                    "duration_ms": item.get("duration_ms"),
                    "link": item.get("link"),
                    "selection_reason": item.get("selection_reason"),
                },
                idx,
            )
        )

    draft_title = f"KPOP_News_{time.strftime('%Y%m%d_%H%M%S')}"
    return {
        "draft_title": draft_title,
        "cover_text": draft_title,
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
            "bgm": "placeholder_only",
            "ducking": True,
        },
        "segments": segments,
    }


def build_material_entry(segment):
    material_id = new_id()
    material = {
        "id": material_id,
        "path": segment["asset_path"],
        "type": segment["asset_type"],
        "duration_ms": segment["duration_ms"],
        "name": os.path.basename(segment["asset_path"]) if segment["asset_path"] else segment["title"],
    }
    return material_id, material


def build_text_entry(segment):
    text_id = new_id()
    subtitle_style = safe_dict(segment.get("subtitle_style"))
    return text_id, {
        "id": text_id,
        "content": segment["subtitle"],
        "font_size": subtitle_style.get("font_size", 8),
        "align": subtitle_style.get("align", "center"),
        "font_family": subtitle_style.get("font_family", "Noto Sans SC"),
        "font_weight": subtitle_style.get("font_weight", "medium"),
        "text_color": subtitle_style.get("text_color", "#FFFFFF"),
        "stroke_color": subtitle_style.get("stroke_color", "#000000"),
        "stroke_width": subtitle_style.get("stroke_width", 1.5),
    }


def copy_material_to_draft(segment, draft_folder, warnings, copy_map):
    asset_path = segment.get("asset_path", "")
    if not asset_path:
        return "", ""

    source_path = Path(asset_path)
    if not source_path.exists():
        warnings.append(f"{segment['title']} 的素材不存在: {asset_path}")
        return asset_path, ""

    materials_dir = draft_folder / "materials"
    materials_dir.mkdir(parents=True, exist_ok=True)
    target_name = f"{segment['id']}_{source_path.name}"
    target_path = materials_dir / target_name

    try:
        shutil.copy2(source_path, target_path)
    except Exception as exc:
        warnings.append(f"{segment['title']} 素材复制失败: {exc}")
        return asset_path, ""

    copy_map[segment["id"]] = {
        "source_path": str(source_path),
        "copied_path": str(target_path),
        "basename": source_path.name,
    }
    return str(target_path), str(source_path)


def build_actual_news_summary(segments):
    actual_news = []
    seen = set()
    for segment in segments:
        for entry in segment.get("source_news", []):
            news_id = safe_text(entry.get("news_id"))
            title = safe_text(entry.get("title"))
            link = safe_text(entry.get("link"))
            key = (news_id, title, link)
            if key in seen:
                continue
            seen.add(key)
            actual_news.append(
                {
                    "news_id": news_id,
                    "title": title,
                    "link": link,
                }
            )
    return actual_news


def validate_draft_output(draft_folder, normalized, materials, tracks, actual_news, warnings):
    validation = {
        "draft_recognized": True,
        "segment_count": len(normalized["segments"]),
        "expected_segment_count": len(normalized["segments"]),
        "copied_material_count": len(materials.get("videos", [])) + len(materials.get("images", [])),
        "text_track_segment_count": sum(len(track.get("segments", [])) for track in tracks if track.get("type") == "text"),
        "video_track_segment_count": sum(len(track.get("segments", [])) for track in tracks if track.get("type") == "video"),
        "missing_asset_segments": [],
        "missing_source_binding_segments": [],
        "actual_news_count": len(actual_news),
        "warnings": list(warnings),
    }

    for segment in normalized["segments"]:
        if not segment.get("asset_path"):
            validation["missing_asset_segments"].append(segment["id"])
        if not segment.get("source_news"):
            validation["missing_source_binding_segments"].append(segment["id"])

    required_files = [
        draft_folder / "draft_meta_info.json",
        draft_folder / "draft_content.json",
    ]
    validation["required_files_exist"] = all(file_path.exists() for file_path in required_files)
    validation["draft_recognized"] = (
        validation["required_files_exist"]
        and validation["segment_count"] > 0
    )
    return validation


def create_jianying_draft(payload, output_dir):
    """Creates a lightweight Jianying-compatible draft scaffold with timeline data."""
    normalized = normalize_input(payload)
    draft_id = new_id()
    draft_name = normalized["draft_title"]
    draft_folder = Path(output_dir) / draft_name
    draft_folder.mkdir(parents=True, exist_ok=True)

    now_ms = int(time.time() * 1000)
    meta_info = {
        "id": draft_id,
        "name": draft_name,
        "tm_draft_create": now_ms,
        "tm_draft_modified": now_ms,
        "draft_fold_path": str(draft_folder),
        "draft_materials_copied_info": {},
        "draft_engineering": {
            "subtitle_style": normalized["subtitle_style"],
            "transition_style": normalized.get("transition_style", {}),
            "audio_strategy": normalized.get("audio_strategy", {}),
            "material_copy_mode": "copy_into_draft_materials",
        },
    }

    materials = {
        "videos": [],
        "images": [],
        "texts": [],
        "audios": [],
        "transitions": [],
    }
    video_track = {"id": new_id(), "type": "video", "segments": []}
    text_track = {"id": new_id(), "type": "text", "segments": []}
    cursor_ms = 0
    warnings = []
    copy_map = {}

    for segment in normalized["segments"]:
        if not segment["asset_path"]:
            warnings.append(f"{segment['title']} 缺少素材路径，已跳过画面引用")

        copied_asset_path, original_asset_path = copy_material_to_draft(segment, draft_folder, warnings, copy_map)
        effective_asset_path = copied_asset_path or segment["asset_path"]
        merged_subtitle_style = dict(normalized["subtitle_style"])
        merged_subtitle_style.update(segment.get("subtitle_style") or {})
        segment["subtitle_style"] = merged_subtitle_style

        material_id, material = build_material_entry(segment)
        material["path"] = effective_asset_path
        material["source_path"] = original_asset_path or segment["asset_path"]
        if segment["asset_type"] == "video":
            materials["videos"].append(material)
        else:
            materials["images"].append(material)

        video_track["segments"].append(
            {
                "id": new_id(),
                "material_id": material_id,
                "material_type": segment["asset_type"],
                "display_name": segment["title"],
                "source_timerange": {"start": 0, "duration": segment["duration_ms"]},
                "target_timerange": {"start": cursor_ms, "duration": segment["duration_ms"]},
                "script": segment["script"],
                "transition": segment.get("transition", {}),
                "source_news": segment.get("source_news", []),
                "source_news_ids": segment.get("source_news_ids", []),
            }
        )

        materials["transitions"].append(
            {
                "id": new_id(),
                "segment_id": segment["id"],
                "name": segment.get("transition", {}).get("name", "hard_cut"),
                "duration_ms": segment.get("transition", {}).get("duration_ms", 0),
                "note": segment.get("transition", {}).get("note", ""),
            }
        )

        text_id, text_material = build_text_entry(segment)
        materials["texts"].append(text_material)
        text_track["segments"].append(
            {
                "id": new_id(),
                "material_id": text_id,
                "material_type": "text",
                "target_timerange": {"start": cursor_ms, "duration": segment["duration_ms"]},
                "content": segment["subtitle"],
                "source_news_ids": segment.get("source_news_ids", []),
            }
        )

        cursor_ms += segment["duration_ms"]

    actual_news = build_actual_news_summary(normalized["segments"])
    draft_content = {
        "id": draft_id,
        "name": draft_name,
        "duration_ms": cursor_ms,
        "cover_text": normalized["cover_text"],
        "subtitle_style": normalized["subtitle_style"],
        "transition_style": normalized.get("transition_style", {}),
        "audio_strategy": normalized.get("audio_strategy", {}),
        "materials": materials,
        "tracks": [video_track, text_track],
        "actual_news": actual_news,
    }

    with open(draft_folder / "draft_meta_info.json", "w", encoding="utf-8") as f:
        meta_info["draft_materials_copied_info"] = copy_map
        json.dump(meta_info, f, ensure_ascii=False, indent=2)

    with open(draft_folder / "draft_content.json", "w", encoding="utf-8") as f:
        json.dump(draft_content, f, ensure_ascii=False, indent=2)

    validation = validate_draft_output(
        draft_folder=draft_folder,
        normalized=normalized,
        materials=materials,
        tracks=[video_track, text_track],
        actual_news=actual_news,
        warnings=warnings,
    )

    with open(draft_folder / "draft_manifest.json", "w", encoding="utf-8") as f:
        json.dump(
            {
                "draft_name": draft_name,
                "draft_path": str(draft_folder),
                "segment_count": len(normalized["segments"]),
                "actual_news": actual_news,
                "material_copy_map": copy_map,
            },
            f,
            ensure_ascii=False,
            indent=2,
        )

    with open(draft_folder / "validation_report.json", "w", encoding="utf-8") as f:
        json.dump(validation, f, ensure_ascii=False, indent=2)

    return {
        "status": "success",
        "draft_path": str(draft_folder),
        "draft_name": draft_name,
        "segment_count": len(normalized["segments"]),
        "warnings": warnings,
        "actual_news": actual_news,
        "actual_news_count": len(actual_news),
        "material_copy_count": len(copy_map),
        "validation": validation,
    }


def write_json_file(file_path, payload):
    if not file_path:
        return
    directory = os.path.dirname(file_path)
    if directory:
        os.makedirs(directory, exist_ok=True)
    with open(file_path, "w", encoding="utf-8") as file_obj:
        json.dump(payload, file_obj, ensure_ascii=False, indent=2)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Generate Jianying Draft from structured JSON")
    parser.add_argument("--data", type=str, default="", help="JSON string containing segments or legacy news")
    parser.add_argument("--data-file", type=str, default="", help="JSON file containing segments or legacy news")
    parser.add_argument("--output", type=str, default="", help="Output directory for the draft")
    parser.add_argument("--output-file", type=str, default="", help="Optional JSON output file path")
    args = parser.parse_args()

    output_drafts_dir = args.output if args.output else (
        "/drafts" if os.path.exists("/drafts") else "/home/node/app/local_drafts"
    )

    try:
        if args.data_file:
            with open(args.data_file, "r", encoding="utf-8") as file_obj:
                payload = json.load(file_obj)
            if isinstance(payload, dict) and isinstance(payload.get("draft"), dict):
                payload = payload.get("draft", {})
        elif args.data:
            payload = parse_payload_input(args.data)
        else:
            raise ValueError("Either --data or --data-file must be provided")
        result = create_jianying_draft(payload, output_drafts_dir)
    except Exception as e:
        result = {
            "status": "error",
            "draft_path": "",
            "draft_name": "",
            "segment_count": 0,
            "warnings": [f"Failed to generate Jianying draft: {e}"],
        }

    write_json_file(args.output_file, result)
    print(json.dumps(result, ensure_ascii=False))
