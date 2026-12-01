# LMS Manrisk di Windows dan Git Bash

Gunakan Python 3.10 atau lebih baru dan jalankan perintah dari folder `lms-flask` yang berisi `run.py`. Siapkan Docker Desktop untuk MariaDB, atau gunakan server MySQL/MariaDB lokal yang sudah terpasang.

## 1. Siapkan Python dan konfigurasi

```bash
python -m venv .venv
source .venv/Scripts/activate
python -m pip install -r requirements.txt
cp -n .env.example .env
python -c "import secrets; print('SECRET_KEY=' + secrets.token_hex(32)); print('LMS_DB_PASSWORD=' + secrets.token_hex(20))"
```

Salin dua nilai yang muncul ke baris yang sesuai di `.env`. Untuk Docker Desktop, atur koneksinya seperti ini. Ganti `PASSWORD_HEX_YANG_SAMA` dengan nilai `LMS_DB_PASSWORD` tanpa menyalin nama variabelnya.

```dotenv
DATABASE_URL=mysql+pymysql://lms_app:PASSWORD_HEX_YANG_SAMA@127.0.0.1:3307/lms_manrisk?charset=utf8mb4
LMS_DB_PORT=3307
COOKIE_SECURE=0
BEHIND_PROXY=0
```

Jika memakai sandi MySQL yang sudah ada, encode karakter khusus untuk bagian sandi pada `DATABASE_URL`. Sandi heksadesimal dari perintah di atas bisa dipakai langsung.

## 2. Jalankan database

**Docker Desktop.** Buka Docker Desktop, tunggu sampai berjalan, lalu jalankan:

```bash
docker compose up -d --wait db
docker compose ps
```

MariaDB tersedia di `127.0.0.1:3307`. Jika port tersebut terpakai, ubah `LMS_DB_PORT` dan port dalam `DATABASE_URL` ke angka yang sama. Data disimpan di volume Docker. `docker compose stop db` menghentikan server dan mempertahankan data. Variabel sandi hanya dipakai ketika volume pertama kali dibuat. Untuk mengubah sandi pada volume yang sudah berisi data, ubah akun di server dan sesuaikan konfigurasi aplikasi.

**MySQL/MariaDB yang sudah terpasang.** Sambungkan Workbench atau klien SQL ke server lokal sebagai administrator. Jalankan skrip berikut, dengan sandi heksadesimal yang dibuat pada langkah 1. Akun ini diberi hak pada satu database agar Flask dapat membuat tabel dan menjalankan pembaruan kolom saat startup.

```sql
CREATE DATABASE IF NOT EXISTS lms_manrisk
  CHARACTER SET utf8mb4 COLLATE utf8mb4_bin;
CREATE USER 'lms_app'@'127.0.0.1' IDENTIFIED BY 'PASSWORD_HEX_YANG_SAMA';
GRANT ALL PRIVILEGES ON lms_manrisk.* TO 'lms_app'@'127.0.0.1';
```

Sesuaikan host dan port pada `DATABASE_URL` dengan server tersebut, biasanya `127.0.0.1:3306`. Workbench berfungsi sebagai klien dan membutuhkan server yang berjalan.

## 3. Buat tabel dan uji Flask

```bash
python -m flask --app run init-db
python -m flask --app run run --debug
```

Buka [http://127.0.0.1:5000](http://127.0.0.1:5000). Gunakan NIK `admin` dan sandi awal `GantiSegera2026`, lalu ganti sandi saat diminta. Akun contoh peserta adalah NIK `12345` dengan sandi awal `Belajar2026`. Uji login, perpustakaan, serta pre-test → kehadiran → post-test → sertifikat untuk program contoh. Sebelum LMS dipakai karyawan, ganti sandi awal admin dan nonaktifkan akun contoh.

Untuk memastikan koneksi Flask menggunakan server SQL yang dimaksud, buka `python -m flask --app run shell`, lalu jalankan:

```python
from sqlalchemy import inspect, text
from app.extensions import db
print(db.engine.dialect.name)
print(db.session.execute(text("SELECT DATABASE(), VERSION()")).one())
print(inspect(db.engine).get_table_names())
```

Untuk membuat tabel lewat Workbench, pilih database kosong `lms_manrisk`, buka dan eksekusi [schema.sql](schema.sql). Jalankan `init-db` setelahnya untuk mengisi data awal. Jalur ini alternatif untuk pembuatan tabel otomatis. Berkas SQL berisi DDL untuk database baru. Perubahan `DATABASE_URL` memakai database tujuan sesuai konfigurasi dan tidak memindahkan data dari SQLite. Simpan SQLite lama dan folder unggahannya jika sudah berisi data.

## Struktur tabel

| Fitur | Tabel |
|---|---|
| Akun dan konfigurasi | `pengguna`, `pengaturan` |
| Perpustakaan | `buku` |
| Program dan soal | `program`, `soal` |
| Tes dan kehadiran | `hasil`, `kehadiran` |
| Jam pembelajaran | `jam` |
| Survei Risk Awareness | `ra_pernyataan`, `ra_jawaban` |
| Notifikasi | `pengumuman` |
| Verifikasi kelulusan | `sertifikat` |
| Audit dan data sementara | `audit`, `penanda` |

`soal.program_id` terhubung dengan `program.id` dan menggunakan `ON DELETE CASCADE`. Hasil tes unik per NIK, program, dan jenis tes. Kehadiran unik per NIK dan program. Jawaban survei unik per NIK dan periode. Kode sertifikat unik untuk verifikasi. Kolom NIK dan program pada tabel riwayat tetap mengikuti model Flask agar riwayat dapat disimpan sesuai perilaku aplikasi. Nilai tanggal mengikuti format teks aplikasi untuk kompatibilitas dengan data Google Sheet lama.

Untuk memperbarui DDL setelah perubahan model:

```bash
python -m database.generate_schema > database/schema.sql
```

## 4. Push ke GitHub

Gunakan repo private milik akun atau organisasi yang berwenang menyimpan source code kantor. Untuk repo baru yang kosong, jalankan dari folder aplikasi. Jika folder sudah berisi commit, lanjutkan dari pemeriksaan `git status` dan jangan buat ulang repo. Jika repo tujuan sudah memiliki riwayat, clone repo itu dan masukkan perubahan pada branch sebelum push.

```bash
git init -b main
git add .
git diff --cached --name-only
git commit -m "Siapkan LMS Manrisk dengan MySQL dan MariaDB"
gh auth login
git remote add origin https://github.com/OWNER/NAMA-REPO.git
git push -u origin main
```

Sebelum commit, periksa daftar file. `.env`, `instance/`, database lokal dan folder ekspor `folder-csv/` sudah dikecualikan. Simpan dump database, CSV pegawai, dan materi kantor di luar folder repo. Hanya DDL tanpa data yang perlu masuk ke GitHub.
