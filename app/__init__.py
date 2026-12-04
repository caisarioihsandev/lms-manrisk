import os
from datetime import timedelta

from flask import Flask, g, render_template, request
from flask_wtf.csrf import CSRFError

from .config import Config
from .extensions import csrf, db


def tambah_kolom_baru():
    """db.create_all() tidak menambah kolom ke tabel yang sudah ada. Fungsi ini menambahkan kolom baru
    (misalnya setelah pembaruan aplikasi) tanpa menyentuh data lama."""
    from sqlalchemy import inspect, text
    insp = inspect(db.engine)
    for tabel in db.metadata.sorted_tables:
        if not insp.has_table(tabel.name):
            continue
        ada = {k["name"] for k in insp.get_columns(tabel.name)}
        for kol in tabel.columns:
            if kol.name in ada:
                continue
            tipe = kol.type.compile(db.engine.dialect)
            bawaan = kol.default.arg if kol.default is not None and not callable(kol.default.arg) else None
            if isinstance(bawaan, bool):
                bawaan = int(bawaan)
            sql = f'ALTER TABLE {tabel.name} ADD COLUMN {kol.name} {tipe}'
            if bawaan is not None:
                sql += " DEFAULT " + (str(bawaan) if isinstance(bawaan, (int, float)) else "'" + str(bawaan).replace("'", "''") + "'")
            with db.engine.begin() as c:
                c.execute(text(sql))


def pindahkan_tingkat_bod_lama():
    from .models import Pengguna
    from .util import cfg_publik, pisahkan_jabatan_lama

    lama = Pengguna.query.filter(Pengguna.tingkat_bod.is_(None))
    data = lama.with_entities(Pengguna.nik, Pengguna.jabatan).all()
    if not data:
        return
    pilihan = cfg_publik()["jabatan"]
    for nik, jabatan_lama in data:
        jabatan, tingkat_bod = pisahkan_jabatan_lama(jabatan_lama, pilihan)
        lama.filter_by(nik=nik).update({Pengguna.jabatan: jabatan, Pengguna.tingkat_bod: tingkat_bod},
                                       synchronize_session=False)
    db.session.commit()


def create_app(config=Config):
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_object(config)
    app.permanent_session_lifetime = timedelta(hours=12)
    if not app.config.get("SECRET_KEY") or app.config["SECRET_KEY"].startswith("ganti-dengan"):
        app.logger.warning("SECRET_KEY belum diisi di .env. Isi dengan teks acak sebelum dipakai di server.")
    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

    if app.config.get("BEHIND_PROXY"):
        # di belakang Nginx/Apache: pakai alamat asli pengunjung, https, dan nama domain dari header proxy
        from werkzeug.middleware.proxy_fix import ProxyFix
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_prefix=1)

    db.init_app(app)
    csrf.init_app(app)
    if app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
        from sqlalchemy import event

        with app.app_context():
            @event.listens_for(db.engine, "connect")
            def _sqlite_pragma(conn, _):
                # WAL: pembaca tidak terhalang penulis; busy_timeout: tunggu, jangan langsung gagal saat sibuk
                cur = conn.cursor()
                cur.execute("PRAGMA journal_mode=WAL")
                cur.execute("PRAGMA busy_timeout=10000")
                cur.execute("PRAGMA synchronous=NORMAL")
                cur.close()

    from . import util
    from .keamanan import is_staf, is_super, muat_pengguna, peran

    @app.before_request
    def _sebelum():
        return muat_pengguna()

    @app.after_request
    def _header(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        if g.get("user"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    app.jinja_env.filters.update(
        dur=util.dur, jam=util.jam_desimal, tgl=util.fmt_tgl, nama_bulan=util.nama_bulan, inisial=util.inisial,
        huruf=lambda i: "ABCDE"[i] if isinstance(i, int) and 0 <= i < 5 else "–",
        relatif=util.waktu_relatif,
    )

    @app.context_processor
    def _konteks():
        u = g.get("user")
        o = {"PERAN": util.PERAN, "JENIS": util.JENIS, "tanggal_hari_ini": util.tanggal_panjang(),
             "is_staf": bool(u and is_staf(u)), "is_super": bool(u and is_super(u)),
             "peran_saya": peran(u) if u else ""}
        if "cfgp" not in g:
            g.cfgp = util.cfg_publik()
        o["cfgp"] = g.cfgp
        if u and "ra_menu" not in g:
            from .layanan import ra_cfg, ra_terbuka
            g.ra_menu = ra_terbuka(ra_cfg())
        o["ra_menu"] = g.get("ra_menu", False)
        if u and "notif" not in g and not g.get("alasan_ganti"):
            from .notif import jumlah_baru, notifikasi
            try:
                g.notif = notifikasi(u)
            except Exception:  # notifikasi tidak boleh membuat halaman gagal dimuat
                app.logger.exception("Gagal membentuk notifikasi")
                g.notif = []
            g.notif_baru = jumlah_baru(g.notif, u.notif_dibaca)
        o["notif"], o["notif_baru"] = g.get("notif", []), g.get("notif_baru", 0)
        return o

    from .blueprints.admin import bp as admin_bp
    from .blueprints.auth import bp as auth_bp
    from .blueprints.belajar import bp as belajar_bp
    app.register_blueprint(auth_bp)
    app.register_blueprint(belajar_bp)
    app.register_blueprint(admin_bp, url_prefix="/admin")

    def galat(kode, judul, pesan):
        if request.path.startswith("/api/"):
            return {"ok": False, "error": pesan}, kode
        return render_template("galat.html", kode=kode, judul=judul, pesan=pesan), kode

    app.register_error_handler(403, lambda e: galat(403, "Akses ditolak", "Halaman ini hanya untuk peran tertentu."))
    app.register_error_handler(404, lambda e: galat(404, "Halaman tidak ditemukan", "Periksa kembali alamat yang Anda buka."))
    app.register_error_handler(413, lambda e: galat(413, "File terlalu besar", "Ukuran file melebihi batas unggah."))
    app.register_error_handler(CSRFError, lambda e: galat(400, "Formulir kedaluwarsa", "Muat ulang halaman lalu coba lagi."))

    from .cli import daftar_perintah, seed
    daftar_perintah(app)
    with app.app_context():  # tabel dibuat otomatis; data awal hanya diisi bila database masih kosong
        db.create_all()
        tambah_kolom_baru()
        pindahkan_tingkat_bod_lama()
        seed()
    return app
