import csv
import io
import json
import os
import re
import secrets
import uuid

from flask import (Blueprint, Response, abort, current_app, flash, g, redirect, render_template, request,
                   send_file, url_for)

from .. import ai, impor_soal, sertifikat
from ..extensions import db
from ..keamanan import Gagal, audit, is_super, peran, staf_wajib, super_wajib
from ..layanan import (RA_SKALA, bulan_tersedia, hasil_program, jam_pengguna, jawaban_peserta, kkm_program, kunci_program, progres, reset_progres_program,
                       ra_laporan, ra_seed, rekap_peserta, ringkasan_program, tandai_hadir)
from ..models import (Audit, Buku, Hasil, Jam, Kehadiran, Penanda, Pengguna, Pengumuman, Program, RAJawaban, RAPernyataan,
                      Sertifikat, Soal)
from ..notif import TUJUAN
from ..util import (PERAN, bulat, cfg_publik, hari_sejak, id_baru, json_aman, penanda_ambil, penanda_hapus, pisahkan_jabatan_lama,
                    penanda_simpan, sekarang, simpan_cfg)

bp = Blueprint("admin", __name__)


def _cek(v):
    return "on" if v else None


def _bool(nama):
    return request.form.get(nama) in ("on", "1", "true", "TRUE")


def _csv(nama, header, rows, delim=","):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=delim)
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
            if not q or q in " ".join([p["nama"], p["nik"], p["unit"] or "", p["jabatan"] or "", p["tingkat_bod"] or ""]).lower()]
    rows.sort(key=lambda p: -p["total"])
    if request.args.get("format") == "csv":
        audit("Ekspor CSV peserta", bulan or "semua periode")
        db.session.commit()
        return _csv(f"jam-belajar-{bulan or 'semua'}.csv",
                    ["NIK", "Nama", "Unit", "Jabatan", "Tingkat BOD", "Peran", "Baca (jam)", "Tes (jam)", "Sesi (jam)", "Total (jam)"],
                    [[p["nik"], p["nama"], p["unit"], p["jabatan"], p["tingkat_bod"], p["peran"]] +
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


@bp.post("/peserta/<nik>/jam-materi/hapus")
@super_wajib
def jam_materi_hapus(nik):
    u = db.session.get(Pengguna, nik) or abort(404)
    q = Jam.query.filter_by(nik=u.nik, jenis="baca")
    ref = request.form.get("ref")
    if ref is not None:
        q = q.filter_by(ref_id=ref)
    jumlah = q.delete()
    audit("Hapus jam belajar materi", f"NIK {u.nik} · {ref if ref is not None else 'semua materi'} · {jumlah} catatan")
    db.session.commit()
    flash(f"{jumlah} catatan jam belajar buku dan video dihapus.", "ok")
    return redirect(url_for("admin.peserta_detail", nik=u.nik))


# ---------- program ----------
@bp.route("/program")
@staf_wajib
def program_list():
    return render_template("admin/program_list.html", program=Program.query.order_by(Program.urutan).all())


def _pilihan_target(p):
    target = p.target()
    data = db.session.query(Pengguna.jabatan, Pengguna.tingkat_bod).distinct().all()
    return {
        "jabatan": sorted(set(target["jabatan"]) | {j.strip() for j, _ in data if j and j.strip()}),
        "bod": sorted(set(cfg_publik()["jabatan"]) | set(target["bod"])
                      | {b.strip() for _, b in data if b and b.strip()}),
    }


def _simpan_program(p):
    f = request.form
    judul = f.get("judul", "").strip()
    if not judul:
        raise Gagal("Judul wajib diisi.")
    link = f.get("sesi_link", "").strip()
    if link and not link.lower().startswith("https://"):
        raise Gagal("Tautan sesi harus diawali https://")
    pilihan = _pilihan_target(p)
    target = {}
    for k, opsi in pilihan.items():
        dipilih = set(f.getlist("target_" + k))
        target[k] = json.dumps([x for x in opsi if x in dipilih], ensure_ascii=False) if dipilih else ""
        if dipilih.difference(opsi) or len(target[k]) > 500:
            raise Gagal("Pilihan sasaran peserta tidak valid atau terlalu panjang.")
    p.target_jabatan, p.target_bod = target["jabatan"], target["bod"]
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
    return render_template("admin/program.html", p=p, tab="atur", err=err, baru=True, pilihan_target=_pilihan_target(p))


@bp.route("/program/<pid>", methods=["GET", "POST"])
@staf_wajib
def program(pid):
    if request.method == "POST":
        kunci_program(pid)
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
    if tab == "atur":
        ctx["pilihan_target"] = _pilihan_target(p)
    if tab == "soal":
        ctx["soal"] = Soal.query.filter_by(program_id=p.id).order_by(Soal.urutan, Soal.id).all()
        ctx["ai_aktif"] = ai.aktif()
    elif tab == "hasil":
        semua = hasil_program(p)
        f = {"jabatan": request.args.get("jabatan", ""), "bod": request.args.get("bod", "")}
        q = (request.args.get("q") or "").strip().lower()
        pilihan, hitung = {}, {}
        for k in f:
            pilihan[k] = sorted({x[k] for x in semua if x[k]})
            hitung[k] = {}
            for x in semua:
                hitung[k][x[k] or "__kosong"] = hitung[k].get(x[k] or "__kosong", 0) + 1
        rows = semua
        for k, v in f.items():
            if v == "__kosong":
                rows = [x for x in rows if not x[k]]
            elif v:
                rows = [x for x in rows if x[k] == v]
        if q:
            rows = [x for x in rows if q in " ".join([x["nama"], x["nik"], x["unit"] or ""]).lower()]
        if request.args.get("format") == "csv":
            kkm = kkm_program(p)
            ket = " ".join(v for v in f.values() if v and v != "__kosong")
            audit("Ekspor peserta & nilai", p.judul + (" · " + ket if ket else ""))
            db.session.commit()
            data = []
            for i, x in enumerate(rows, 1):
                hd = x["hadir"]
                data.append([i, x["nik"], x["nama"], x["unit"], x["jabatan"], x["bod"], "" if x["pre"] is None else x["pre"],
                             ("Hadir (" + ("manual" if hd.cara == "admin" else "kode") + ")") if hd else ("Belum" if p.pakai_sesi else ""),
                             hd.waktu if hd else "", "" if x["post"] is None else x["post"],
                             x["post"] - x["pre"] if x["pre"] is not None and x["post"] is not None else "",
                             "Belum post-test" if x["post"] is None else "Lulus" if x["post"] >= kkm else "Belum lulus"])
            nama = re.sub(r"[^A-Za-z0-9 ._-]+", "-", f"Peserta dan nilai - {p.judul}" + (f" - {ket}" if ket else "")).strip() + ".csv"
            # pemisah titik koma: langsung terbuka per kolom di Excel berbahasa Indonesia
            return _csv(nama, ["No", "NIK", "Nama", "Unit kerja", "Jabatan", "BOD", "Pre-test", "Kehadiran", "Waktu hadir",
                               "Post-test", "Selisih", "Status"], data, delim=";")
        ctx.update(hasil=rows, total_peserta=len(semua), f=f, q=q, pilihan=pilihan, hitung=hitung)
    return render_template("admin/program.html", **ctx)


@bp.post("/program/<pid>/reset")
@super_wajib
def program_reset(pid):
    kunci_program(pid)
    p = _program(pid)
    reset_progres_program(p.id)
    audit("Reset progres program", p.judul)
    db.session.commit()
    flash("Progres seluruh peserta dan jam belajar dari program ini direset.", "ok")
    return redirect(url_for("admin.program", pid=p.id, tab="hasil"))


@bp.post("/program/<pid>/hapus")
@super_wajib
def program_hapus(pid):
    kunci_program(pid)
    p = _program(pid)
    audit("Hapus program", p.judul)
    reset_progres_program(p.id, hapus=True)
    Soal.query.filter_by(program_id=p.id).delete()
    db.session.delete(p)
    db.session.commit()
    flash("Program, progres peserta, dan jam belajar dari program ini dihapus.", "ok")
    return redirect(url_for("admin.program_list"))


@bp.post("/program/<pid>/hadir/<nik>")
@staf_wajib
def tandai(pid, nik):
    kunci_program(pid)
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
    kunci_program(pid)
    p = _program(pid)
    if jenis not in ("pre", "post"):
        abort(400)
    Hasil.query.filter_by(nik=nik, program_id=pid, jenis=jenis).delete()
    if is_super(g.user):
        Jam.query.filter_by(nik=nik, jenis="tes", ref_id=f"{pid}:{jenis}").delete()
    penanda_hapus(f"mulai_{nik}_{pid}_{jenis}")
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
    if request.method == "POST":
        kunci_program(pid)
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
    kunci_program(pid)
    q = db.session.get(Soal, qid)
    if q and q.program_id == pid:
        audit("Hapus soal", q.teks[:80])
        db.session.delete(q)
        db.session.commit()
        flash("Soal dihapus.", "ok")
    return redirect(url_for("admin.program", pid=pid, tab="soal"))


@bp.get("/program/<pid>/soal/template.xlsx")
@staf_wajib
def soal_template(pid):
    _program(pid)
    return send_file(impor_soal.template_excel(), as_attachment=True, download_name="Template_Impor_Soal.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@bp.post("/program/<pid>/soal/impor")
@staf_wajib
def soal_impor(pid):
    _program(pid)
    try:
        rows = impor_soal.baca_excel(request.files.get("file_soal"))
    except Gagal as e:
        flash(str(e), "err")
    else:
        kunci_program(pid)
        p = _program(pid)
        bank = Soal.query.filter_by(program_id=p.id).all()
        bidang = tuple(rows[0])
        sudah = {tuple(getattr(q, k) or "" for k in bidang) for q in bank}
        urut = max((q.urutan or 0 for q in bank), default=0)
        jumlah = 0
        for row in rows:
            isi = tuple(row.values())
            if isi in sudah:
                continue
            sudah.add(isi)
            jumlah += 1
            db.session.add(Soal(id=id_baru("q"), program_id=p.id, urutan=urut + jumlah, **row))
        audit("Impor soal Excel", f"{p.judul} · {jumlah} soal ditambahkan")
        db.session.commit()
        flash(f"{jumlah} soal ditambahkan. {len(rows) - jumlah} baris identik dilewati.", "ok")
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
    kunci_program(pid)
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
    u = ada or Pengguna(nik=nik, tingkat_bod="", dibuat=sekarang(), sesi_ver=secrets.randbelow(1_000_000_000) + 1000)
    ganti_nama = bool(ada) and (ada.nama != d["nama"].strip() or (ada.unit or "") != (d.get("unit") or "").strip())
    u.nama, u.unit, u.peran = d["nama"].strip(), (d.get("unit") or "").strip(), pr
    for kolom, label in (("jabatan", "Jabatan"), ("tingkat_bod", "Tingkat BOD")):
        if kolom in d:
            nilai = (d[kolom] or "").strip()
            if len(nilai) > 80:
                raise Gagal(f"{label} maksimal 80 karakter.")
            setattr(u, kolom, nilai)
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
            edit = {"nik": u.nik, "nama": u.nama, "unit": u.unit, "jabatan": u.jabatan, "tingkat_bod": u.tingkat_bod, "peran": peran(u),
                    "aktif": _cek(u.aktif)}
    q = request.args.get("q", "").strip().lower()
    semua = Pengguna.query.order_by(Pengguna.nama).all()
    rows = [u for u in semua if not q or q in " ".join([u.nama, u.nik, u.unit or "", u.jabatan or "", u.tingkat_bod or ""]).lower()]
    hitung = {k: sum(1 for u in semua if peran(u) == k) for k in ("superadmin", "manager", "peserta")}
    return render_template("admin/pengguna.html", rows=rows, hitung=hitung, edit=edit, baru=baru, err=err,
                           q=request.args.get("q", ""), boleh_kelola=boleh_kelola, peran=peran,
                           pilihan_bod=cfg_publik()["jabatan"])


HEADER_PENGGUNA = ("NIK", "Nama Lengkap", "Jabatan", "Unit Kerja", "Tingkat BOD", "Peran", "Aktif", "Password Awal")
KOLOM_PENGGUNA = ("nik", "nama", "jabatan", "unit", "tingkat_bod", "peran", "aktif", "password_awal")
ALIAS_KOLOM_PENGGUNA = dict(zip((x.lower() for x in HEADER_PENGGUNA), KOLOM_PENGGUNA))
ALIAS_KOLOM_PENGGUNA.update({x: x for x in KOLOM_PENGGUNA})
ALIAS_KOLOM_PENGGUNA.update({"password": "password_awal", "tingkat jabatan": "tingkat_bod", "bod": "tingkat_bod"})
PERAN_IMPOR = {**{label.casefold(): k for k, label in PERAN.items()}, **{k: k for k in PERAN},
              "admin": "superadmin", "manajer": "manager", "manager risk": "manager"}


@bp.get("/pengguna/template.csv")
@super_wajib
def pengguna_template():
    return _csv("Template_Impor_Karyawan_LMS.csv", HEADER_PENGGUNA, [["", "", "", "", "", "", "TRUE", ""]])


def _data_impor_pengguna(r):
    pr = PERAN_IMPOR.get(r.get("peran", "").casefold() or "pengguna")
    if pr is None:
        raise Gagal("Peran harus Superadmin, Manajer Risiko, atau Pengguna.")
    aktif = r.get("aktif", "").upper() or "TRUE"
    if aktif not in ("TRUE", "FALSE", "1", "0", "YA", "TIDAK", "Y", "N"):
        raise Gagal("Isi Aktif dengan TRUE atau FALSE.")
    for kolom, batas in (("nik", 40), ("nama", 160), ("unit", 160), ("jabatan", 80), ("tingkat_bod", 80), ("password_awal", 120)):
        if len(r.get(kolom, "")) > batas:
            raise Gagal(f"Kolom {HEADER_PENGGUNA[KOLOM_PENGGUNA.index(kolom)]} maksimal {batas} karakter.")
    return {**r, "peran": pr, "password": r.get("password_awal"),
            "aktif": aktif in ("TRUE", "1", "YA", "Y")}


@bp.post("/pengguna/impor")
@super_wajib
def pengguna_impor():
    f = request.files.get("csv")
    tujuan = url_for("admin.pengguna")
    if not f or not f.filename:
        flash("Pilih file CSV.", "err")
        return redirect(tujuan)

    try:
        teks = f.read().decode("utf-8-sig")
        header = teks.partition("\n")[0]
        delim = ";" if header.count(";") > header.count(",") else ","
        pembaca = csv.reader(io.StringIO(teks, newline=""), delimiter=delim, strict=True)
        judul = [k.strip().casefold() for k in next(pembaca, [])]
        kolom = [ALIAS_KOLOM_PENGGUNA.get(k) for k in judul]
        format_lama = "unit" in judul and "unit kerja" not in judul and "tingkat_bod" not in kolom
        terpakai = [k for k in kolom if k]
        if not {"nik", "nama"}.issubset(terpakai) or len(terpakai) != len(set(terpakai)):
            raise Gagal("Judul kolom CSV tidak valid. Gunakan template dari menu Pengguna.")
    except (UnicodeDecodeError, csv.Error, Gagal):
        flash("File CSV tidak dapat dibaca. Gunakan template LMS dan simpan sebagai CSV UTF-8.", "err")
        return redirect(tujuan)

    ok, gagal = 0, []
    pilihan_bod = cfg_publik()["jabatan"] if format_lama else []
    try:
        for values in pembaca:
            i = pembaca.line_num
            if not any(v.strip() for v in values):
                continue
            try:
                if len(values) > len(kolom):
                    raise Gagal("Jumlah kolom melebihi judul kolom CSV.")
                r = {k: v.strip() for k, v in zip(kolom, values) if k}
                if r.get("aktif", "").upper() == "TRUE" and not any(v for k, v in r.items() if k != "aktif"):
                    continue  # baris kosong bawaan template
                if format_lama and r.get("jabatan"):
                    _, tingkat_bod = pisahkan_jabatan_lama(r["jabatan"], pilihan_bod)
                    if tingkat_bod:
                        r["tingkat_bod"] = tingkat_bod
                        del r["jabatan"]
                d = _data_impor_pengguna(r)
                with db.session.begin_nested():
                    simpan_pengguna(d, not db.session.get(Pengguna, d.get("nik", "")), g.user)
                ok += 1
            except Gagal as e:
                gagal.append(f"baris {i}: {e}")
    except csv.Error:
        gagal.append(f"baris {pembaca.line_num}: format CSV rusak. Pembacaan dihentikan.")
    audit("Impor pengguna CSV", f"{ok} berhasil, {len(gagal)} gagal")
    db.session.commit()
    flash(f"{ok} pengguna diimpor." + (f" Gagal: {'; '.join(gagal[:10])}" if gagal else ""), "ok" if not gagal else "err")
    return redirect(tujuan)


def _hapus_akun(nik_list):
    for awal in range(0, len(nik_list), 500):
        batch = nik_list[awal:awal + 500]
        for model in (Hasil, Kehadiran, Jam, RAJawaban):
            model.query.filter(model.nik.in_(batch)).delete(synchronize_session=False)
        # Nomor dan kode sertifikat tetap tercatat untuk verifikasi dan tidak ikut akun baru dengan NIK sama.
        Sertifikat.query.filter(Sertifikat.nik.in_(batch)).update(
            {Sertifikat.nik: None, Sertifikat.batal: True, Sertifikat.alasan_batal: "Akun pengguna dihapus"},
            synchronize_session=False,
        )
        Pengguna.query.filter(Pengguna.nik.in_(batch)).delete(synchronize_session=False)

    nik_set = set(nik_list)
    for penanda in Penanda.query:
        kunci = penanda.kunci
        for awalan in ("ra_mulai_", "gagal_", "kode_", "mulai_", "ai_draf_"):
            if not kunci.startswith(awalan):
                continue
            pemilik = kunci[len(awalan):]
            if awalan == "mulai_":
                pemilik = pemilik.rsplit("_", 2)[0]
            elif awalan == "ai_draf_":
                pemilik = pemilik.rsplit("_", 1)[0]
            if pemilik in nik_set:
                db.session.delete(penanda)
            break


@bp.post("/pengguna/hapus")
@super_wajib
def pengguna_hapus():
    nik = request.form.get("nik", "")
    u = db.session.get(Pengguna, nik) or abort(404)
    if u.nik == g.user.nik:
        abort(403)
    audit("Hapus pengguna", f"NIK {u.nik} · {u.nama}")
    _hapus_akun([u.nik])
    db.session.commit()
    flash("Akun pengguna dan riwayat belajarnya dihapus.", "ok")
    return redirect(url_for("admin.pengguna"))


@bp.post("/pengguna/hapus-semua-karyawan")
@super_wajib
def pengguna_hapus_semua():
    if request.form.get("konfirmasi") != "HAPUS KARYAWAN":
        flash("Ketik HAPUS KARYAWAN untuk mengonfirmasi.", "err")
        return redirect(url_for("admin.pengguna"))
    nik_list = [u.nik for u in Pengguna.query if peran(u) in ("manager", "peserta")]
    if nik_list:
        _hapus_akun(nik_list)
        audit("Hapus seluruh karyawan", f"{len(nik_list)} akun Pengguna dan Manajer Risiko")
        db.session.commit()
    flash(f"{len(nik_list)} akun karyawan dan riwayat belajarnya dihapus.", "ok")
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
        return _csv(f"risk-awareness-{d['periode']}.csv", ["NIK", "Nama", "Unit", "Jabatan", "Tingkat BOD", "Skor", "Level", "Waktu"] + dims,
                    [[h["nik"], h["nama"], h["unit"], h["jabatan"], h["tingkat_bod"], h["skor"], h["level"], h["waktu"]] +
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
    rows = [s for s in semua if not q or q in " ".join([s.no, s.nama or "", s.nik or "", s.unit or "", s.program or "", s.kode]).lower()]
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
    if s.nik is None:
        flash("Sertifikat dari akun yang sudah dihapus tidak dapat dipulihkan.", "err")
        return redirect(url_for("admin.sertifikat_list"))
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
