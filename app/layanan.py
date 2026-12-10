"""Logika pembelajaran: jam belajar, progres program, tes, kehadiran, dan Risk Awareness."""
import hashlib
import json
import time
import uuid

from .extensions import db
from .keamanan import Gagal, peran
from .models import Buku, Hasil, Jam, Kehadiran, Penanda, Pengguna, Program, RAJawaban, RAPernyataan, Sertifikat, Soal
from .util import (angka, bulat, cfg, cfg_publik, hari_ini, id_baru, json_aman, kini, parse_waktu,
                   penanda_ambil, penanda_hapus, penanda_simpan, sekarang, simpan_cfg)

MAKS_DETIK_PER_DENYUT = 150  # batas detik baca per kiriman (anti-manipulasi)
MAKS_DETIK_TES = 3 * 3600  # batas durasi tes yang dihitung sebagai jam belajar
JENIS_JAM = ("baca", "tes", "sesi")


# ---------- jam pembelajaran ----------
def tambah_jam(nik, jenis, ref, judul, detik):
    detik = int(round(detik or 0))
    if detik <= 0:
        return
    tgl = hari_ini()
    kunci = "|".join([nik, jenis, ref, tgl])
    r = db.session.get(Jam, kunci)
    if r:
        r.detik = (r.detik or 0) + detik
        r.judul, r.terakhir = judul, sekarang()
    else:
        db.session.add(Jam(kunci=kunci, nik=nik, tanggal=tgl, bulan=tgl[:7], jenis=jenis, ref_id=ref,
                           judul=judul, detik=detik, terakhir=sekarang()))


def rekap_jam(rows):
    per_jenis = {j: 0 for j in JENIS_JAM}
    per_bulan, akt = {}, {}
    for r in rows:
        if r.jenis not in per_jenis:
            continue
        d = r.detik or 0
        per_jenis[r.jenis] += d
        b = per_bulan.setdefault(r.bulan, {j: 0 for j in JENIS_JAM})
        b[r.jenis] += d
        a = akt.setdefault(r.jenis + "|" + r.ref_id,
                           {"jenis": r.jenis, "ref": r.ref_id, "judul": r.judul, "detik": 0, "terakhir": ""})
        a["detik"] += d
        if (r.terakhir or "") > a["terakhir"]:
            a["terakhir"], a["judul"] = r.terakhir, r.judul
    per_jenis["total"] = sum(per_jenis[j] for j in JENIS_JAM)
    for b in per_bulan.values():
        b["total"] = sum(b[j] for j in JENIS_JAM)
    return {"per_jenis": per_jenis, "per_bulan": per_bulan,
            "aktivitas": sorted(akt.values(), key=lambda a: a["terakhir"], reverse=True)}


def jam_pengguna(nik):
    return rekap_jam(Jam.query.filter_by(nik=nik).all())


def catat_baca(u, buku_id, detik):
    b = db.session.get(Buku, buku_id)
    if not b:
        return 0
    d = min(max(0, bulat(detik)), MAKS_DETIK_PER_DENYUT)
    tambah_jam(u.nik, "baca", b.id, b.judul, d)
    db.session.commit()
    return d


# ---------- program ----------
def kunci_program(pid):
    # Akhiri transaksi baca autentikasi agar snapshot dibuat sesudah lock tulis diperoleh.
    db.session.rollback()
    # UPDATE yang sama nilainya menahan lock tulis hingga commit, termasuk pada SQLite.
    Program.query.filter_by(id=pid).update({Program.urutan: Program.urutan}, synchronize_session=False)


def reset_progres_program(pid, hapus=False):
    Hasil.query.filter_by(program_id=pid).delete()
    Kehadiran.query.filter_by(program_id=pid).delete()
    Jam.query.filter(
        ((Jam.jenis == "sesi") & (Jam.ref_id == pid))
        | ((Jam.jenis == "tes") & Jam.ref_id.in_((f"{pid}:pre", f"{pid}:post")))
    ).delete(synchronize_session=False)
    Penanda.query.filter(
        Penanda.kunci.startswith("mulai_", autoescape=True),
        db.or_(*(Penanda.kunci.endswith(f"_{pid}_{jenis}", autoescape=True) for jenis in ("pre", "post"))),
    ).delete(synchronize_session=False)
    alasan = "Program dihapus" if hapus else "Progres program direset"
    Sertifikat.query.filter_by(program_id=pid, batal=False).update(
        {Sertifikat.batal: True, Sertifikat.alasan_batal: alasan}, synchronize_session=False
    )


