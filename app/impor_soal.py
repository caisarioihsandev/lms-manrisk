"""Template dan validasi impor bank soal Excel."""
import io
import zipfile

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.datavalidation import DataValidation

from .keamanan import Gagal

HEADER = ("Pertanyaan", "Pilihan A", "Pilihan B", "Pilihan C", "Pilihan D", "Pilihan E",
          "Kunci Jawaban", "Dipakai di", "Pembahasan")
TAHAP = {"Pre-test & post-test": "keduanya", "Pre-test saja": "pre", "Post-test saja": "post"}
MAKS_BARIS = 1000
MAKS_BYTES = 5 * 1024 * 1024


def template_excel():
    wb = Workbook()
    ws = wb.active
    ws.title = "Soal"
    ws.append(HEADER)
    ws.freeze_panes = "B2"
    for cell, width in zip(ws[1], (45, 28, 28, 28, 28, 28, 18, 26, 45)):
        cell.font = Font(color="FFFFFF", bold=True)
        cell.fill = PatternFill("solid", fgColor="17365D")
        ws.column_dimensions[cell.column_letter].width = width
    for kolom, pilihan in (("G", "A,B,C,D,E"), ("H", ",".join(TAHAP))):
        aturan = DataValidation(type="list", formula1=f'"{pilihan}"', showErrorMessage=True,
                                 errorTitle="Pilihan tidak valid", error="Gunakan pilihan pada daftar.")
        ws.add_data_validation(aturan)
        aturan.add(f"{kolom}2:{kolom}{MAKS_BARIS + 1}")

    petunjuk = wb.create_sheet("Petunjuk")
    petunjuk.column_dimensions["A"].width = 105
    for baris in (
        "Impor Soal Learning Risiko",
        "Isi lembar Soal mulai dari baris 2. Pertahankan judul dan urutan kolom.",
        "Isi semua kolom. Pilihan A–E harus berbeda. Gunakan teks atau angka tanpa rumus.",
        "Kunci Jawaban adalah huruf pilihan yang benar sebelum pilihan diacak oleh LMS.",
        "Gunakan daftar pada kolom Dipakai di. Pembahasan muncul untuk soal yang dikerjakan di post-test.",
        f"Maksimal {MAKS_BARIS} baris soal dan ukuran file 5 MB.",
    ):
        petunjuk.append([baris])
    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)
    return buf


def baca_excel(unggahan):
    if not unggahan or not unggahan.filename.lower().endswith(".xlsx"):
        raise Gagal("Pilih file Excel berformat .xlsx.")
    data = unggahan.read(MAKS_BYTES + 1)
    if len(data) > MAKS_BYTES:
        raise Gagal("Ukuran file Excel maksimal 5 MB.")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as arsip:
            if sum(item.file_size for item in arsip.infolist()) > 32 * 1024 * 1024:
                raise Gagal("Isi file Excel terlalu besar.")
        wb = load_workbook(io.BytesIO(data), read_only=True, keep_links=False)
    except Gagal:
        raise
    except Exception as e:
        raise Gagal("File Excel tidak dapat dibuka. Gunakan template LMS.") from e

    try:
        if "Soal" not in wb.sheetnames:
            raise Gagal("Lembar Soal tidak ditemukan.")
        ws = wb["Soal"]
        ws.reset_dimensions()
        rows = ws.iter_rows(max_col=len(HEADER))
        if tuple(c.value for c in next(rows, ())) != HEADER:
            raise Gagal("Judul atau urutan kolom berbeda dari template LMS.")
        hasil = []
        tahap = {label.casefold(): nilai for label, nilai in TAHAP.items()}
        for nomor, row in enumerate(rows, 2):
            if nomor > MAKS_BARIS + 1:
                raise Gagal(f"Gunakan maksimal {MAKS_BARIS} baris soal.")
            if any(c.data_type in ("f", "e") for c in row):
                raise Gagal(f"Baris {nomor}: gunakan nilai biasa tanpa rumus atau galat Excel.")
            isi = [str(c.value).strip() if c.value is not None else "" for c in row]
            if not any(isi):
                continue
            teks, a, b, c, d, e, kunci, pemakaian, bahas = isi
            if not all(isi):
                raise Gagal(f"Baris {nomor}: semua kolom wajib diisi.")
            if len({o.casefold() for o in (a, b, c, d, e)}) != 5:
                raise Gagal(f"Baris {nomor}: pilihan A–E harus berbeda.")
            kunci = kunci.upper()
            if kunci not in tuple("ABCDE"):
                raise Gagal(f"Baris {nomor}: kunci jawaban harus A, B, C, D, atau E.")
            tes = tahap.get(pemakaian.casefold())
            if tes is None:
                raise Gagal(f"Baris {nomor}: pilih tahap tes sesuai daftar pada template.")
            if any(len(v) > 10000 for v in isi):
                raise Gagal(f"Baris {nomor}: tiap kolom maksimal 10.000 karakter.")
            hasil.append(dict(zip(("teks", "opsi_a", "opsi_b", "opsi_c", "opsi_d", "opsi_e",
                                    "jawaban", "tes", "pembahasan"), (teks, a, b, c, d, e, kunci, tes, bahas))))
        if not hasil:
            raise Gagal("Lembar Soal belum berisi pertanyaan.")
        return hasil
    except Gagal:
        raise
    except Exception as e:
        raise Gagal("Isi lembar Soal tidak dapat dibaca. Gunakan template LMS.") from e
    finally:
        wb.close()
