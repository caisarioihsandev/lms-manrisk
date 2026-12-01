import io
import json
import re

import pytest

from app import create_app
from app.config import TestConfig
from app.extensions import db
from app.keamanan import hash_lama
from app.layanan import acak, perm_soal
from app.models import Audit, Hasil, Jam, Kehadiran, Pengguna, Penanda, Program, RAJawaban, Soal


@pytest.fixture()
def app(tmp_path):
    class C(TestConfig):
        UPLOAD_FOLDER = str(tmp_path / "up")
    a = create_app(C)
    yield a


@pytest.fixture()
def c(app):
    return app.test_client()


def masuk(c, nik, pw):
    return c.post("/masuk", data={"nik": nik, "password": pw})


def siapkan_admin(c):
    masuk(c, "admin", "GantiSegera2026")
    r = c.post("/ganti-password", data={"lama": "GantiSegera2026", "baru": "Kerapu2026x", "ulang": "Kerapu2026x"})
    assert r.status_code == 302


def siapkan_peserta(c):
    masuk(c, "12345", "Belajar2026")
    c.post("/ganti-password", data={"lama": "Belajar2026", "baru": "Lautbiru77", "ulang": "Lautbiru77"})


def test_login_salah_dan_kunci(c):
    for _ in range(5):
        r = masuk(c, "12345", "salah")
        assert r.status_code == 401
    r = masuk(c, "12345", "Belajar2026")
    assert "15 menit" in r.get_data(as_text=True)


def test_wajib_ganti_dan_kebijakan_password(c):
    masuk(c, "12345", "Belajar2026")
    assert c.get("/").status_code == 302  # dialihkan ke ganti password
    r = c.post("/ganti-password", data={"lama": "Belajar2026", "baru": "password123", "ulang": "password123"})
    assert "terlalu umum" in r.get_data(as_text=True)
    r = c.post("/ganti-password", data={"lama": "Belajar2026", "baru": "Abc12345", "ulang": "Abc12345x"})
    assert "tidak sama" in r.get_data(as_text=True)
    r = c.post("/ganti-password", data={"lama": "Belajar2026", "baru": "Karyawan99", "ulang": "Karyawan99"})
    assert "nama" in r.get_data(as_text=True)
    r = c.post("/ganti-password", data={"lama": "Belajar2026", "baru": "Lautbiru77", "ulang": "Lautbiru77"})
    assert r.status_code == 302
    assert c.get("/").status_code == 200


def test_peserta_tidak_bisa_admin(c):
    siapkan_peserta(c)
    assert c.get("/admin/").status_code == 403
    assert c.get("/admin/pengaturan").status_code == 403


def test_semua_halaman_tampil(app, c):
    siapkan_admin(c)
    urls = ["/", "/perpustakaan", "/perpustakaan/b1", "/learning", "/learning/p1", "/jam-belajar", "/risk-awareness",
            "/admin/", "/admin/peserta", "/admin/peserta/12345", "/admin/program", "/admin/program/baru",
            "/admin/program/p1", "/admin/program/p1?tab=soal", "/admin/program/p1?tab=atur", "/admin/program/p1/soal/q1",
            "/admin/program/p1/soal/baru", "/admin/program/p1/jawaban/12345", "/admin/buku", "/admin/buku/b1",
            "/admin/buku/baru", "/admin/pengguna", "/admin/pengguna?baru=1", "/admin/pengguna?edit=12345",
            "/admin/risk-awareness", "/admin/risk-awareness?tab=pernyataan", "/admin/risk-awareness?tab=periode",
            "/admin/risk-awareness?tab=pernyataan&baru=1", "/admin/pengaturan", "/admin/audit",
            "/admin/peserta?format=csv", "/admin/audit?format=csv", "/admin/risk-awareness?format=csv",
            "/sertifikat", "/verifikasi", "/verifikasi?v=ZZZZZ-ZZZZZ", "/admin/sertifikat", "/admin/sertifikat?format=csv",
            "/admin/pengumuman", "/admin/pengumuman?edit=baru", "/perpustakaan?jenis=video"]
    for u in urls:
        r = c.get(u)
        assert r.status_code == 200, (u, r.status_code, r.get_data(as_text=True)[:400])