def kkm_program(p):
    return p.kkm or cfg_publik()["kkm"]


def progres(nik):
    o = {}
    for r in Hasil.query.filter_by(nik=nik):
        o.setdefault(r.program_id, {})[r.jenis] = r
    for r in Kehadiran.query.filter_by(nik=nik):
        o.setdefault(r.program_id, {})["hadir"] = r
    return o


def status_program(p, pr):
    pre_done = not p.pakai_pre or "pre" in pr
    hadir = not p.pakai_sesi or "hadir" in pr
    post_done = not p.pakai_post or "post" in pr
    tot = sum([p.pakai_pre, p.pakai_sesi, p.pakai_post])
    sel = sum([bool(p.pakai_pre and "pre" in pr), bool(p.pakai_sesi and "hadir" in pr),
               bool(p.pakai_post and "post" in pr)])
    selesai = pre_done and hadir and post_done
    return {
        "pr": pr, "pre_done": pre_done, "hadir": hadir, "post_done": post_done, "tot": tot, "sel": sel,
        "pct": round(sel / tot * 100) if tot else 0,
        "post_open": pre_done and (not p.post_setelah_sesi or hadir) and p.post_dibuka,
        "selesai": selesai,
        "label": ("Selesai", "ok") if selesai else ("Berjalan", "run") if sel else ("Belum mulai", "mut"),
        "now": "pre" if not pre_done else "sesi" if not hadir else "post" if not post_done else "",
    }


def cocok_target(p, u):
    target = p.target()
    return ((not target["jabatan"] or (u.jabatan or "").strip() in target["jabatan"])
            and (not target["bod"] or (u.tingkat_bod or "").strip() in target["bod"]))


def program_terlihat(p, u):
    return peran(u) != "peserta" or cocok_target(p, u)


def program_aktif(u):
    return [p for p in Program.query.filter_by(aktif=True).order_by(Program.urutan, Program.judul)
            if program_terlihat(p, u)]


def soal_tes(pid, jenis):
    q = Soal.query.filter_by(program_id=pid).order_by(Soal.urutan, Soal.id).all()
    return [s for s in q if s.tes in (jenis, "keduanya", "", None)]


def acak(n, seed):
    """Permutasi indeks tampil -> indeks asli, tetap sama untuk seed yang sama (sama dengan versi Apps Script)."""
    d = hashlib.sha256(str(seed).encode("utf-8")).digest()
    p = list(range(n))
    for i in range(n - 1, 0, -1):
        j = (d[i] + d[i + 8] * 256) % (i + 1)
        p[i], p[j] = p[j], p[i]
    return p


def perm_soal(nik, s, jenis):
    return acak(len(s.opsi()), "|".join([nik, s.id, jenis]))


def _soal_tersedia(u, p, jenis):
    if jenis not in ("pre", "post"):
        raise Gagal("Jenis tes tidak dikenal.")
    if not p or not p.aktif or not getattr(p, "pakai_" + jenis):
        raise Gagal("Tes tidak tersedia.")
    pr = progres(u.nik).get(p.id, {})
    if jenis in pr:
        raise Gagal("Anda sudah mengerjakan tes ini.")
    if jenis == "post" and not status_program(p, pr)["post_open"]:
        raise Gagal("Post-test belum terbuka untuk Anda.")
    soal = soal_tes(p.id, jenis)
    if not soal:
        raise Gagal("Soal belum tersedia.")
    return soal


def _versi_soal(soal):
    data = [(s.id, s.teks, s.opsi(), s.jawaban) for s in soal]
    return hashlib.sha256(json.dumps(data).encode()).hexdigest()


def mulai_tes(u, p, jenis):
    soal = _soal_tersedia(u, p, jenis)
    k = f"mulai_{u.nik}_{p.id}_{jenis}"
    versi = _versi_soal(soal)
    sesi = json_aman(penanda_ambil(k), {})
    if not isinstance(sesi, dict) or sesi.get("versi") != versi:
        sesi = {"mulai": time.time(), "versi": versi, "token": uuid.uuid4().hex}
        penanda_simpan(k, json.dumps(sesi), 6 * 3600)
    db.session.commit()
    out = []
    for s in soal:
        o, pm = s.opsi(), perm_soal(u.nik, s, jenis)
        out.append({"id": s.id, "teks": s.teks, "opsi": [o[i] for i in pm]})
    return out, sesi["token"]


