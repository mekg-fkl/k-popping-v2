import argparse
import json
import logging
import math
import os
import shutil
import statistics
import subprocess 
import tempfile
from pathlib import Path

import yt_dlp
from PIL import Image, ImageStat


logger = logging.getLogger(__name__)


def _run_command(command, timeout=60):
    try:
        completed = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
        return completed.returncode, completed.stdout, completed.stderr
    except Exception as exc:
        return -1, "", str(exc)


def _safe_int(value, default=None):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _safe_float(value, default=None):
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _parse_fps(value):
    if not value or value in {"0/0", "N/A"}:
        return None
    if "/" in str(value):
        numerator, denominator = str(value).split("/", 1)
        numerator = _safe_float(numerator)
        denominator = _safe_float(denominator)
        if numerator is None or denominator in {None, 0}:
            return None
        return round(numerator / denominator, 3)
    return _safe_float(value)


def _load_image_metrics(image_path):
    try:
        image = Image.open(image_path).convert("RGB")
    except Exception:
        return {}

    width, height = image.size
    grayscale = image.convert("L")
    hsv = image.convert("HSV")

    brightness = ImageStat.Stat(grayscale).mean[0]
    saturation = ImageStat.Stat(hsv.split()[1]).mean[0]

    lower_crop = grayscale.crop((0, int(height * 0.62), width, height))
    upper_crop = grayscale.crop((0, 0, width, int(height * 0.28)))
    center_crop = grayscale.crop((0, int(height * 0.28), width, int(height * 0.72)))

    def edge_ratio(crop):
        pixels = crop.load()
        crop_width, crop_height = crop.size
        if crop_width < 2 or crop_height < 2:
            return 0.0
        edge_count = 0
        sample_count = 0
        for y in range(crop_height - 1):
            for x in range(crop_width - 1):
                current_px = pixels[x, y]
                right_px = pixels[x + 1, y]
                lower_px = pixels[x, y + 1]
                if abs(current_px - right_px) > 24 or abs(current_px - lower_px) > 24:
                    edge_count += 1
                sample_count += 1
        return round(edge_count / sample_count, 4) if sample_count else 0.0

    return {
        "width": width,
        "height": height,
        "brightness": round(brightness, 2),
        "saturation": round(saturation, 2),
        "lower_text_band_ratio": edge_ratio(lower_crop),
        "upper_title_band_ratio": edge_ratio(upper_crop),
        "center_detail_ratio": edge_ratio(center_crop),
    }


