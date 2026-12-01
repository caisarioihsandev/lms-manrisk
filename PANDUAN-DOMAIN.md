# Panduan Memasang LMS MR di Cloud dan Menghubungkannya ke Domain/Subdomain

Panduan ini memakai contoh subdomain `lms.perindo.co.id` dan server Linux Ubuntu 22.04 atau 24.04. Ganti `lms.perindo.co.id` dengan subdomain yang benar-benar dipakai, dan `203.0.113.10` dengan alamat IP publik server Anda. Kedua nilai itu hanya contoh.

Hasil akhirnya: karyawan membuka `https://lms.perindo.co.id`, aplikasi berjalan di server Anda sendiri dengan database SQLite, dan semua file unggahan tersimpan di disk server.

## 1. Yang perlu disiapkan

| Kebutuhan | Keterangan |
|---|---|
| Server cloud (VPS) | Ubuntu 22.04/24.04. Perkiraan awal untuk ratusan karyawan: 2 vCPU, 2–4 GB RAM, disk 40 GB. Angka ini perkiraan; pantau pemakaian setelah berjalan. |
| IP publik server | Didapat dari penyedia cloud, misalnya `203.0.113.10`. |
| Akses SSH | Login sebagai user yang bisa `sudo`. |
| Akses pengelolaan DNS domain | Biasanya dipegang tim IT atau pengelola domain `perindo.co.id` (di panel registrar, Cloudflare, atau DNS hosting). Tanpa ini subdomain tidak bisa diarahkan. |
| File aplikasi | `lms-mr-flask.zip` dari paket ini. |

Port yang harus terbuka di firewall penyedia cloud (security group): 22 (SSH), 80 (HTTP), dan 443 (HTTPS).

## 2. Siapkan server

Masuk ke server lewat SSH, lalu jalankan:

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-venv python3-pip nginx sqlite3 unzip certbot python3-certbot-nginx
sudo timedatectl set-timezone Asia/Jakarta

# user khusus untuk menjalankan aplikasi (tidak bisa login dengan password)
sudo adduser --system --group --home /opt/lms-mr lms
sudo usermod -a -G www-data lms

# firewall di dalam server
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

Periksa versi Python dengan `python3 --version`. Aplikasi membutuhkan Python 3.10 atau lebih baru (Ubuntu 22.04 membawa 3.10, Ubuntu 24.04 membawa 3.12).

## 3. Pasang aplikasi

Kirim file zip dari komputer Anda ke server:

```bash
scp lms-mr-flask.zip namauser@203.0.113.10:/tmp/
```

Di server:

```bash
sudo unzip /tmp/lms-mr-flask.zip -d /tmp/lms
sudo cp -r /tmp/lms/lms-flask/. /opt/lms-mr/
cd /opt/lms-mr
sudo python3 -m venv venv
sudo venv/bin/pip install -r requirements.txt
sudo cp .env.example .env
```

Buka `.env` (`sudo nano /opt/lms-mr/.env`) dan isi:

```ini
SECRET_KEY=<isi hasil perintah di bawah>
COOKIE_SECURE=0
BEHIND_PROXY=1
MAX_UPLOAD_MB=20
```

Ubah `COOKIE_SECURE` menjadi 1 nanti setelah HTTPS aktif (langkah 7). Jangan menulis komentar di baris yang sama dengan nilai.

Buat `SECRET_KEY` dengan:

```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

Siapkan database dan hak akses folder:

```bash
cd /opt/lms-mr
sudo chown -R lms:www-data /opt/lms-mr
sudo chmod 640 /opt/lms-mr/.env
sudo -u lms venv/bin/flask --app run init-db
```

Uji sebentar: `sudo -u lms venv/bin/gunicorn -b 127.0.0.1:8000 run:app`, lalu di jendela SSH lain jalankan `curl -I http://127.0.0.1:8000/masuk`. Bila muncul `HTTP/1.1 200 OK`, hentikan dengan Ctrl+C.

## 4. Jalankan sebagai layanan

```bash
sudo cp /opt/lms-mr/deploy/lms-mr.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now lms-mr
sudo systemctl status lms-mr        # harus tertulis active (running)
```

Layanan ini otomatis hidup lagi bila server restart atau aplikasi berhenti. Log bisa dilihat dengan `sudo journalctl -u lms-mr -f`.

## 5. Pasang Nginx

