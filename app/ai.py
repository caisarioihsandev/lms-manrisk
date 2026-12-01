"""Pembuat draf soal pilihan ganda dengan Google Gemini atau Claude (Anthropic)."""
import json
import re
import uuid

import requests
from flask import current_app

from .keamanan import Gagal
from .layanan import acak
from .models import Buku, Soal
from .util import bulat, cfg, simpan_cfg

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/"
CLAUDE_URL = "https://api.anthropic.com/v1/"
CLAUDE_MODEL_BAWAAN = "claude-sonnet-5-5"
NAMA = {"gemini": "Google Gemini", "claude": "Claude (Anthropic)"}
WAKTU_TUNGGU = 120


def penyedia():
    return "claude" if cfg().get("ai_provider") == "claude" else "gemini"


def kunci(p=None):
    p = p or penyedia()
    c = cfg().get("claude_api_key" if p == "claude" else "gemini_api_key", "")
    return c or current_app.config.get("CLAUDE_API_KEY" if p == "claude" else "GEMINI_API_KEY", "")


def aktif():
    return bool(kunci())


def status():
    c = cfg()
    info = {}
    for p in ("gemini", "claude"):
        k = kunci(p)
        info[p] = {"ada": bool(k), "akhiran": k[-4:] if k else "", "model": c.get(p + "_model", "")}
    return {"penyedia": penyedia(), "aktif": aktif(), **info, "claude_bawaan": CLAUDE_MODEL_BAWAAN}


def _pesan(r, p):
    c, nama, m = r.status_code, NAMA[p], ""
    try:
        m = (r.json().get("error") or {}).get("message", "")
    except ValueError:
        pass
    if c == 429:
        return f"Kuota {nama} sedang habis atau terlalu banyak permintaan. Coba lagi beberapa menit lagi."
    if c in (401, 403):
        return f"Kunci API {nama} ditolak ({c}). Periksa kunci di menu Pengaturan." + (f" Detail: {m}" if m else "")
    if c == 400 and re.search(r"credit|balance|billing", m, re.I):
        return f"Saldo kredit {nama} tidak cukup. Isi kredit di konsol penyedia AI. Detail: {m}"
    if c in (503, 529):
        return f"{nama} sedang sibuk. Coba lagi beberapa saat lagi."
    return f"{nama} mengembalikan galat {c}" + (f": {m}" if m else ".")


def _gemini(path, key, body=None):
    h = {"x-goog-api-key": key}
    try:
        if body is None:
            return requests.get(GEMINI_URL + path, headers=h, timeout=WAKTU_TUNGGU)
        return requests.post(GEMINI_URL + path, headers=h, json=body, timeout=WAKTU_TUNGGU)
    except requests.RequestException:
        raise Gagal("Tidak dapat terhubung ke Google Gemini. Periksa koneksi internet server.")


def _claude(path, key, body=None):
    h = {"x-api-key": key, "anthropic-version": "2023-06-01"}
    try:
        if body is None:
            return requests.get(CLAUDE_URL + path, headers=h, timeout=WAKTU_TUNGGU)
        return requests.post(CLAUDE_URL + path, headers=h, json=body, timeout=WAKTU_TUNGGU)
    except requests.RequestException:
        raise Gagal("Tidak dapat terhubung ke Claude. Periksa koneksi internet server.")


def model_gemini(key):
    """Model yang diatur Superadmin, atau Gemini Flash dengan versi tertinggi yang tersedia."""
    tetap = cfg().get("gemini_model", "")
    if tetap:
        return tetap
    r = _gemini("models?pageSize=1000", key)
    if r.status_code != 200:
        raise Gagal(_pesan(r, "gemini"))
    nama = [m["name"].replace("models/", "") for m in r.json().get("models", [])
            if "generateContent" in m.get("supportedGenerationMethods", [])]

    def ver(n):
        x = re.match(r"^gemini-(\d+(?:\.\d+)?)-flash$", n)
        return float(x.group(1)) if x else -1
    terbaik = sorted([n for n in nama if ver(n) >= 0], key=ver, reverse=True)
    if terbaik:
        return terbaik[0]
    lain = [n for n in nama if re.match(r"^gemini-.*flash", n) and not re.search(r"lite|tts|image|live|audio|embed", n)]
    if lain or nama:
        return (lain or nama)[0]
    raise Gagal("Tidak ada model Gemini yang bisa dipakai dengan kunci ini.")


