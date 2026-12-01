import csv
import io
import json
import os
import re
import uuid

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request,
                   url_for)

from .. import ai, sertifikat
from ..extensions import db
from ..keamanan import Gagal, audit, is_super, peran, staf_wajib, super_wajib
from ..layanan import (RA_SKALA, bulan_tersedia, hasil_program, jam_pengguna, jawaban_peserta, kkm_program, progres,
                       ra_laporan, ra_seed, rekap_peserta, ringkasan_program, tandai_hadir)
from ..models import (Audit, Buku, Hasil, Kehadiran, Pengguna, Pengumuman, Program, RAJawaban, RAPernyataan,
                      Sertifikat, Soal)
from ..notif import TUJUAN
from ..util import (bulat, cfg_publik, hari_sejak, id_baru, json_aman, penanda_ambil, penanda_hapus,
                    penanda_simpan, sekarang, simpan_cfg)

bp = Blueprint("admin", __name__)


def _cek(v):
    return "on" if v else None


def _bool(nama):
    return request.form.get(nama) in ("on", "1", "true", "TRUE")


def _csv(nama, header, rows):
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(header)

    def aman(v):  # cegah formula injection saat dibuka di Excel
        s = "" if v is None else str(v)
        return "'" + s if s[:1] in ("=", "+", "-", "@") else s
    for r in rows:
        w.writerow([aman(x) for x in r])
    return Response("﻿" + buf.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f'attachment; filename="{nama}"'})


def _program(pid):
    p = db.session.get(Program, pid)
    if not p:
        abort(404)
    return p


# ---------- dashboard & peserta ----------
@bp.route("/")
@staf_wajib
def dashboard():
    bulan = request.args.get("bulan", "")
    peserta = [p for p in rekap_peserta(bulan) if p["aktif"] and p["peran"] == "peserta"]
    total = sum(p["total"] for p in peserta)
    jenis = {j: sum(p[j] for p in peserta) for j in ("baca", "tes", "sesi")}
    unit = {}
    for p in peserta:
        x = unit.setdefault(p["unit"] or "(tanpa unit)", [0, 0])
        x[0] += 1
        x[1] += p["total"]
    prog = ringkasan_program()
    return render_template("admin/dashboard.html", bulan=bulan, bulan_list=bulan_tersedia(), peserta=peserta,
                           total=total, jenis=jenis, program=prog, n_buku=Buku.query.count(),
                           unit=sorted(unit.items(), key=lambda x: -x[1][1]))


@bp.route("/peserta")
@staf_wajib
def peserta():
    bulan, q = request.args.get("bulan", ""), request.args.get("q", "").strip().lower()
    rows = [p for p in rekap_peserta(bulan)
            if not q or q in " ".join([p["nama"], p["nik"], p["unit"] or "", p["jabatan"] or ""]).lower()]
    rows.sort(key=lambda p: -p["total"])
    if request.args.get("format") == "csv":
        audit("Ekspor CSV peserta", bulan or "semua periode")
        db.session.commit()
        return _csv(f"jam-belajar-{bulan or 'semua'}.csv",
                    ["NIK", "Nama", "Unit", "Jabatan", "Peran", "Baca (jam)", "Tes (jam)", "Sesi (jam)", "Total (jam)"],
                    [[p["nik"], p["nama"], p["unit"], p["jabatan"], p["peran"]] +
                     [round(p[j] / 3600, 2) for j in ("baca", "tes", "sesi", "total")] for p in rows])
    return render_template("admin/peserta.html", rows=rows, bulan=bulan, bulan_list=bulan_tersedia(),
                           q=request.args.get("q", ""))


@bp.route("/peserta/<nik>")
@staf_wajib
def peserta_detail(nik):
    u = db.session.get(Pengguna, nik) or abort(404)
    pr = progres(nik)
    progs = {p.id: p for p in Program.query}
    return render_template("admin/peserta_detail.html", u=u, jam=jam_pengguna(nik),
                           program=[(progs.get(pid), x) for pid, x in pr.items()])


# ---------- program ----------
@bp.route("/program")
@staf_wajib
def program_list():
    return render_template("admin/program_list.html", program=Program.query.order_by(Program.urutan).all())


def _simpan_program(p):
    f = request.form
    judul = f.get("judul", "").strip()
    if not judul:
        raise Gagal("Judul wajib diisi.")
    link = f.get("sesi_link", "").strip()
    if link and not link.lower().startswith("https://"):
        raise Gagal("Tautan sesi harus diawali https://")
    p.judul, p.deskripsi = judul, f.get("deskripsi", "").strip()
    p.kkm, p.urutan = bulat(f.get("kkm")), bulat(f.get("urutan"))
    for k in ("pakai_pre", "pakai_sesi", "pakai_post", "post_setelah_sesi", "post_dibuka", "aktif"):
        setattr(p, k, _bool(k))
    p.sesi_jenis, p.sesi_mulai = f.get("sesi_jenis", "Zoom"), f.get("sesi_mulai", "").strip()
    p.sesi_durasi_menit = max(0, bulat(f.get("sesi_durasi_menit")))
    p.sesi_link, p.sesi_lokasi, p.kode_hadir = link, f.get("sesi_lokasi", "").strip(), f.get("kode_hadir", "").strip()


