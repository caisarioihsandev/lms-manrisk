import json
import re
import time
import uuid
from urllib.parse import parse_qs, urlparse
from datetime import datetime
from zoneinfo import ZoneInfo

from flask import current_app

from .extensions import db
from .models import Pengaturan, Penanda

CFG_DEFAULT = {
    "judul": "Learning Center Manajemen Risiko",
    "deskripsi": "Baca koleksi buku, ikuti program pembelajaran, dan pantau jam belajar Anda.",
    "kkm": "70",
    "jabatan": "BOD-1, BOD-2, BOD-3, BOD-4, BOD-5, Lainnya",
    "kategori": "Manajemen Risiko, Audit, Kepatuhan & GCG, Lainnya",
    "target_jam": "",
    "masa_password_hari": "180",
    "pw_awal_hari": "14",
    "sesi_staf_menit": "60",
    # sertifikat
    "sert_aktif": "TRUE",
    "sert_prefix": "SERT/LMS-MR",
    "sert_kota": "Jakarta",
    "sert_ttd_nama": "",
    "sert_ttd_jabatan": "",
    "sert_ttd_file": "",
    "sert_url": "",
    "sert_versi": "1",
}
PERAN = {"superadmin": "Superadmin", "manager": "Manajer Risiko", "peserta": "Pengguna"}
JENIS = {
    "baca": ("Buku & video", "#2eaadc"),
    "tes": ("Pre/post-test", "#3a64a6"),
    "sesi": ("Sesi Zoom & kegiatan", "#d8b36a"),
}


def tz():
    return ZoneInfo(current_app.config.get("TIMEZONE", "Asia/Jakarta"))


def kini():
    return datetime.now(tz())


def sekarang():
    return kini().strftime("%Y-%m-%d %H:%M:%S")


def hari_ini():
    return kini().strftime("%Y-%m-%d")


def pisahkan_jabatan_lama(jabatan, pilihan_bod):
    jabatan = jabatan or ""
    nilai = jabatan.strip()
    if nilai and (re.fullmatch(r"BOD\s*-\s*\d+", nilai, re.IGNORECASE)
                  or nilai.casefold() in {p.casefold() for p in pilihan_bod}):
        return "", nilai
    return jabatan, ""


def bulan_ini():
    return kini().strftime("%Y-%m")


def id_baru(awalan):
    return awalan + uuid.uuid4().hex[:10]


def angka(v, bawaan=0):
    try:
        return float(str(v).replace(",", ".").strip())
    except (TypeError, ValueError):
        return bawaan


def bulat(v, bawaan=0):
    return int(round(angka(v, bawaan)))


def parse_waktu(t):
    """Teks 'YYYY-MM-DD HH:MM[:SS]' atau 'YYYY-MM-DDTHH:MM' (zona aplikasi) -> datetime ber-zona."""
    t = (t or "").strip().replace("T", " ")
    for f in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(t, f).replace(tzinfo=tz())
        except ValueError:
            pass
    return None


def hari_sejak(t):
    d = parse_waktu(t)
    return (kini() - d).total_seconds() / 86400 if d else 0


# ---------- pengaturan ----------
def cfg():
    o = dict(CFG_DEFAULT)
    for r in Pengaturan.query.all():
        o[r.kunci] = r.nilai or ""
    return o


def simpan_cfg(d):
    for k, v in d.items():
        r = db.session.get(Pengaturan, k)
        if r:
            r.nilai = "" if v is None else str(v)
        else:
            db.session.add(Pengaturan(kunci=k, nilai="" if v is None else str(v)))


def daftar(s):
    return [x.strip() for x in (s or "").split(",") if x.strip()]


def cfg_publik():
    c = cfg()
    return {
        "judul": c["judul"],
        "deskripsi": c["deskripsi"],
        "kkm": bulat(c["kkm"]),
        "jabatan": daftar(c["jabatan"]),
        "kategori": daftar(c["kategori"]),
        "target_jam": angka(c["target_jam"]) or None,
        "masa_password": bulat(c["masa_password_hari"]),
        "pw_awal_hari": bulat(c["pw_awal_hari"]) or 14,
        "sesi_staf_menit": bulat(c["sesi_staf_menit"]) or 60,
        "sert": {"aktif": c.get("sert_aktif") == "TRUE", "prefix": c.get("sert_prefix", ""), "kota": c.get("sert_kota", ""),
                 "ttd_nama": c.get("sert_ttd_nama", ""), "ttd_jabatan": c.get("sert_ttd_jabatan", ""),
                 "ada_ttd": bool(c.get("sert_ttd_file")), "url": c.get("sert_url", "")},
    }


# ---------- penanda sementara ----------
def penanda_ambil(kunci):
    r = db.session.get(Penanda, kunci)
    if not r:
        return None
    if r.kedaluwarsa and r.kedaluwarsa < time.time():
        db.session.delete(r)
        return None
    return r.nilai


