import argparse
import json
import os
from collections import Counter
from datetime import datetime, timezone


STYLE_MEMORY_FILE = os.path.join(os.path.dirname(__file__), "data", "viral_style_memory.json")


def load_style_memory(memory_path):
    if not os.path.exists(memory_path):
        return {
            "version": 1,
            "updated_at": "",
            "total_learning_rounds": 0,
            "total_samples_seen": 0,
            "style_memory": {
                "hook_patterns": [],
                "shot_rhythm": [],
                "caption_style": [],
                "transition_style": [],
                "music_style": [],
                "ending_cta_style": [],
                "douyin_clip_blueprint": [],
                "fixed_news_templates": [],
                "variable_news_templates": [],
                "video_observation_patterns": []
            },
            "recent_rounds": []
        }

    with open(memory_path, "r", encoding="utf-8") as f:
        return json.load(f)


def save_style_memory(memory_path, memory):
    os.makedirs(os.path.dirname(memory_path), exist_ok=True)
    with open(memory_path, "w", encoding="utf-8") as f:
        json.dump(memory, f, ensure_ascii=False, indent=2)


def normalize_to_list(value):
    if isinstance(value, list):
        normalized = []
        for item in value:
            if isinstance(item, (dict, list)):
                normalized.append(json.dumps(item, ensure_ascii=False, sort_keys=True))
            else:
                text = str(item).strip()
                if text:
                    normalized.append(text)
        return normalized
    if isinstance(value, str) and value.strip():
        return [value.strip()]
    if isinstance(value, dict):
        return [json.dumps(value, ensure_ascii=False, sort_keys=True)]
    return []


def merge_unique(existing, incoming, limit=12):
    merged = list(existing)
    existing_set = {item for item in merged}
    for item in incoming:
        if item not in existing_set:
            merged.append(item)
            existing_set.add(item)
    return merged[-limit:]


def build_learning_summary(style_memory):
    memory = style_memory.get("style_memory", {})
    return {
        "hook_patterns": normalize_to_list(memory.get("hook_patterns"))[:5],
        "shot_rhythm": normalize_to_list(memory.get("shot_rhythm"))[:5],
        "caption_style": normalize_to_list(memory.get("caption_style"))[:5],
        "transition_style": normalize_to_list(memory.get("transition_style"))[:5],
        "music_style": normalize_to_list(memory.get("music_style"))[:5],
        "ending_cta_style": normalize_to_list(memory.get("ending_cta_style"))[:5],
        "douyin_clip_blueprint": normalize_to_list(memory.get("douyin_clip_blueprint"))[:5],
        "fixed_news_templates": normalize_to_list(memory.get("fixed_news_templates"))[:3],
        "variable_news_templates": normalize_to_list(memory.get("variable_news_templates"))[:3],
        "video_observation_patterns": normalize_to_list(memory.get("video_observation_patterns"))[:5],
    }


def summarize_samples(samples):
    platform_counter = Counter()
    source_counter = Counter()
    analysis_counter = Counter()
    for sample in samples or []:
        if not isinstance(sample, dict):
            continue
        platform_counter[str(sample.get("platform", "unknown"))] += 1
        source_counter[str(sample.get("sample_source", "unknown"))] += 1
        analysis = sample.get("video_analysis", {})
        if isinstance(analysis, dict):
            analysis_counter[str(analysis.get("status", "missing"))] += 1
    return {
        "platform_distribution": dict(platform_counter),
        "source_distribution": dict(source_counter),
        "video_analysis_distribution": dict(analysis_counter),
    }