@bp.route("/program/baru", methods=["GET", "POST"])
@staf_wajib
def program_baru():
    p = Program(id="", judul="", kkm=cfg_publik()["kkm"], urutan=Program.query.count() + 1, sesi_jenis="Zoom",
                sesi_durasi_menit=90, pakai_pre=True, pakai_sesi=True, pakai_post=True, post_setelah_sesi=True,
                post_dibuka=True, aktif=True)
    err = ""
    if request.method == "POST":
        try:
            _simpan_program(p)
            p.id, p.dibuat = id_baru("p"), sekarang()
            db.session.add(p)
            audit("Tambah program", p.judul)
            db.session.commit()
            flash("Program tersimpan.", "ok")
            return redirect(url_for("admin.program", pid=p.id, tab="soal"))
        except Gagal as e:
            err = str(e)
    return render_template("admin/program.html", p=p, tab="atur", err=err, baru=True)


@bp.route("/program/<pid>", methods=["GET", "POST"])
@staf_wajib
def program(pid):
    p = _program(pid)
    tab, err = request.args.get("tab", "hasil"), ""
    if request.method == "POST":
        try:
            _simpan_program(p)
            audit("Ubah program", p.judul)
            db.session.commit()
            flash("Program tersimpan.", "ok")
            return redirect(url_for("admin.program", pid=p.id, tab="atur"))
        except Gagal as e:
            db.session.rollback()
            err, tab = str(e), "atur"
    ctx = {"p": p, "tab": tab, "err": err, "baru": False, "kkm": kkm_program(p)}
    if tab == "soal":
        ctx["soal"] = Soal.query.filter_by(program_id=p.id).order_by(Soal.urutan, Soal.id).all()
        ctx["ai_aktif"] = ai.aktif()
    elif tab == "hasil":
        ctx["hasil"] = hasil_program(p)
    return render_template("admin/program.html", **ctx)


@bp.post("/program/<pid>/hapus")
@staf_wajib
def program_hapus(pid):
    p = _program(pid)
    audit("Hapus program", p.judul)
    Soal.query.filter_by(program_id=p.id).delete()
    db.session.delete(p)
    db.session.commit()
    flash("Program dihapus.", "ok")
    return redirect(url_for("admin.program_list"))


@bp.post("/program/<pid>/hadir/<nik>")
@staf_wajib
def tandai(pid, nik):
    p = _program(pid)
    db.session.get(Pengguna, nik) or abort(404)
    if tandai_hadir(nik, p, "admin"):
        audit("Tandai hadir", f"NIK {nik} · {p.judul}")
    db.session.commit()
    flash("Kehadiran ditandai.", "ok")
    return redirect(url_for("admin.program", pid=pid, tab="hasil"))


@bp.post("/program/<pid>/reset/<nik>/<jenis>")
@staf_wajib
def reset_tes(pid, nik, jenis):
    p = _program(pid)
    if jenis not in ("pre", "post"):
        abort(400)
    Hasil.query.filter_by(nik=nik, program_id=pid, jenis=jenis).delete()
    if jenis == "post":  # sertifikat dari nilai yang direset ikut dibatalkan; nomor baru terbit bila lulus lagi
        sertifikat.batalkan_karena_reset(nik, pid)
    audit("Reset nilai tes", f"{jenis}-test · NIK {nik} · {p.judul}")
    db.session.commit()
    flash(f"Nilai {jenis}-test direset. Pengguna bisa mengerjakan ulang.", "ok")
    return redirect(url_for("admin.program", pid=pid, tab="hasil"))


@bp.route("/program/<pid>/jawaban/<nik>")
@staf_wajib
def jawaban(pid, nik):
    p = _program(pid)
    u = db.session.get(Pengguna, nik) or abort(404)
    return render_template("admin/jawaban.html", p=p, u=u, d=jawaban_peserta(nik, pid))


