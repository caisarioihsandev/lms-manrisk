"""Sertifikat kelulusan post-test.

- Nomor terbit otomatis saat nilai post-test mencapai KKM: AWALAN/TAHUN/0001 (urut per tahun).
- Kode verifikasi 10 karakter acak (bukan nomor urut) dipakai di QR dan halaman /verifikasi.
- PDF dibuat dengan reportlab saat pertama kali diunduh, disimpan di UPLOAD_FOLDER/sertifikat, lalu dipakai ulang.
  Bila pengaturan sertifikat atau nama pengguna berubah, PDF dibuat ulang pada unduhan berikutnya.
"""
import io
import os
import secrets

from flask import current_app, url_for

from .extensions import db
from .keamanan import Gagal
from .models import Hasil, Program, Sertifikat
from .util import BULAN, bulat, cfg, parse_waktu, sekarang

HURUF = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"  # tanpa I, O, 0, 1 agar tidak tertukar saat diketik


def folder(sub):
    p = os.path.join(current_app.config["UPLOAD_FOLDER"], sub)
    os.makedirs(p, exist_ok=True)
    return p


def norm_kode(k):
    return "".join(c for c in (k or "").upper() if c.isalnum())


def kkm(p):
    return p.kkm or bulat(cfg().get("kkm")) or 0


def _kode_baru():
    while True:
        k = "".join(secrets.choice(HURUF) for _ in range(10))
        k = k[:5] + "-" + k[5:]
        if not Sertifikat.query.filter_by(kode=k).first():
            return k


def terbitkan(u, p, nilai):
    """Terbitkan sertifikat (tanpa commit). Mengembalikan nomor, atau None bila fitur dimatikan."""
    c = cfg()
    if c.get("sert_aktif") != "TRUE":
        return None
    ada = Sertifikat.query.filter_by(nik=u.nik, program_id=p.id, batal=False).first()
    if ada:
        return ada.no
    waktu = sekarang()
    awal = (c.get("sert_prefix") or "SERT/LMS-MR").rstrip("/") + "/" + waktu[:4] + "/"
    mx = 0
    for (no,) in db.session.query(Sertifikat.no).filter(Sertifikat.no.like(awal + "%")):
        mx = max(mx, bulat(no[len(awal):]))
    no = f"{awal}{mx + 1:04d}"
    db.session.add(Sertifikat(no=no, kode=_kode_baru(), nik=u.nik, nama=u.nama, unit=u.unit or "", program_id=p.id,
                              program=p.judul, nilai=nilai, kkm=kkm(p), tanggal=waktu[:10], dibuat=waktu, batal=False))
    db.session.flush()
    return no


def lengkapi(u):
    """Post-test yang lulus sebelum fitur sertifikat aktif mendapat sertifikat saat pengguna membuka aplikasi.
    Program yang sertifikatnya pernah dibatalkan admin tidak diterbitkan ulang otomatis."""
    if cfg().get("sert_aktif") != "TRUE":
        return
    from .layanan import kunci_program

    nik = u.nik
    punya = {s.program_id for s in Sertifikat.query.filter_by(nik=nik)}
    kandidat = [h.program_id for h in Hasil.query.filter_by(nik=nik, jenis="post") if h.program_id not in punya]
    for pid in kandidat:
        kunci_program(pid)
        p = db.session.get(Program, pid)
        h = Hasil.query.filter_by(nik=nik, program_id=pid, jenis="post").first()
        if p and h and h.nilai >= kkm(p) and not Sertifikat.query.filter_by(nik=nik, program_id=pid).first():
            terbitkan(u, p, h.nilai)
            db.session.commit()
        else:
            db.session.rollback()


def batalkan_karena_reset(nik, pid):
    for s in Sertifikat.query.filter_by(nik=nik, program_id=pid, batal=False):
        s.batal, s.alasan_batal = True, "Nilai post-test direset"


def perbarui_data_pengguna(u):
    """Dipanggil saat nama atau unit pengguna dikoreksi."""
    for s in Sertifikat.query.filter_by(nik=u.nik):
        s.nama, s.unit, s.versi = u.nama, u.unit or "", ""


