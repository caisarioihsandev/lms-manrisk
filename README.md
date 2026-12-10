# LMS Manajemen Risiko PT Perikanan Indonesia (Persero), versi Flask

Versi Python dari LMS yang sebelumnya berjalan di Google Apps Script (setara versi 18). Fiturnya:

- login NIK dengan tiga peran (Superadmin, Manajer Risiko, Pengguna) dan kebijakan password,
- perpustakaan buku, PDF, tautan, dan video (YouTube, Google Drive, Vimeo, .mp4) dengan pencatat waktu baca/tonton,
- Learning Risiko: pre-test, sesi Zoom dengan kode kehadiran, post-test, pembahasan, pilihan jawaban diacak,
- jam pembelajaran otomatis dan laporan per karyawan,
- sertifikat PDF otomatis saat post-test mencapai KKM, dengan nomor, kode verifikasi, QR, dan halaman verifikasi publik `/verifikasi`,
- notifikasi (ikon lonceng) dan menu Pengumuman,
- Risk Awareness tahunan, pembuat soal AI (Gemini atau Claude), log audit, ekspor CSV,
- tampilan yang menyesuaikan HP, laptop, dan TV.

Teknologi: Python 3.10 atau lebih baru, Flask 3, Jinja2, SQLAlchemy, Flask-WTF (proteksi CSRF). Database bawaan SQLite; bisa diganti PostgreSQL atau MySQL lewat `DATABASE_URL`.

## Menjalankan lokal dengan MySQL/MariaDB

Panduan Windows dan Git Bash, pemetaan 14 tabel, impor SQL lewat Workbench, dan langkah push ke GitHub ada di [database/LOKAL-DAN-GITHUB.md](database/LOKAL-DAN-GITHUB.md). Skema SQL tersedia di [database/schema.sql](database/schema.sql).

Kalau `DATABASE_URL` kosong, aplikasi akan memakai SQLite. Untuk menguji MySQL/MariaDB, isi `DATABASE_URL` sebelum menjalankan Flask.

## Menjalankan di server / cloud sendiri

Langkah lengkap memasang aplikasi di VPS dan menghubungkannya ke domain atau subdomain kantor (misalnya `lms.perindo.co.id`) ada di **PANDUAN-DOMAIN.md**. Contoh file konfigurasinya ada di folder `deploy/`: `lms-mr.service` (systemd), `nginx-lms.conf` (Nginx), dan `backup.sh` (cadangan harian).

Ringkasnya:

Linux:

```bash
gunicorn -w 3 -b 0.0.0.0:8000 "run:app"
```

Windows Server:

```bash
waitress-serve --port=8000 run:app
```

Pasang di belakang Nginx atau IIS dengan HTTPS, lalu isi `COOKIE_SECURE=1` dan `BEHIND_PROXY=1` di `.env`. Folder `instance/` berisi database SQLite (`lms.sqlite3`) dan semua file unggahan (`uploads/buku`, `uploads/sertifikat`, `uploads/ttd`), jadi folder ini yang perlu dicadangkan. Lokasi unggahan bisa dipindah lewat `UPLOAD_FOLDER` di `.env`, misalnya ke disk tambahan. Untuk MySQL/MariaDB, cadangkan database dengan dump dan salin folder unggahan secara terpisah. Contoh skrip `deploy/backup.sh` mencadangkan SQLite dan unggahan.

## Memindahkan data dari versi Google Sheet

1. Buka Spreadsheet database LMS lama.
2. Untuk setiap sheet (Pengguna, Pengaturan, Buku, Program, Soal, Hasil, Kehadiran, Jam, RA_Pernyataan, RA_Jawaban, Audit), pilih File > Download > Comma Separated Values. Simpan dengan nama sheet, misalnya `Pengguna.csv`, dalam satu folder.
3. Jalankan:

```bash
flask --app run impor-sheet folder-csv
```

Password pengguna lama tetap berlaku, karena algoritme hash Apps Script dikenali. Saat pengguna login pertama kali di versi Flask, hash lamanya otomatis diganti ke hash yang lebih kuat. Urutan acak pilihan jawaban juga dibuat dengan rumus yang sama, sehingga pembahasan dan rincian jawaban lama tetap cocok. PDF yang dulu disimpan di Google Drive tetap ditampilkan dari Drive.

## Perintah lain