def kirim_tes(u, p, jenis, jawaban, token):
    soal = _soal_tersedia(u, p, jenis)
    k = f"mulai_{u.nik}_{p.id}_{jenis}"
    sesi = json_aman(penanda_ambil(k), {})
    if (not isinstance(sesi, dict) or sesi.get("versi") != _versi_soal(soal)
            or token != sesi.get("token")):
        raise Gagal("Sesi tes berubah, direset, atau kedaluwarsa. Buka kembali halaman tes.")
    jw, benar = {}, 0
    for s in soal:
        pm, v = perm_soal(u.nik, s, jenis), jawaban.get(s.id)
        t = bulat(v, -1) if v not in (None, "") else -1
        jw[s.id] = pm[t] if 0 <= t < len(pm) else None  # disimpan dalam urutan asli soal
        if jw[s.id] is not None and jw[s.id] == s.kunci():
            benar += 1
    jumlah = len(soal)
    nilai = round(benar / jumlah * 100) if jumlah else 0
    detik = min(max(0, time.time() - sesi["mulai"]), MAKS_DETIK_TES)
    penanda_hapus(k)
    db.session.add(Hasil(id=id_baru("h"), nik=u.nik, program_id=p.id, jenis=jenis, nilai=nilai, benar=benar,
                         jumlah=jumlah, detik=round(detik), waktu=sekarang(), jawaban_json=json.dumps(jw)))
    tambah_jam(u.nik, "tes", p.id + ":" + jenis, ("Pre-test " if jenis == "pre" else "Post-test ") + p.judul, detik)
    sert = None
    if jenis == "post" and nilai >= kkm_program(p):
        from .sertifikat import terbitkan
        sert = terbitkan(u, p, nilai)
    db.session.commit()
    return {"nilai": nilai, "benar": benar, "jumlah": jumlah, "kkm": kkm_program(p), "sertifikat": sert}


def pembahasan(u, p):
    h = Hasil.query.filter_by(nik=u.nik, program_id=p.id, jenis="post").first()
    if not h:
        return None
    post = json_aman(h.jawaban_json)
    pre = Hasil.query.filter_by(nik=u.nik, program_id=p.id, jenis="pre").first()
    jawaban_pre = json_aman(pre.jawaban_json) if pre else {}
    out = []
    for s in Soal.query.filter_by(program_id=p.id).order_by(Soal.urutan, Soal.id):
        if s.id in post:
            jenis, jawaban = "post", post[s.id]
        elif s.id in jawaban_pre and s.tes == "pre":
            jenis, jawaban = "pre", jawaban_pre[s.id]
        else:
            continue
        o, pm = s.opsi(), perm_soal(u.nik, s, jenis)
        out.append({"teks": s.teks, "opsi": [o[i] for i in pm], "jenis": jenis,
                    "saya": pm.index(jawaban) if jawaban in pm else None,
                    "kunci": pm.index(s.kunci()) if s.kunci() in pm else None, "pembahasan": s.pembahasan})
    return out


def sesi_boleh_kode(p):
    m = parse_waktu(p.sesi_mulai)
    return not m or kini().timestamp() > m.timestamp() - 15 * 60


def kirim_kode(u, p, kode):
    k = "kode_" + u.nik
    if bulat(penanda_ambil(k)) >= 10:
        raise Gagal("Terlalu banyak percobaan. Coba lagi 1 jam lagi.")
    if not p or not p.pakai_sesi or not p.kode_hadir:
        raise Gagal("Sesi ini tidak memakai kode kehadiran.")
    if Kehadiran.query.filter_by(nik=u.nik, program_id=p.id).first():
        return 0
    if not sesi_boleh_kode(p):
        raise Gagal("Kode bisa dimasukkan mulai 15 menit sebelum sesi.")
    if (kode or "").strip().upper() != p.kode_hadir.strip().upper():
        penanda_simpan(k, bulat(penanda_ambil(k)) + 1, 3600)
        db.session.commit()
        raise Gagal("Kode kehadiran tidak cocok.")
    tandai_hadir(u.nik, p, "kode")
    db.session.commit()
    return p.sesi_durasi_menit or 0


