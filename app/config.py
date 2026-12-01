import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent


class Config:
    # Wajib diganti di server produksi (isi di file .env)
    SECRET_KEY = os.environ.get("SECRET_KEY") or "ganti-dengan-kunci-acak-yang-panjang"
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL") or "sqlite:///" + str(BASE_DIR / "instance" / "lms.sqlite3")
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    UPLOAD_FOLDER = os.environ.get("UPLOAD_FOLDER") or str(BASE_DIR / "instance" / "uploads")
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_UPLOAD_MB") or "20") * 1024 * 1024

    SESSION_COOKIE_NAME = "lms_mr"
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    # Aktifkan (1) bila aplikasi dibuka lewat HTTPS
    SESSION_COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "0") == "1"
    WTF_CSRF_TIME_LIMIT = None

    TIMEZONE = os.environ.get("TZ_APP", "Asia/Jakarta")
    # Isi 1 bila aplikasi dijalankan di belakang Nginx/Apache (reverse proxy) agar domain dan https terbaca benar
    BEHIND_PROXY = os.environ.get("BEHIND_PROXY", "0") == "1"
    PREFERRED_URL_SCHEME = "https" if os.environ.get("COOKIE_SECURE", "0") == "1" else "http"

    # Kunci AI bisa diisi lewat .env atau lewat menu Pengaturan (Superadmin)
    GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
    CLAUDE_API_KEY = os.environ.get("CLAUDE_API_KEY", "")


class TestConfig(Config):
    TESTING = True
    SQLALCHEMY_DATABASE_URI = "sqlite://"
    WTF_CSRF_ENABLED = False
    SECRET_KEY = "tes"