def simpan_kunci(p, key, model):
    """Uji kunci lalu simpan. Mengembalikan nama model yang dipakai."""
    if p not in NAMA:
        raise Gagal("Penyedia AI tidak dikenal.")
    key = (key or "").strip() or kunci(p)
    if not key:
        raise Gagal(f"Isi kunci API {NAMA[p]}.")
    model = (model or "").strip()
    if p == "claude":
        m = model or CLAUDE_MODEL_BAWAAN
        r = _claude("models/" + m, key)
        if r.status_code == 404:
            raise Gagal(f'Model "{m}" tidak ditemukan di akun Claude ini. Kosongkan kolom model untuk memakai {CLAUDE_MODEL_BAWAAN}.')
        if r.status_code != 200:
            raise Gagal(_pesan(r, "claude"))
        dipakai = m
    else:
        if model:
            r = _gemini("models/" + model, key)
            if r.status_code != 200:
                raise Gagal(f'Model "{model}" tidak ditemukan.' if r.status_code == 404 else _pesan(r, "gemini"))
            dipakai = model
        else:
            simpan_cfg({"gemini_model": ""})
            dipakai = model_gemini(key)
    simpan_cfg({p + "_api_key": key, p + "_model": model, "ai_provider": p})
    return dipakai


def hapus_kunci(p):
    simpan_cfg({p + "_api_key": ""})


def _prompt(prog, d, jumlah):
    topik = (d.get("topik") or "").strip()[:500]
    materi = (d.get("materi") or "").strip()
    if d.get("buku_id"):
        from .extensions import db
        b = db.session.get(Buku, d["buku_id"])
        if b and b.tipe == "teks":
            materi = f"Judul: {b.judul}\n{b.isi}" + (f"\n\n{materi}" if materi else "")
    materi = materi[:40000]
    if not topik and not materi:
        raise Gagal("Isi topik atau pilih materi sumber.")
    tingkat = {"dasar": "dasar (pemahaman konsep dan istilah)",
               "lanjut": "lanjut (analisis kasus dan pengambilan keputusan)"}.get(
        d.get("tingkat"), "menengah (penerapan pada situasi kerja sehari-hari)")
    ada = "\n".join("- " + s.teks for s in Soal.query.filter_by(program_id=prog.id).limit(80))
    baris = [
        "Anda menyusun soal pelatihan manajemen risiko untuk karyawan PT Perikanan Indonesia (Persero), BUMN di bidang perikanan.",
        f'Buat tepat {jumlah} soal pilihan ganda dalam Bahasa Indonesia yang baku dan jelas untuk program "{prog.judul}".',
        f"Deskripsi program: {prog.deskripsi}" if prog.deskripsi else "",
        f"Topik atau fokus soal: {topik}" if topik else "",
        f"Tingkat kesulitan: {tingkat}.",
        "Aturan:",
        "- Setiap soal memiliki tepat 4 pilihan jawaban dan hanya satu yang benar.",
        "- Pilihan yang salah harus masuk akal dan sejenis dengan jawaban benar, bukan pilihan asal.",
        '- Jangan memakai pilihan seperti "semua benar", "semua salah", "A dan B benar", atau yang merujuk pilihan lain, karena urutan pilihan akan diacak.',
        "- Jangan menulis huruf A/B/C/D di awal pilihan.",
        '- "jawaban" adalah indeks pilihan yang benar, dimulai dari 0.',
        '- "pembahasan" berisi 1 sampai 3 kalimat yang menjelaskan mengapa jawaban itu benar.',
        "- Soal harus bisa dijawab dari materi sumber di bawah. Jangan mengarang angka, nomor pasal, atau nama peraturan yang tidak ada di materi."
        if materi else "- Gunakan prinsip umum manajemen risiko (misalnya ISO 31000) dan jangan mengarang nomor peraturan atau angka spesifik.",
        f"- Jangan mengulang atau memparafrasekan soal yang sudah ada berikut:\n{ada}" if ada else "",
        'Format jawaban: hanya sebuah array JSON tanpa teks lain, dengan setiap elemen berbentuk {"teks": string, "opsi": [4 string], "jawaban": angka, "pembahasan": string}.',
        f"\nMateri sumber (di antara tanda <<< dan >>>):\n<<<\n{materi}\n>>>" if materi else "",
    ]
    return "\n".join(x for x in baris if x)