```bash
sudo cp /opt/lms-mr/deploy/nginx-lms.conf /etc/nginx/sites-available/lms-mr
sudo nano /etc/nginx/sites-available/lms-mr      # ganti server_name dengan subdomain Anda
sudo ln -s /etc/nginx/sites-available/lms-mr /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```

`nginx -t` harus menjawab `syntax is ok` dan `test is successful`.

## 6. Arahkan subdomain ke server (DNS)

Langkah ini dilakukan di panel pengelola DNS domain, bukan di server. Bila panel dipegang tim IT, kirimkan tabel berikut kepada mereka.

Tambahkan satu record:

| Tipe | Nama / Host | Nilai / Tujuan | TTL |
|---|---|---|---|
| A | `lms` | `203.0.113.10` (IP publik server) | 3600 atau Auto |

Catatan:

- Kolom Nama cukup diisi `lms`, bukan `lms.perindo.co.id`. Sebagian panel menambahkan nama domain secara otomatis.
- Bila server punya IPv6, tambahkan juga record `AAAA` dengan nama `lms` dan alamat IPv6 server.
- Bila penyedia cloud memberi nama host (misalnya load balancer) dan bukan IP tetap, pakai record `CNAME` dengan nama `lms` dan nilai nama host tersebut.
- Bila DNS dikelola di Cloudflare, set awan oranye (proxy) ke abu-abu (DNS only) dulu sampai HTTPS di langkah 7 berhasil.
- Memakai domain utama (`perindo.co.id`) untuk LMS tidak disarankan karena biasanya sudah dipakai situs perusahaan. Subdomain lebih aman.

Perubahan DNS biasanya terbaca dalam beberapa menit, tetapi bisa lebih lama tergantung TTL dan penyedia DNS. Periksa dari komputer Anda:

```bash
nslookup lms.perindo.co.id
```

Lanjutkan ke langkah 7 hanya setelah jawabannya menunjukkan IP server Anda. Setelah itu `http://lms.perindo.co.id` sudah bisa dibuka, tetapi belum aman.

## 7. Aktifkan HTTPS (gembok)

```bash
sudo certbot --nginx -d lms.perindo.co.id
```

Ikuti pertanyaannya (email untuk pemberitahuan, setuju syarat layanan). Certbot memasang sertifikat Let's Encrypt gratis, menambah blok HTTPS ke konfigurasi Nginx, dan memasang pembaruan otomatis. Pastikan pembaruan berjalan:

```bash
sudo certbot renew --dry-run
```

Setelah HTTPS aktif, ubah `.env`:

```ini
COOKIE_SECURE=1
```

lalu `sudo systemctl restart lms-mr`.

Bila perusahaan memakai sertifikat SSL sendiri (wildcard `*.perindo.co.id`), lewati Certbot dan pasang sertifikat itu di blok `server { listen 443 ssl; ... }` Nginx bersama tim IT.

## 8. Login pertama dan pengaturan awal

1. Buka `https://lms.perindo.co.id`, masuk dengan NIK `admin` dan password `GantiSegera2026`, lalu buat password baru.
2. Menu Pengguna: nonaktifkan atau ubah akun contoh `12345`, lalu tambahkan karyawan (satu per satu atau impor CSV).
3. Menu Pengaturan > Sertifikat: isi nama dan jabatan penandatangan, kota, dan alamat verifikasi `https://lms.perindo.co.id/verifikasi`. Alamat ini yang tercetak di QR sertifikat.
4. Menu Pengaturan > Pembuat soal AI: isi kunci API bila dipakai.
5. Coba alur lengkap dengan satu akun uji: pre-test, kode kehadiran, post-test, unduh sertifikat, lalu pindai QR-nya dari HP.

## 9. Memindahkan data dari versi Google Apps Script (opsional)

1. Buka Spreadsheet database LMS lama. Untuk setiap sheet (Pengguna, Pengaturan, Buku, Program, Soal, Hasil, Kehadiran, Jam, RA_Pernyataan, RA_Jawaban, Audit), pilih File > Download > Comma Separated Values dan simpan dengan nama sheet, misalnya `Pengguna.csv`.
2. Kirim folder CSV ke server (`scp -r folder-csv namauser@203.0.113.10:/tmp/`).
3. Jalankan:

```bash
cd /opt/lms-mr
sudo -u lms venv/bin/flask --app run impor-sheet /tmp/folder-csv
sudo systemctl restart lms-mr
```

