"""Titik masuk aplikasi.
Pengembangan : flask --app run run --debug
Produksi     : gunicorn -w 3 -b 0.0.0.0:8000 "run:app"   (Linux)
               waitress-serve --port=8000 run:app          (Windows)
"""
from dotenv import load_dotenv

load_dotenv()

from app import create_app  # noqa: E402

app = create_app()

if __name__ == "__main__":
    app.run(debug=True)