# ---------- soal ----------
@bp.route("/program/<pid>/soal/<qid>", methods=["GET", "POST"])
@staf_wajib
def soal(pid, qid):
    p = _program(pid)
    q = Soal(id="", program_id=p.id, tes="keduanya", teks="",
             urutan=Soal.query.filter_by(program_id=p.id).count() + 1) if qid == "baru" else db.session.get(Soal, qid)
    if not q or q.program_id != p.id:
        abort(404)
    err = ""
    if request.method == "POST":
        f = request.form
        opsi = [f.get(f"opsi_{k}", "").strip() for k in range(5)]
        k = bulat(f.get("kunci"), -1)
        isi = [o for o in opsi if o]
        if not f.get("teks", "").strip() or len(isi) < 2 or opsi[:len(isi)] != isi:
            err = "Isi pertanyaan dan minimal 2 pilihan berurutan dari A."
        elif not 0 <= k < len(isi):
            err = "Tandai jawaban benar."
        else:
            q.teks, q.tes = f["teks"].strip(), f.get("tes") if f.get("tes") in ("pre", "post", "keduanya") else "keduanya"
            q.urutan, q.pembahasan = bulat(f.get("urutan")), f.get("pembahasan", "").strip()
            q.opsi_a, q.opsi_b, q.opsi_c, q.opsi_d, q.opsi_e = opsi
            q.jawaban = "ABCDE"[k]
            baru = not q.id
            if baru:
                q.id = id_baru("q")
                db.session.add(q)
            audit("Tambah soal" if baru else "Ubah soal", f"{p.judul} · {q.teks[:80]}")
            db.session.commit()
            flash("Soal tersimpan.", "ok")
            return redirect(url_for("admin.program", pid=p.id, tab="soal"))
    return render_template("admin/soal.html", p=p, q=q, err=err)


@bp.post("/program/<pid>/soal/<qid>/hapus")
@staf_wajib
def soal_hapus(pid, qid):
    q = db.session.get(Soal, qid)
    if q and q.program_id == pid:
        audit("Hapus soal", q.teks[:80])
        db.session.delete(q)
        db.session.commit()
        flash("Soal dihapus.", "ok")
    return redirect(url_for("admin.program", pid=pid, tab="soal"))


# ---------- soal AI ----------
def _kunci_draf(pid):
    return f"ai_draf_{g.user.nik}_{pid}"


@bp.route("/program/<pid>/ai", methods=["GET", "POST"])
@staf_wajib
def soal_ai(pid):
    p = _program(pid)
    if not ai.aktif():
        flash("Pembuat soal AI belum aktif. Superadmin perlu mengisi kunci API di menu Pengaturan.", "err")
        return redirect(url_for("admin.program", pid=pid, tab="soal"))
    form, err = dict(request.form), ""
    draf = json_aman(penanda_ambil(_kunci_draf(pid)), None) if request.method == "GET" and not request.args.get("ulang") else None
    if request.method == "POST":
        try:
            draf = ai.buat_soal(p, form)
            penanda_simpan(_kunci_draf(pid), json.dumps(draf), 6 * 3600)
            audit("Buat draf soal AI", f"{draf['penyedia']} · {p.judul} · {len(draf['soal'])} soal")
            db.session.commit()
            return redirect(url_for("admin.soal_ai", pid=pid))
        except Gagal as e:
            err = str(e)
    buku = Buku.query.filter_by(tipe="teks").order_by(Buku.judul).all()
    return render_template("admin/soal_ai.html", p=p, draf=draf, form=form, err=err, buku=buku)


@bp.post("/program/<pid>/ai/simpan")
@staf_wajib
def soal_ai_simpan(pid):
    p = _program(pid)
    draf = json_aman(penanda_ambil(_kunci_draf(pid)), None)
    if not draf:
        flash("Draf soal sudah kedaluwarsa. Buat ulang.", "err")
        return redirect(url_for("admin.soal_ai", pid=pid))
    pilih = {bulat(i, -1) for i in request.form.getlist("pilih")}
    urut = max([s.urutan or 0 for s in Soal.query.filter_by(program_id=p.id)] or [0])
    n = 0
    for i, d in enumerate(draf["soal"]):
        if i not in pilih:
            continue
        o = (d["opsi"] + [""] * 5)[:5]
        urut += 1
        db.session.add(Soal(id=id_baru("q"), program_id=p.id, urutan=urut, tes=d["tes"], teks=d["teks"],
                            opsi_a=o[0], opsi_b=o[1], opsi_c=o[2], opsi_d=o[3], opsi_e=o[4],
                            jawaban="ABCDE"[d["jawaban"]], pembahasan=d.get("pembahasan", "")))
        n += 1
    penanda_hapus(_kunci_draf(pid))
    audit("Tambah soal dari AI", f"{p.judul} · {n} soal")
    db.session.commit()
    flash(f"{n} soal dari AI tersimpan.", "ok")
    return redirect(url_for("admin.program", pid=pid, tab="soal"))


@bp.post("/program/<pid>/ai/batal")
@staf_wajib
def soal_ai_batal(pid):
    penanda_hapus(_kunci_draf(pid))
    db.session.commit()
    return redirect(url_for("admin.program", pid=pid, tab="soal"))


# ---------- buku ----------
@bp.route("/buku")
@staf_wajib
def buku_list():
    return render_template("admin/buku_list.html", buku=Buku.query.order_by(Buku.urutan, Buku.judul).all())


