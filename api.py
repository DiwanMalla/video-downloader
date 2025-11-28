import os
import requests
from flask import Flask, request, jsonify, Response
from flask import send_file
from flask_sqlalchemy import SQLAlchemy
from flask_cors import CORS
import download
from yt_dlp import YoutubeDL

db = SQLAlchemy()
app = Flask(__name__)
# Use the directory where api.py is located for the database
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///" + os.path.join(BASE_DIR, "db.sqlite3")
app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False
db.init_app(app)
CORS(app)


class History(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String)
    image = db.Column(db.String)
    link = db.Column(db.String)

    def __repr__(self):
        return f"-\nID:{self.id}\nTITLE:{self.title}\nIMAGE:{self.image}\nLINK:{self.link}\n-"


@app.route("/", methods=["GET"])
def main_route():
    return jsonify({"error": "Wrong URL"})


@app.route("/history", methods=["GET"])
def history():
    db_query = History.query.order_by(History.id.desc()).all()
    result = []
    for row in db_query:
        result.append(
            {"id": row.id, "title": row.title, "image": row.image, "link": row.link}
        )
    return jsonify(result)


@app.route("/extract_info", methods=["POST"])
def extract_info():
    data = request.json
    print(f"Received data: {data}, type: {type(data)}")
    ydl_opts = {
        'extractor_args': {'youtube': {'player_client': ['default']}},
        'quiet': True,
        'no_warnings': True,
    }
    with YoutubeDL(ydl_opts) as ydl:
        try:
            info = ydl.extract_info(data, download=False)
            sanitized = ydl.sanitize_info(info)
            save_view = History(
                title=sanitized.get("title", "Unknown"),
                image=sanitized.get("thumbnail", ""),
                link=sanitized.get("original_url", data),
            )
            db.session.add(save_view)
            db.session.commit()
            return jsonify(sanitized)
        except Exception as e:
            print(f"Error extracting info: {e}")
            import traceback
            traceback.print_exc()
            return {"error": "Wrong URL"}


@app.route("/get_me_link", methods=["POST"])
def get_download_link():
    data = request.json
    print(data)
    file = download.get_file(data["url"], data["type"])
    return {"url": "http://127.0.0.1:8080/serve_file/" + file}


@app.route("/serve_file/<file>")
def serve_file(file):
    download_file = os.path.join(BASE_DIR, "files", file)
    return send_file(download_file, as_attachment=True)


@app.route("/proxy_image", methods=["GET"])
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
        response = requests.get(image_url, headers=headers, timeout=10)
        response.raise_for_status()
        
        content_type = response.headers.get("Content-Type", "image/jpeg")
        return Response(response.content, content_type=content_type)
    except Exception as e:
        print(f"Error proxying image: {e}")
        return jsonify({"error": "Failed to fetch image"}), 500


if __name__ == "__main__":
    app.run(threaded=True, debug=True, port=8080)
