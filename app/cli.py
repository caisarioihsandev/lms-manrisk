"""Perintah terminal:
  flask --app run init-db                 buat tabel + data awal (admin, contoh buku & program)
  flask --app run impor-sheet FOLDER      impor CSV hasil unduhan setiap sheet dari versi Google Sheet
  flask --app run reset-password NIK PW   pasang password awal baru untuk satu akun (darurat)
"""
import csv
import os

import click

from .extensions import db
from .models import (Audit, Buku, Hasil, Jam, Kehadiran, Pengaturan, Pengguna, Program, RAJawaban, RAPernyataan,
                     Soal)
from .util import CFG_DEFAULT, cfg_publik, pisahkan_jabatan_lama, sekarang

BENAR = ("TRUE", "YA", "1", "Y")


def _b(v):
    return str(v or "").strip().upper() in BENAR


def _i(v):
    try:
        return int(round(float(str(v).replace(",", ".") or 0)))
    except ValueError:
        return 0


def seed():
    if not Pengaturan.query.first():
        for k, v in CFG_DEFAULT.items():
            db.session.add(Pengaturan(kunci=k, nilai=v))
    if not Pengguna.query.first():
        db.session.add(Pengguna(nik="admin", nama="Superadmin LMS", unit="Manajemen Risiko", tingkat_bod="Lainnya",
                                peran="superadmin", aktif=True, password_awal="GantiSegera2026", harus_ganti=True,
                                dibuat=sekarang(), pw_awal_tgl=sekarang()))
        db.session.add(Pengguna(nik="12345", nama="Contoh Karyawan", unit="Operasional", tingkat_bod="BOD-4",
                                peran="peserta", aktif=True, password_awal="Belajar2026", harus_ganti=True,
                                dibuat=sekarang(), pw_awal_tgl=sekarang()))
    if not Buku.query.first():
        db.session.add(Buku(id="b1", urutan=1, judul="Pengantar Manajemen Risiko berbasis ISO 31000:2018",
                            kategori="Manajemen Risiko", penulis="Bagian Manajemen Risiko", tipe="teks", aktif=True,
                            ringkasan="Definisi risiko, prinsip dan kerangka kerja, proses manajemen risiko, perlakuan risiko, dan peran setiap karyawan.",
                            isi="\n".join([
                                "## 1. Apa itu risiko",
                                "ISO 31000:2018 mendefinisikan risiko sebagai efek dari ketidakpastian terhadap sasaran. Efek itu bisa negatif (ancaman), positif (peluang), atau keduanya.",
                                "- Sumber risiko: hal yang berpotensi menimbulkan risiko",
                                "- Kemungkinan (likelihood): seberapa besar peluang peristiwa terjadi",
                                "- Dampak (consequence): akibat peristiwa terhadap sasaran",
                                "Manajemen risiko bertujuan menciptakan dan melindungi nilai, bukan menghilangkan semua risiko.",
                                "## 2. Prinsip dan kerangka kerja",
                                "Delapan prinsip: terintegrasi; terstruktur dan komprehensif; disesuaikan; inklusif; dinamis; informasi terbaik yang tersedia; faktor manusia dan budaya; perbaikan berkelanjutan.",
                                "Kerangka kerja berpusat pada kepemimpinan dan komitmen, dijalankan melalui integrasi, desain, implementasi, evaluasi, dan perbaikan.",
                                "## 3. Proses manajemen risiko",
                                "- Komunikasi dan konsultasi", "- Ruang lingkup, konteks, dan kriteria",
                                "- Asesmen risiko: identifikasi, analisis, evaluasi", "- Perlakuan risiko",
                                "- Pemantauan dan reviu", "- Pencatatan dan pelaporan",
                                "## 4. Perlakuan risiko dan peran karyawan",
                                "Opsi perlakuan: menghindari, mengambil atau meningkatkan risiko untuk peluang, menghilangkan sumber, mengubah kemungkinan, mengubah dampak, berbagi, dan menahan risiko.",
                                "Setiap karyawan adalah lini pertama: kenali risiko di pekerjaan Anda, laporkan kepada atasan atau bagian risiko, dan jalankan pengendalian yang ditetapkan."])))
    if not Program.query.first():
        db.session.add(Program(id="p1", urutan=1, judul="Pengenalan Manajemen Risiko ISO 31000", kkm=70,
                               deskripsi="Pre-test, sesi Zoom bersama bagian manajemen risiko, lalu post-test.",
                               pakai_pre=True, pakai_sesi=True, pakai_post=True, post_setelah_sesi=True,
                               post_dibuka=True, aktif=True, sesi_jenis="Zoom", sesi_durasi_menit=90,
                               kode_hadir="RISIKO2026"))
        # Pastikan induk sudah tersimpan sebelum soal dengan foreign key dibuat.
        db.session.flush()
        Q = [
            ("Menurut ISO 31000:2018, risiko didefinisikan sebagai…", ["Kerugian finansial yang pasti terjadi", "Efek dari ketidakpastian terhadap sasaran", "Kejadian buruk di luar kendali perusahaan", "Pelanggaran peraturan"], "B", "Definisi risiko di ISO 31000:2018."),
            ("Efek dari ketidakpastian menurut ISO 31000 dapat bersifat…", ["Negatif saja", "Positif saja", "Negatif, positif, atau keduanya", "Netral"], "C", "Risiko mencakup ancaman dan peluang."),
            ("Tujuan utama manajemen risiko menurut ISO 31000:2018 adalah…", ["Menghilangkan seluruh risiko", "Menciptakan dan melindungi nilai", "Memenuhi permintaan auditor", "Mengurangi jumlah karyawan"], "B", ""),
            ("Tiga tahap dalam asesmen risiko adalah…", ["Identifikasi, analisis, evaluasi", "Perencanaan, pelaksanaan, pelaporan", "Identifikasi, mitigasi, audit", "Analisis, asuransi, pemantauan"], "A", ""),
            ("Tingkat risiko umumnya ditentukan dari kombinasi…", ["Biaya dan anggaran", "Kemungkinan dan dampak", "Jumlah karyawan dan unit", "Frekuensi rapat"], "B", ""),
            ("Membeli asuransi untuk aset perusahaan adalah contoh perlakuan risiko…", ["Menghindari", "Menahan", "Berbagi", "Menghilangkan sumber"], "C", ""),
            ("Dalam model tiga lini, unit operasional berperan sebagai…", ["Lini pertama, pemilik risiko", "Lini kedua", "Lini ketiga, audit internal", "Pihak eksternal"], "A", ""),
            ("Tahapan yang berlangsung di setiap tahap proses lainnya adalah…", ["Evaluasi dan perlakuan risiko", "Komunikasi-konsultasi serta pemantauan-reviu", "Identifikasi saja", "Pencatatan saja"], "B", ""),
            ("Kerangka kerja ISO 31000:2018 berpusat pada…", ["Sistem informasi", "Kepemimpinan dan komitmen", "Asuransi", "Audit eksternal"], "B", ""),
            ("Anda menemukan potensi kejadian yang bisa mengganggu target unit. Tindakan paling tepat adalah…", ["Menunggu kejadian terjadi", "Mengabaikannya", "Melaporkan ke atasan atau bagian risiko", "Membahasnya di media sosial"], "C", ""),
        ]
        for i, (t, o, k, bhs) in enumerate(Q, 1):
            db.session.add(Soal(id=f"q{i}", program_id="p1", urutan=i, tes="keduanya", teks=t, opsi_a=o[0],
                                opsi_b=o[1], opsi_c=o[2], opsi_d=o[3], jawaban=k, pembahasan=bhs))
    db.session.commit()


