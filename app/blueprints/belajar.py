import os

from flask import (Blueprint, abort, current_app, flash, g, jsonify, redirect, render_template, request,
                   send_from_directory, url_for)

from ..extensions import db
from ..keamanan import Gagal, is_staf, login_wajib
from ..layanan import (catat_baca, jam_pengguna, kirim_kode, kirim_tes, kkm_program, kunci_program, mulai_tes, pembahasan,
                       progres, program_aktif, program_terlihat, ra_kirim, ra_mulai, ra_status, sesi_boleh_kode, status_program)
from ..models import Buku, Jam, Program, Sertifikat
from ..layanan import RA_SKALA
from ..util import bulan_ini, cfg_publik, info_video, kini, parse_waktu, sekarang
from .. import sertifikat as SRT

bp = Blueprint("belajar", __name__)
COVER = ["#0b1f3a,#1a3a66", "#11294b,#2b5c98", "#0f2b45,#1aa39a", "#1a2f55,#3a64a6", "#2a1f4a,#3a64a6", "#0b1f3a,#2eaadc"]


@bp.app_context_processor
def _cover():
    return {"COVER": COVER}


@bp.route("/")
@login_wajib
def beranda():
    u = g.user
    jam = jam_pengguna(u.nik)
    bi = bulan_ini()
    thn = bi[:4]
    tahun = sum(v["total"] for k, v in jam["per_bulan"].items() if k.startswith(thn))
    ps = program_aktif(g.user)
    pr = progres(u.nik)
    st = {p.id: status_program(p, pr.get(p.id, {})) for p in ps}
    now = kini().timestamp()
    akan = []
    for p in ps:
        m = parse_waktu(p.sesi_mulai)
        if p.pakai_sesi and m and m.timestamp() + (p.sesi_durasi_menit or 60) * 60 > now:
            akan.append((m, p))
    akan = [p for _, p in sorted(akan, key=lambda x: x[0])][:4]
    h = kini().hour
    salam = "Selamat pagi" if h < 11 else "Selamat siang" if h < 15 else "Selamat sore" if h < 19 else "Selamat malam"
    return render_template("belajar/beranda.html", jam=jam, bulan=jam["per_bulan"].get(bi, {}), tahun=tahun, thn=thn,
                           ps=ps, st=st, selesai=sum(1 for s in st.values() if s["selesai"]), akan=akan,
                           lanjut=[p for p in ps if not st[p.id]["selesai"]][:4], salam=salam, ra=ra_status(u))


# ---------- perpustakaan ----------
@bp.route("/perpustakaan")
@login_wajib
def perpustakaan():
    kat, cari = request.args.get("kat", ""), request.args.get("q", "").strip().lower()
    jenis = request.args.get("jenis", "")
    kategori = cfg_publik()["kategori"]
    q = Buku.query.filter_by(aktif=True)
    if kat:
        q = q.filter_by(kategori=kat)
    if jenis == "video":
        q = q.filter_by(tipe="video")
    elif jenis == "bacaan":
        q = q.filter(Buku.tipe != "video")
    buku = [b for b in q.order_by(Buku.urutan, Buku.judul)
            if not cari or cari in " ".join([b.judul, b.penulis or "", b.ringkasan or ""]).lower()]
    baca = {a["ref"]: a["detik"] for a in jam_pengguna(g.user.nik)["aktivitas"] if a["jenis"] == "baca"}
    return render_template("belajar/perpustakaan.html", buku=buku, kat=kat, cari=request.args.get("q", ""),
                           kategori=kategori, baca=baca, jenis=jenis)


def _buku_boleh(bid):
    b = db.session.get(Buku, bid)
    if not b or (not b.aktif and not is_staf(g.user)):
        abort(404)
    return b


@bp.route("/perpustakaan/<bid>")
@login_wajib
def baca(bid):
    b = _buku_boleh(bid)
    detik = sum(r.detik or 0 for r in Jam.query.filter_by(nik=g.user.nik, jenis="baca", ref_id=b.id))
    return render_template("belajar/baca.html", b=b, detik=detik, video=info_video(b.tautan) if b.tipe == "video" else None)