def buat_soal(prog, d):
    p, key = penyedia(), kunci()
    if not key:
        raise Gagal("Pembuat soal AI belum aktif. Superadmin perlu mengisi kunci API di menu Pengaturan.")
    jumlah = min(20, max(1, bulat(d.get("jumlah")) or 10))
    prompt = _prompt(prog, d, jumlah)
    if p == "claude":
        model = cfg().get("claude_model") or CLAUDE_MODEL_BAWAAN
        r = _claude("messages", key, {"model": model, "max_tokens": min(16000, 1200 + jumlah * 600),
                                      "messages": [{"role": "user", "content": prompt}]})
        if r.status_code != 200:
            raise Gagal(_pesan(r, "claude"))
        j = r.json()
        if j.get("stop_reason") == "refusal":
            raise Gagal("Claude menolak permintaan ini. Coba ubah topik atau materinya.")
        teks = "".join(c.get("text", "") for c in j.get("content", []) if c.get("type") == "text")
        model = j.get("model", model)
    else:
        model = model_gemini(key)
        body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {"temperature": 0.7, "responseMimeType": "application/json",
                                     "responseSchema": {"type": "ARRAY", "items": {"type": "OBJECT", "properties": {
                                         "teks": {"type": "STRING"}, "opsi": {"type": "ARRAY", "items": {"type": "STRING"}},
                                         "jawaban": {"type": "INTEGER"}, "pembahasan": {"type": "STRING"}},
                                         "required": ["teks", "opsi", "jawaban", "pembahasan"]}}}}
        r = _gemini(f"models/{model}:generateContent", key, body)
        if r.status_code != 200:
            raise Gagal(_pesan(r, "gemini"))
        parts = (((r.json().get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
        teks = "".join(x.get("text", "") for x in parts)
    teks = re.sub(r"^```(?:json)?\s*|\s*```$", "", teks.strip(), flags=re.I)
    a, b = teks.find("["), teks.rfind("]")
    if a >= 0 and b > a:
        teks = teks[a:b + 1]
    try:
        arr = json.loads(teks)
    except ValueError:
        raise Gagal("Jawaban AI tidak bisa dibaca. Coba buat ulang.")
    tes = d.get("tes") if d.get("tes") in ("pre", "post", "keduanya") else "keduanya"
    hasil = []
    for q in arr if isinstance(arr, list) else []:
        opsi = [str(o).strip() for o in (q.get("opsi") or []) if str(o).strip()]
        k = bulat(q.get("jawaban"), -1)
        if not str(q.get("teks", "")).strip() or not 2 <= len(opsi) <= 5 or not 0 <= k < len(opsi):
            continue
        pr = acak(len(opsi), uuid.uuid4().hex)  # supaya kunci tidak menumpuk di satu huruf
        hasil.append({"teks": str(q["teks"]).strip(), "opsi": [opsi[i] for i in pr], "jawaban": pr.index(k),
                      "pembahasan": str(q.get("pembahasan", "")).strip(), "tes": tes})
    if not hasil:
        raise Gagal("AI tidak menghasilkan soal yang valid. Coba buat ulang atau perjelas topiknya.")
    return {"soal": hasil[:jumlah], "model": model, "penyedia": p}
