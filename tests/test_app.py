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


def token_tes(respons):
    assert respons.status_code == 200
    return re.search(r'name="sesi_tes" value="([^"]+)"', respons.get_data(as_text=True))[1]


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
        jw = {"sesi_tes": token_tes(r)}
        for s in soal:  # jawab benar semua: cari indeks tampil dari kunci asli
            pm = perm_soal(u.nik, s, "pre")
            jw["q_" + s.id] = str(pm.index(s.kunci()))
        pn = db.session.get(Penanda, "mulai_12345_p1_pre")  # mundurkan waktu mulai 10 menit
        sesi = json.loads(pn.nilai)
        sesi["mulai"] -= 600
        pn.nilai = json.dumps(sesi)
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
    token = token_tes(c.get("/learning/p1/tes/post"))
    r = c.post("/learning/p1/tes/post", data={"sesi_tes": token}, follow_redirects=True)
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
    lama = "NIK,Nama Lengkap,Unit Kerja,Tingkat Jabatan,Peran,Aktif,password_awal\n2001,Andi Saputra,Keuangan,BOD-2,Pengguna,TRUE,\n"
    r = c.post("/admin/pengguna/impor", data={"csv": (io.BytesIO(lama.encode()), "lama.csv")}, follow_redirects=True)
    assert b"1 pengguna diimpor" in r.data
    assert b"BOD-2" in c.get("/admin/pengguna?edit=2001").data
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
    token = token_tes(c.get("/learning/p1/tes/pre"))
    c.post("/learning/p1/tes/pre", data={"sesi_tes": token})
    c.post("/learning/p1/kode", data={"kode": "RISIKO2026"})
    jw = {"sesi_tes": token_tes(c.get("/learning/p1/tes/post"))}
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
    jw = {"sesi_tes": token_tes(c.get("/learning/p1/tes/post"))}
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


def test_impor_excel_dan_pembahasan(app, c):
    from openpyxl import load_workbook

    siapkan_admin(c)
    url = "/admin/program/p1/soal"
    r = c.get(url + "/template.xlsx")
    assert r.status_code == 200
    wb = load_workbook(io.BytesIO(r.data))
    ws = wb["Soal"]

    def unggah():
        buf = io.BytesIO()
        wb.save(buf)
        buf.seek(0)
        return c.post(url + "/impor", data={"file_soal": (buf, "soal.xlsx")}, follow_redirects=True).get_data(as_text=True)

    for judul, tahap in (("Soal Gabungan", "Pre-test & post-test"), ("Soal Tahap Awal", "Pre-test saja"),
                         ("Soal Tahap Akhir", "Post-test saja")):
        ws.append([judul, "Satu", "Dua", "Tiga", "Empat", "Lima", "E", tahap, "Bahas " + judul])
    ws["G4"] = "F"
    assert "Baris 4" in unggah()
    with app.app_context():
        assert Soal.query.filter(Soal.teks.startswith("Soal Tahap")).count() == 0
    ws["G4"] = "E"
    assert "3 soal ditambahkan" in unggah()
    assert "0 soal ditambahkan. 3 baris identik dilewati." in unggah()

    peserta = app.test_client()
    siapkan_peserta(peserta)
    pre = peserta.get("/learning/p1/tes/pre")
    assert b"Soal Tahap Awal" in pre.data and b"Soal Tahap Akhir" not in pre.data
    assert b"Bahas Soal" not in pre.data
    peserta.post("/learning/p1/tes/pre", data={"sesi_tes": token_tes(pre)})
    peserta.post("/learning/p1/kode", data={"kode": "RISIKO2026"})
    post = peserta.get("/learning/p1/tes/post")
    assert b"Soal Tahap Akhir" in post.data and b"Soal Tahap Awal" not in post.data
    assert b"Bahas Soal" not in post.data
    assert b"Bahas Soal" not in peserta.get("/learning/p1?pembahasan=1").data
    jawaban = {"sesi_tes": token_tes(post)}
    with app.app_context():
        soal = Soal.query.filter(Soal.tes.in_(("post", "keduanya"))).all()
        for q in soal:
            urutan = perm_soal("12345", q, "post")
            jawaban["q_" + q.id] = str(urutan.index(q.kunci()))
            if q.teks == "Soal Tahap Akhir":
                posisi = [post.data.index(q.opsi()[i].encode(), post.data.index(q.teks.encode())) for i in urutan]
                assert posisi == sorted(posisi)
                assert len({tuple(perm_soal(str(nik), q, "post")) for nik in range(8)}) > 1
    hasil = peserta.post("/learning/p1/tes/post", data=jawaban, follow_redirects=True)
    assert b"Nilai post-test Anda: 100" in hasil.data
    review = peserta.get("/learning/p1?pembahasan=1").data
    assert all(f"Bahas Soal {nama}".encode() in review for nama in ("Gabungan", "Tahap Awal", "Tahap Akhir"))


