from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for

from ..keamanan import Gagal, ganti_password as ganti_pw, login_wajib, proses_login

bp = Blueprint("auth", __name__)


def _aman(nxt):
    return nxt if nxt and nxt.startswith("/") and not nxt.startswith("//") else url_for("belajar.beranda")


@bp.route("/masuk", methods=["GET", "POST"])
def masuk():
    if g.get("user"):
        return redirect(url_for("belajar.beranda"))
    err, nik = "", ""
    if request.method == "POST":
        nik = request.form.get("nik", "").strip()
        try:
            proses_login(nik, request.form.get("password", ""))
            return redirect(_aman(request.args.get("next")))
        except Gagal as e:
            err = str(e)
    return render_template("auth/masuk.html", err=err, nik=nik), (401 if err else 200)


@bp.post("/keluar")
def keluar():
    session.clear()
    flash("Anda sudah keluar.", "info")
    return redirect(url_for("auth.masuk"))


@bp.route("/ganti-password", methods=["GET", "POST"])
@login_wajib
def ganti_password():
    err = ""
    if request.method == "POST":
        try:
            ganti_pw(g.user, request.form.get("lama"), request.form.get("baru"), request.form.get("ulang"))
            flash("Password baru tersimpan.", "ok")
            return redirect(url_for("belajar.beranda"))
        except Gagal as e:
            err = str(e)
    return render_template("auth/ganti.html", err=err, paksa=bool(g.alasan_ganti), alasan=g.alasan_ganti)