@bp.route("/buku/<bid>", methods=["GET", "POST"])
@staf_wajib
def buku(bid):
    b = Buku(id="", judul="", tipe="teks", aktif=True, urutan=Buku.query.count() + 1) if bid == "baru" else db.session.get(Buku, bid)
    if not b:
        abort(404)
    err = ""
    if request.method == "POST":
        f = request.form
        try:
            tipe = f.get("tipe") if f.get("tipe") in ("teks", "pdf", "tautan", "video") else "teks"
            if not f.get("judul", "").strip():
                raise Gagal("Judul wajib diisi.")
            drive = f.get("drive_id", "").strip()
            m = re.search(r"/d/([\w-]{20,})", drive) or re.search(r"[?&]id=([\w-]{20,})", drive)
            if m:
                drive = m.group(1)
            berkas = request.files.get("file_pdf")
            nama_pdf = b.file_pdf
            if tipe == "pdf" and berkas and berkas.filename:
                data = berkas.read()
                if not data.startswith(b"%PDF"):
                    raise Gagal("File yang diunggah bukan PDF.")
                nama_pdf = f"buku-{uuid.uuid4().hex}.pdf"
                with open(os.path.join(sertifikat.folder("buku"), nama_pdf), "wb") as fh:
                    fh.write(data)
            if tipe == "pdf" and not (nama_pdf or drive):
                raise Gagal("Unggah file PDF atau isi link Google Drive.")
            tautan = (f.get("video", "") if tipe == "video" else f.get("tautan", "")).strip()
            if tipe in ("tautan", "video") and not tautan.lower().startswith("https://"):
                raise Gagal("Tautan " + ("video " if tipe == "video" else "") + "harus diawali https://")
            b.judul, b.kategori, b.penulis = f["judul"].strip(), f.get("kategori", ""), f.get("penulis", "").strip()
            b.ringkasan, b.tipe, b.urutan, b.aktif = f.get("ringkasan", "").strip(), tipe, bulat(f.get("urutan")), _bool("aktif")
            b.isi = f.get("isi", "") if tipe == "teks" else ""
            b.drive_id, b.tautan = drive, tautan
            if nama_pdf != b.file_pdf:
                b.file_pdf = nama_pdf
            baru = not b.id
            if baru:
                b.id, b.dibuat = id_baru("b"), sekarang()
                db.session.add(b)
            audit("Tambah buku" if baru else "Ubah buku", b.judul)
            db.session.commit()
            flash("Buku tersimpan.", "ok")
            return redirect(url_for("admin.buku_list"))
        except Gagal as e:
            db.session.rollback()
            err = str(e)
    return render_template("admin/buku.html", b=b, err=err, kategori=cfg_publik()["kategori"])


@bp.post("/buku/<bid>/hapus")
@staf_wajib
def buku_hapus(bid):
    b = db.session.get(Buku, bid) or abort(404)
    audit("Hapus buku", b.judul)
    if b.file_pdf:
        for d in (sertifikat.folder("buku"), current_app.config["UPLOAD_FOLDER"]):
            try:
                os.remove(os.path.join(d, os.path.basename(b.file_pdf)))
            except OSError:
                pass
    db.session.delete(b)
    db.session.commit()
    flash("Buku dihapus.", "ok")
    return redirect(url_for("admin.buku_list"))


# ---------- pengguna ----------
def _bersihkan_pw_awal():
    batas = cfg_publik()["pw_awal_hari"]
    for u in Pengguna.query.filter(Pengguna.password_hash == "", Pengguna.password_awal != ""):
        tgl = u.pw_awal_tgl or u.dibuat
        if not tgl:
            u.pw_awal_tgl = sekarang()
        elif hari_sejak(tgl) > batas:
            u.password_awal = ""
    db.session.commit()


def boleh_kelola(u):
    return is_super(g.user) or peran(u) == "peserta"


def simpan_pengguna(d, baru, aktor):
    nik = (d.get("nik") or "").strip()
    if not nik or not (d.get("nama") or "").strip():
        raise Gagal("NIK dan nama wajib diisi.")
    ada = db.session.get(Pengguna, nik)
    if baru and ada:
        raise Gagal(f"NIK {nik} sudah terdaftar.")
    if not baru and not ada:
        raise Gagal("Pengguna tidak ditemukan.")
    pr = peran(Pengguna(peran=d.get("peran")))
    if peran(aktor) == "manager":
        if pr != "peserta":
            raise Gagal("Manajer Risiko hanya dapat membuat akun dengan peran Pengguna.")
        if ada and peran(ada) != "peserta":
            raise Gagal("Manajer Risiko hanya dapat mengubah akun dengan peran Pengguna.")
    aktif = bool(d.get("aktif"))
    if ada and ada.nik == aktor.nik and (pr != peran(aktor) or not aktif):
        raise Gagal("Anda tidak dapat menurunkan peran atau menonaktifkan akun sendiri.")
    u = ada or Pengguna(nik=nik, dibuat=sekarang(), sesi_ver=1)
    ganti_nama = bool(ada) and (ada.nama != d["nama"].strip() or (ada.unit or "") != (d.get("unit") or "").strip())
    u.nama, u.unit, u.jabatan, u.peran = d["nama"].strip(), (d.get("unit") or "").strip(), d.get("jabatan") or "", pr
    if ganti_nama:
        sertifikat.perbarui_data_pengguna(u)  # PDF sertifikat dibuat ulang dengan nama baru
    if ada and ada.aktif and not aktif:
        u.sesi_ver = (u.sesi_ver or 1) + 1  # keluarkan dari semua sesi
    u.aktif = aktif
    pw = (d.get("password") or "").strip()
    if pw:
        if len(pw) < 6:
            raise Gagal("Password awal minimal 6 karakter.")
        u.password_awal, u.password_hash, u.salt, u.harus_ganti = pw, "", "", True
        u.pw_awal_tgl, u.pw_diganti = sekarang(), ""
        u.sesi_ver = (u.sesi_ver or 1) + 1
    elif not ada:
        raise Gagal("Isi password awal untuk pengguna baru.")
    if not ada:
        db.session.add(u)
    return u


