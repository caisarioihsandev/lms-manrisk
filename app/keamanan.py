"""Login, sesi, kebijakan password, pembatasan percobaan login, dan log audit."""
import base64
import hashlib
import hmac
import time
from functools import wraps

from flask import abort, flash, g, redirect, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from .extensions import db
from .models import Audit, Pengguna
from .util import (bulat, cfg_publik, hari_sejak, penanda_ambil, penanda_hapus, penanda_simpan,
                   sekarang, kini)

SESI_PESERTA_DETIK = 6 * 3600
BATAS_GAGAL_NIK = 5
KUNCI_NIK_DETIK = 15 * 60
BATAS_GAGAL_PER_MENIT = 60
PW_UMUM = {"password", "password1", "password123", "12345678", "123456789", "1234567890", "qwerty123",
           "qwertyuiop", "abc12345", "admin123", "welcome1", "bismillah", "indonesia", "indonesia1",
           "perindo123", "perindo2026", "risiko123", "belajar123"}


class Gagal(Exception):
    """Kesalahan yang pesannya aman ditampilkan ke pengguna."""


# ---------- hash password ----------
def hash_lama(pw, salt):
    """Algoritme hash versi Google Apps Script, agar password lama tetap berlaku setelah migrasi."""
    h = salt + "|" + pw
    for _ in range(200):
        h = base64.b64encode(hashlib.sha256((h + salt).encode("utf-8")).digest()).decode()
    return h


def buat_hash(pw):
    return generate_password_hash(pw)


def cocok(u, pw):
    if not u.password_hash:
        return False
    if u.salt and not u.password_hash.startswith(("scrypt:", "pbkdf2:")):
        return hmac.compare_digest(hash_lama(pw, u.salt), u.password_hash)
    return check_password_hash(u.password_hash, pw)


# ---------- peran ----------
def peran(u):
    p = (u.peran or "").strip().lower() if u else ""
    if p in ("superadmin", "admin"):
        return "superadmin"
    if p in ("manager", "manajer", "manajer risiko", "manager risk"):
        return "manager"
    return "peserta"


def is_staf(u):
    return peran(u) != "peserta"


def is_super(u):
    return peran(u) == "superadmin"


def alasan_ganti(u):
    """'awal' (login pertama / direset), 'kedaluwarsa' (lewat masa berlaku), atau ''."""
    if u.harus_ganti:
        return "awal"
    masa = cfg_publik()["masa_password"]
    if masa > 0 and u.pw_diganti and hari_sejak(u.pw_diganti) > masa:
        return "kedaluwarsa"
    return ""


def durasi_sesi(u):
    if peran(u) == "peserta":
        return SESI_PESERTA_DETIK
    return max(15, cfg_publik()["sesi_staf_menit"]) * 60


def cek_password(pw, u, cek_lama=True):
    if len(pw) < 8:
        return "Password baru minimal 8 karakter."
    if not any(c.isalpha() for c in pw) or not any(c.isdigit() for c in pw):
        return "Password baru harus berisi huruf dan angka."
    k = pw.lower()
    if k in PW_UMUM or len(set(k)) == 1:
        return "Password terlalu umum. Pilih yang lebih sulit ditebak."
    if u.nik and u.nik.lower() in k:
        return "Password tidak boleh memuat NIK."
    if any(w in k for w in (u.nama or "").lower().split() if len(w) >= 4):
        return "Password tidak boleh memuat nama Anda."
    if cek_lama and cocok(u, pw):
        return "Password baru harus berbeda dari password lama."
    return ""


# ---------- audit ----------
def tulis_audit(u, aksi, detail=""):
    if not u:
        return
    db.session.add(Audit(waktu=sekarang(), nik=u.nik, nama=u.nama, peran=peran(u), aksi=aksi,
                         detail=(detail or "")[:500]))


def audit(aksi, detail=""):
    tulis_audit(g.get("user"), aksi, detail)