| Perintah | Fungsi |
|---|---|
| `flask --app run init-db` | Membuat tabel dan data awal bila database masih kosong |
| `flask --app run impor-sheet FOLDER` | Mengimpor CSV dari versi Google Sheet |
| `flask --app run reset-password NIK PASSWORD` | Memasang password awal baru untuk satu akun (misalnya bila Superadmin lupa password) |
| `python -m pytest -q` | Menjalankan pengujian otomatis |

## Struktur folder

```
run.py                  titik masuk aplikasi
app/__init__.py         pembuatan aplikasi, filter template, penanganan galat
app/config.py           pengaturan dari .env
app/models.py           tabel database
app/keamanan.py         login, sesi, aturan password, pembatasan login, audit
app/layanan.py          jam belajar, tes, kehadiran, Risk Awareness, laporan
app/ai.py               pembuat soal Gemini / Claude
app/cli.py              perintah init-db, impor-sheet, reset-password
app/notif.py            notifikasi (ikon lonceng)
app/sertifikat.py       penerbitan, PDF, QR, dan verifikasi sertifikat
deploy/                 contoh systemd, Nginx, dan skrip cadangan
app/blueprints/         rute: auth (masuk, keluar, ganti password), belajar (pengguna), admin
app/templates/          template Jinja
app/static/             CSS, JavaScript, logo
tests/                  pengujian pytest
```

## Keamanan yang sudah ada

- Password disimpan sebagai hash (scrypt bawaan Werkzeug). Password awal dihapus setelah login pertama dan kedaluwarsa bila tidak dipakai dalam batas hari yang diatur.
- Aturan password baru: minimal 8 karakter, huruf dan angka, bukan password umum, tidak memuat NIK atau nama, berbeda dari password lama. Masa berlaku bawaan 180 hari.
- Satu NIK dikunci 15 menit setelah 5 kali salah password; login seluruh sistem ditahan sementara bila ada lebih dari 60 kegagalan per menit.
- Sesi staf berakhir setelah 60 menit tanpa aktivitas (bisa diatur), pengguna biasa 6 jam. Menonaktifkan akun atau mereset password langsung memutus sesi akun tersebut.
- Semua formulir memakai token CSRF. Hak akses diperiksa di server untuk setiap halaman.
- Log Audit mencatat login staf dan semua perubahan oleh admin, tanpa pernah mencatat password atau kunci API.
- Ekspor CSV melindungi dari formula injection saat dibuka di Excel.

## Perbedaan dengan versi Apps Script

- Tampilan dirender di server dengan Jinja, bukan aplikasi satu halaman. Setiap menu punya alamat sendiri, misalnya `/learning/p1`, sehingga bisa di-bookmark.
- PDF bisa diunggah langsung ke server (hanya bisa dibuka pengguna yang sudah masuk), selain tetap mendukung link Google Drive.
- Superadmin bisa mengimpor banyak karyawan sekaligus dari file CSV di menu Pengguna.
- Aplikasi tidak bergantung pada akun Google, jadi masalah login multi-akun di Chrome tidak terjadi.
- File unggahan dan PDF sertifikat disimpan di disk server (folder `UPLOAD_FOLDER`), bukan di Google Drive WORKHUB. Buku yang sudah memakai link Google Drive tetap ditampilkan dari Drive.
- PDF sertifikat dibuat dengan reportlab dan QR dibuat di server sendiri, tanpa layanan luar.
- Data dari versi Apps Script: sheet Pengumuman dan Sertifikat belum termasuk di perintah `impor-sheet`; sertifikat lama akan diterbitkan ulang otomatis (dengan nomor baru) dari nilai post-test yang diimpor saat peserta membuka menu Sertifikat Saya.

## Catatan kapasitas SQLite

SQLite dijalankan dalam mode WAL dengan batas tunggu 10 detik, sehingga pembaca tidak terhalang saat ada yang menyimpan data. Untuk satu server dengan ratusan karyawan dan pemakaian wajar, ini memadai. Bila pemakaian bersamaan sangat tinggi (misalnya seluruh karyawan mengerjakan post-test di menit yang sama) atau aplikasi dipasang di lebih dari satu server, pindah ke PostgreSQL cukup dengan mengisi `DATABASE_URL`.

## Impor soal Excel dan reset jam belajar

### Impor soal

Buka **Kelola Program → Kelola → Soal → Unduh template Excel**. Isi lembar
**Soal** dengan pertanyaan, lima pilihan, kunci jawaban A–E, tahap tes,
dan pembahasan. Unggah file .xlsx lewat **Impor soal**. LMS menambahkan baris
yang valid setelah seluruh file lolos validasi dan melewati baris identik.