@bp.route("/pengguna", methods=["GET", "POST"])
@staf_wajib
def pengguna():
    err, edit, baru = "", None, False
    if request.method == "POST":
        baru = request.form.get("baru") == "1"
        try:
            ada = db.session.get(Pengguna, request.form.get("nik", "").strip())
            u = simpan_pengguna(request.form, baru, g.user)
            aksi = "Tambah pengguna" if baru else "Ubah pengguna"
            det = f"NIK {u.nik} · {u.nama} · {peran(u)}" + (" · password direset" if request.form.get("password") and not baru else "")
            if ada and ada.aktif != u.aktif:
                det += " · " + ("diaktifkan" if u.aktif else "dinonaktifkan")
            audit(aksi, det)
            db.session.commit()
            flash("Pengguna tersimpan.", "ok")
            return redirect(url_for("admin.pengguna"))
        except Gagal as e:
            db.session.rollback()
            err = str(e)
            edit = dict(request.form)
    else:
        _bersihkan_pw_awal()
        if request.args.get("baru"):
            edit, baru = {"aktif": "on", "peran": "peserta"}, True
        elif request.args.get("edit"):
            u = db.session.get(Pengguna, request.args["edit"]) or abort(404)
            if not boleh_kelola(u):
                abort(403)
            edit = {"nik": u.nik, "nama": u.nama, "unit": u.unit, "jabatan": u.jabatan, "peran": peran(u),
                    "aktif": _cek(u.aktif)}
    q = request.args.get("q", "").strip().lower()
    semua = Pengguna.query.order_by(Pengguna.nama).all()
    rows = [u for u in semua if not q or q in " ".join([u.nama, u.nik, u.unit or ""]).lower()]
    hitung = {k: sum(1 for u in semua if peran(u) == k) for k in ("superadmin", "manager", "peserta")}
    return render_template("admin/pengguna.html", rows=rows, hitung=hitung, edit=edit, baru=baru, err=err,
                           q=request.args.get("q", ""), boleh_kelola=boleh_kelola, peran=peran,
                           jabatan=cfg_publik()["jabatan"])


@bp.post("/pengguna/impor")
@super_wajib
def pengguna_impor():
    f = request.files.get("csv")
    if not f or not f.filename:
        flash("Pilih file CSV.", "err")
        return redirect(url_for("admin.pengguna"))
    teks = f.read().decode("utf-8-sig", errors="replace")
    contoh = teks[:2000]
    delim = ";" if contoh.count(";") > contoh.count(",") else ","
    ok, gagal = 0, []
    for i, r in enumerate(csv.DictReader(io.StringIO(teks), delimiter=delim), start=2):
        r = {(k or "").strip().lower(): (v or "").strip() for k, v in r.items()}
        d = {"nik": r.get("nik"), "nama": r.get("nama"), "unit": r.get("unit"), "jabatan": r.get("jabatan"),
             "peran": r.get("peran") or "peserta", "password": r.get("password_awal") or r.get("password"),
             "aktif": r.get("aktif", "TRUE").upper() not in ("FALSE", "0", "TIDAK", "N")}
        try:
            with db.session.begin_nested():
                simpan_pengguna(d, not db.session.get(Pengguna, d["nik"] or ""), g.user)
            ok += 1
        except Gagal as e:
            gagal.append(f"baris {i}: {e}")
    audit("Impor pengguna CSV", f"{ok} berhasil, {len(gagal)} gagal")
    db.session.commit()
    flash(f"{ok} pengguna diimpor." + (f" Gagal: {'; '.join(gagal[:10])}" if gagal else ""), "ok" if not gagal else "err")
    return redirect(url_for("admin.pengguna"))