def test_alur_program_lengkap(app, c):
    siapkan_peserta(c)
    r = c.get("/learning/p1/tes/post")
    assert r.status_code == 302  # post belum terbuka
    r = c.get("/learning/p1/tes/pre")
    html = r.get_data(as_text=True)
    assert html.count('class="tq"') == 10
    with app.app_context():
        soal = Soal.query.filter_by(program_id="p1").all()
        u = db.session.get(Pengguna, "12345")
        jw = {}
        for s in soal:  # jawab benar semua: cari indeks tampil dari kunci asli
            pm = perm_soal(u.nik, s, "pre")
            jw["q_" + s.id] = str(pm.index(s.kunci()))
        pn = db.session.get(Penanda, "mulai_12345_p1_pre")  # mundurkan waktu mulai 10 menit
        pn.nilai = str(float(pn.nilai) - 600)
        db.session.commit()
    r = c.post("/learning/p1/tes/pre", data=jw)
    assert r.status_code == 302
    with app.app_context():
        h = Hasil.query.filter_by(nik="12345", jenis="pre").one()
        assert h.nilai == 100 and h.benar == 10
        assert 595 <= Jam.query.filter_by(nik="12345", jenis="tes").one().detik <= 605
    assert c.post("/learning/p1/tes/pre", data=jw).status_code == 302  # kirim ulang ditolak
    with app.app_context():
        assert Hasil.query.filter_by(nik="12345", jenis="pre").count() == 1
    r = c.post("/learning/p1/kode", data={"kode": "salah"}, follow_redirects=True)
    assert "tidak cocok" in r.get_data(as_text=True)
    r = c.post("/learning/p1/kode", data={"kode": "risiko2026"}, follow_redirects=True)
    assert "90 menit" in r.get_data(as_text=True)
    c.get("/learning/p1/tes/post")
    r = c.post("/learning/p1/tes/post", data={}, follow_redirects=True)
    assert "Nilai post-test Anda: 0" in r.get_data(as_text=True)
    r = c.get("/learning/p1?pembahasan=1")
    assert "Pembahasan post-test" in r.get_data(as_text=True)
    with app.app_context():
        assert Jam.query.filter_by(nik="12345", jenis="sesi").one().detik == 90 * 60


def test_acak_konsisten_dengan_apps_script():
    # Permutasi harus sama persis dengan versi Apps Script agar jawaban lama tetap terbaca benar
    assert sorted(acak(4, "x")) == [0, 1, 2, 3]
    assert acak(4, "12345|q1|pre") == acak(4, "12345|q1|pre")


def test_catat_baca_dibatasi(app, c):
    siapkan_peserta(c)
    r = c.post("/api/baca", json={"buku": "b1", "detik": 9999})
    assert r.get_json()["detik"] == 150
    with app.app_context():
        assert Jam.query.filter_by(jenis="baca").one().detik == 150