Pilihan jawaban diacak menurut peserta, soal, dan tahap tes. Urutannya tetap
sama saat halaman tes dibuka ulang. Pembahasan muncul setelah peserta
mengirim post-test melalui **Lihat pembahasan**. Peserta yang sedang mengerjakan
tes perlu membuka ulang halaman tes jika bank soal untuk tahap itu berubah.

### Reset oleh Superadmin

- **Kelola Program → Kelola → Pengaturan → Reset progres seluruh peserta**
  menghapus nilai, kehadiran, sesi tes yang sedang terbuka, serta jam tes
  dan sesi dari program tersebut. Program dan bank soal tetap tersedia.
  Sertifikat program yang sudah terbit dibatalkan.
- **Hapus program** juga menghapus program dan bank soalnya.
- **Peserta & Jam → detail peserta → Aktivitas** menyediakan **Hapus jam**
  untuk satu materi atau **Hapus semua jam buku dan video** untuk peserta
  tersebut. Aktivitas baru akan kembali dihitung.

### Memperbarui instalasi yang sudah berjalan

Cadangkan database dan folder unggahan. Perbarui kode aplikasi sambil
mempertahankan konfigurasi `.env`, database, dan direktori unggahan produksi.
Jalankan `python -m pip install -r requirements.txt` di lingkungan Python
yang digunakan LMS, lalu restart aplikasi. Pembaruan ini menggunakan
tabel yang sudah ada. Peserta dengan halaman tes yang masih terbuka saat
pembaruan perlu membuka ulang halaman tes.

## Impor dan hapus akun karyawan

Superadmin dapat mengunduh template CSV UTF-8 dari menu **Pengguna**.
Isi NIK, Nama Lengkap, Jabatan, Unit Kerja, Tingkat BOD (misalnya BOD-3),
Peran (Superadmin, Manajer Risiko, atau Pengguna), Aktif (TRUE/FALSE),
dan Password Awal. Pertahankan NIK sebagai teks jika diawali angka nol.
Isi Password Awal untuk akun baru. Untuk NIK yang sudah terdaftar,
baris impor memperbarui akun. Jika Password Awal kosong, password
akun tersebut tetap berlaku. Template CSV lama masih dapat digunakan.

Saat versi ini pertama kali dijalankan, LMS menambahkan kolom Tingkat BOD.
Nilai BOD yang sebelumnya tersimpan di kolom Jabatan dipindahkan otomatis.
Nama jabatan yang sudah tersimpan dipertahankan. Cadangkan database sebelum
mengganti versi aplikasi. Jalankan satu proses aplikasi pada startup pertama
agar migrasi selesai sebelum worker produksi lain dijalankan.

Klik **Hapus** pada baris karyawan untuk menghapus satu akun.
**Hapus seluruh karyawan** mencakup semua akun berperan Pengguna
dan Manajer Risiko, termasuk akun nonaktif dan akun di luar hasil
pencarian. Ketik `HAPUS KARYAWAN` untuk mengonfirmasi. Akun Superadmin
dipertahankan pada penghapusan massal, dan Superadmin tidak dapat
menghapus akun yang sedang digunakannya sendiri.

Penghapusan akun juga menghapus hasil tes, kehadiran, jam belajar, dan
jawaban Risk Awareness. Sertifikat yang sudah terbit dibatalkan, dan
log audit penghapusan tetap tersedia.

## Sasaran peserta Learning Risiko

Di **Kelola Program → Pengaturan**, pilih jabatan dan tingkat BOD peserta.
Daftar jabatan berasal dari data pengguna. Jika kedua kriteria dipilih, peserta
harus cocok dengan keduanya. Kosongkan pilihan untuk membuka program bagi semua
peserta. Program lama tetap terbuka bagi semua peserta sampai sasarannya diatur.

Di **Peserta & nilai**, cari peserta atau filter menurut jabatan dan BOD.
**Ekspor CSV** mengunduh hasil sesuai filter beserta nilai dan kehadiran.
Pengguna aktif yang sudah memiliki nilai atau kehadiran tetap tercantum pada
tab ini setelah sasaran diubah. Pada sesi dengan tautan rapat dan kode
kehadiran, peserta diingatkan untuk bergabung sebelum mengirim kode.

Saat memperbarui instalasi, gunakan konfigurasi database dan folder unggahan
yang sedang dipakai. Saat aplikasi mulai, dua kolom sasaran ditambahkan ke
tabel program yang ada. File `database/schema.sql` disediakan untuk database baru.