# ---------- Risk Awareness ----------
@bp.route("/risk-awareness")
@staf_wajib
def ra():
    ra_seed()
    tab = request.args.get("tab", "hasil")
    d = ra_laporan(request.args.get("periode"))
    if request.args.get("format") == "csv":
        dims = sorted({k for h in d["hasil"] for k in h["dimensi"]})
        return _csv(f"risk-awareness-{d['periode']}.csv", ["NIK", "Nama", "Unit", "Jabatan", "Skor", "Level", "Waktu"] + dims,
                    [[h["nik"], h["nama"], h["unit"], h["jabatan"], h["skor"], h["level"], h["waktu"]] +
                     [h["dimensi"].get(k, "") for k in dims] for h in d["hasil"]])
    edit = None
    if request.args.get("edit"):
        edit = db.session.get(RAPernyataan, request.args["edit"])
    elif request.args.get("baru"):
        edit = RAPernyataan(id="", dimensi="", teks="", aktif=True, terbalik=False,
                            urutan=RAPernyataan.query.count() + 1)
    return render_template("admin/ra.html", d=d, tab=tab, edit=edit, pernyataan=RAPernyataan.query.order_by(
        RAPernyataan.urutan).all(), skala=RA_SKALA)


@bp.post("/risk-awareness/periode")
@super_wajib
def ra_periode():
    f = request.form
    per = f.get("periode", "").strip()
    try:
        if not per:
            raise Gagal("Isi nama periode, misalnya 2026.")
        for t in (f.get("mulai", ""), f.get("selesai", "")):
            if t and not re.match(r"^\d{4}-\d{2}-\d{2}$", t):
                raise Gagal("Format tanggal harus YYYY-MM-DD.")
        bt, bs = bulat(f.get("batas_tinggi")) or 80, bulat(f.get("batas_sedang")) or 60
        if not (0 < bs < bt <= 100):
            raise Gagal("Batas level tidak valid: batas Sedang harus lebih kecil dari batas Tinggi.")
        from ..layanan import ra_cfg
        lama = ra_cfg()
        if _bool("buka") and (not lama["buka"] or lama["periode"] != per):
            simpan_cfg({"ra_dibuka_tgl": sekarang()})  # dipakai notifikasi "Risk Awareness dibuka"
        simpan_cfg({"ra_buka": "TRUE" if _bool("buka") else "FALSE", "ra_periode": per, "ra_mulai": f.get("mulai", ""),
                    "ra_selesai": f.get("selesai", ""), "ra_batas_tinggi": bt, "ra_batas_sedang": bs})
        audit("Ubah periode Risk Awareness", f"periode {per} · {'dibuka' if _bool('buka') else 'ditutup'}")
        db.session.commit()
        flash("Pengaturan Risk Awareness tersimpan.", "ok")
    except Gagal as e:
        flash(str(e), "err")
    return redirect(url_for("admin.ra", tab="periode"))


@bp.post("/risk-awareness/pernyataan")
@staf_wajib
def ra_pernyataan_simpan():
    f = request.form
    if not f.get("teks", "").strip() or not f.get("dimensi", "").strip():
        flash("Dimensi dan pernyataan wajib diisi.", "err")
        return redirect(url_for("admin.ra", tab="pernyataan", baru=1))
    r = db.session.get(RAPernyataan, f.get("id", "")) if f.get("id") else None
    baru = r is None
    if baru:
        r = RAPernyataan(id=id_baru("r"))
        db.session.add(r)
    r.dimensi, r.teks, r.urutan = f["dimensi"].strip(), f["teks"].strip(), bulat(f.get("urutan"))
    r.terbalik, r.aktif = _bool("terbalik"), _bool("aktif")
    audit("Tambah pernyataan Risk Awareness" if baru else "Ubah pernyataan Risk Awareness", r.teks[:80])
    db.session.commit()
    flash("Pernyataan tersimpan.", "ok")
    return redirect(url_for("admin.ra", tab="pernyataan"))


@bp.post("/risk-awareness/pernyataan/<rid>/hapus")
@staf_wajib
def ra_pernyataan_hapus(rid):
    r = db.session.get(RAPernyataan, rid)
    if r:
        audit("Hapus pernyataan Risk Awareness", r.teks[:80])
        db.session.delete(r)
        db.session.commit()
    return redirect(url_for("admin.ra", tab="pernyataan"))


@bp.post("/risk-awareness/reset/<nik>/<periode>")
@staf_wajib
def ra_reset(nik, periode):
    RAJawaban.query.filter_by(nik=nik, periode=periode).delete()
    audit("Reset Risk Awareness", f"NIK {nik} · periode {periode}")
    db.session.commit()
    flash("Jawaban direset. Pengguna bisa mengisi ulang.", "ok")
    return redirect(url_for("admin.ra", periode=periode))


# ---------- pengaturan & audit ----------
@bp.route("/pengaturan", methods=["GET", "POST"])
@super_wajib
def pengaturan():
    if request.method == "POST":
        f = request.form
        masa, awal, sesi = bulat(f.get("masa_password_hari")), bulat(f.get("pw_awal_hari")), bulat(f.get("sesi_staf_menit"))
        try:
            if not (masa == 0 or 30 <= masa <= 730):
                raise Gagal("Masa berlaku password harus 0 (tidak berlaku) atau 30 sampai 730 hari.")
            if not 1 <= awal <= 90:
                raise Gagal("Batas password awal harus 1 sampai 90 hari.")
            if not 15 <= sesi <= 360:
                raise Gagal("Durasi sesi staf harus 15 sampai 360 menit.")
            simpan_cfg({k: f.get(k, "").strip() for k in ("judul", "deskripsi", "kkm", "jabatan", "kategori", "target_jam")})
            simpan_cfg({"masa_password_hari": masa, "pw_awal_hari": awal, "sesi_staf_menit": sesi})
            audit("Ubah pengaturan aplikasi", f"masa password {masa} hari · sesi staf {sesi} menit")
            db.session.commit()
            flash("Pengaturan tersimpan.", "ok")
            return redirect(url_for("admin.pengaturan"))
        except Gagal as e:
            flash(str(e), "err")
    from ..util import cfg
    return render_template("admin/pengaturan.html", c=cfg(), ai=ai.status(), prov=request.args.get("prov"))