def url_verifikasi(kode, c=None):
    base = (c or cfg()).get("sert_url", "").strip()
    if base:
        return base + ("&" if "?" in base else "?") + "v=" + kode
    return url_for("belajar.verifikasi", v=kode, _external=True)


def tanggal_panjang(t):
    d = parse_waktu(t)
    return f"{d.day} {BULAN[d.month - 1]} {d.year}" if d else (t or "")


def cek(kode):
    k = norm_kode(kode)
    if len(k) != 10:
        raise Gagal("Kode verifikasi terdiri dari 10 huruf/angka, misalnya ABCDE-23456.")
    s = Sertifikat.query.filter_by(kode=k[:5] + "-" + k[5:]).first()
    if not s:
        return {"ditemukan": False, "kode": k[:5] + "-" + k[5:]}
    return {"ditemukan": True, "sah": not s.batal, "no": s.no, "kode": s.kode, "nama": s.nama, "unit": s.unit,
            "program": s.program, "nilai": s.nilai, "tanggal": tanggal_panjang(s.tanggal),
            "alasan": s.alasan_batal if s.batal else ""}


# ---------- PDF ----------
def file_pdf(s):
    """Path PDF sertifikat; dibuat bila belum ada atau pengaturan berubah."""
    c = cfg()
    ver = c.get("sert_versi") or "1"
    d = folder("sertifikat")
    if s.file and s.versi == ver and os.path.exists(os.path.join(d, s.file)):
        return os.path.join(d, s.file)
    nama = f"sertifikat-{s.kode}-{secrets.token_hex(4)}.pdf"
    with open(os.path.join(d, nama), "wb") as fh:
        fh.write(buat_pdf(s, c))
    if s.file and s.file != nama:
        try:
            os.remove(os.path.join(d, os.path.basename(s.file)))
        except OSError:
            pass
    s.file, s.versi = nama, ver
    db.session.commit()
    return os.path.join(d, nama)


def nama_unduhan(s):
    return ("Sertifikat " + s.no + " " + s.nama).replace("/", "-").replace("\\", "-") + ".pdf"


def _qr(teks):
    import qrcode
    img = qrcode.make(teks, border=0)
    b = io.BytesIO()
    img.save(b, "PNG")
    b.seek(0)
    return b