Password karyawan lama tetap berlaku. Sheet Pengumuman dan Sertifikat tidak ikut diimpor. Sertifikat diterbitkan ulang otomatis dari nilai post-test yang lulus, dengan nomor dan kode baru, saat peserta membuka menu Sertifikat Saya. Bila sertifikat versi lama sudah tersebar, umumkan bahwa kode lama tidak lagi bisa dicek di alamat baru.

PDF buku yang dulu disimpan di Google Drive tetap ditampilkan dari Drive selama file di Drive masih dibagikan "Siapa saja yang memiliki link".

## 10. Cadangan dan pembaruan

Cadangan harian otomatis (database dan semua file unggahan, 30 hari terakhir):

```bash
sudo chmod +x /opt/lms-mr/deploy/backup.sh
sudo crontab -e
# tambahkan baris:
15 1 * * * /opt/lms-mr/deploy/backup.sh
```

Cadangan tersimpan di `/opt/lms-mr-backup`. Salin juga secara berkala ke tempat lain (penyimpanan objek penyedia cloud atau server kantor), karena cadangan di server yang sama ikut hilang bila server rusak.

Memperbarui aplikasi ke versi baru:

```bash
/opt/lms-mr/deploy/backup.sh
sudo unzip -o /tmp/lms-mr-flask-baru.zip -d /tmp/lms-baru
sudo rsync -a --exclude instance --exclude .env --exclude venv /tmp/lms-baru/lms-flask/ /opt/lms-mr/
sudo /opt/lms-mr/venv/bin/pip install -r /opt/lms-mr/requirements.txt
sudo chown -R lms:www-data /opt/lms-mr
sudo systemctl restart lms-mr
```

Kolom database baru ditambahkan otomatis saat aplikasi dijalankan; data lama tidak dihapus.

## 11. Bila LMS harus berada di sub-alamat, bukan subdomain

Contoh: `https://perindo.co.id/lms`. Di konfigurasi Nginx situs utama, tambahkan:

```nginx
location /lms/static/ { alias /opt/lms-mr/app/static/; }
location /lms/ {
    proxy_pass http://127.0.0.1:8000/;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Prefix /lms;
}
```

`BEHIND_PROXY=1` di `.env` membuat aplikasi membaca awalan `/lms` dari header itu. Isi alamat verifikasi sertifikat dengan `https://perindo.co.id/lms/verifikasi`. Cara subdomain tetap lebih sederhana dan lebih disarankan.

## 12. Masalah yang sering muncul

| Gejala | Penyebab umum dan cara mengatasi |
|---|---|
| 502 Bad Gateway | Layanan aplikasi mati. Cek `sudo systemctl status lms-mr` dan `sudo journalctl -u lms-mr -n 50`. |
| Certbot gagal (challenge failed) | DNS belum mengarah ke server, port 80 tertutup, atau proxy Cloudflare masih aktif. Cek `nslookup` dan aturan firewall. |
| 413 Request Entity Too Large saat unggah PDF | Naikkan `client_max_body_size` di Nginx dan `MAX_UPLOAD_MB` di `.env`, lalu reload Nginx dan restart layanan. |
| Login terus kembali ke halaman masuk | `COOKIE_SECURE=1` diisi padahal situs masih dibuka lewat http. Aktifkan HTTPS dulu atau kembalikan ke 0. |
| QR sertifikat mengarah ke alamat yang salah | Isi alamat verifikasi di Pengaturan > Sertifikat, atau pastikan `BEHIND_PROXY=1` dan header `X-Forwarded-Host` dikirim Nginx. |
| "database is locked" | Jarang terjadi karena mode WAL. Bila sering, kurangi `--workers` di file layanan atau pindah ke PostgreSQL lewat `DATABASE_URL`. |
| Permission denied di folder instance | Jalankan `sudo chown -R lms:www-data /opt/lms-mr` lalu restart layanan. |

## 13. Alternatif: hosting cPanel

Bila perusahaan memakai hosting bersama dengan cPanel dan fitur "Setup Python App" tersedia, aplikasi bisa dijalankan di sana dengan file masuk `run.py` dan objek `app`, lalu subdomain dibuat lewat menu Domains di cPanel. Ketersediaan fitur, versi Python, dan batas sumber daya berbeda-beda di setiap penyedia, jadi tanyakan dulu ke penyedia hosting. Untuk ratusan pengguna, VPS seperti di panduan ini lebih bisa diandalkan.
