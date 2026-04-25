import argparse
import json
import os
import time
import asyncio
import edge_tts
from pathlib import Path

# Fix moviepy ffmpeg error
import imageio_ffmpeg
os.environ["IMAGEIO_FFMPEG_EXE"] = imageio_ffmpeg.get_ffmpeg_exe()

from moviepy.editor import VideoFileClip, ImageClip, AudioFileClip, TextClip, CompositeVideoClip, concatenate_videoclips, ColorClip

async def generate_tts(text, output_path, voice="zh-CN-XiaoxiaoNeural"):
    """Generate TTS audio file using edge-tts"""
    if not text.strip():
        return False
    try:
        communicate = edge_tts.Communicate(text, voice)
        await communicate.save(output_path)
        return True
    except Exception as e:
        print(f"TTS Generation failed for text '{text}': {e}")
        return False

def create_text_clip(text, duration, resolution=(1080, 1920)):
    """Create a TextClip with stroke for subtitles"""
    w, h = resolution
    # Basic subtitle style as per rules: centered at bottom with stroke
    # Note: TextClip requires ImageMagick. If not installed, this will fallback or error.
    # To make it robust without ImageMagick, we would need to draw it manually with PIL,
    # but let's try the standard MoviePy TextClip first.
    try:
        # On Windows, try a typical system font path if available
        font_path = 'C:/Windows/Fonts/msyh.ttc' # Microsoft YaHei
        if not os.path.exists(font_path):
            font_path = 'Arial' # Fallback
            
        txt_clip = TextClip(
            text,
            fontsize=50,
            color='white',
            stroke_color='black',
            stroke_width=2,
            font=font_path,
            method='caption',
            size=(w - 100, None)
        )
        # Position at bottom with some margin
        txt_clip = txt_clip.set_position(('center', h - 200)).set_duration(duration)
        return txt_clip
    except Exception as e:
        print(f"Warning: Failed to create TextClip: {e}. Subtitles will be omitted.")
        return None

def process_segment(segment, segment_index, temp_dir, resolution=(1080, 1920)):
    """Process a single segment from the draft and return a MoviePy clip"""
    w, h = resolution
    target_duration = segment.get("duration_ms", 4500) / 1000.0
    asset_path = segment.get("asset_path")
    asset_type = segment.get("asset_type")
    subtitle_text = segment.get("subtitle", "")
    
    # 1. Generate Audio
    audio_path = os.path.join(temp_dir, f"audio_{segment_index}.mp3")
    audio_clip = None
    if subtitle_text:
        # Run async TTS generation synchronously
        success = asyncio.run(generate_tts(subtitle_text, audio_path))
        if success and os.path.exists(audio_path):
            audio_clip = AudioFileClip(audio_path)
            # Update target duration to match audio length if audio is longer
            # Or adjust audio if it's too long, but usually we want to keep the whole voiceover
            target_duration = max(target_duration, audio_clip.duration)

    # 2. Process Visual Asset
    visual_clip = None
    if asset_path and os.path.exists(asset_path):
        try:
            if asset_type == "video":
                visual_clip = VideoFileClip(asset_path)
                # Loop video if it's shorter than target duration
                if visual_clip.duration < target_duration:
                    # Very simple loop: just freeze last frame or loop. Moviepy has fx.loop
                    # To avoid complex fx imports, we just set duration (might freeze last frame)
                    # A better way is to loop, but for MVP, let's just subclip if it's long enough,
                    # or freeze if it's too short.
                    pass 
                
                # Subclip to target duration
                actual_duration = min(visual_clip.duration, target_duration)
                visual_clip = visual_clip.subclip(0, actual_duration)
                
                # If still shorter than target (e.g. short video), we'll just use its actual duration
                target_duration = actual_duration 
                
            elif asset_type == "image":
                visual_clip = ImageClip(asset_path).set_duration(target_duration)
                
            # Resize and crop to 9:16 (1080x1920)
            # This is a naive resize_and_crop.
            clip_w, clip_h = visual_clip.size
            target_ratio = w / h
            clip_ratio = clip_w / clip_h
            
            if clip_ratio > target_ratio:
                # Video is wider, crop width
                new_w = int(clip_h * target_ratio)
                x_center = clip_w / 2
                visual_clip = visual_clip.crop(x1=x_center - new_w/2, y1=0, x2=x_center + new_w/2, y2=clip_h)
            else:
                # Video is taller, crop height
                new_h = int(clip_w / target_ratio)
                y_center = clip_h / 2
                visual_clip = visual_clip.crop(x1=0, y1=y_center - new_h/2, x2=clip_w, y2=y_center + new_h/2)
                
            visual_clip = visual_clip.resize(newsize=resolution)
            
        except Exception as e:
            print(f"Error processing asset {asset_path}: {e}")
            visual_clip = None

    # Fallback visual if no valid asset
    if visual_clip is None:
        # Create a black color clip as fallback
        visual_clip = ColorClip(size=resolution, color=(0,0,0)).set_duration(target_duration)

    # 3. Add Audio
    if audio_clip:
        visual_clip = visual_clip.set_audio(audio_clip)

    # 4. Add Subtitles
    if subtitle_text:
        txt_clip = create_text_clip(subtitle_text, target_duration, resolution)
        if txt_clip:
            visual_clip = CompositeVideoClip([visual_clip, txt_clip])

    return visual_clip