def summarize_video_observations(samples):
    pace_counter = Counter()
    caption_counter = Counter()
    intro_cut_values = []

    for sample in samples or []:
        if not isinstance(sample, dict):
            continue
        analysis = sample.get("video_analysis", {})
        if not isinstance(analysis, dict):
            continue
        shot_rhythm = analysis.get("shot_rhythm", {})
        caption_signals = analysis.get("caption_signals", {})
        pace_counter[str(shot_rhythm.get("pace_label", "unknown"))] += 1
        caption_counter[str(caption_signals.get("density_label", "unknown"))] += 1
        intro_cut_count = shot_rhythm.get("intro_cut_count_first_3s")
        if isinstance(intro_cut_count, int):
            intro_cut_values.append(intro_cut_count)

    return {
        "dominant_pace": pace_counter.most_common(1)[0][0] if pace_counter else "unknown",
        "dominant_caption_density": caption_counter.most_common(1)[0][0] if caption_counter else "unknown",
        "median_intro_cut_count_first_3s": int(sorted(intro_cut_values)[len(intro_cut_values) // 2]) if intro_cut_values else None,
    }


def extract_video_level_learning(samples):
    aggregated = {
        "hook_patterns": [],
        "shot_rhythm": [],
        "caption_style": [],
        "transition_style": [],
        "douyin_clip_blueprint": [],
        "fixed_news_templates": [],
        "variable_news_templates": [],
        "video_observation_patterns": [],
    }

    for sample in samples or []:
        if not isinstance(sample, dict):
            continue
        analysis = sample.get("video_analysis", {})
        if not isinstance(analysis, dict):
            continue
        learning_signals = analysis.get("learning_signals", {})
        if isinstance(learning_signals, dict):
            for key in [
                "hook_patterns",
                "shot_rhythm",
                "caption_style",
                "transition_style",
                "douyin_clip_blueprint",
                "fixed_news_templates",
                "variable_news_templates",
            ]:
                aggregated[key].extend(normalize_to_list(learning_signals.get(key)))

        structure_template = analysis.get("structure_template")
        if isinstance(structure_template, dict) and structure_template:
            aggregated["video_observation_patterns"].extend(normalize_to_list([structure_template]))

        shot_rhythm = analysis.get("shot_rhythm")
        caption_signals = analysis.get("caption_signals")
        compact_observation = {}
        if isinstance(shot_rhythm, dict) and shot_rhythm:
            compact_observation["shot_rhythm"] = shot_rhythm
        if isinstance(caption_signals, dict) and caption_signals:
            compact_observation["caption_signals"] = caption_signals
        if compact_observation:
            aggregated["video_observation_patterns"].extend(normalize_to_list([compact_observation]))

    return aggregated


def update_style_memory(memory, learning_payload, samples):
    now = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    sample_count = len(samples) if isinstance(samples, list) else 0
    derived_learning = extract_video_level_learning(samples)

    style_memory = memory.setdefault("style_memory", {})
    for key in [
        "hook_patterns",
        "shot_rhythm",
        "caption_style",
        "transition_style",
        "music_style",
        "ending_cta_style",
        "douyin_clip_blueprint",
        "fixed_news_templates",
        "variable_news_templates",
        "video_observation_patterns",
    ]:
        style_memory[key] = merge_unique(
            normalize_to_list(style_memory.get(key)),
            normalize_to_list(learning_payload.get(key)) + normalize_to_list(derived_learning.get(key))
        )

    memory["updated_at"] = now
    memory["total_learning_rounds"] = int(memory.get("total_learning_rounds", 0)) + 1
    memory["total_samples_seen"] = int(memory.get("total_samples_seen", 0)) + sample_count

    round_record = {
        "learned_at": now,
        "sample_count": sample_count,
        "sample_titles": [
            sample.get("title", "") if isinstance(sample, dict) else ""
            for sample in (samples or [])[:5]
        ],
        "sample_pool": summarize_samples(samples),
        "video_observation_summary": summarize_video_observations(samples),
        "summary": build_learning_summary({
            "style_memory": {
                **learning_payload,
                **derived_learning,
            }
        })
    }
    recent_rounds = memory.get("recent_rounds", [])
    recent_rounds.append(round_record)
    memory["recent_rounds"] = recent_rounds[-10:]
    return memory


def main():
    parser = argparse.ArgumentParser(description="Update viral editing style memory")
    parser.add_argument("--learning", required=True, help="JSON string from the viral analysis agent")
    parser.add_argument("--samples", default="[]", help="JSON list of collected public video samples")
    parser.add_argument("--memory", default=STYLE_MEMORY_FILE, help="Path to style memory JSON file")
    args = parser.parse_args()

    try:
        learning_payload = json.loads(args.learning)
    except Exception as e:
        print(json.dumps({
            "status": "error",
            "message": f"Invalid learning payload: {e}",
            "memory_path": args.memory
        }, ensure_ascii=False))
        return

    try:
        samples = json.loads(args.samples)
    except Exception:
        samples = []

    memory = load_style_memory(args.memory)
    updated_memory = update_style_memory(memory, learning_payload, samples)
    save_style_memory(args.memory, updated_memory)

    print(json.dumps({
        "status": "success",
        "memory_path": args.memory,
        "updated_at": updated_memory["updated_at"],
        "total_learning_rounds": updated_memory["total_learning_rounds"],
        "total_samples_seen": updated_memory["total_samples_seen"],
        "style_memory": updated_memory["style_memory"],
        "recent_rounds": updated_memory["recent_rounds"][-3:]
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
