-- Dibuat oleh python -m database.generate_schema
-- Pilih database lms_manrisk sebelum menjalankan file ini.
-- Nilai default Python dan data awal diisi oleh aplikasi.

CREATE TABLE audit (
	id INTEGER NOT NULL AUTO_INCREMENT,
	waktu VARCHAR(19),
	nik VARCHAR(40),
	nama VARCHAR(160),
	peran VARCHAR(20),
	aksi VARCHAR(120),
	detail VARCHAR(500),
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_audit_waktu ON audit (waktu);

CREATE TABLE buku (
	id VARCHAR(20) NOT NULL,
	urutan INTEGER,
	judul VARCHAR(255) NOT NULL,
	kategori VARCHAR(120),
	penulis VARCHAR(200),
	ringkasan TEXT,
	tipe VARCHAR(10),
	drive_id VARCHAR(200),
	file_pdf VARCHAR(200),
	tautan VARCHAR(500),
	isi TEXT,
	aktif BOOL,
	dibuat VARCHAR(19),
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE hasil (
	id VARCHAR(20) NOT NULL,
	nik VARCHAR(40),
	program_id VARCHAR(20),
	jenis VARCHAR(5),
	nilai INTEGER,
	benar INTEGER,
	jumlah INTEGER,
	detik INTEGER,
	waktu VARCHAR(19),
	jawaban_json TEXT,
	PRIMARY KEY (id),
	CONSTRAINT uq_hasil UNIQUE (nik, program_id, jenis)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_hasil_nik ON hasil (nik);
CREATE INDEX ix_hasil_program_id ON hasil (program_id);

CREATE TABLE jam (
	kunci VARCHAR(200) NOT NULL,
	nik VARCHAR(40),
	tanggal VARCHAR(10),
	bulan VARCHAR(7),
	jenis VARCHAR(5),
	ref_id VARCHAR(60),
	judul VARCHAR(255),
	detik INTEGER,
	terakhir VARCHAR(19),
	PRIMARY KEY (kunci)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_jam_bulan ON jam (bulan);
CREATE INDEX ix_jam_nik ON jam (nik);

CREATE TABLE kehadiran (
	id INTEGER NOT NULL AUTO_INCREMENT,
	nik VARCHAR(40),
	program_id VARCHAR(20),
	waktu VARCHAR(19),
	menit INTEGER,
	cara VARCHAR(10),
	PRIMARY KEY (id),
	CONSTRAINT uq_hadir UNIQUE (nik, program_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_kehadiran_nik ON kehadiran (nik);
CREATE INDEX ix_kehadiran_program_id ON kehadiran (program_id);

CREATE TABLE penanda (
	kunci VARCHAR(200) NOT NULL,
	nilai TEXT,
	kedaluwarsa DOUBLE,
	PRIMARY KEY (kunci)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_penanda_kedaluwarsa ON penanda (kedaluwarsa);

CREATE TABLE pengaturan (
	kunci VARCHAR(60) NOT NULL,
	nilai TEXT,
	PRIMARY KEY (kunci)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE pengguna (
	nik VARCHAR(40) NOT NULL,
	nama VARCHAR(160) NOT NULL,
	unit VARCHAR(160),
	jabatan VARCHAR(80),
	tingkat_bod VARCHAR(80),
	peran VARCHAR(20),
	aktif BOOL,
	password_awal VARCHAR(120),
	password_hash VARCHAR(255),
	salt VARCHAR(64),
	harus_ganti BOOL,
	dibuat VARCHAR(19),
	login_terakhir VARCHAR(19),
	pw_diganti VARCHAR(19),
	pw_awal_tgl VARCHAR(19),
	sesi_ver INTEGER,
	notif_dibaca VARCHAR(19),
	PRIMARY KEY (nik)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE pengumuman (
	id VARCHAR(20) NOT NULL,
	judul VARCHAR(200) NOT NULL,
	isi TEXT,
	tujuan VARCHAR(40),
	peran VARCHAR(10),
	mulai VARCHAR(10),
	selesai VARCHAR(10),
	dibuat VARCHAR(19),
	oleh VARCHAR(160),
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE program (
	id VARCHAR(20) NOT NULL,
	urutan INTEGER,
	judul VARCHAR(255) NOT NULL,
	deskripsi TEXT,
	kkm INTEGER,
	pakai_pre BOOL,
	pakai_sesi BOOL,
	pakai_post BOOL,
	post_setelah_sesi BOOL,
	post_dibuka BOOL,
	aktif BOOL,
	sesi_jenis VARCHAR(60),
	sesi_mulai VARCHAR(19),
	sesi_durasi_menit INTEGER,
	sesi_link VARCHAR(500),
	sesi_lokasi VARCHAR(255),
	kode_hadir VARCHAR(60),
	dibuat VARCHAR(19),
	target_jabatan VARCHAR(500),
	target_bod VARCHAR(500),
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE ra_jawaban (
	id VARCHAR(20) NOT NULL,
	periode VARCHAR(40),
	nik VARCHAR(40),
	waktu VARCHAR(19),
	detik INTEGER,
	skor INTEGER,
	level VARCHAR(10),
	dimensi_json TEXT,
	jawaban_json TEXT,
	PRIMARY KEY (id),
	CONSTRAINT uq_ra UNIQUE (nik, periode)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_ra_jawaban_nik ON ra_jawaban (nik);
CREATE INDEX ix_ra_jawaban_periode ON ra_jawaban (periode);

CREATE TABLE ra_pernyataan (
	id VARCHAR(20) NOT NULL,
	urutan INTEGER,
	dimensi VARCHAR(120),
	teks TEXT,
	terbalik BOOL,
	aktif BOOL,
	PRIMARY KEY (id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;

CREATE TABLE sertifikat (
	no VARCHAR(80) NOT NULL,
	kode VARCHAR(11),
	nik VARCHAR(40),
	nama VARCHAR(160),
	unit VARCHAR(160),
	program_id VARCHAR(20),
	program VARCHAR(255),
	nilai INTEGER,
	kkm INTEGER,
	tanggal VARCHAR(10),
	file VARCHAR(200),
	versi VARCHAR(30),
	batal BOOL,
	alasan_batal VARCHAR(300),
	dibuat VARCHAR(19),
	PRIMARY KEY (no)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE UNIQUE INDEX ix_sertifikat_kode ON sertifikat (kode);
CREATE INDEX ix_sertifikat_nik ON sertifikat (nik);
CREATE INDEX ix_sertifikat_program_id ON sertifikat (program_id);

CREATE TABLE soal (
	id VARCHAR(20) NOT NULL,
	program_id VARCHAR(20),
	urutan INTEGER,
	tes VARCHAR(10),
	teks TEXT NOT NULL,
	opsi_a TEXT,
	opsi_b TEXT,
	opsi_c TEXT,
	opsi_d TEXT,
	opsi_e TEXT,
	jawaban VARCHAR(1),
	pembahasan TEXT,
	PRIMARY KEY (id),
	FOREIGN KEY(program_id) REFERENCES program (id) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;
CREATE INDEX ix_soal_program_id ON soal (program_id);