def render_video_from_draft(draft_path, output_mp4):
    """Render a final MP4 video from a Jianying draft folder"""
    draft_dir = Path(draft_path)
    content_file = draft_dir / "draft_content.json"
    
    if not content_file.exists():
        raise FileNotFoundError(f"Draft content not found: {content_file}")
        
    with open(content_file, "r", encoding="utf-8") as f:
        draft_data = json.load(f)
        
    segments = draft_data.get("segments", [])
    if not segments:
        # Fallback to look into tracks if it's the newer schema
        tracks = draft_data.get("tracks", [])
        for track in tracks:
            if track.get("type") == "video":
                # This requires complex mapping to materials. 
                # Let's hope the caller passed the original unified payload or we can extract it.
                pass
                
    # Actually, generate_draft.py creates draft_content.json with a specific schema.
    # Wait, let's look at generate_draft.py. It saves `draft_content` which has `materials` and `tracks`.
    # The original unified segments are NOT in `draft_content.json` directly as a flat list in the new schema.
    # BUT wait, the `draft_content` created by `generate_draft.py` in V2 DOES NOT have a flat `segments` list.
    # Ah, let's read the `test_step4.json` or the output of editing_agent instead!
    pass

def render_from_agent_payload(payload_file, output_mp4):
    """Render video directly from the editing_agent output payload"""
    with open(payload_file, "r", encoding="utf-8") as f:
        data = json.load(f)
        
    segments = data.get("draft", {}).get("segments", [])
    if not segments:
        segments = data.get("segments", [])
        
    if not segments:
        print("No segments found in payload.")
        return False
        
    temp_dir = Path("temp_render")
    temp_dir.mkdir(exist_ok=True)
    
    try:
        clips = []
        for i, segment in enumerate(segments):
            print(f"Processing segment {i+1}/{len(segments)}...")
            clip = process_segment(segment, i, str(temp_dir))
            if clip:
                clips.append(clip)
                
        if not clips:
            print("No valid clips generated.")
            return False
            
        print("Concatenating clips...")
        final_video = concatenate_videoclips(clips, method="compose")
        
        print(f"Rendering final video to {output_mp4}...")
        # Use a reasonable bitrate and preset for fast rendering
        final_video.write_videofile(
            output_mp4, 
            fps=30, 
            codec="libx264", 
            audio_codec="aac",
            preset="ultrafast",
            threads=4
        )
        print("Rendering complete!")
        return True
        
    finally:
        # Cleanup temp audio files
        for f in temp_dir.glob("*.mp3"):
            try:
                f.unlink()
            except:
                pass

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Render final MP4 video from Agent payload")
    parser.add_argument("--data-file", required=True, help="JSON file from editing_agent (step 4)")
    parser.add_argument("--output-file", required=True, help="Output MP4 file path")
    args = parser.parse_args()
    
    success = render_from_agent_payload(args.data_file, args.output_file)
    if success:
        # Output a simple JSON result for n8n
        result = {
            "status": "success",
            "video_path": os.path.abspath(args.output_file)
        }
    else:
        result = {
            "status": "error",
            "video_path": "",
            "error": "Failed to render video"
        }
        
    print(json.dumps(result, ensure_ascii=False))
