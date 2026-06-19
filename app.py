import os
import re
import json
import uuid
import datetime
import tempfile
import subprocess
import io

import boto3
from botocore.client import Config
from flask import Flask, request, jsonify
from flask_cors import CORS

# =========================================================
# CẤU HÌNH — SỬA 2 CÂU HỘI THOẠI Ở ĐÂY
# =========================================================
SENTENCES = [
    "Câu hội thoại số một, khoảng mười từ ở đây",
    "Câu hội thoại số hai, khoảng mười từ ở đây",
]

# =========================================================
# CẤU HÌNH CLOUDFLARE R2 (lấy từ biến môi trường khi deploy)
# =========================================================
R2_ACCOUNT_ID = os.environ.get("R2_ACCOUNT_ID", "")
R2_ACCESS_KEY_ID = os.environ.get("R2_ACCESS_KEY_ID", "")
R2_SECRET_ACCESS_KEY = os.environ.get("R2_SECRET_ACCESS_KEY", "")
R2_BUCKET_NAME = os.environ.get("R2_BUCKET_NAME", "stt-dataset")

# Domain GitHub Pages được phép gọi API (sửa thành domain thật của bạn)
ALLOWED_ORIGIN = os.environ.get("ALLOWED_ORIGIN", "*")

app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": ALLOWED_ORIGIN}})
app.config["MAX_CONTENT_LENGTH"] = 20 * 1024 * 1024  # 20MB / request


def get_r2_client():
    return boto3.client(
        "s3",
        endpoint_url=f"https://{R2_ACCOUNT_ID}.r2.cloudflarestorage.com",
        aws_access_key_id=R2_ACCESS_KEY_ID,
        aws_secret_access_key=R2_SECRET_ACCESS_KEY,
        config=Config(signature_version="s3v4"),
        region_name="auto",
    )


def slugify_name(name: str) -> str:
    """Chuyển tên người thành tên thư mục/key an toàn (giữ unicode tiếng Việt)."""
    name = name.strip()
    name = re.sub(r"\s+", "_", name)
    name = re.sub(r"[^\w\u00C0-\u1EF9_-]", "", name, flags=re.UNICODE)
    return name or "unknown"


def convert_to_wav(src_path: str, dst_path: str, sample_rate: int = 16000):
    """Convert audio (webm/ogg/...) sang .wav mono 16-bit PCM bằng ffmpeg."""
    cmd = [
        "ffmpeg", "-y",
        "-i", src_path,
        "-ac", "1",
        "-ar", str(sample_rate),
        "-sample_fmt", "s16",
        dst_path,
    ]
    result = subprocess.run(cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise RuntimeError(f"ffmpeg lỗi: {result.stderr[-500:]}")


def append_metadata_to_r2(record: dict):
    """Đọc metadata.jsonl hiện có trên R2 (nếu có), append dòng mới, ghi lại."""
    client = get_r2_client()
    key = "metadata.jsonl"
    existing = ""
    try:
        obj = client.get_object(Bucket=R2_BUCKET_NAME, Key=key)
        existing = obj["Body"].read().decode("utf-8")
    except client.exceptions.NoSuchKey:
        existing = ""
    except Exception:
        existing = ""

    new_content = existing + json.dumps(record, ensure_ascii=False) + "\n"
    client.put_object(
        Bucket=R2_BUCKET_NAME,
        Key=key,
        Body=new_content.encode("utf-8"),
        ContentType="application/x-ndjson",
    )


@app.route("/")
def health():
    return jsonify({"ok": True, "service": "stt-collector-backend"})


@app.route("/api/sentences")
def get_sentences():
    return jsonify({"sentences": SENTENCES})


@app.route("/api/upload", methods=["POST"])
def upload():
    name = request.form.get("name", "").strip()
    sentence_index = request.form.get("sentence_index", "").strip()
    take_number = request.form.get("take_number", "").strip()
    audio_file = request.files.get("audio")

    if not name:
        return jsonify({"ok": False, "error": "Thiếu tên người ghi âm"}), 400
    if sentence_index == "" or not sentence_index.isdigit():
        return jsonify({"ok": False, "error": "Thiếu/sai sentence_index"}), 400
    sentence_index = int(sentence_index)
    if sentence_index < 0 or sentence_index >= len(SENTENCES):
        return jsonify({"ok": False, "error": "sentence_index ngoài phạm vi"}), 400
    if audio_file is None:
        return jsonify({"ok": False, "error": "Thiếu file audio"}), 400
    if not all([R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY]):
        return jsonify({"ok": False, "error": "Server chưa cấu hình R2 (thiếu biến môi trường)"}), 500

    person_slug = slugify_name(name)
    sentence_dir = f"sentence_{sentence_index + 1}"

    timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
    take_part = f"take{take_number}" if take_number.isdigit() else uuid.uuid4().hex[:6]
    filename = f"{take_part}_{timestamp}.wav"
    r2_key = f"{person_slug}/{sentence_dir}/{filename}"

    # Lưu file gốc tạm, convert sang wav thật, rồi upload lên R2
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as tmp_src:
        audio_file.save(tmp_src.name)
        tmp_src_path = tmp_src.name

    tmp_wav_path = tmp_src_path.replace(".webm", ".wav")

    try:
        convert_to_wav(tmp_src_path, tmp_wav_path)

        client = get_r2_client()
        with open(tmp_wav_path, "rb") as f:
            client.put_object(
                Bucket=R2_BUCKET_NAME,
                Key=r2_key,
                Body=f.read(),
                ContentType="audio/wav",
            )

        record = {
            "person": name,
            "person_slug": person_slug,
            "sentence_index": sentence_index,
            "sentence_text": SENTENCES[sentence_index],
            "take_number": take_number,
            "filename": filename,
            "r2_key": r2_key,
            "timestamp": timestamp,
        }
        append_metadata_to_r2(record)

    except RuntimeError as e:
        return jsonify({"ok": False, "error": str(e)}), 500
    except Exception as e:
        return jsonify({"ok": False, "error": f"Lỗi upload lên R2: {e}"}), 500
    finally:
        for p in (tmp_src_path, tmp_wav_path):
            if os.path.exists(p):
                os.remove(p)

    return jsonify({"ok": True, "path": r2_key})


@app.route("/api/stats")
def stats():
    """Tổng hợp số lượt ghi âm theo từng người, đọc trực tiếp metadata.jsonl trên R2."""
    if not all([R2_ACCOUNT_ID, R2_ACCESS_KEY_ID, R2_SECRET_ACCESS_KEY]):
        return jsonify({"ok": False, "error": "Server chưa cấu hình R2"}), 500

    client = get_r2_client()
    people = {}
    try:
        obj = client.get_object(Bucket=R2_BUCKET_NAME, Key="metadata.jsonl")
        content = obj["Body"].read().decode("utf-8")
        for line in content.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            p = rec["person"]
            people.setdefault(p, {})
            idx = rec["sentence_index"]
            people[p][idx] = people[p].get(idx, 0) + 1
    except client.exceptions.NoSuchKey:
        pass
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 500

    return jsonify({"ok": True, "sentences": SENTENCES, "people": people})


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