@bp.route("/perpustakaan/<bid>/pdf")
@login_wajib
def pdf(bid):
    b = _buku_boleh(bid)
    if b.tipe != "pdf" or not b.file_pdf:
        abort(404)
    nama = os.path.basename(b.file_pdf)
    d = SRT.folder("buku")
    if not os.path.exists(os.path.join(d, nama)):  # unggahan versi lama tersimpan langsung di UPLOAD_FOLDER
        d = current_app.config["UPLOAD_FOLDER"]
    return send_from_directory(d, nama, mimetype="application/pdf", as_attachment=False)


@bp.post("/api/baca")
@login_wajib
def api_baca():
    d = request.get_json(silent=True) or {}
    return jsonify(ok=True, detik=catat_baca(g.user, str(d.get("buku", "")), d.get("detik", 0)))


# ---------- Learning Risiko ----------
@bp.route("/learning")
@login_wajib
def learning():
    ps = program_aktif(g.user)
    pr = progres(g.user.nik)
    st = {p.id: status_program(p, pr.get(p.id, {})) for p in ps}
    posts = [s["pr"]["post"].nilai for s in st.values() if "post" in s["pr"]]
    f = request.args.get("f", "semua")
    tampil = [p for p in ps if f == "semua" or (f == "selesai" and st[p.id]["selesai"])
              or (f == "berjalan" and st[p.id]["sel"] and not st[p.id]["selesai"]) or (f == "belum" and not st[p.id]["sel"])]
    return render_template("belajar/learning.html", ps=ps, st=st, tampil=tampil, f=f,
                           rata=round(sum(posts) / len(posts)) if posts else None)


def _program(pid):
    p = db.session.get(Program, pid)
    if not p or not program_terlihat(p, g.user) or (not p.aktif and not is_staf(g.user)):
        abort(404)
    return p


@bp.route("/learning/<pid>")
@login_wajib
def program(pid):
    p = _program(pid)
    s = status_program(p, progres(g.user.nik).get(p.id, {}))
    ps = program_aktif(g.user)
    idx = next((i for i, x in enumerate(ps) if x.id == p.id), 0)
    rv = pembahasan(g.user, p) if request.args.get("pembahasan") and "post" in s["pr"] else None
    if "post" in s["pr"]:
        SRT.lengkapi(g.user)
    serts = Sertifikat.query.filter_by(nik=g.user.nik, program_id=p.id).order_by(Sertifikat.dibuat.desc()).all()
    return render_template("belajar/program.html", p=p, s=s, kkm=kkm_program(p), boleh_kode=sesi_boleh_kode(p),
                           review=rv, idx=idx, sert=next((x for x in serts if not x.batal), None),
                           sert_batal=next((x for x in serts if x.batal), None), sert_aktif=cfg_publik()["sert"]["aktif"])


@bp.route("/learning/<pid>/tes/<jenis>", methods=["GET", "POST"])
@login_wajib
def tes(pid, jenis):
    kunci_program(pid)
    p = _program(pid)
    if request.method == "POST":
        jw = {k[2:]: v for k, v in request.form.items() if k.startswith("q_")}
        try:
            r = kirim_tes(g.user, p, jenis, jw, request.form.get("sesi_tes"))
            lulus = "memenuhi" if r["nilai"] >= r["kkm"] else "di bawah"
            flash(f"Nilai {'pre' if jenis == 'pre' else 'post'}-test Anda: {r['nilai']} "
                  f"({r['benar']} dari {r['jumlah']} benar, {lulus} KKM {r['kkm']}).", "ok")
            if r.get("sertifikat"):
                flash(f"Selamat, Anda lulus! Sertifikat nomor {r['sertifikat']} sudah terbit di menu Sertifikat Saya.", "ok")
            return redirect(url_for("belajar.program", pid=p.id, kirim=jenis))
        except Gagal as e:
            flash(str(e), "err")
            return redirect(url_for("belajar.program", pid=p.id))
    try:
        qs, sesi = mulai_tes(g.user, p, jenis)
    except Gagal as e:
        flash(str(e), "err")
        return redirect(url_for("belajar.program", pid=p.id))
    return render_template("belajar/tes.html", p=p, jenis=jenis, qs=qs, sesi=sesi)