# ---------- login ----------
def proses_login(nik, pw):
    nik = (nik or "").strip()
    pw = pw or ""
    kg = "gagal_global_" + kini().strftime("%Y%m%d%H%M")
    if bulat(penanda_ambil(kg)) >= BATAS_GAGAL_PER_MENIT:
        raise Gagal("Sistem sedang menerima terlalu banyak percobaan login. Coba lagi 1 menit lagi.")
    kn = "gagal_" + nik
    gagal = bulat(penanda_ambil(kn))
    if gagal >= BATAS_GAGAL_NIK:
        raise Gagal("Terlalu banyak percobaan gagal. Coba lagi 15 menit lagi.")

    u = db.session.get(Pengguna, nik)
    ok = False
    if u and u.aktif:
        if u.password_hash:
            ok = cocok(u, pw)
        elif u.password_awal:
            ok = hmac.compare_digest(pw, u.password_awal)
            tgl = u.pw_awal_tgl or u.dibuat
            if ok and tgl and hari_sejak(tgl) > cfg_publik()["pw_awal_hari"]:
                u.password_awal = ""
                db.session.commit()
                raise Gagal("Password awal Anda sudah kedaluwarsa. Hubungi bagian Manajemen Risiko "
                            "untuk reset password.")
    if not ok:
        penanda_simpan(kn, gagal + 1, KUNCI_NIK_DETIK)
        penanda_simpan(kg, bulat(penanda_ambil(kg)) + 1, 120)
        if gagal + 1 == BATAS_GAGAL_NIK and u:
            tulis_audit(u, "Akun terkunci sementara", "5 kali password salah, dikunci 15 menit")
        db.session.commit()
        raise Gagal("NIK atau password salah.")

    penanda_hapus(kn)
    u.login_terakhir = sekarang()
    if not u.password_hash:  # login pertama: simpan sebagai hash, hapus teks aslinya
        u.password_hash, u.salt = buat_hash(pw), ""
        u.password_awal, u.pw_awal_tgl, u.harus_ganti = "", "", True
    elif u.salt:  # hash lama dari Apps Script: ganti ke hash baru yang lebih kuat
        u.password_hash, u.salt = buat_hash(pw), ""
    if not u.pw_diganti:
        u.pw_diganti = sekarang()
    if is_staf(u):
        tulis_audit(u, "Login")
    db.session.commit()

    session.clear()
    session.permanent = True
    session.update(nik=u.nik, ver=u.sesi_ver or 1, akt=time.time())
    return u


def ganti_password(u, lama, baru, ulang):
    if not cocok(u, lama or ""):
        raise Gagal("Password lama salah.")
    if baru != ulang:
        raise Gagal("Ulangan password baru tidak sama.")
    salah = cek_password(baru or "", u)
    if salah:
        raise Gagal(salah)
    u.password_hash, u.salt = buat_hash(baru), ""
    u.harus_ganti = False
    u.pw_diganti = sekarang()
    tulis_audit(u, "Ganti password")
    db.session.commit()


# ---------- sesi per permintaan ----------
BEBAS_GANTI = {"belajar.verifikasi", "auth.ganti_password", "auth.keluar", "static"}


def muat_pengguna():
    g.user = None
    nik = session.get("nik")
    if not nik:
        return None
    u = db.session.get(Pengguna, nik)
    idle = time.time() - float(session.get("akt", 0))
    if not u or not u.aktif or session.get("ver") != (u.sesi_ver or 1) or idle > durasi_sesi(u):
        session.clear()
        flash("Sesi berakhir, silakan masuk lagi.", "info")
        return None
    session["akt"] = time.time()
    g.user = u
    g.alasan_ganti = alasan_ganti(u)
    if g.alasan_ganti and request.endpoint not in BEBAS_GANTI:
        if request.is_json or request.path.startswith("/api/"):
            abort(403)
        return redirect(url_for("auth.ganti_password"))
    return None


def login_wajib(f):
    @wraps(f)
    def w(*a, **k):
        if not g.get("user"):
            if request.path.startswith("/api/"):
                abort(401)
            return redirect(url_for("auth.masuk", next=request.full_path if request.method == "GET" else None))
        return f(*a, **k)
    return w


def staf_wajib(f):
    @wraps(f)
    @login_wajib
    def w(*a, **k):
        if not is_staf(g.user):
            abort(403)
        return f(*a, **k)
    return w


def super_wajib(f):
    @wraps(f)
    @login_wajib
    def w(*a, **k):
        if not is_super(g.user):
            abort(403)
        return f(*a, **k)
    return w