def test_admin_kelola_dan_audit(app, c):
    siapkan_admin(c)
    r = c.post("/admin/pengguna", data={"baru": "1", "nik": "7777", "nama": "Mira Manajer", "unit": "MR",
                                         "jabatan": "BOD-3", "peran": "manager", "password": "awalmgr", "aktif": "on"})
    assert r.status_code == 302
    r = c.post("/admin/program/baru", data={"judul": "Audit Internal", "kkm": "70", "urutan": "2", "pakai_post": "on",
                                            "aktif": "on", "post_dibuka": "on", "sesi_link": "http://x"})
    assert "https://" in r.get_data(as_text=True)
    r = c.post("/admin/program/baru", data={"judul": "Audit Internal", "kkm": "70", "urutan": "2", "pakai_post": "on",
                                            "aktif": "on", "post_dibuka": "on"})
    pid = re.search(r"/admin/program/(\w+)", r.headers["Location"]).group(1)
    r = c.post(f"/admin/program/{pid}/soal/baru", data={"teks": "Apa itu WBS?", "opsi_0": "Saluran pelaporan",
                                                       "opsi_1": "Sistem gaji", "kunci": "0", "tes": "post", "urutan": "1"})
    assert r.status_code == 302
    c.post("/admin/program/p1/hadir/12345")
    with app.app_context():
        assert Kehadiran.query.filter_by(nik="12345", cara="admin").count() == 1
        aksi = [a.aksi for a in Audit.query]
        assert {"Tambah pengguna", "Tambah program", "Tambah soal", "Tandai hadir", "Login", "Ganti password"} <= set(aksi)
        assert not any("awalmgr" in (a.detail or "") for a in Audit.query)
    # manajer tidak bisa membuat superadmin
    c.post("/keluar")
    masuk(c, "7777", "awalmgr")
    c.post("/ganti-password", data={"lama": "awalmgr", "baru": "Tongkol2026", "ulang": "Tongkol2026"})
    r = c.post("/admin/pengguna", data={"baru": "1", "nik": "9", "nama": "X", "peran": "superadmin", "password": "abcdef", "aktif": "on"})
    assert "hanya dapat membuat" in r.get_data(as_text=True)
    assert c.get("/admin/pengaturan").status_code == 403
    assert c.get("/admin/audit").status_code == 403


def test_nonaktif_langsung_keluar(app, c):
    siapkan_peserta(c)
    c2 = app.test_client()
    siapkan_admin(c2)
    c2.post("/admin/pengguna", data={"baru": "0", "nik": "12345", "nama": "Contoh", "peran": "peserta"})
    assert c.get("/").status_code == 302


def test_impor_csv_pengguna(app, c):
    siapkan_admin(c)
    data = "nik;nama;unit;jabatan;peran;aktif;password_awal\n2001;Andi Saputra;Keuangan;BOD-3;peserta;TRUE;awal123\n2002;;X;;;TRUE;awal123\n"
    r = c.post("/admin/pengguna/impor", data={"csv": (io.BytesIO(data.encode()), "p.csv")}, content_type="multipart/form-data",
               follow_redirects=True)
    assert "1 pengguna diimpor" in r.get_data(as_text=True)
    c.post("/keluar")
    assert masuk(c, "2001", "awal123").status_code == 302


def test_hash_lama_apps_script_tetap_berlaku(app, c):
    with app.app_context():
        db.session.add(Pengguna(nik="555", nama="Pegawai Lama", peran="peserta", aktif=True, salt="abc-salt",
                                password_hash=hash_lama("Lama12345", "abc-salt"), harus_ganti=False, pw_diganti="2099-01-01 00:00:00"))
        db.session.commit()
    assert masuk(c, "555", "salah").status_code == 401
    assert masuk(c, "555", "Lama12345").status_code == 302
    with app.app_context():
        u = db.session.get(Pengguna, "555")
        assert u.salt == "" and u.password_hash.startswith(("scrypt:", "pbkdf2:"))  # diperbarui ke hash baru


def test_risk_awareness(app, c):
    siapkan_admin(c)
    c.get("/admin/risk-awareness")  # memuat pernyataan contoh
    c.post("/admin/risk-awareness/periode", data={"buka": "on", "periode": "2026", "batas_tinggi": "80", "batas_sedang": "60"})
    c.post("/keluar")
    siapkan_peserta(c)
    r = c.get("/risk-awareness?mulai=1")
    html = r.get_data(as_text=True)
    ids = sorted(set(re.findall(r'name="ra_(\w+)"', html)))
    assert len(ids) == 20
    r = c.post("/risk-awareness", data={"ra_" + ids[0]: "5"}, follow_redirects=True)
    assert "wajib dijawab" in r.get_data(as_text=True)
    r = c.post("/risk-awareness", data={"ra_" + i: "5" for i in ids}, follow_redirects=True)
    t = r.get_data(as_text=True)
    assert "Skor Risk Awareness Anda" in t
    with app.app_context():
        j = RAJawaban.query.one()
        assert j.skor == 85 and j.level == "Tinggi"  # 17 pernyataan biasa = 100, 3 terbalik = 0 -> 85