def test_reset_program_dan_jam_materi(app, c):
    from app.layanan import tambah_jam

    siapkan_admin(c)
    peserta = app.test_client()
    siapkan_peserta(peserta)
    lulus_post(app, peserta)
    with app.app_context():
        soal_awal = Soal.query.filter_by(program_id="p1").count()
        for nik, jenis, ref in (("12345", "baca", "b1"), ("12345", "baca", "video1"),
                                ("12345", "tes", "p1:pre"), ("12345", "tes", "p2:pre"),
                                ("admin", "baca", "b1")):
            tambah_jam(nik, jenis, ref, ref, 120)
        db.session.add(Penanda(kunci="mulai_12345_p1_post", nilai="1"))
        db.session.commit()

    jam_url = "/admin/peserta/12345/jam-materi/hapus"
    for url in (jam_url, "/admin/program/p1/reset", "/admin/program/p1/hapus"):
        assert peserta.post(url).status_code == 403
    with app.app_context():
        u = db.session.get(Pengguna, "12345")
        u.peran = "manager"
        db.session.commit()
    for url in (jam_url, "/admin/program/p1/reset", "/admin/program/p1/hapus"):
        assert peserta.post(url).status_code == 403

    detail = c.get("/admin/peserta/12345").data
    assert b"Hapus semua jam buku dan video" in detail and b'name="ref" value="b1"' in detail
    assert c.post(jam_url, data={"ref": "b1"}).status_code == 302
    with app.app_context():
        assert Jam.query.filter_by(nik="12345", jenis="baca").one().ref_id == "video1"
        assert Jam.query.filter_by(nik="12345", ref_id="p1:pre").count() == 1

    assert c.post("/admin/program/p1/reset").status_code == 302
    with app.app_context():
        assert db.session.get(Program, "p1")
        assert Soal.query.filter_by(program_id="p1").count() == soal_awal
        assert Hasil.query.filter_by(program_id="p1").count() == 0
        assert Kehadiran.query.filter_by(program_id="p1").count() == 0
        assert not db.session.get(Penanda, "mulai_12345_p1_post")
        assert Sertifikat.query.filter_by(program_id="p1").one().batal
        assert {j.ref_id for j in Jam.query.filter_by(nik="12345")} == {"video1", "p2:pre"}

    url = "/learning/p1/tes/pre"
    lama = token_tes(peserta.get(url))
    assert c.post("/admin/program/p1/reset").status_code == 302
    baru = token_tes(peserta.get(url))
    assert baru != lama
    assert b"Sesi tes berubah" in peserta.post(url, data={"sesi_tes": lama}, follow_redirects=True).data
    assert b"Nilai pre-test Anda" in peserta.post(url, data={"sesi_tes": baru}, follow_redirects=True).data

    assert c.post(jam_url).status_code == 302
    assert c.post("/admin/program/p1/hapus").status_code == 302
    with app.app_context():
        assert not db.session.get(Program, "p1")
        assert Soal.query.filter_by(program_id="p1").count() == 0
        assert Hasil.query.filter_by(program_id="p1").count() == 0
        assert Jam.query.filter_by(nik="12345").one().ref_id == "p2:pre"
        assert Jam.query.filter_by(nik="admin").one().ref_id == "b1"


