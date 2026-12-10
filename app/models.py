"""Struktur database. Nama tabel dan kolom mengikuti sheet di versi Google Apps Script
agar data lama bisa diimpor langsung (lihat perintah `flask impor-sheet`).
Waktu disimpan sebagai teks 'YYYY-MM-DD HH:MM:SS' zona Asia/Jakarta, sama seperti versi Sheet."""
import json

from .extensions import db


class Pengguna(db.Model):
    __tablename__ = "pengguna"
    nik = db.Column(db.String(40), primary_key=True)
    nama = db.Column(db.String(160), nullable=False)
    unit = db.Column(db.String(160), default="")
    jabatan = db.Column(db.String(80), default="")
    tingkat_bod = db.Column(db.String(80))  # NULL menandai baris yang belum dimigrasi
    peran = db.Column(db.String(20), default="peserta")  # superadmin | manager | peserta
    aktif = db.Column(db.Boolean, default=True)
    password_awal = db.Column(db.String(120), default="")  # dihapus setelah login pertama
    password_hash = db.Column(db.String(255), default="")
    salt = db.Column(db.String(64), default="")  # hanya untuk hash lama dari Apps Script
    harus_ganti = db.Column(db.Boolean, default=True)
    dibuat = db.Column(db.String(19), default="")
    login_terakhir = db.Column(db.String(19), default="")
    pw_diganti = db.Column(db.String(19), default="")
    pw_awal_tgl = db.Column(db.String(19), default="")
    sesi_ver = db.Column(db.Integer, default=1)  # naik saat password direset, memutus sesi lama
    notif_dibaca = db.Column(db.String(19), default="")  # waktu terakhir panel notifikasi dibuka


class Pengaturan(db.Model):
    __tablename__ = "pengaturan"
    kunci = db.Column(db.String(60), primary_key=True)
    nilai = db.Column(db.Text, default="")


class Buku(db.Model):
    __tablename__ = "buku"
    id = db.Column(db.String(20), primary_key=True)
    urutan = db.Column(db.Integer, default=0)
    judul = db.Column(db.String(255), nullable=False)
    kategori = db.Column(db.String(120), default="")
    penulis = db.Column(db.String(200), default="")
    ringkasan = db.Column(db.Text, default="")
    tipe = db.Column(db.String(10), default="teks")  # teks | pdf | tautan | video
    drive_id = db.Column(db.String(200), default="")  # PDF di Google Drive (opsional)
    file_pdf = db.Column(db.String(200), default="")  # PDF yang diunggah ke server
    tautan = db.Column(db.String(500), default="")
    isi = db.Column(db.Text, default="")
    aktif = db.Column(db.Boolean, default=True)
    dibuat = db.Column(db.String(19), default="")


class Program(db.Model):
    __tablename__ = "program"
    id = db.Column(db.String(20), primary_key=True)
    urutan = db.Column(db.Integer, default=0)
    judul = db.Column(db.String(255), nullable=False)
    deskripsi = db.Column(db.Text, default="")
    kkm = db.Column(db.Integer, default=0)
    pakai_pre = db.Column(db.Boolean, default=True)
    pakai_sesi = db.Column(db.Boolean, default=True)
    pakai_post = db.Column(db.Boolean, default=True)
    post_setelah_sesi = db.Column(db.Boolean, default=True)
    post_dibuka = db.Column(db.Boolean, default=True)
    aktif = db.Column(db.Boolean, default=True)
    sesi_jenis = db.Column(db.String(60), default="Zoom")
    sesi_mulai = db.Column(db.String(19), default="")  # YYYY-MM-DDTHH:MM
    sesi_durasi_menit = db.Column(db.Integer, default=0)
    sesi_link = db.Column(db.String(500), default="")
    sesi_lokasi = db.Column(db.String(255), default="")
    kode_hadir = db.Column(db.String(60), default="")
    dibuat = db.Column(db.String(19), default="")

    # Kosong berarti semua karyawan. Jika kedua filter diisi, karyawan harus cocok keduanya.
    target_jabatan = db.Column(db.String(500), default="")
    target_bod = db.Column(db.String(500), default="")

    def target(self):
        def daftar_sasaran(nilai):
            if nilai and nilai.startswith("["):
                try:
                    data = json.loads(nilai)
                    if isinstance(data, list) and all(isinstance(x, str) for x in data):
                        return data
                except ValueError:
                    pass
            return [x.strip() for x in (nilai or "").split(",") if x.strip()]

        return {"jabatan": daftar_sasaran(self.target_jabatan), "bod": daftar_sasaran(self.target_bod)}


class Soal(db.Model):
    __tablename__ = "soal"
    id = db.Column(db.String(20), primary_key=True)
    program_id = db.Column(db.String(20), db.ForeignKey("program.id", ondelete="CASCADE"), index=True)
    urutan = db.Column(db.Integer, default=0)
    tes = db.Column(db.String(10), default="keduanya")  # pre | post | keduanya
    teks = db.Column(db.Text, nullable=False)
    opsi_a = db.Column(db.Text, default="")
    opsi_b = db.Column(db.Text, default="")
    opsi_c = db.Column(db.Text, default="")
    opsi_d = db.Column(db.Text, default="")
    opsi_e = db.Column(db.Text, default="")
    jawaban = db.Column(db.String(1), default="A")
    pembahasan = db.Column(db.Text, default="")

    def opsi(self):
        return [o for o in (self.opsi_a, self.opsi_b, self.opsi_c, self.opsi_d, self.opsi_e) if o]

    def kunci(self):
        return "ABCDE".find((self.jawaban or "").upper())