def tandai_hadir(nik, p, cara):
    if Kehadiran.query.filter_by(nik=nik, program_id=p.id).first():
        return False
    menit = p.sesi_durasi_menit or 0
    db.session.add(Kehadiran(nik=nik, program_id=p.id, waktu=sekarang(), menit=menit, cara=cara))
    tambah_jam(nik, "sesi", p.id, p.judul, menit * 60)
    return True


# ---------- laporan admin ----------
def bulan_tersedia():
    return [r[0] for r in db.session.query(Jam.bulan).distinct().order_by(Jam.bulan.desc()) if r[0]]


def rekap_peserta(bulan=""):
    jam = {}
    q = Jam.query
    if bulan:
        q = q.filter_by(bulan=bulan)
    for r in q:
        o = jam.setdefault(r.nik, {j: 0 for j in JENIS_JAM})
        if r.jenis in o:
            o[r.jenis] += r.detik or 0
    out = []
    for u in Pengguna.query.order_by(Pengguna.nama):
        j = jam.get(u.nik, {x: 0 for x in JENIS_JAM})
        out.append({"nik": u.nik, "nama": u.nama, "unit": u.unit, "jabatan": u.jabatan, "tingkat_bod": u.tingkat_bod, "peran": peran(u),
                    "aktif": u.aktif, "login": u.login_terakhir, **j, "total": sum(j.values())})
    return out


def ringkasan_program():
    kkm_def = cfg_publik()["kkm"]
    out = []
    for p in Program.query.order_by(Program.urutan):
        pre = [h.nilai for h in Hasil.query.filter_by(program_id=p.id, jenis="pre")]
        post = [h.nilai for h in Hasil.query.filter_by(program_id=p.id, jenis="post")]
        avg = (lambda a: round(sum(a) / len(a), 1) if a else None)
        kkm = p.kkm or kkm_def
        out.append({"id": p.id, "judul": p.judul, "aktif": p.aktif, "n_pre": len(pre), "n_post": len(post),
                    "n_hadir": Kehadiran.query.filter_by(program_id=p.id).count(),
                    "avg_pre": avg(pre), "avg_post": avg(post),
                    "lulus": round(sum(1 for v in post if v >= kkm) / len(post) * 100) if post else None})
    return out


def hasil_program(p):
    hasil = {(h.nik, h.jenis): h for h in Hasil.query.filter_by(program_id=p.id)}
    hadir = {h.nik: h for h in Kehadiran.query.filter_by(program_id=p.id)}
    out = []
    for u in Pengguna.query.filter_by(aktif=True).order_by(Pengguna.nama):
        pre, post = hasil.get((u.nik, "pre")), hasil.get((u.nik, "post"))
        if not (cocok_target(p, u) or pre or post or u.nik in hadir):
            continue
        out.append({"nik": u.nik, "nama": u.nama, "unit": u.unit,
                    "jabatan": (u.jabatan or "").strip(), "bod": (u.tingkat_bod or "").strip(),
                    "pre": pre.nilai if pre else None,
                    "post": post.nilai if post else None, "hadir": hadir.get(u.nik)})
    return out


def jawaban_peserta(nik, pid):
    soal = {s.id: s for s in Soal.query.filter_by(program_id=pid)}
    out = {}
    for h in Hasil.query.filter_by(nik=nik, program_id=pid):
        jw = json_aman(h.jawaban_json)
        out[h.jenis] = {"nilai": h.nilai, "waktu": h.waktu, "detik": h.detik, "rincian": [
            {"teks": soal[i].teks if i in soal else "(soal dihapus)", "jawaban": v,
             "kunci": soal[i].kunci() if i in soal else None} for i, v in jw.items()]}
    return out