def _baca(folder, nama):
    for n in (nama, nama.lower()):
        for ext in (".csv",):
            p = os.path.join(folder, n + ext)
            if os.path.exists(p):
                with open(p, encoding="utf-8-sig", newline="") as f:
                    return list(csv.DictReader(f))
    return None


def impor(folder):
    """Impor CSV per sheet (nama file = nama sheet, mis. Pengguna.csv). Baris yang sudah ada dilewati."""
    laporan = {}

    def masuk(nama, model, kunci, ubah):
        rows = _baca(folder, nama)
        if rows is None:
            return
        n = 0
        for r in rows:
            r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
            if not r.get(kunci):
                continue
            if kunci != "_" and db.session.get(model, r[kunci]):
                continue
            db.session.add(model(**ubah(r)))
            n += 1
        db.session.flush()
        laporan[nama] = n

    pilihan_bod = cfg_publik()["jabatan"]

    def profil(r):
        jabatan = r.get("jabatan", "")
        if "tingkat_bod" in r:
            return {"jabatan": jabatan, "tingkat_bod": r["tingkat_bod"]}
        jabatan, tingkat_bod = pisahkan_jabatan_lama(jabatan, pilihan_bod)
        return {"jabatan": jabatan, "tingkat_bod": tingkat_bod}

    masuk("Pengguna", Pengguna, "nik", lambda r: dict(
        nik=r["nik"], nama=r.get("nama", ""), unit=r.get("unit", ""), **profil(r),
        peran=r.get("peran", "peserta"), aktif=_b(r.get("aktif")), password_awal=r.get("password_awal", ""),
        password_hash=r.get("password_hash", ""), salt=r.get("salt", ""), harus_ganti=_b(r.get("harus_ganti")),
        dibuat=r.get("dibuat", ""), login_terakhir=r.get("login_terakhir", ""), pw_diganti=r.get("pw_diganti", ""),
        pw_awal_tgl=r.get("pw_awal_tgl", ""), sesi_ver=1))
    rows = _baca(folder, "Pengaturan")
    if rows is not None:
        for r in rows:
            k = (r.get("kunci") or "").strip()
            if k and k != "folder_buku_id":
                p = db.session.get(Pengaturan, k)
                if p:
                    p.nilai = r.get("nilai", "")
                else:
                    db.session.add(Pengaturan(kunci=k, nilai=r.get("nilai", "")))
        laporan["Pengaturan"] = len(rows)
    masuk("Buku", Buku, "id", lambda r: dict(
        id=r["id"], urutan=_i(r.get("urutan")), judul=r.get("judul", ""), kategori=r.get("kategori", ""),
        penulis=r.get("penulis", ""), ringkasan=r.get("ringkasan", ""), tipe=r.get("tipe") or "teks",
        drive_id=r.get("drive_id", ""), tautan=r.get("tautan", ""), isi=r.get("isi", ""), aktif=_b(r.get("aktif"))))
    masuk("Program", Program, "id", lambda r: dict(
        id=r["id"], urutan=_i(r.get("urutan")), judul=r.get("judul", ""), deskripsi=r.get("deskripsi", ""),
        kkm=_i(r.get("kkm")), pakai_pre=_b(r.get("pakai_pre")), pakai_sesi=_b(r.get("pakai_sesi")),
        pakai_post=_b(r.get("pakai_post")), post_setelah_sesi=_b(r.get("post_setelah_sesi")),
        post_dibuka=_b(r.get("post_dibuka")), aktif=_b(r.get("aktif")), sesi_jenis=r.get("sesi_jenis", ""),
        sesi_mulai=r.get("sesi_mulai", ""), sesi_durasi_menit=_i(r.get("sesi_durasi_menit")),
        sesi_link=r.get("sesi_link", ""), sesi_lokasi=r.get("sesi_lokasi", ""), kode_hadir=r.get("kode_hadir", "")))
    masuk("Soal", Soal, "id", lambda r: dict(
        id=r["id"], program_id=r.get("program_id"), urutan=_i(r.get("urutan")), tes=r.get("tes") or "keduanya",
        teks=r.get("teks", ""), opsi_a=r.get("opsi_a", ""), opsi_b=r.get("opsi_b", ""), opsi_c=r.get("opsi_c", ""),
        opsi_d=r.get("opsi_d", ""), opsi_e=r.get("opsi_e", ""), jawaban=(r.get("jawaban") or "A")[:1].upper(),
        pembahasan=r.get("pembahasan", "")))
    masuk("Hasil", Hasil, "id", lambda r: dict(
        id=r["id"], nik=r.get("nik"), program_id=r.get("program_id"), jenis=r.get("jenis"), nilai=_i(r.get("nilai")),
        benar=_i(r.get("benar")), jumlah=_i(r.get("jumlah")), detik=_i(r.get("detik")), waktu=r.get("waktu", ""),
        jawaban_json=r.get("jawaban_json") or "{}"))
    rows = _baca(folder, "Kehadiran")
    if rows is not None:
        n = 0
        for r in rows:
            if r.get("nik") and not Kehadiran.query.filter_by(nik=r["nik"], program_id=r.get("program_id")).first():
                db.session.add(Kehadiran(nik=r["nik"], program_id=r.get("program_id"), waktu=r.get("waktu", ""),
                                         menit=_i(r.get("menit")), cara=r.get("cara") or "kode"))
                n += 1
        laporan["Kehadiran"] = n
    masuk("Jam", Jam, "kunci", lambda r: dict(
        kunci=r["kunci"], nik=r.get("nik"), tanggal=r.get("tanggal", ""), bulan=r.get("bulan", ""),
        jenis=r.get("jenis"), ref_id=r.get("ref_id", ""), judul=r.get("judul", ""), detik=_i(r.get("detik")),
        terakhir=r.get("terakhir", "")))
    masuk("RA_Pernyataan", RAPernyataan, "id", lambda r: dict(
        id=r["id"], urutan=_i(r.get("urutan")), dimensi=r.get("dimensi", ""), teks=r.get("teks", ""),
        terbalik=_b(r.get("terbalik")), aktif=_b(r.get("aktif"))))
    masuk("RA_Jawaban", RAJawaban, "id", lambda r: dict(
        id=r["id"], periode=r.get("periode"), nik=r.get("nik"), waktu=r.get("waktu", ""), detik=_i(r.get("detik")),
        skor=_i(r.get("skor")), level=r.get("level", ""), dimensi_json=r.get("dimensi_json") or "{}",
        jawaban_json=r.get("jawaban_json") or "{}"))
    rows = _baca(folder, "Audit")
    if rows is not None:
        for r in rows:
            db.session.add(Audit(waktu=r.get("waktu", ""), nik=r.get("nik", ""), nama=r.get("nama", ""),
                                 peran=r.get("peran", ""), aksi=r.get("aksi", ""), detail=r.get("detail", "")[:500]))
        laporan["Audit"] = len(rows)
    db.session.commit()
    return laporan


