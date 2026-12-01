"""Notifikasi (ikon lonceng). Dibentuk otomatis dari data: kelas baru, sesi terdekat, post-test yang sudah
terbuka, buku/video baru, Risk Awareness, sertifikat terbit, dan masa berlaku password. Ditambah pengumuman
yang ditulis Manajer Risiko atau Superadmin di menu Pengumuman."""
from datetime import timedelta

from .keamanan import peran
from .layanan import progres, ra_cfg, ra_terbuka, status_program
from .models import Buku, Pengumuman, Program, RAJawaban, Sertifikat
from .util import cfg, cfg_publik, hari_ini, kini, parse_waktu

# tujuan pengumuman -> (label, endpoint)
TUJUAN = {
    "": ("Tidak membuka halaman", None),
    "beranda": ("Beranda", "belajar.beranda"),
    "perpustakaan": ("Perpustakaan", "belajar.perpustakaan"),
    "learning": ("Learning Risiko", "belajar.learning"),
    "risk-awareness": ("Risk Awareness", "belajar.risk_awareness"),
    "sertifikat": ("Sertifikat Saya", "belajar.sertifikat_saya"),
    "jam": ("Jam Belajar Saya", "belajar.jam_belajar"),
}
IKON = {"umum": "bell", "kelas": "cap", "buku": "book", "video": "play", "sesi": "video", "tes": "test",
        "ra": "shield", "pw": "key", "sert": "award"}


def _fmt(d):
    return d.strftime("%Y-%m-%d %H:%M:%S")


def notifikasi(u, maks=30):
    out, now, hari = [], kini(), timedelta(days=1)
    pr_user = peran(u)

    def tambah(nid, jenis, judul, isi, waktu, ke=None, **kw):
        if not waktu:
            return
        out.append({"id": nid, "jenis": jenis, "judul": judul, "isi": isi or "", "waktu": _fmt(min(waktu, now)),
                    "ke": ke, "kw": kw, "ikon": IKON.get(jenis, "bell")})

    h = hari_ini()
    for p in Pengumuman.query.all():
        if (p.mulai and h < p.mulai) or (p.selesai and h > p.selesai):
            continue
        if (p.peran == "peserta" and pr_user != "peserta") or (p.peran == "staf" and pr_user == "peserta"):
            continue
        w = max([d for d in (parse_waktu(p.dibuat), parse_waktu(p.mulai)) if d], default=None)
        tambah("u" + p.id, "umum", p.judul, p.isi, w, TUJUAN.get(p.tujuan or "", (None, None))[1])

    pr = progres(u.nik)
    for p in Program.query.filter_by(aktif=True):
        d = parse_waktu(p.dibuat)
        if d and now - d < 30 * hari:
            tambah("p" + p.id, "kelas", "Kelas baru: " + p.judul, p.deskripsi or "Program pembelajaran baru sudah tersedia.",
                   d, "belajar.program", pid=p.id)
        x = pr.get(p.id, {})
        st = status_program(p, x)
        m = parse_waktu(p.sesi_mulai)
        if p.pakai_sesi and m and "hadir" not in x:
            akhir = m + timedelta(minutes=max(30, p.sesi_durasi_menit or 0))
            if m - timedelta(minutes=15) <= now <= akhir:
                tambah("s" + p.id + "now", "sesi", (p.sesi_jenis or "Sesi") + " sedang berlangsung",
                       p.judul + ". Gabung lalu masukkan kode kehadiran.", m - timedelta(minutes=15), "belajar.program", pid=p.id)
            elif now < m <= now + 3 * hari:
                tambah("s" + p.id, "sesi", f"Jadwal {p.sesi_jenis or 'sesi'}: {p.judul}",
                       f"Dimulai {m:%d/%m/%Y %H:%M} WIB.", m - 3 * hari, "belajar.program", pid=p.id)
        if p.pakai_post and st["post_open"] and "post" not in x:
            w = (parse_waktu(x["hadir"].waktu) if "hadir" in x else None) or (parse_waktu(x["pre"].waktu) if "pre" in x else None) or d
            tambah("t" + p.id, "tes", "Post-test sudah bisa dikerjakan", p.judul, w, "belajar.program", pid=p.id)

    for b in Buku.query.filter_by(aktif=True):
        d = parse_waktu(b.dibuat)
        if d and now - d < 30 * hari:
            v = b.tipe == "video"
            tambah("b" + b.id, "video" if v else "buku", ("Video baru: " if v else "Buku baru: ") + b.judul,
                   b.ringkasan or "Koleksi baru di Perpustakaan.", d, "belajar.baca", bid=b.id)

    rc = ra_cfg()
    if rc["buka"] and not RAJawaban.query.filter_by(nik=u.nik, periode=rc["periode"]).first():
        mulai, selesai, dibuka = parse_waktu(rc["mulai"]), parse_waktu(rc["selesai"]), parse_waktu(cfg().get("ra_dibuka_tgl", ""))
        if ra_terbuka(rc):
            tambah("ra" + rc["periode"], "ra", f"Penilaian Risk Awareness {rc['periode']} dibuka",
                   "Isi kuesioner tahunan kesadaran risiko" + (f" paling lambat {selesai:%d/%m/%Y}" if selesai else "") + ".",
                   max([x for x in (dibuka, mulai) if x], default=now - timedelta(minutes=1)), "belajar.risk_awareness")
            if selesai and selesai - now <= 7 * hari and selesai >= now - hari:
                tambah("rax" + rc["periode"], "ra", "Batas pengisian Risk Awareness segera berakhir",
                       f"Pengisian ditutup {selesai:%d/%m/%Y}.", selesai - 7 * hari, "belajar.risk_awareness")
        elif mulai and mulai > now:
            tambah("raw" + rc["periode"], "ra", f"Risk Awareness {rc['periode']} akan dibuka",
                   f"Penilaian dibuka mulai {mulai:%d/%m/%Y}.", dibuka or mulai - 7 * hari)

    for s in Sertifikat.query.filter_by(nik=u.nik, batal=False):
        d = parse_waktu(s.dibuat)
        if d and now - d < 30 * hari:
            tambah("c" + s.no, "sert", "Sertifikat terbit: " + s.program, f"Nomor {s.no}. Unduh PDF di menu Sertifikat Saya.",
                   d, "belajar.sertifikat_saya")

    masa, pg = cfg_publik()["masa_password"], parse_waktu(u.pw_diganti)
    if masa > 0 and pg and not u.harus_ganti:
        habis = pg + timedelta(days=masa)
        if now < habis <= now + 14 * hari:
            tambah("pw", "pw", "Password segera kedaluwarsa",
                   f"Password Anda berlaku sampai {habis:%d/%m/%Y}. Ganti sebelum tanggal itu.", habis - 14 * hari, "auth.ganti_password")

    out.sort(key=lambda n: n["waktu"], reverse=True)
    return out[:maks]


def jumlah_baru(daftar, dibaca):
    return sum(1 for n in daftar if n["waktu"] > (dibaca or ""))