def buat_pdf(s, c):
    from reportlab.lib.colors import HexColor, white
    from reportlab.lib.pagesizes import A4, landscape
    from reportlab.lib.units import mm
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas

    NAVY, GOLD, MUT, BIRU = HexColor("#0b1f3a"), HexColor("#d8b36a"), HexColor("#62718a"), HexColor("#1a3a66")
    W, H = landscape(A4)
    buf = io.BytesIO()
    cv = canvas.Canvas(buf, pagesize=(W, H))
    cv.setTitle(f"Sertifikat {s.no}")
    cv.setAuthor("Learning Center Manajemen Risiko PT Perikanan Indonesia (Persero)")

    # bingkai: biru tua, putih, garis emas
    cv.setFillColor(NAVY)
    cv.rect(0, 0, W, H, stroke=0, fill=1)
    cv.setFillColor(white)
    cv.rect(10 * mm, 10 * mm, W - 20 * mm, H - 20 * mm, stroke=0, fill=1)
    cv.setStrokeColor(GOLD)
    cv.setLineWidth(1.6)
    cv.rect(13 * mm, 13 * mm, W - 26 * mm, H - 26 * mm, stroke=1, fill=0)

    cx = W / 2
    y = H - 22 * mm
    logo = os.path.join(current_app.static_folder, "img", "logo-gelap.png")
    if os.path.exists(logo):
        img = ImageReader(logo)
        iw, ih = img.getSize()
        lh = 17 * mm
        cv.drawImage(img, cx - lh * iw / ih / 2, y - lh, width=lh * iw / ih, height=lh, mask="auto")
    y -= 17 * mm + 12 * mm

    def teks(t, ukuran, font="Helvetica", warna=NAVY, jarak=0):
        cv.setFillColor(warna)
        cv.setFont(font, ukuran)
        if jarak:
            lebar = sum(cv.stringWidth(ch, font, ukuran) for ch in t) + jarak * (len(t) - 1)
            x = cx - lebar / 2
            for ch in t:
                cv.drawString(x, y, ch)
                x += cv.stringWidth(ch, font, ukuran) + jarak
        else:
            cv.drawCentredString(cx, y, t)

    def muat(t, ukuran, font, maks):  # kecilkan huruf bila teks terlalu panjang
        while ukuran > 10 and cv.stringWidth(t, font, ukuran) > maks:
            ukuran -= 1
        return ukuran

    teks("SERTIFIKAT", 31, "Helvetica-Bold", jarak=4 * mm)
    y -= 7 * mm
    teks("Nomor: " + s.no, 10, warna=MUT)
    y -= 13 * mm
    teks("Diberikan kepada", 12)
    y -= 12 * mm
    teks(s.nama, muat(s.nama, 27, "Times-Bold", W - 80 * mm), "Times-Bold")
    y -= 5 * mm
    cv.setStrokeColor(GOLD)
    cv.setLineWidth(1.2)
    cv.line(cx - 60 * mm, y, cx + 60 * mm, y)
    if s.unit:
        y -= 7 * mm
        teks(s.unit, 11, warna=MUT)
    y -= 12 * mm
    teks("atas keberhasilannya menyelesaikan program pembelajaran", 12)
    y -= 10 * mm
    teks(s.program, muat(s.program, 18, "Helvetica-Bold", W - 70 * mm), "Helvetica-Bold", BIRU)
    y -= 9 * mm
    teks(f"dengan nilai post-test {s.nilai}" + (f" (KKM {s.kkm})" if s.kkm else ""), 11.5)
    y -= 7 * mm
    teks("Learning Center Manajemen Risiko · PT Perikanan Indonesia (Persero)", 10.5, warna=MUT)

    # kiri bawah: QR dan kode verifikasi
    url = url_verifikasi(s.kode, c)
    qx, qy, qs = 30 * mm, 24 * mm, 25 * mm
    cv.drawImage(ImageReader(_qr(url)), qx, qy, width=qs, height=qs)
    tx = qx + qs + 5 * mm
    cv.setFillColor(MUT)
    cv.setFont("Helvetica", 8.5)
    cv.drawString(tx, qy + 19 * mm, "Kode verifikasi")
    cv.setFillColor(NAVY)
    cv.setFont("Helvetica-Bold", 12)
    cv.drawString(tx, qy + 13 * mm, " ".join(s.kode))
    cv.setFillColor(MUT)
    cv.setFont("Helvetica", 8.5)
    cv.drawString(tx, qy + 7.5 * mm, "Pindai QR untuk memeriksa keaslian,")
    cv.drawString(tx, qy + 3.5 * mm, "atau buka LMS dan pilih Cek keaslian sertifikat.")

    # kanan bawah: tempat, tanggal, penandatangan
    rx = W - 75 * mm
    kota = (c.get("sert_kota") or "").strip()
    cv.setFillColor(NAVY)
    cv.setFont("Helvetica", 10.5)
    cv.drawCentredString(rx, 62 * mm, (kota + ", " if kota else "") + tanggal_panjang(s.tanggal))
    nama_ttd, jab = (c.get("sert_ttd_nama") or "").strip(), (c.get("sert_ttd_jabatan") or "").strip()
    ttd = os.path.join(folder("ttd"), os.path.basename(c.get("sert_ttd_file") or "")) if c.get("sert_ttd_file") else ""
    if nama_ttd or (ttd and os.path.exists(ttd)):
        cv.drawCentredString(rx, 56 * mm, jab)
        if ttd and os.path.exists(ttd):
            img = ImageReader(ttd)
            iw, ih = img.getSize()
            th = 17 * mm
            cv.drawImage(img, rx - th * iw / ih / 2, 33 * mm, width=th * iw / ih, height=th, mask="auto")
        cv.setStrokeColor(NAVY)
        cv.setLineWidth(0.8)
        cv.line(rx - 32 * mm, 30 * mm, rx + 32 * mm, 30 * mm)
        cv.setFont("Helvetica-Bold", 11.5)
        cv.drawCentredString(rx, 25 * mm, nama_ttd)
    else:
        cv.drawCentredString(rx, 56 * mm, "Learning Center")
        cv.setFont("Helvetica-Bold", 11.5)
        cv.drawCentredString(rx, 51 * mm, "Manajemen Risiko")
    cv.showPage()
    cv.save()
    return buf.getvalue()