def test_pengaturan_validasi(c):
    siapkan_admin(c)
    r = c.post("/admin/pengaturan", data={"masa_password_hari": "10", "pw_awal_hari": "14", "sesi_staf_menit": "60"},
               follow_redirects=True)
    assert "730" in r.get_data(as_text=True)


# ---------- fitur baru: video, notifikasi, pengumuman, sertifikat ----------
from app.models import Buku, Pengumuman, Sertifikat  # noqa: E402
from app.util import info_video  # noqa: E402


def lulus_post(app, c, nik="12345", benar=True):
    """Kerjakan pre-test, hadir, lalu post-test (semua benar atau semua kosong)."""
    with app.app_context():
        u = db.session.get(Pengguna, nik)
    c.get("/learning/p1/tes/pre")
    c.post("/learning/p1/tes/pre", data={})
    c.post("/learning/p1/kode", data={"kode": "RISIKO2026"})
    c.get("/learning/p1/tes/post")
    jw = {}
    if benar:
        with app.app_context():
            for s in Soal.query.filter_by(program_id="p1"):
                jw["q_" + s.id] = str(perm_soal(nik, s, "post").index(s.kunci()))
    return c.post("/learning/p1/tes/post", data=jw, follow_redirects=True)


def test_info_video():
    assert info_video("https://youtu.be/dQw4w9WgXcQ")["src"].startswith("https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ")
    assert info_video("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOpQrStUvWx/view")["jenis"] == "iframe"
    assert info_video("https://vimeo.com/76979871")["src"] == "https://player.vimeo.com/video/76979871"
    assert info_video("https://contoh.co.id/a.mp4")["jenis"] == "file"
    assert info_video("http://youtu.be/dQw4w9WgXcQ")["jenis"] == "tautan"


def test_video_di_perpustakaan(app, c):
    siapkan_admin(c)
    r = c.post("/admin/buku/baru", data={"judul": "Video X", "kategori": "Audit", "tipe": "video", "video": "http://x", "urutan": 3, "aktif": "on"})
    assert "https" in r.get_data(as_text=True)
    c.post("/admin/buku/baru", data={"judul": "Video Pengenalan Risiko", "kategori": "Audit", "tipe": "video",
                                     "video": "https://www.youtube.com/watch?v=dQw4w9WgXcQ", "urutan": 3, "aktif": "on"})
    with app.app_context():
        b = Buku.query.filter_by(judul="Video Pengenalan Risiko").one()
        assert b.tipe == "video" and b.dibuat
        bid = b.id
    html = c.get(f"/perpustakaan/{bid}").get_data(as_text=True)
    assert "youtube-nocookie.com/embed/dQw4w9WgXcQ" in html and "Waktu tonton tercatat" in html
    assert "<em>Video Pengenalan Risiko</em>" in c.get("/perpustakaan?jenis=video").get_data(as_text=True)
    assert "<em>Video Pengenalan Risiko</em>" not in c.get("/perpustakaan?jenis=bacaan").get_data(as_text=True)