class Hasil(db.Model):
    __tablename__ = "hasil"
    id = db.Column(db.String(20), primary_key=True)
    nik = db.Column(db.String(40), index=True)
    program_id = db.Column(db.String(20), index=True)
    jenis = db.Column(db.String(5))  # pre | post
    nilai = db.Column(db.Integer, default=0)
    benar = db.Column(db.Integer, default=0)
    jumlah = db.Column(db.Integer, default=0)
    detik = db.Column(db.Integer, default=0)
    waktu = db.Column(db.String(19))
    jawaban_json = db.Column(db.Text, default="{}")
    __table_args__ = (db.UniqueConstraint("nik", "program_id", "jenis", name="uq_hasil"),)


class Kehadiran(db.Model):
    __tablename__ = "kehadiran"
    id = db.Column(db.Integer, primary_key=True)
    nik = db.Column(db.String(40), index=True)
    program_id = db.Column(db.String(20), index=True)
    waktu = db.Column(db.String(19))
    menit = db.Column(db.Integer, default=0)
    cara = db.Column(db.String(10))  # kode | admin
    __table_args__ = (db.UniqueConstraint("nik", "program_id", name="uq_hadir"),)


class Jam(db.Model):
    """Log jam pembelajaran, satu baris per pengguna + jenis + referensi + tanggal."""
    __tablename__ = "jam"
    kunci = db.Column(db.String(200), primary_key=True)
    nik = db.Column(db.String(40), index=True)
    tanggal = db.Column(db.String(10))
    bulan = db.Column(db.String(7), index=True)
    jenis = db.Column(db.String(5))  # baca | tes | sesi
    ref_id = db.Column(db.String(60))
    judul = db.Column(db.String(255))
    detik = db.Column(db.Integer, default=0)
    terakhir = db.Column(db.String(19))


class RAPernyataan(db.Model):
    __tablename__ = "ra_pernyataan"
    id = db.Column(db.String(20), primary_key=True)
    urutan = db.Column(db.Integer, default=0)
    dimensi = db.Column(db.String(120))
    teks = db.Column(db.Text)
    terbalik = db.Column(db.Boolean, default=False)
    aktif = db.Column(db.Boolean, default=True)


class RAJawaban(db.Model):
    __tablename__ = "ra_jawaban"
    id = db.Column(db.String(20), primary_key=True)
    periode = db.Column(db.String(40), index=True)
    nik = db.Column(db.String(40), index=True)
    waktu = db.Column(db.String(19))
    detik = db.Column(db.Integer, default=0)
    skor = db.Column(db.Integer, default=0)
    level = db.Column(db.String(10))
    dimensi_json = db.Column(db.Text, default="{}")
    jawaban_json = db.Column(db.Text, default="{}")
    __table_args__ = (db.UniqueConstraint("nik", "periode", name="uq_ra"),)


class Audit(db.Model):
    __tablename__ = "audit"
    id = db.Column(db.Integer, primary_key=True)
    waktu = db.Column(db.String(19), index=True)
    nik = db.Column(db.String(40))
    nama = db.Column(db.String(160))
    peran = db.Column(db.String(20))
    aksi = db.Column(db.String(120))
    detail = db.Column(db.String(500), default="")


class Penanda(db.Model):
    """Penyimpanan sementara dengan masa berlaku: penghitung login gagal, waktu mulai tes, draf soal AI."""
    __tablename__ = "penanda"
    kunci = db.Column(db.String(200), primary_key=True)
    nilai = db.Column(db.Text, default="")
    kedaluwarsa = db.Column(db.Double, index=True)  # epoch detik


class Pengumuman(db.Model):
    """Pesan dari Manajemen Risiko yang tampil di notifikasi (ikon lonceng)."""
    __tablename__ = "pengumuman"
    id = db.Column(db.String(20), primary_key=True)
    judul = db.Column(db.String(200), nullable=False)
    isi = db.Column(db.Text, default="")
    tujuan = db.Column(db.String(40), default="")  # halaman yang dibuka saat diketuk
    peran = db.Column(db.String(10), default="semua")  # semua | peserta | staf
    mulai = db.Column(db.String(10), default="")
    selesai = db.Column(db.String(10), default="")
    dibuat = db.Column(db.String(19), default="")
    oleh = db.Column(db.String(160), default="")


class Sertifikat(db.Model):
    """Sertifikat kelulusan post-test. Nomor urut per tahun; keaslian dicek dengan kode acak."""
    __tablename__ = "sertifikat"
    no = db.Column(db.String(80), primary_key=True)
    kode = db.Column(db.String(11), unique=True, index=True)
    nik = db.Column(db.String(40), index=True)
    nama = db.Column(db.String(160))
    unit = db.Column(db.String(160), default="")
    program_id = db.Column(db.String(20), index=True)
    program = db.Column(db.String(255))
    nilai = db.Column(db.Integer, default=0)
    kkm = db.Column(db.Integer, default=0)
    tanggal = db.Column(db.String(10))
    file = db.Column(db.String(200), default="")  # PDF tersimpan di UPLOAD_FOLDER/sertifikat
    versi = db.Column(db.String(30), default="")  # PDF dibuat ulang bila berbeda dengan pengaturan
    batal = db.Column(db.Boolean, default=False)
    alasan_batal = db.Column(db.String(300), default="")
    dibuat = db.Column(db.String(19), default="")
