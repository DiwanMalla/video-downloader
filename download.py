import os
import re
from yt_dlp import YoutubeDL

# Use the directory where download.py is located
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

def sanitize_filename(title):
    """Remove or replace characters that are not safe for filenames."""
    # Remove characters not allowed in filenames
    sanitized = re.sub(r'[<>:"/\\|?*]', '', title)
    # Replace multiple spaces with single space
    sanitized = re.sub(r'\s+', ' ', sanitized)
    # Trim to reasonable length (max 100 chars)
    sanitized = sanitized[:100].strip()
    return sanitized

def get_file(url, video_type):
    files_dir = os.path.join(BASE_DIR, "files")
    
    # Create files directory if it doesn't exist
    os.makedirs(files_dir, exist_ok=True)
    
    # First, extract info to get the title
    with YoutubeDL({"quiet": True, "no_warnings": True, "extractor_args": {"youtube": {"player_client": ["default"]}}}) as ydl:
        info = ydl.extract_info(url, download=False)
        title = sanitize_filename(info.get("title", "video"))

    if video_type == "video":
        ydl_opts = {
            "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
            "ffmpeg_location": "/opt/homebrew/bin/ffmpeg",
            "outtmpl": os.path.join(files_dir, title + ".%(ext)s"),
            "merge_output_format": "mp4",
            "extractor_args": {"youtube": {"player_client": ["default"]}},
            "postprocessors": [{
                "key": "FFmpegVideoConvertor",
                "preferedformat": "mp4",
            }],
        }

    if video_type == "audio":
        ydl_opts = {
            "format": "bestaudio/best",
            "ffmpeg_location": "/opt/homebrew/bin/ffmpeg",
            "outtmpl": os.path.join(files_dir, title + ".%(ext)s"),
            "extractor_args": {"youtube": {"player_client": ["default"]}},
            "postprocessors": [
                {
                    "key": "FFmpegMetadata",
                    "add_metadata": True,
                },
                {
                    "key": "FFmpegExtractAudio",
                    "preferredcodec": "mp3",
                },
            ],
        }

    with YoutubeDL(ydl_opts) as ydl:
        ydl.download(url)
        if video_type == "video":
            return title + ".mp4"
        if video_type == "audio":
            return title + ".mp3"