# ---------- Risk Awareness ----------
RA_SKALA = ["Sangat tidak setuju", "Tidak setuju", "Netral", "Setuju", "Sangat setuju"]
RA_CONTOH = [
    ("Kepemimpinan & komitmen", "Atasan saya menunjukkan contoh dalam mempertimbangkan risiko saat mengambil keputusan.", 0),
    ("Kepemimpinan & komitmen", "Manajemen menyampaikan dengan jelas bahwa pengelolaan risiko adalah tanggung jawab semua karyawan.", 0),
    ("Kepemimpinan & komitmen", "Target kerja di unit saya lebih diutamakan daripada pertimbangan risiko.", 1),
    ("Kepemimpinan & komitmen", "Unit saya menyediakan waktu untuk membahas risiko dalam rapat rutin.", 0),
    ("Pemahaman risiko", "Saya memahami risiko utama yang dapat menghambat sasaran unit kerja saya.", 0),
    ("Pemahaman risiko", "Saya mengetahui tingkat risiko yang dapat diterima (selera risiko) perusahaan dalam pekerjaan saya.", 0),
    ("Pemahaman risiko", "Saya memahami perbedaan antara kemungkinan dan dampak suatu risiko.", 0),
    ("Pemahaman risiko", "Saya mengetahui kebijakan dan pedoman manajemen risiko yang berlaku di perusahaan.", 0),
    ("Pelaporan & komunikasi", "Saya merasa aman melaporkan risiko, kesalahan, atau kejadian kerugian tanpa takut disalahkan.", 0),
    ("Pelaporan & komunikasi", "Saya mengetahui saluran untuk melaporkan risiko atau dugaan pelanggaran, termasuk Whistleblowing System.", 0),
    ("Pelaporan & komunikasi", "Saya cenderung diam bila menemukan potensi masalah yang bukan tanggung jawab langsung saya.", 1),
    ("Pelaporan & komunikasi", "Informasi tentang risiko dan kejadian kerugian dibagikan secara terbuka di unit saya.", 0),
    ("Penerapan dalam pekerjaan", "Saya mempertimbangkan risiko sebelum memulai pekerjaan atau kegiatan baru.", 0),
    ("Penerapan dalam pekerjaan", "Saya menjalankan pengendalian yang ditetapkan walaupun membuat pekerjaan lebih lama.", 0),
    ("Penerapan dalam pekerjaan", "Saya ikut memperbarui daftar risiko (risk register) unit kerja saya.", 0),
    ("Penerapan dalam pekerjaan", "Saya kadang melewati prosedur bila sedang dikejar tenggat waktu.", 1),
    ("Akuntabilitas", "Saya mengetahui risiko mana yang menjadi tanggung jawab saya sebagai pemilik risiko atau pelaksana pengendalian.", 0),
    ("Akuntabilitas", "Kinerja pengelolaan risiko menjadi bagian dari penilaian kinerja di unit saya.", 0),
    ("Akuntabilitas", "Tindak lanjut atas risiko yang dilaporkan dipantau sampai selesai.", 0),
    ("Akuntabilitas", "Saya bersedia bertanggung jawab atas dampak keputusan yang saya ambil.", 0),
]


def ra_cfg():
    c = cfg()
    return {"buka": c.get("ra_buka") == "TRUE", "periode": c.get("ra_periode") or kini().strftime("%Y"),
            "mulai": c.get("ra_mulai", ""), "selesai": c.get("ra_selesai", ""),
            "batas_tinggi": bulat(c.get("ra_batas_tinggi")) or 80, "batas_sedang": bulat(c.get("ra_batas_sedang")) or 60}


def ra_terbuka(rc):
    if not rc["buka"]:
        return False
    h = hari_ini()
    return not (rc["mulai"] and h < rc["mulai"]) and not (rc["selesai"] and h > rc["selesai"])


def ra_level(skor, rc):
    return "Tinggi" if skor >= rc["batas_tinggi"] else "Sedang" if skor >= rc["batas_sedang"] else "Rendah"


def ra_seed():
    if RAPernyataan.query.first() or cfg().get("ra_seed") == "TRUE":
        return
    for i, (dim, teks, balik) in enumerate(RA_CONTOH, 1):
        db.session.add(RAPernyataan(id=id_baru("r"), urutan=i, dimensi=dim, teks=teks, terbalik=bool(balik), aktif=True))
    simpan_cfg({"ra_seed": "TRUE"})
    db.session.commit()


def ra_pernyataan(hanya_aktif=False):
    q = RAPernyataan.query
    if hanya_aktif:
        q = q.filter_by(aktif=True)
    return q.order_by(RAPernyataan.urutan, RAPernyataan.id).all()


def ra_status(u):
    rc = ra_cfg()
    h = RAJawaban.query.filter_by(nik=u.nik, periode=rc["periode"]).first()
    return {"buka": ra_terbuka(rc), "periode": rc["periode"], "selesai": rc["selesai"], "hasil": h,
            "dimensi": json_aman(h.dimensi_json) if h else {}}