@bp.post("/learning/<pid>/kode")
@login_wajib
def kode(pid):
    kunci_program(pid)
    p = _program(pid)
    try:
        menit = kirim_kode(g.user, p, request.form.get("kode"))
        flash(f"Kehadiran tercatat. {menit} menit masuk ke jam pembelajaran." if menit else "Kehadiran sudah tercatat.", "ok")
    except Gagal as e:
        flash(str(e), "err")
    return redirect(url_for("belajar.program", pid=p.id))


# ---------- jam belajar ----------
@bp.route("/jam-belajar")
@login_wajib
def jam_belajar():
    return render_template("belajar/jam.html", jam=jam_pengguna(g.user.nik))


# ---------- Risk Awareness ----------
@bp.route("/risk-awareness", methods=["GET", "POST"])
@login_wajib
def risk_awareness():
    ra = ra_status(g.user)
    if request.method == "POST":
        jw = {k[3:]: v for k, v in request.form.items() if k.startswith("ra_")}
        try:
            r = ra_kirim(g.user, jw)
            flash(f"Skor Risk Awareness Anda: {r['skor']} ({r['level']}).", "ok")
            return redirect(url_for("belajar.risk_awareness"))
        except Gagal as e:
            flash(str(e), "err")
    isi = None
    if not ra["hasil"] and ra["buka"] and (request.args.get("mulai") or request.method == "POST"):
        try:
            rc, pern = ra_mulai(g.user)
            isi = {"pernyataan": pern, "skala": RA_SKALA}
        except Gagal as e:
            flash(str(e), "err")
    return render_template("belajar/ra.html", ra=ra, isi=isi, jawaban=request.form)


# ---------- sertifikat ----------
@bp.route("/sertifikat")
@login_wajib
def sertifikat_saya():
    SRT.lengkapi(g.user)
    rows = Sertifikat.query.filter_by(nik=g.user.nik).order_by(Sertifikat.dibuat.desc()).all()
    n_post = sum(1 for p in program_aktif(g.user) if p.pakai_post)
    return render_template("belajar/sertifikat.html", aktif=[s for s in rows if not s.batal],
                           batal=[s for s in rows if s.batal], n_post=n_post)


@bp.route("/sertifikat/<kode>.pdf")
@login_wajib
def sertifikat_pdf(kode):
    s = Sertifikat.query.filter_by(kode=kode).first()
    if not s or (s.nik != g.user.nik and not is_staf(g.user)):
        abort(404)
    if s.batal:
        flash(f"Sertifikat {s.no} sudah dibatalkan" + (f": {s.alasan_batal}" if s.alasan_batal else "") + ".", "err")
        return redirect(url_for("belajar.sertifikat_saya"))
    path = SRT.file_pdf(s)
    return send_from_directory(os.path.dirname(path), os.path.basename(path), mimetype="application/pdf",
                               as_attachment=request.args.get("unduh") == "1", download_name=SRT.nama_unduhan(s))


@bp.route("/verifikasi")
def verifikasi():
    """Halaman publik (tanpa login) untuk memeriksa keaslian sertifikat. Dibatasi per IP agar kode tidak ditebak."""
    from ..util import bulat, penanda_ambil, penanda_simpan
    kode, hasil, err = request.args.get("v", "").strip(), None, ""
    if kode:
        ip = request.remote_addr or ""  # alamat asli bila BEHIND_PROXY=1
        k = "cek_" + ip + "_" + kini().strftime("%Y%m%d%H%M")
        n = bulat(penanda_ambil(k)) + 1
        penanda_simpan(k, n, 120)
        db.session.commit()
        if n > 30:
            err = "Terlalu banyak pengecekan. Coba lagi sebentar lagi."
        else:
            try:
                hasil = SRT.cek(kode)
            except Gagal as e:
                err = str(e)
    return render_template("verifikasi.html", kode=kode, hasil=hasil, err=err)


@bp.post("/api/notif/dibaca")
@login_wajib
def notif_dibaca():
    g.user.notif_dibaca = sekarang()
    db.session.commit()
    return jsonify(ok=True, waktu=g.user.notif_dibaca)