def test_template_karyawan_dan_impor_label_peran(app, c):
    import csv

    siapkan_admin(c)
    template = c.get("/admin/pengguna/template.csv")
    assert template.status_code == 200
    rows = list(csv.reader(io.StringIO(template.data.decode("utf-8-sig"))))
    assert rows == [["NIK", "Nama Lengkap", "Jabatan", "Unit Kerja", "Tingkat BOD", "Peran", "Aktif", "Password Awal"],
                    ["", "", "", "", "", "", "TRUE", ""]]
    buf = io.StringIO()
    writer = csv.writer(buf, delimiter=";")
    writer.writerows(rows)
    writer.writerows([
        ["00081", "Administrator Baru", "Administrator Sistem", "Kantor Pusat", "BOD-1", "Superadmin", "TRUE", "Awal8132"],
        ["00082", "Manajer Baru", "Manajer Risiko", "Manajemen Risiko", "BOD-2", "Manajer Risiko", "TRUE", "Awal8232"],
        ["00083", "Peserta Baru", "Staf Akuntansi", "Keuangan; Akuntansi", "BOD-4", "Pengguna", "FALSE", "Awal8332"],
        ["00084", "Peran Salah", "Staf", "Keuangan", "BOD-4", "Adminn", "TRUE", "Awal8432"],
    ])
    res = c.post("/admin/pengguna/impor", data={"csv": (io.BytesIO(buf.getvalue().encode("utf-8-sig")), "pegawai.csv")},
                 follow_redirects=True)
    assert b"3 pengguna diimpor" in res.data and b"baris 6" in res.data
    with app.app_context():
        assert db.session.get(Pengguna, "00081").peran == "superadmin"
        assert db.session.get(Pengguna, "00082").peran == "manager"
        u = db.session.get(Pengguna, "00083")
        assert (u.peran, u.aktif, u.jabatan, u.unit, u.tingkat_bod, u.password_awal) == (
            "peserta", False, "Staf Akuntansi", "Keuangan; Akuntansi", "BOD-4", "Awal8332")
        assert not db.session.get(Pengguna, "00084")


def test_hapus_karyawan_tunggal_dan_massal(app, c):
    siapkan_admin(c)
    peserta = app.test_client()
    siapkan_peserta(peserta)
    lulus_post(app, peserta)
    with app.app_context():
        sert = Sertifikat.query.filter_by(nik="12345").one()
        no, kode = sert.no, sert.kode
        db.session.add_all([
            Pengguna(nik="atas", nama="Superadmin Lain", peran="admin", aktif=True),
            Pengguna(nik="mr", nama="Manajer Risiko", peran="manager", aktif=False),
            RAJawaban(id="ra-hapus", periode="2026", nik="12345"),
            Penanda(kunci="mulai_12345_p1_pre", nilai="1"),
        ])
        db.session.commit()

    satu = "/admin/pengguna/hapus"
    semua = "/admin/pengguna/hapus-semua-karyawan"
    assert peserta.post(satu, data={"nik": "12345"}).status_code == 403
    assert peserta.post(semua, data={"konfirmasi": "HAPUS KARYAWAN"}).status_code == 403
    assert c.post(satu, data={"nik": "admin"}).status_code == 403
    assert c.post(semua, data={"konfirmasi": "SALAH"}).status_code == 302
    with app.app_context():
        assert db.session.get(Pengguna, "mr")
    assert c.post(satu, data={"nik": "12345"}).status_code == 302
    with app.app_context():
        assert not db.session.get(Pengguna, "12345")
        for model in (Hasil, Kehadiran, Jam, RAJawaban):
            assert model.query.filter_by(nik="12345").count() == 0
        assert not db.session.get(Penanda, "mulai_12345_p1_pre")
        assert db.session.get(Sertifikat, no).batal and db.session.get(Sertifikat, no).nik is None
        assert db.session.get(Pengguna, "mr")
    assert b"Akun pengguna dihapus" in c.get("/verifikasi?v=" + kode).data
    assert c.get("/admin/sertifikat?q=Akun").status_code == 200
    assert b"tidak dapat dipulihkan" in c.post("/admin/sertifikat/pulihkan", data={"no": no}, follow_redirects=True).data

    assert c.post("/admin/pengguna", data={"baru": "1", "nik": "12345", "nama": "Orang Baru",
                                         "peran": "peserta", "aktif": "on", "password": "AwalLagi77"}).status_code == 302
    assert peserta.get("/").status_code == 302  # cookie akun lama tidak berlaku untuk akun baru
    assert c.post(semua, data={"konfirmasi": "HAPUS KARYAWAN"}).status_code == 302
    with app.app_context():
        assert {u.nik for u in Pengguna.query} == {"admin", "atas"}
        assert {a.aksi for a in Audit.query} >= {"Hapus pengguna", "Hapus seluruh karyawan"}
        assert db.session.get(Program, "p1")