def ra_mulai(u):
    rc = ra_cfg()
    if not ra_terbuka(rc):
        raise Gagal("Penilaian Risk Awareness sedang tidak dibuka.")
    if RAJawaban.query.filter_by(nik=u.nik, periode=rc["periode"]).first():
        raise Gagal(f"Anda sudah mengisi penilaian periode {rc['periode']}.")
    p = ra_pernyataan(True)
    if not p:
        raise Gagal("Pernyataan penilaian belum disiapkan.")
    k = "ra_mulai_" + u.nik
    if not penanda_ambil(k):
        penanda_simpan(k, time.time(), 6 * 3600)
    db.session.commit()
    return rc, p


def ra_kirim(u, jawaban):
    rc = ra_cfg()
    if not ra_terbuka(rc):
        raise Gagal("Penilaian Risk Awareness sedang tidak dibuka.")
    if RAJawaban.query.filter_by(nik=u.nik, periode=rc["periode"]).first():
        raise Gagal(f"Anda sudah mengisi penilaian periode {rc['periode']}.")
    jw, dim = {}, {}
    for r in ra_pernyataan(True):
        v = bulat(jawaban.get(r.id))
        if not 1 <= v <= 5:
            raise Gagal("Semua pernyataan wajib dijawab.")
        jw[r.id] = v
        dim.setdefault(r.dimensi, []).append(6 - v if r.terbalik else v)
    indeks = (lambda a: round((sum(a) / len(a) - 1) / 4 * 100))
    dim_skor = {k: indeks(v) for k, v in dim.items()}
    skor = indeks([x for v in dim.values() for x in v])
    level = ra_level(skor, rc)
    k = "ra_mulai_" + u.nik
    mulai = angka(penanda_ambil(k))
    detik = min(time.time() - mulai, MAKS_DETIK_TES) if mulai else 0
    penanda_hapus(k)
    db.session.add(RAJawaban(id=id_baru("a"), periode=rc["periode"], nik=u.nik, waktu=sekarang(), detik=round(detik),
                             skor=skor, level=level, dimensi_json=json.dumps(dim_skor), jawaban_json=json.dumps(jw)))
    tambah_jam(u.nik, "tes", "ra:" + rc["periode"], "Penilaian Risk Awareness " + rc["periode"], detik)
    db.session.commit()
    return {"skor": skor, "level": level}


def ra_laporan(periode=None):
    rc = ra_cfg()
    periode = periode or rc["periode"]
    pengguna = {u.nik: u for u in Pengguna.query}
    peserta = [u for u in pengguna.values() if u.aktif and peran(u) == "peserta"]
    semua = RAJawaban.query.all()
    periode_list = sorted({r.periode for r in semua} | {rc["periode"]}, reverse=True)
    hasil = []
    for r in semua:
        if r.periode != periode:
            continue
        p = pengguna.get(r.nik)
        hasil.append({"nik": r.nik, "nama": p.nama if p else "(dihapus)", "unit": p.unit if p else "",
                      "jabatan": p.jabatan if p else "", "tingkat_bod": p.tingkat_bod if p else "", "skor": r.skor, "level": r.level,
                      "dimensi": json_aman(r.dimensi_json), "waktu": r.waktu})
    hasil.sort(key=lambda h: -h["skor"])
    sudah = {h["nik"] for h in hasil}
    dims, unit = {}, {}
    for h in hasil:
        for k, v in h["dimensi"].items():
            dims.setdefault(k, []).append(v)
        unit.setdefault(h["unit"] or "(tanpa unit)", []).append(h["skor"])
    return {
        "cfg": rc, "terbuka": ra_terbuka(rc), "periode": periode, "periode_list": periode_list, "hasil": hasil,
        "belum": [u for u in sorted(peserta, key=lambda x: x.nama) if u.nik not in sudah],
        "jumlah_peserta": len(peserta),
        "rata": round(sum(h["skor"] for h in hasil) / len(hasil)) if hasil else None,
        "dim_rata": {k: round(sum(v) / len(v)) for k, v in dims.items()},
        "unit_rata": sorted(((k, len(v), round(sum(v) / len(v))) for k, v in unit.items()), key=lambda x: -x[1]),
        "level": {lv: sum(1 for h in hasil if h["level"] == lv) for lv in ("Tinggi", "Sedang", "Rendah")},
    }
