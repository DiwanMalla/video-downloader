import modal
import os

# Create Modal app
app = modal.App("video-downloader-api")

# Define the image with all dependencies
image = (
    modal.Image.debian_slim(python_version="3.11")
    .apt_install("ffmpeg")
    .pip_install(
        "flask",
        "flask-cors",
        "flask-sqlalchemy",
        "yt-dlp",
        "requests",
        "asgiref",
    )
)

# Create a persistent volume for the database and downloaded files
volume = modal.Volume.from_name("video-downloader-data", create_if_missing=True)

@app.function(
    image=image,
    volumes={"/data": volume},
    timeout=600,
)
@modal.concurrent(max_inputs=10)
@modal.wsgi_app()
def flask_app():
    from flask import Flask, request, jsonify, Response, send_file
    from flask_sqlalchemy import SQLAlchemy
    from flask_cors import CORS
    from yt_dlp import YoutubeDL
    import requests as req
    import re
    import os

    db = SQLAlchemy()
    flask_app = Flask(__name__)
    
    # Use persistent volume for database
    flask_app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:////data/db.sqlite3"
    flask_app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
    db.init_app(flask_app)
    CORS(flask_app)

    class History(db.Model):
        id = db.Column(db.Integer, primary_key=True)
        title = db.Column(db.String)
        image = db.Column(db.String)
        link = db.Column(db.String)

        def __repr__(self):
            return f"-\nID:{self.id}\nTITLE:{self.title}\nIMAGE:{self.image}\nLINK:{self.link}\n-"

    with flask_app.app_context():
        db.create_all()

    @flask_app.route("/", methods=["GET"])
    def main_route():
        return jsonify({"status": "Video Downloader API is running!"})

    @flask_app.route("/history", methods=["GET"])
    def history():
        with flask_app.app_context():
            db_query = History.query.order_by(History.id.desc()).all()
            result = []
            for row in db_query:
                result.append(
                    {"id": row.id, "title": row.title, "image": row.image, "link": row.link}
                )
            return jsonify(result)

    @flask_app.route("/extract_info", methods=["POST"])
    def extract_info():
        data = request.json
        print(f"Received data: {data}, type: {type(data)}")
        
        # First try Cobalt API (works better for YouTube)
        try:
            cobalt_result = get_cobalt_info(data)
            if cobalt_result and not cobalt_result.get("error"):
                # Save to history
                with flask_app.app_context():
                    save_view = History(
                        title=cobalt_result.get("title", "Unknown"),
                        image=cobalt_result.get("thumbnail", ""),
                        link=data,
                    )
                    db.session.add(save_view)
                    db.session.commit()
                return jsonify(cobalt_result)
        except Exception as e:
            print(f"Cobalt API failed: {e}")
        
        # Fallback to yt-dlp for non-YouTube sites
        client_configs = [
            ['tv', 'web'],
            ['ios', 'web'],
            ['android', 'web'],
            ['mweb'],
        ]
        
        last_error = None
        for clients in client_configs:
            ydl_opts = {
                'extractor_args': {
                    'youtube': {
                        'player_client': clients,
                    }
                },
                'quiet': True,
                'no_warnings': True,
                'geo_bypass': True,
                'nocheckcertificate': True,
                'socket_timeout': 30,
            }
            try:
                with YoutubeDL(ydl_opts) as ydl:
                    info = ydl.extract_info(data, download=False)
                    sanitized = ydl.sanitize_info(info)
                    with flask_app.app_context():
                        save_view = History(
                            title=sanitized.get("title", "Unknown"),
                            image=sanitized.get("thumbnail", ""),
                            link=sanitized.get("original_url", data),
                        )
                        db.session.add(save_view)
                        db.session.commit()
                    return jsonify(sanitized)
            except Exception as e:
                last_error = e
                print(f"Failed with clients {clients}: {e}")
                continue
        
        # All attempts failed
        print(f"All client configurations failed. Last error: {last_error}")
        return {"error": "Could not extract video info. YouTube may be blocking requests."}
    
    def get_cobalt_info(url):
        """Use Cobalt API to get video info."""
        try:
            # Use Cobalt API
            cobalt_api = "https://api.cobalt.tools/api/json"
            headers = {
                "Accept": "application/json",
                "Content-Type": "application/json",
            }
            payload = {
                "url": url,
                "filenamePattern": "basic",
            }
            
            response = req.post(cobalt_api, json=payload, headers=headers, timeout=30)
            data = response.json()
            
            if data.get("status") == "error":
                return {"error": data.get("text", "Unknown error")}
            
            # Extract video ID for thumbnail
            video_id = None
            if "youtube.com" in url or "youtu.be" in url:
                import re
                match = re.search(r'(?:v=|youtu\.be/)([a-zA-Z0-9_-]{11})', url)
                if match:
                    video_id = match.group(1)
            
            # Build response similar to yt-dlp format
            result = {
                "title": data.get("filename", "Video"),
                "original_url": url,
                "thumbnail": f"https://i.ytimg.com/vi/{video_id}/maxresdefault.jpg" if video_id else "",
                "duration": 0,
                "cobalt_url": data.get("url"),
                "cobalt_status": data.get("status"),
            }
            
            return result
        except Exception as e:
            print(f"Cobalt API error: {e}")
            return {"error": str(e)}

    def sanitize_filename(title):
        """Remove or replace characters that are not safe for filenames."""
        sanitized = re.sub(r'[<>:"/\\|?*]', '', title)
        sanitized = re.sub(r'\s+', ' ', sanitized)
        sanitized = sanitized[:100].strip()
        return sanitized

    @flask_app.route("/get_me_link", methods=["POST"])
    def get_download_link():
        data = request.json
        print(data)
        url = data["url"]
        video_type = data["type"]
        
        files_dir = "/data/files"
        os.makedirs(files_dir, exist_ok=True)
        
        # Common yt-dlp options to avoid bot detection
        common_opts = {
            "quiet": True, 
            "no_warnings": True, 
            "extractor_args": {
                "youtube": {
                    "player_client": ["tv", "web"],
                }
            },
            "geo_bypass": True,
            "nocheckcertificate": True,
        }
        
        # First, extract info to get the title
        with YoutubeDL(common_opts) as ydl:
            info = ydl.extract_info(url, download=False)
            title = sanitize_filename(info.get("title", "video"))

        if video_type == "video":
            ydl_opts = {
                **common_opts,
                "format": "bestvideo[height<=1080][ext=mp4]+bestaudio[ext=m4a]/bestvideo[height<=1080]+bestaudio/best[height<=1080]/best",
                "outtmpl": os.path.join(files_dir, title + ".%(ext)s"),
                "merge_output_format": "mp4",
                "postprocessors": [{
                    "key": "FFmpegVideoConvertor",
                    "preferedformat": "mp4",
                }],
            }
            filename = title + ".mp4"

        if video_type == "audio":
            ydl_opts = {
                **common_opts,
                "format": "bestaudio/best",
                "outtmpl": os.path.join(files_dir, title + ".%(ext)s"),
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
            filename = title + ".mp3"

        with YoutubeDL(ydl_opts) as ydl:
            ydl.download(url)
        
        # Return the Modal URL for serving the file
        return {"url": f"/serve_file/{filename}"}

    @flask_app.route("/serve_file/<path:file>")
    def serve_file(file):
        download_file = os.path.join("/data/files", file)
        return send_file(download_file, as_attachment=True)

    @flask_app.route("/proxy_image", methods=["GET"])
    def proxy_image():
        """Proxy external images to bypass hotlink protection."""
        image_url = request.args.get("url")
        if not image_url:
            return jsonify({"error": "No URL provided"}), 400
        
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Referer": image_url,
            }
            response = req.get(image_url, headers=headers, timeout=10)
            response.raise_for_status()
            
            content_type = response.headers.get("Content-Type", "image/jpeg")
            return Response(response.content, content_type=content_type)
        except Exception as e:
            print(f"Error proxying image: {e}")
            return jsonify({"error": "Failed to fetch image"}), 500

    return flask_app