@bp.post("/pengaturan/ai")
@super_wajib
def pengaturan_ai():
    p = request.form.get("penyedia", "gemini")
    try:
        if request.form.get("aksi") == "hapus":
            ai.hapus_kunci(p)
            audit("Hapus kunci AI", ai.NAMA.get(p, p))
            flash("Kunci dihapus.", "ok")
        else:
            m = ai.simpan_kunci(p, request.form.get("kunci"), request.form.get("model"))
            audit("Simpan kunci AI", f"{ai.NAMA[p]} · model {m}")
            flash(f"Kunci {ai.NAMA[p]} berfungsi. Model yang dipakai: {m}.", "ok")
        db.session.commit()
    except Gagal as e:
        db.session.rollback()
        flash(str(e), "err")
    return redirect(url_for("admin.pengaturan", prov=p))


@bp.route("/audit")
@super_wajib
def audit_log():
    q = request.args.get("q", "").strip().lower()
    rows = Audit.query.order_by(Audit.id.desc()).limit(1000).all()
    r = [a for a in rows if not q or q in " ".join([a.nama or "", a.nik or "", a.aksi or "", a.detail or "", a.waktu or ""]).lower()]
    if request.args.get("format") == "csv":
        return _csv("log-audit.csv", ["Waktu", "NIK", "Nama", "Peran", "Aksi", "Detail"],
                    [[a.waktu, a.nik, a.nama, a.peran, a.aksi, a.detail] for a in r])
    return render_template("admin/audit.html", rows=r, total=len(rows), q=request.args.get("q", ""))


# ---------- pengumuman (tampil di notifikasi) ----------
@bp.route("/pengumuman", methods=["GET", "POST"])
@staf_wajib
def pengumuman():
    from ..util import hari_ini
    edit = None
    eid = request.args.get("edit") or request.form.get("id")
    if eid == "baru":
        edit = Pengumuman(id="", judul="", peran="semua", tujuan="")
    elif eid:
        edit = db.session.get(Pengumuman, eid) or abort(404)
    if request.method == "POST":
        f = request.form
        try:
            judul = f.get("judul", "").strip()
            if not judul:
                raise Gagal("Judul pengumuman wajib diisi.")
            mulai, selesai = f.get("mulai", "").strip(), f.get("selesai", "").strip()
            for t in (mulai, selesai):
                if t and not re.match(r"^\d{4}-\d{2}-\d{2}$", t):
                    raise Gagal("Format tanggal harus YYYY-MM-DD.")
            if mulai and selesai and selesai < mulai:
                raise Gagal("Tanggal selesai harus sesudah tanggal mulai.")
            baru = not edit.id
            edit.judul, edit.isi = judul[:200], f.get("isi", "").strip()[:2000]
            edit.tujuan = f.get("tujuan") if f.get("tujuan") in TUJUAN else ""
            edit.peran = f.get("peran") if f.get("peran") in ("semua", "peserta", "staf") else "semua"
            edit.mulai, edit.selesai = mulai, selesai
            if baru:
                edit.id, edit.dibuat, edit.oleh = id_baru("n"), sekarang(), g.user.nama
                db.session.add(edit)
            audit("Tambah pengumuman" if baru else "Ubah pengumuman", judul)
            db.session.commit()
            flash("Pengumuman disimpan.", "ok")
            return redirect(url_for("admin.pengumuman"))
        except Gagal as e:
            db.session.rollback()
            flash(str(e), "err")
    rows = Pengumuman.query.order_by(Pengumuman.dibuat.desc()).all()
    return render_template("admin/pengumuman.html", rows=rows, edit=edit, TUJUAN=TUJUAN, hari=hari_ini())


@bp.post("/pengumuman/<nid>/hapus")
@staf_wajib
def pengumuman_hapus(nid):
    n = db.session.get(Pengumuman, nid) or abort(404)
    audit("Hapus pengumuman", n.judul)
    db.session.delete(n)
    db.session.commit()
    flash("Pengumuman dihapus.", "ok")
    return redirect(url_for("admin.pengumuman"))