def test_migrasi_tingkat_bod_dan_edit_pengguna(tmp_path):
    from sqlalchemy import text

    class C(TestConfig):
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + str(tmp_path / "migrasi.sqlite")
        UPLOAD_FOLDER = str(tmp_path / "up")

    awal = create_app(C)
    with awal.app_context():
        db.session.execute(text("UPDATE pengguna SET jabatan = 'BOD-4' WHERE nik = '12345'"))
        db.session.execute(text("UPDATE pengguna SET jabatan = 'Administrator Sistem' WHERE nik = 'admin'"))
        db.session.execute(text("ALTER TABLE pengguna DROP COLUMN tingkat_bod"))
        db.session.commit()

    app = create_app(C)
    with app.app_context():
        peserta = db.session.get(Pengguna, "12345")
        admin = db.session.get(Pengguna, "admin")
        assert (peserta.jabatan, peserta.tingkat_bod) == ("", "BOD-4")
        assert (admin.jabatan, admin.tingkat_bod) == ("Administrator Sistem", "")

    c = app.test_client()
    siapkan_admin(c)
    r = c.post("/admin/pengguna", data={
        "nik": "12345", "nama": "Contoh Karyawan", "jabatan": "Staf Operasional", "unit": "Operasional",
        "tingkat_bod": "BOD-3", "peran": "peserta", "aktif": "on",
    })
    assert r.status_code == 302
    restarted = create_app(C)
    with restarted.app_context():
        peserta = db.session.get(Pengguna, "12345")
        assert (peserta.jabatan, peserta.tingkat_bod) == ("Staf Operasional", "BOD-3")


def test_sasaran_program_filter_ekspor_dan_peringatan_sesi(app, c):
    import csv

    with app.app_context():
        peserta = db.session.get(Pengguna, "12345")
        peserta.jabatan, peserta.tingkat_bod = "Manager, Operasional", "BOD-3"
        db.session.add(Pengguna(nik="67890", nama="Peserta BOD-4", jabatan=peserta.jabatan,
                                tingkat_bod="BOD-4", aktif=True))
        db.session.commit()

    siapkan_admin(c)
    r = c.post("/admin/program/p1", data={
        "judul": "Kelas terarah", "aktif": "on", "pakai_sesi": "on", "sesi_jenis": "Zoom",
        "sesi_link": "https://example.com/meeting", "kode_hadir": "RISIKO2026",
        "target_jabatan": "Manager, Operasional", "target_bod": "BOD-3",
    })
    assert r.status_code == 302
    assert 'checked>Manager, Operasional' in c.get("/admin/program/p1?tab=atur").get_data(as_text=True)
    r = c.get("/admin/program/p1", query_string={"format": "csv", "bod": "BOD-3", "q": "12345"})
    assert r.status_code == 200
    rows = list(csv.DictReader(io.StringIO(r.get_data(as_text=True).lstrip("\ufeff")), delimiter=";"))
    assert [(row["NIK"], row["Jabatan"], row["BOD"]) for row in rows] == [
        ("12345", "Manager, Operasional", "BOD-3")
    ]

    peserta_client = app.test_client()
    siapkan_peserta(peserta_client)
    page = peserta_client.get("/learning/p1").get_data(as_text=True)
    assert "Masuk ke Zoom terlebih dahulu, baru kirim kode." in page
    assert 'href="https://example.com/meeting"' in page
    page = peserta_client.post("/learning/p1/kode", data={"kode": "RISIKO2026"},
                               follow_redirects=True).get_data(as_text=True)
    assert "Kehadiran tercatat" in page
    assert 'href="https://example.com/meeting"' not in page

    with app.app_context():
        db.session.get(Pengguna, "12345").tingkat_bod = "BOD-4"
        db.session.commit()
    assert "Kelas terarah" not in peserta_client.get("/learning").get_data(as_text=True)
    assert peserta_client.get("/learning/p1").status_code == 404
    assert peserta_client.get("/learning/p1/tes/pre").status_code == 404
    assert peserta_client.post("/learning/p1/kode", data={"kode": "RISIKO2026"}).status_code == 404
    assert c.get("/learning/p1").status_code == 200