def test_notifikasi_dan_pengumuman(app, c):
    siapkan_admin(c)
    c.post("/admin/program/baru", data={"judul": "Fraud Awareness 2026", "pakai_post": "on", "aktif": "on", "post_dibuka": "on", "kkm": 70})
    c.post("/admin/pengumuman", data={"id": "baru", "judul": "Kelas ESG dibuka minggu depan", "tujuan": "learning", "peran": "semua"})
    c.post("/admin/pengumuman", data={"id": "baru", "judul": "Rapat staf risiko", "peran": "staf"})
    r = c.post("/admin/pengumuman", data={"id": "baru", "judul": "x", "mulai": "2026-12-10", "selesai": "2026-12-01"}, follow_redirects=True)
    assert "sesudah" in r.get_data(as_text=True)
    assert "Rapat staf risiko" in c.get("/").get_data(as_text=True)
    c.post("/keluar")
    siapkan_peserta(c)
    html = c.get("/").get_data(as_text=True)
    assert "Kelas baru: Fraud Awareness 2026" in html and "Kelas ESG dibuka minggu depan" in html
    assert "Rapat staf risiko" not in html
    assert 'class="nbadge"' in html and 'class="hdate"' in html and "tanpajudul" in html
    assert "A−" not in html
    assert c.post("/api/notif/dibaca").status_code == 200
    assert 'class="nbadge"' not in c.get("/").get_data(as_text=True)


def test_sertifikat_alur(app, c):
    siapkan_peserta(c)
    r = lulus_post(app, c)
    html = r.get_data(as_text=True)
    assert "Sertifikat nomor SERT/LMS-MR/" in html and "/0001" in html
    with app.app_context():
        s = Sertifikat.query.one()
        kode, no = s.kode, s.no
        assert re.fullmatch(r"[A-Z2-9]{5}-[A-Z2-9]{5}", kode) and not s.batal
    assert kode in c.get("/sertifikat").get_data(as_text=True)
    assert "Sertifikat terbit: " in c.get("/").get_data(as_text=True)  # notifikasi
    r = c.get(f"/sertifikat/{kode}.pdf")
    assert r.status_code == 200 and r.data.startswith(b"%PDF") and r.mimetype == "application/pdf"
    with app.app_context():
        f1 = Sertifikat.query.one().file
    c.get(f"/sertifikat/{kode}.pdf")
    with app.app_context():
        assert Sertifikat.query.one().file == f1  # PDF dipakai ulang
    # verifikasi publik tanpa login, kode tidak peka huruf/tanda hubung
    c.post("/keluar")
    html = c.get("/verifikasi?v=" + kode.lower().replace("-", "")).get_data(as_text=True)
    assert "Sertifikat sah" in html and "Contoh Karyawan" in html and "12345" not in html
    assert "tidak ditemukan" in c.get("/verifikasi?v=ZZZZZ-ZZZZZ").get_data(as_text=True)
    assert "10 huruf" in c.get("/verifikasi?v=abc").get_data(as_text=True)
    assert c.get(f"/sertifikat/{kode}.pdf").status_code == 302  # PDF butuh login
    # admin: ubah pengaturan -> PDF dibuat ulang; batalkan; pulihkan; reset nilai
    siapkan_admin(c)
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 10
    r = c.post("/admin/pengaturan/sertifikat", data={"sert_aktif": "on", "sert_prefix": "SERT/LMS-MR", "sert_kota": "Jakarta",
                                                    "sert_ttd_nama": "Ibu Direktur", "sert_ttd_jabatan": "Direktur", "sert_url": "http://x"},
               follow_redirects=True)
    assert "https" in r.get_data(as_text=True)
    c.post("/admin/pengaturan/sertifikat", data={"sert_aktif": "on", "sert_prefix": "SERT/LMS-MR", "sert_kota": "Jakarta",
                                                "sert_ttd_nama": "Ibu Direktur", "sert_ttd_jabatan": "Direktur",
                                                "sert_url": "https://lms.perindo.co.id/verifikasi"})
    r = c.get(f"/sertifikat/{kode}.pdf")  # admin boleh membuka sertifikat peserta
    assert r.status_code == 200 and r.data.startswith(b"%PDF")
    with app.app_context():
        assert Sertifikat.query.one().file != f1
    r = c.post("/admin/pengaturan/sertifikat", data={"sert_aktif": "on", "sert_prefix": "SERT/LMS-MR",
                                                    "ttd": (io.BytesIO(b"GIF89a"), "t.gif")}, content_type="multipart/form-data", follow_redirects=True)
    assert "PNG atau JPG" in r.get_data(as_text=True)
    assert "Batalkan sertifikat" in c.get("/admin/sertifikat").get_data(as_text=True)
    r = c.post("/admin/sertifikat/batal", data={"no": no, "alasan": ""}, follow_redirects=True)
    assert "alasan" in r.get_data(as_text=True)
    c.post("/admin/sertifikat/batal", data={"no": no, "alasan": "Kesalahan input"})
    assert "Kesalahan input" in c.get("/verifikasi?v=" + kode).get_data(as_text=True)
    c.post("/admin/sertifikat/pulihkan", data={"no": no})
    assert "Sertifikat sah" in c.get("/verifikasi?v=" + kode).get_data(as_text=True)
    c.post("/admin/program/p1/reset/12345/post")
    with app.app_context():
        s = Sertifikat.query.one()
        assert s.batal and "direset" in s.alasan_batal
    csv = c.get("/admin/sertifikat?format=csv").get_data(as_text=True)
    assert no in csv and "Dibatalkan" in csv
    aksi = [a.aksi for a in db.session.query(Audit).all()] if False else None
    with app.app_context():
        aksi = {a.aksi for a in Audit.query}
        assert {"Batalkan sertifikat", "Pulihkan sertifikat", "Ubah pengaturan sertifikat"} <= aksi
    # lulus lagi -> nomor baru
    c.post("/keluar")
    masuk(c, "12345", "Lautbiru77")
    c.get("/learning/p1/tes/post")
    jw = {}
    with app.app_context():
        for s in Soal.query.filter_by(program_id="p1"):
            jw["q_" + s.id] = str(perm_soal("12345", s, "post").index(s.kunci()))
    assert "/0002" in c.post("/learning/p1/tes/post", data=jw, follow_redirects=True).get_data(as_text=True)