# ---------- sertifikat ----------
@bp.route("/sertifikat")
@staf_wajib
def sertifikat_list():
    q = request.args.get("q", "").strip().lower()
    semua = Sertifikat.query.order_by(Sertifikat.dibuat.desc()).all()
    rows = [s for s in semua if not q or q in " ".join([s.no, s.nama or "", s.nik, s.unit or "", s.program or "", s.kode]).lower()]
    if request.args.get("format") == "csv":
        return _csv("sertifikat.csv", ["Nomor", "Kode verifikasi", "NIK", "Nama", "Unit kerja", "Program", "Nilai", "KKM",
                                       "Tanggal terbit", "Status", "Alasan batal"],
                    [[s.no, s.kode, s.nik, s.nama, s.unit, s.program, s.nilai, s.kkm, s.tanggal,
                      "Dibatalkan" if s.batal else "Sah", s.alasan_batal] for s in rows])
    return render_template("admin/sertifikat.html", rows=rows, semua=semua, q=request.args.get("q", ""),
                           aktif=cfg_publik()["sert"]["aktif"])


def _sert(no):
    return Sertifikat.query.filter_by(no=no).first() or abort(404)


@bp.post("/sertifikat/batal")
@staf_wajib
def sertifikat_batal():
    s = _sert(request.form.get("no", ""))
    alasan = request.form.get("alasan", "").strip()
    if not alasan:
        flash("Isi alasan pembatalan.", "err")
    else:
        s.batal, s.alasan_batal = True, alasan[:300]
        audit("Batalkan sertifikat", f"{s.no} · {alasan[:120]}")
        db.session.commit()
        flash(f"Sertifikat {s.no} dibatalkan.", "ok")
    return redirect(url_for("admin.sertifikat_list", q=request.args.get("q") or None))


@bp.post("/sertifikat/pulihkan")
@staf_wajib
def sertifikat_pulihkan():
    s = _sert(request.form.get("no", ""))
    lain = Sertifikat.query.filter(Sertifikat.nik == s.nik, Sertifikat.program_id == s.program_id,
                                   Sertifikat.batal.is_(False), Sertifikat.no != s.no).first()
    if lain:
        flash(f"Peserta ini sudah punya sertifikat aktif lain untuk program yang sama ({lain.no}).", "err")
    else:
        s.batal, s.alasan_batal = False, ""
        audit("Pulihkan sertifikat", s.no)
        db.session.commit()
        flash(f"Sertifikat {s.no} dipulihkan.", "ok")
    return redirect(url_for("admin.sertifikat_list"))


@bp.post("/pengaturan/sertifikat")
@super_wajib
def pengaturan_sertifikat():
    f = request.form
    try:
        url = f.get("sert_url", "").strip()
        if url and not url.lower().startswith("https://"):
            raise Gagal("Alamat verifikasi harus diawali https://")
        prefix = f.get("sert_prefix", "").strip().rstrip("/")
        if not prefix or len(prefix) > 40:
            raise Gagal("Awalan nomor sertifikat wajib diisi (maksimal 40 karakter).")
        simpan_cfg({"sert_aktif": "TRUE" if _bool("sert_aktif") else "FALSE", "sert_prefix": prefix,
                    "sert_kota": f.get("sert_kota", "").strip(), "sert_ttd_nama": f.get("sert_ttd_nama", "").strip(),
                    "sert_ttd_jabatan": f.get("sert_ttd_jabatan", "").strip(), "sert_url": url,
                    "sert_versi": uuid.uuid4().hex[:12]})  # PDF lama dibuat ulang saat diunduh berikutnya
        berkas = request.files.get("ttd")
        if berkas and berkas.filename:
            data = berkas.read()
            if not (data.startswith(b"\x89PNG") or data.startswith(b"\xff\xd8")):
                raise Gagal("Gambar tanda tangan harus PNG atau JPG.")
            if len(data) > 1024 * 1024:
                raise Gagal("Gambar tanda tangan maksimal 1 MB.")
            ext = ".png" if data.startswith(b"\x89PNG") else ".jpg"
            nama = f"ttd-{uuid.uuid4().hex[:10]}{ext}"
            with open(os.path.join(sertifikat.folder("ttd"), nama), "wb") as fh:
                fh.write(data)
            _hapus_ttd()
            simpan_cfg({"sert_ttd_file": nama})
            audit("Unggah tanda tangan sertifikat", nama)
        if f.get("hapus_ttd"):
            _hapus_ttd()
            simpan_cfg({"sert_ttd_file": ""})
            audit("Hapus tanda tangan sertifikat")
        audit("Ubah pengaturan sertifikat", f"{'penerbitan aktif' if _bool('sert_aktif') else 'penerbitan dimatikan'} · awalan {prefix}")
        db.session.commit()
        flash("Pengaturan sertifikat tersimpan.", "ok")
    except Gagal as e:
        db.session.rollback()
        flash(str(e), "err")
    return redirect(url_for("admin.pengaturan") + "#sertifikat")


def _hapus_ttd():
    from ..util import cfg
    lama = cfg().get("sert_ttd_file")
    if lama:
        try:
            os.remove(os.path.join(sertifikat.folder("ttd"), os.path.basename(lama)))
        except OSError:
            pass