def daftar_perintah(app):
    @app.cli.command("init-db")
    def init_db():
        """Buat tabel database dan data awal."""
        db.create_all()
        seed()
        click.echo("Database siap. Login pertama: NIK admin, password GantiSegera2026 (wajib diganti).")

    @app.cli.command("impor-sheet")
    @click.argument("folder", type=click.Path(exists=True, file_okay=False))
    def impor_sheet(folder):
        """Impor data dari CSV setiap sheet versi Google Sheet (Pengguna.csv, Program.csv, dst.)."""
        db.create_all()
        for k, v in impor(folder).items():
            click.echo(f"{k}: {v} baris")
        click.echo("Selesai. Password lama pengguna tetap berlaku.")

    @app.cli.command("reset-password")
    @click.argument("nik")
    @click.argument("password")
    def reset_password(nik, password):
        """Pasang password awal baru (pengguna wajib menggantinya saat login)."""
        u = db.session.get(Pengguna, nik)
        if not u:
            raise click.ClickException("NIK tidak ditemukan.")
        u.password_awal, u.password_hash, u.salt, u.harus_ganti = password, "", "", True
        u.pw_awal_tgl, u.aktif, u.sesi_ver = sekarang(), True, (u.sesi_ver or 1) + 1
        db.session.commit()
        click.echo(f"Password awal untuk {u.nama} sudah dipasang.")