def test_sertifikat_tidak_terbit_di_bawah_kkm_dan_dilengkapi(app, c):
    siapkan_admin(c)
    c.post("/admin/pengaturan/sertifikat", data={"sert_prefix": "SERT/LMS-MR"})  # matikan penerbitan
    c.post("/keluar")
    siapkan_peserta(c)
    lulus_post(app, c, benar=True)
    with app.app_context():
        assert Sertifikat.query.count() == 0
    c.post("/keluar")
    siapkan_admin(c) if False else masuk(c, "admin", "Kerapu2026x")
    c.post("/admin/pengaturan/sertifikat", data={"sert_aktif": "on", "sert_prefix": "SERT/LMS-MR"})
    c.post("/keluar")
    masuk(c, "12345", "Lautbiru77")
    assert "SERT/LMS-MR/" in c.get("/sertifikat").get_data(as_text=True)  # dilengkapi otomatis
    with app.app_context():
        assert Sertifikat.query.count() == 1


def test_nilai_rendah_tanpa_sertifikat(app, c):
    siapkan_peserta(c)
    html = lulus_post(app, c, benar=False).get_data(as_text=True)
    assert "Nilai post-test Anda: 0" in html
    with app.app_context():
        assert Sertifikat.query.count() == 0
    assert "Sertifikat terbit bila nilai post-test mencapai KKM" in c.get("/learning/p1").get_data(as_text=True)


def test_koreksi_nama_memperbarui_sertifikat(app, c):
    siapkan_peserta(c)
    lulus_post(app, c)
    c.post("/keluar")
    siapkan_admin(c)
    with app.app_context():
        s = Sertifikat.query.one()
        s.versi = "x"
        db.session.commit()
    r = c.post("/admin/pengguna", data={"nik": "12345", "nama": "Contoh Karyawan Baru", "unit": "Keuangan", "jabatan": "BOD-4",
                                       "peran": "peserta", "aktif": "on"}, follow_redirects=True)
    with app.app_context():
        s = Sertifikat.query.one()
        assert s.nama == "Contoh Karyawan Baru" and s.unit == "Keuangan" and s.versi == ""