def penanda_simpan(kunci, nilai, detik):
    r = db.session.get(Penanda, kunci)
    exp = time.time() + detik
    if r:
        r.nilai, r.kedaluwarsa = str(nilai), exp
    else:
        db.session.add(Penanda(kunci=kunci, nilai=str(nilai), kedaluwarsa=exp))


def penanda_hapus(kunci):
    r = db.session.get(Penanda, kunci)
    if r:
        db.session.delete(r)


def penanda_tambah(kunci, detik):
    """Naikkan penghitung; masa berlaku dihitung dari kenaikan pertama."""
    r = db.session.get(Penanda, kunci)
    if r and r.kedaluwarsa >= time.time():
        r.nilai = str(bulat(r.nilai) + 1)
        return bulat(r.nilai)
    if r:
        db.session.delete(r)
        db.session.flush()
    db.session.add(Penanda(kunci=kunci, nilai="1", kedaluwarsa=time.time() + detik))
    return 1


def bersihkan_penanda():
    Penanda.query.filter(Penanda.kedaluwarsa < time.time()).delete()


def json_aman(t, bawaan=None):
    try:
        return json.loads(t or "")
    except (TypeError, ValueError):
        return {} if bawaan is None else bawaan


# ---------- format untuk template ----------
BULAN = ["Januari", "Februari", "Maret", "April", "Mei", "Juni", "Juli", "Agustus", "September",
         "Oktober", "November", "Desember"]
BLN = ["Jan", "Feb", "Mar", "Apr", "Mei", "Jun", "Jul", "Agu", "Sep", "Okt", "Nov", "Des"]
HARI = ["Senin", "Selasa", "Rabu", "Kamis", "Jumat", "Sabtu", "Minggu"]


def dur(s):
    s = int(round(s or 0))
    h, m = s // 3600, s % 3600 // 60
    if 0 < s < 60:
        return "< 1 m"
    return f"{h} j {m} m" if h else f"{m} m"


def jam_desimal(s):
    v = round((s or 0) / 360) / 10
    return str(int(v)) if v == int(v) else f"{v:.1f}".replace(".", ",")


def fmt_tgl(t, jam=True):
    d = parse_waktu(t) if isinstance(t, str) else t
    if not d:
        return t or ""
    s = f"{d.day} {BLN[d.month - 1]} {d.year}"
    return f"{HARI[d.weekday()][:3]}, {s}, {d:%H.%M}" if jam else s


def nama_bulan(k):
    try:
        y, m = str(k).split("-")
        return f"{BULAN[int(m) - 1]} {y}"
    except (ValueError, IndexError):
        return k


def tanggal_panjang(d=None):
    d = d or kini()
    return f"{HARI[d.weekday()]}, {d.day} {BULAN[d.month - 1]} {d.year}"


def inisial(n):
    return "".join(w[0] for w in (n or "?").split()[:2]).upper()


# ---------- video ----------
def info_video(url):
    """Kenali tautan video agar bisa diputar langsung di aplikasi.
    Hasil: {"jenis": "iframe" | "file" | "tautan", "src": ..., "sumber": ...}."""
    url = (url or "").strip()
    if not url.lower().startswith("https://"):
        return {"jenis": "tautan", "src": "", "sumber": ""}
    u = urlparse(url)
    host = (u.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    vid = ""
    if host == "youtu.be":
        vid = u.path.strip("/").split("/")[0]
    elif host in ("youtube.com", "youtube-nocookie.com"):
        if u.path == "/watch":
            vid = (parse_qs(u.query).get("v") or [""])[0]
        else:
            m = re.match(r"^/(embed|shorts|live)/([\w-]+)", u.path)
            vid = m.group(2) if m else ""
    if re.fullmatch(r"[\w-]{6,20}", vid or ""):
        return {"jenis": "iframe", "src": f"https://www.youtube-nocookie.com/embed/{vid}?rel=0&modestbranding=1", "sumber": "YouTube"}
    if host == "drive.google.com":
        m = re.search(r"/file/d/([\w-]{20,})", u.path) or re.search(r"[?&]id=([\w-]{20,})", "?" + u.query)
        if m:
            return {"jenis": "iframe", "src": f"https://drive.google.com/file/d/{m.group(1)}/preview", "sumber": "Google Drive"}
    if host in ("vimeo.com", "player.vimeo.com"):
        m = re.search(r"/(\d{5,})", u.path)
        if m:
            return {"jenis": "iframe", "src": f"https://player.vimeo.com/video/{m.group(1)}", "sumber": "Vimeo"}
    if re.search(r"\.(mp4|webm|ogg)$", u.path, re.I):
        return {"jenis": "file", "src": url, "sumber": "Video"}
    return {"jenis": "tautan", "src": url, "sumber": host}


def waktu_relatif(t):
    d = parse_waktu(t)
    if not d:
        return ""
    s = (kini() - d).total_seconds()
    if s < 60:
        return "baru saja"
    if s < 3600:
        return f"{int(s // 60)} menit lalu"
    if s < 86400:
        return f"{int(s // 3600)} jam lalu"
    if s < 7 * 86400:
        return f"{int(s // 86400)} hari lalu"
    return fmt_tgl(d, False)