class VideoSampleAnalyzer:
    def __init__(self):
        self.ffmpeg_bin = shutil.which("ffmpeg")
        self.ffprobe_bin = shutil.which("ffprobe")
        self.tesseract_bin = shutil.which("tesseract")

    def tools_status(self):
        return {
            "ffmpeg": bool(self.ffmpeg_bin),
            "ffprobe": bool(self.ffprobe_bin),
            "tesseract": bool(self.tesseract_bin),
        }

    def resolve_media_source(self, sample):
        local_path = str(
            sample.get("local_video_path")
            or sample.get("local_path")
            or sample.get("asset_path")
            or ""
        ).strip()
        if local_path and os.path.exists(local_path):
            return {
                "status": "success",
                "source_mode": "local_file",
                "media_path": local_path,
                "display_path": local_path,
                "thumbnail_url": sample.get("thumbnail_url", ""),
            }

        url = str(sample.get("url", "")).strip()
        if not url:
            return {
                "status": "error",
                "source_mode": "missing",
                "error": "missing_url",
                "thumbnail_url": sample.get("thumbnail_url", ""),
            }

        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "skip_download": True,
            "ignoreerrors": True,
            "noplaylist": True,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=False)
        except Exception as exc:
            return {
                "status": "error",
                "source_mode": "unresolved",
                "error": f"yt_dlp_resolve_failed: {exc}",
                "thumbnail_url": sample.get("thumbnail_url", ""),
            }

        if not info:
            return {
                "status": "error",
                "source_mode": "unresolved",
                "error": "empty_media_info",
                "thumbnail_url": sample.get("thumbnail_url", ""),
            }

        requested_formats = info.get("requested_formats") or []
        direct_url = ""
        if requested_formats:
            direct_url = requested_formats[0].get("url", "")
        if not direct_url:
            direct_url = info.get("url", "")

        if not direct_url:
            return {
                "status": "error",
                "source_mode": "unresolved",
                "error": "missing_direct_stream_url",
                "thumbnail_url": info.get("thumbnail", "") or sample.get("thumbnail_url", ""),
            }

        return {
            "status": "success",
            "source_mode": "remote_stream",
            "media_path": direct_url,
            "display_path": url,
            "thumbnail_url": info.get("thumbnail", "") or sample.get("thumbnail_url", ""),
        }

    def download_media_fallback(self, source_url, download_dir):
        if not source_url:
            return {"status": "error", "error": "missing_source_url"}

        output_template = str(Path(download_dir) / "video_sample.%(ext)s")
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "ignoreerrors": False,
            "noplaylist": True,
            "outtmpl": output_template,
            "format": "mp4/best[ext=mp4]/best",
            "socket_timeout": 20,
        }

        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(source_url, download=True)
                file_path = ydl.prepare_filename(info)
        except Exception as exc:
            return {"status": "error", "error": f"yt_dlp_download_failed: {exc}"}

        if not file_path or not os.path.exists(file_path):
            matches = sorted(Path(download_dir).glob("video_sample.*"))
            if matches:
                file_path = str(matches[0])

        if not file_path or not os.path.exists(file_path):
            return {"status": "error", "error": "downloaded_file_missing"}

        return {
            "status": "success",
            "media_path": file_path,
        }

    def probe_media(self, media_path):
        if not self.ffprobe_bin:
            return {"status": "error", "error": "ffprobe_unavailable"}

        command = [
            self.ffprobe_bin,
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=index,codec_type,width,height,avg_frame_rate",
            "-of",
            "json",
            media_path,
        ]
        returncode, stdout, stderr = _run_command(command, timeout=40)
        if returncode != 0:
            return {"status": "error", "error": stderr.strip() or "ffprobe_failed"}

        try:
            payload = json.loads(stdout or "{}")
        except Exception as exc:
            return {"status": "error", "error": f"invalid_ffprobe_json: {exc}"}

        video_stream = next(
            (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"),
            {},
        )
        duration_ms = int(float(payload.get("format", {}).get("duration", 0)) * 1000) if payload.get("format", {}).get("duration") else None
        return {
            "status": "success",
            "duration_ms": duration_ms,
            "width": _safe_int(video_stream.get("width")),
            "height": _safe_int(video_stream.get("height")),
            "fps": _parse_fps(video_stream.get("avg_frame_rate")),
        }

    def detect_scene_cuts(self, media_path):
        if not self.ffmpeg_bin:
            return {"status": "error", "error": "ffmpeg_unavailable"}

        command = [
            self.ffmpeg_bin,
            "-hide_banner",
            "-i",
            media_path,
            "-vf",
            "select=gt(scene\\,0.35),metadata=print:file=-",
            "-an",
            "-f",
            "null",
            "-",
        ]
        returncode, stdout, stderr = _run_command(command, timeout=80)
        combined = "\n".join([stdout, stderr])
        if returncode not in {0, 255} and not combined:
            return {"status": "error", "error": "scene_detection_failed"}

        timestamps = []
        for raw_line in combined.splitlines():
            line = raw_line.strip()
            if "pts_time:" in line:
                ts = line.split("pts_time:", 1)[1].strip()
                value = _safe_float(ts)
                if value is not None:
                    timestamps.append(round(value, 3))

        timestamps = sorted(set(timestamps))
        return {"status": "success", "scene_cuts_sec": timestamps}

    def extract_frame(self, media_path, time_sec, output_path):
        if not self.ffmpeg_bin:
            return False
        command = [
            self.ffmpeg_bin,
            "-hide_banner",
            "-y",
            "-ss",
            str(max(time_sec, 0)),
            "-i",
            media_path,
            "-frames:v",
            "1",
            output_path,
        ]
        returncode, _, _ = _run_command(command, timeout=40)
        return returncode == 0 and os.path.exists(output_path)

    def ocr_image(self, image_path):
        if not self.tesseract_bin:
            return {"status": "unavailable", "text": ""}

        command = [
            self.tesseract_bin,
            image_path,
            "stdout",
            "--psm",
            "6",
        ]
        returncode, stdout, stderr = _run_command(command, timeout=25)
        if returncode != 0:
            return {"status": "error", "text": "", "error": stderr.strip() or "ocr_failed"}

        text = " ".join(line.strip() for line in (stdout or "").splitlines() if line.strip())
        return {"status": "success", "text": text[:280]}

    def analyze_frames(self, media_path, technical_meta):
        duration_ms = technical_meta.get("duration_ms")
        if not duration_ms:
            sample_times = [0.5, 1.5, 3.0]
        else:
            duration_sec = max(duration_ms / 1000.0, 1.0)
            anchors = [0.03, 0.12, 0.3, 0.55, 0.82]
            sample_times = sorted({round(min(duration_sec - 0.1, max(duration_sec * anchor, 0.2)), 2) for anchor in anchors})

        frame_reports = []
        with tempfile.TemporaryDirectory(prefix="video_sample_") as temp_dir:
            for index, time_sec in enumerate(sample_times):
                image_path = str(Path(temp_dir) / f"frame_{index + 1}.jpg")
                if not self.extract_frame(media_path, time_sec, image_path):
                    continue

                metrics = _load_image_metrics(image_path)
                ocr = self.ocr_image(image_path)
                frame_reports.append(
                    {
                        "time_sec": round(time_sec, 2),
                        "image_metrics": metrics,
                        "ocr_status": ocr.get("status", "unavailable"),
                        "ocr_text": ocr.get("text", ""),
                    }
                )
        return frame_reports

    def analyze_thumbnail(self, thumbnail_url):
        if not thumbnail_url:
            return {}
        try:
            from urllib.request import urlopen

            with tempfile.TemporaryDirectory(prefix="thumb_sample_") as temp_dir:
                image_path = str(Path(temp_dir) / "thumbnail.jpg")
                with urlopen(thumbnail_url, timeout=15) as response:
                    data = response.read()
                with open(image_path, "wb") as file_obj:
                    file_obj.write(data)
                return _load_image_metrics(image_path)
        except Exception:
            return {}

    def build_shot_rhythm(self, scene_cuts_sec, duration_ms):
        if not duration_ms:
            duration_ms = 0

        timestamps_ms = [int(value * 1000) for value in scene_cuts_sec]
        boundaries = [0] + timestamps_ms + ([duration_ms] if duration_ms else [])
        shot_lengths = []
        if len(boundaries) >= 2:
            for left, right in zip(boundaries, boundaries[1:]):
                if right > left:
                    shot_lengths.append(right - left)

        avg_shot_duration = int(statistics.mean(shot_lengths)) if shot_lengths else None
        median_shot_duration = int(statistics.median(shot_lengths)) if shot_lengths else None
        fast_cut_ratio = round(
            len([value for value in shot_lengths if value <= 1200]) / len(shot_lengths),
            3,
        ) if shot_lengths else 0.0

        if avg_shot_duration is None:
            pace_label = "unknown"
        elif avg_shot_duration <= 1100:
            pace_label = "fast"
        elif avg_shot_duration <= 2200:
            pace_label = "medium"
        else:
            pace_label = "slow"

        duration_sec = duration_ms / 1000.0 if duration_ms else 0.0
        cut_density = round(len(scene_cuts_sec) / (duration_sec / 10.0), 2) if duration_sec > 0 else 0.0
        intro_cut_count = len([value for value in scene_cuts_sec if value <= 3.0])

        return {
            "scene_cut_count": len(scene_cuts_sec),
            "avg_shot_duration_ms": avg_shot_duration,
            "median_shot_duration_ms": median_shot_duration,
            "fast_cut_ratio": fast_cut_ratio,
            "cut_density_per_10s": cut_density,
            "intro_cut_count_first_3s": intro_cut_count,
            "pace_label": pace_label,
        }

    def build_caption_signals(self, frame_reports):
        lower_ratios = []
        upper_ratios = []
        text_snippets = []
        text_frames = 0
        ocr_available = False

        for frame in frame_reports:
            metrics = frame.get("image_metrics", {})
            lower_ratios.append(metrics.get("lower_text_band_ratio", 0.0))
            upper_ratios.append(metrics.get("upper_title_band_ratio", 0.0))
            if frame.get("ocr_status") == "success":
                ocr_available = True
            text = str(frame.get("ocr_text", "")).strip()
            if text:
                text_frames += 1
                text_snippets.append(text[:80])

        sampled = len(frame_reports)
        avg_lower = round(statistics.mean(lower_ratios), 4) if lower_ratios else 0.0
        avg_upper = round(statistics.mean(upper_ratios), 4) if upper_ratios else 0.0
        text_frame_ratio = round(text_frames / sampled, 3) if sampled else 0.0

        if avg_lower >= 0.2 or text_frame_ratio >= 0.6:
            density_label = "high"
        elif avg_lower >= 0.12 or text_frame_ratio >= 0.3:
            density_label = "medium"
        else:
            density_label = "low"

        if avg_lower >= avg_upper:
            layout_hint = "lower_third"
        elif avg_upper > 0.12:
            layout_hint = "top_banner"
        else:
            layout_hint = "mixed"

        return {
            "sampled_frame_count": sampled,
            "subtitle_band_ratio_avg": avg_lower,
            "title_band_ratio_avg": avg_upper,
            "text_frame_ratio": text_frame_ratio,
            "density_label": density_label,
            "layout_hint": layout_hint,
            "ocr_status": "available" if ocr_available else "unavailable",
            "ocr_snippets": text_snippets[:6],
        }

    def build_cover_signals(self, frame_reports, thumbnail_metrics):
        if frame_reports:
            first_frame_metrics = frame_reports[0].get("image_metrics", {})
            source = "first_frame"
            metrics = first_frame_metrics
        else:
            source = "thumbnail"
            metrics = thumbnail_metrics

        if not metrics:
            return {"source": source, "status": "missing"}

        emphasis_label = "text_forward" if max(
            metrics.get("lower_text_band_ratio", 0.0),
            metrics.get("upper_title_band_ratio", 0.0),
        ) >= 0.18 else "image_forward"

        return {
            "source": source,
            "status": "success",
            "brightness": metrics.get("brightness"),
            "saturation": metrics.get("saturation"),
            "emphasis_label": emphasis_label,
        }

    def build_structure_template(self, shot_rhythm, caption_signals, duration_ms):
        pace = shot_rhythm.get("pace_label", "unknown")
        intro_cuts = shot_rhythm.get("intro_cut_count_first_3s", 0)
        caption_density = caption_signals.get("density_label", "low")
        layout_hint = caption_signals.get("layout_hint", "mixed")

        opening = "前 1-3 秒高冲突钩子"
        if intro_cuts <= 1 and caption_density == "low":
            opening = "前 1-3 秒单镜头主导的标题钩子"
        elif intro_cuts >= 3:
            opening = "前 1-3 秒快切镜头叠加强字幕钩子"

        if pace == "fast":
            body = "主体段落采用快节奏事实推进，每 0.8-1.2 秒切镜并穿插 B-roll"
        elif pace == "medium":
            body = "主体段落采用快慢交替节奏，核心事实用短镜头，解释段落稍拉长"
        else:
            body = "主体段落以信息讲解为主，镜头切换较少，依赖字幕补足信息"

        ending = "结尾 2-4 秒用提问或关注引导收束"
        if caption_density == "high" and layout_hint == "lower_third":
            ending = "结尾 2-4 秒用大字幕 CTA 收束，并保持底部字幕连续不断"

        total_duration_label = "30-45 秒" if duration_ms and duration_ms <= 45000 else "45-90 秒"
        return {
            "duration_window": total_duration_label,
            "opening_pattern": opening,
            "body_pattern": body,
            "ending_pattern": ending,
        }

    def build_learning_signals(self, shot_rhythm, caption_signals, cover_signals, structure_template):
        hook_pattern = structure_template["opening_pattern"]
        if cover_signals.get("emphasis_label") == "text_forward":
            hook_pattern += "，首屏通常带大字标题或顶栏信息"

        transition_pattern = "硬切 + 缩放转场"
        if shot_rhythm.get("intro_cut_count_first_3s", 0) >= 3:
            transition_pattern = "高频硬切 + 局部放大转场"

        caption_pattern = {
            "density": caption_signals.get("density_label"),
            "layout": caption_signals.get("layout_hint"),
            "ocr_snippets": caption_signals.get("ocr_snippets", [])[:3],
        }

        rhythm_pattern = {
            "avg_shot_duration_ms": shot_rhythm.get("avg_shot_duration_ms"),
            "cut_density_per_10s": shot_rhythm.get("cut_density_per_10s"),
            "pace_label": shot_rhythm.get("pace_label"),
            "intro_cut_count_first_3s": shot_rhythm.get("intro_cut_count_first_3s"),
        }

        blueprint = {
            "structure_template": [
                {"segment": "hook", "guideline": structure_template.get("opening_pattern")},
                {"segment": "body", "guideline": structure_template.get("body_pattern")},
                {"segment": "ending", "guideline": structure_template.get("ending_pattern")},
            ]
        }

        return {
            "hook_patterns": [hook_pattern],
            "shot_rhythm": [rhythm_pattern],
            "caption_style": [caption_pattern],
            "transition_style": [transition_pattern],
            "fixed_news_templates": [
                {
                    "name": "news_flash",
                    "duration_window": structure_template.get("duration_window"),
                    "opening": structure_template.get("opening_pattern"),
                    "body": structure_template.get("body_pattern"),
                    "ending": structure_template.get("ending_pattern"),
                }
            ],
            "variable_news_templates": [
                {
                    "slot": "hook_visual",
                    "options": [
                        "热搜截图",
                        "人物特写",
                        "声明截图",
                    ],
                },
                {
                    "slot": "evidence_insert",
                    "options": [
                        "新闻标题卡",
                        "评论区截图",
                        "舞台/活动 B-roll",
                    ],
                },
                {
                    "slot": "ending_cta",
                    "options": [
                        "互动提问",
                        "关注引导",
                        "后续预告",
                    ],
                },
            ],
            "douyin_clip_blueprint": [blueprint],
        }

    def analyze_sample(self, sample):
        tools = self.tools_status()
        resolution = self.resolve_media_source(sample)
        temp_source_dir = None
        result = {
            "status": "skipped",
            "analysis_version": 1,
            "source_mode": resolution.get("source_mode", "unknown"),
            "tools": tools,
            "technical_meta": {},
            "shot_rhythm": {},
            "caption_signals": {},
            "cover_signals": {},
            "structure_template": {},
            "learning_signals": {},
            "notes": [],
        }
        try:
            if resolution.get("status") != "success":
                result["status"] = "error"
                result["notes"].append(resolution.get("error", "resolve_media_failed"))
                thumbnail_metrics = self.analyze_thumbnail(resolution.get("thumbnail_url", ""))
                if thumbnail_metrics:
                    result["cover_signals"] = self.build_cover_signals([], thumbnail_metrics)
                return result

            if not self.ffprobe_bin or not self.ffmpeg_bin:
                result["status"] = "partial"
                result["notes"].append("ffmpeg_or_ffprobe_unavailable")
                thumbnail_metrics = self.analyze_thumbnail(resolution.get("thumbnail_url", ""))
                result["cover_signals"] = self.build_cover_signals([], thumbnail_metrics)
                return result

            technical_meta = self.probe_media(resolution["media_path"])
            if technical_meta.get("status") != "success" and resolution.get("source_mode") == "remote_stream":
                temp_source_dir = tempfile.TemporaryDirectory(prefix="video_source_")
                fallback = self.download_media_fallback(sample.get("url") or resolution.get("display_path"), temp_source_dir.name)
                if fallback.get("status") == "success":
                    resolution["media_path"] = fallback["media_path"]
                    resolution["source_mode"] = "downloaded_local_fallback"
                    result["source_mode"] = "downloaded_local_fallback"
                    result["notes"].append("used_download_fallback")
                    technical_meta = self.probe_media(resolution["media_path"])
                else:
                    result["notes"].append(fallback.get("error", "download_fallback_failed"))

            if technical_meta.get("status") != "success":
                result["status"] = "partial"
                result["notes"].append(technical_meta.get("error", "probe_failed"))
                thumbnail_metrics = self.analyze_thumbnail(resolution.get("thumbnail_url", ""))
                result["cover_signals"] = self.build_cover_signals([], thumbnail_metrics)
                return result

            scene_detection = self.detect_scene_cuts(resolution["media_path"])
            frame_reports = self.analyze_frames(resolution["media_path"], technical_meta)
            thumbnail_metrics = self.analyze_thumbnail(resolution.get("thumbnail_url", ""))

            shot_rhythm = self.build_shot_rhythm(
                scene_detection.get("scene_cuts_sec", []),
                technical_meta.get("duration_ms") or 0,
            )
            caption_signals = self.build_caption_signals(frame_reports)
            cover_signals = self.build_cover_signals(frame_reports, thumbnail_metrics)
            structure_template = self.build_structure_template(
                shot_rhythm,
                caption_signals,
                technical_meta.get("duration_ms"),
            )
            learning_signals = self.build_learning_signals(
                shot_rhythm,
                caption_signals,
                cover_signals,
                structure_template,
            )

            result.update(
                {
                    "status": "success",
                    "technical_meta": {
                        "duration_ms": technical_meta.get("duration_ms"),
                        "width": technical_meta.get("width"),
                        "height": technical_meta.get("height"),
                        "fps": technical_meta.get("fps"),
                    },
                    "shot_rhythm": shot_rhythm,
                    "caption_signals": caption_signals,
                    "cover_signals": cover_signals,
                    "structure_template": structure_template,
                    "learning_signals": learning_signals,
                }
            )

            if not frame_reports:
                result["status"] = "partial"
                result["notes"].append("frame_sampling_failed")
            if caption_signals.get("ocr_status") != "available":
                result["notes"].append("ocr_unavailable_or_no_text")
            return result
        finally:
            if temp_source_dir is not None:
                temp_source_dir.cleanup()


def summarize_video_analysis(samples):
    analyzable = 0
    successful = 0
    pace_counter = {"fast": 0, "medium": 0, "slow": 0, "unknown": 0}
    caption_counter = {"high": 0, "medium": 0, "low": 0}
    intro_cut_values = []

    for sample in samples or []:
        analysis = sample.get("video_analysis")
        if not isinstance(analysis, dict):
            continue
        analyzable += 1
        if analysis.get("status") in {"success", "partial"}:
            successful += 1
        shot_rhythm = analysis.get("shot_rhythm", {})
        caption_signals = analysis.get("caption_signals", {})
        pace_counter[shot_rhythm.get("pace_label", "unknown")] = pace_counter.get(
            shot_rhythm.get("pace_label", "unknown"),
            0,
        ) + 1
        density = caption_signals.get("density_label")
        if density in caption_counter:
            caption_counter[density] += 1
        intro_cut_count = shot_rhythm.get("intro_cut_count_first_3s")
        if isinstance(intro_cut_count, int):
            intro_cut_values.append(intro_cut_count)

    median_intro_cuts = int(statistics.median(intro_cut_values)) if intro_cut_values else None
    dominant_caption_density = max(caption_counter, key=lambda key: caption_counter[key]) if sum(caption_counter.values()) else "unknown"
    dominant_pace = max(pace_counter, key=lambda key: pace_counter[key]) if sum(pace_counter.values()) else "unknown"

    return {
        "analyzed_sample_count": analyzable,
        "successful_analysis_count": successful,
        "dominant_pace": dominant_pace,
        "dominant_caption_density": dominant_caption_density,
        "median_intro_cut_count_first_3s": median_intro_cuts,
    }


def analyze_video_samples(samples, max_analysis_count=4):
    analyzer = VideoSampleAnalyzer()
    enriched_samples = []
    analyzed = 0

    for sample in samples or []:
        sample_copy = dict(sample)
        should_analyze = analyzed < max_analysis_count and (
            sample_copy.get("platform") in {"youtube", "tiktok", "instagram", "naver_tv"}
            or sample_copy.get("url")
        )
        if should_analyze:
            sample_copy["video_analysis"] = analyzer.analyze_sample(sample_copy)
            analyzed += 1
        else:
            sample_copy["video_analysis"] = {
                "status": "skipped",
                "analysis_version": 1,
                "reason": "analysis_budget_exhausted",
                "tools": analyzer.tools_status(),
            }
        enriched_samples.append(sample_copy)

    return {
        "samples": enriched_samples,
        "summary": summarize_video_analysis(enriched_samples),
        "tools": analyzer.tools_status(),
    }


def main():
    parser = argparse.ArgumentParser(description="Analyze public video samples at video level")
    parser.add_argument("--samples", default="[]", help="JSON list of public video samples")
    parser.add_argument("--max-analysis-count", type=int, default=4, help="Maximum number of samples to analyze")
    args = parser.parse_args()

    try:
        samples = json.loads(args.samples)
    except Exception:
        samples = []

    if not isinstance(samples, list):
        samples = []

    result = analyze_video_samples(samples, max_analysis_count=args.max_analysis_count)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
