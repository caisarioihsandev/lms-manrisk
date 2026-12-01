"""Cetak DDL MySQL/MariaDB dari model Flask, tanpa koneksi database."""
from sqlalchemy.dialects.mysql import dialect
from sqlalchemy.schema import CreateIndex, CreateTable

from app import models


def main():
    mysql = dialect()
    print("-- Dibuat oleh python -m database.generate_schema")
    print("-- Pilih database lms_manrisk sebelum menjalankan file ini.")
    print("-- Nilai default Python dan data awal diisi oleh aplikasi.")
    for table in models.db.metadata.sorted_tables:
        ddl = str(CreateTable(table).compile(dialect=mysql)).strip()
        ddl = "\n".join(line.rstrip() for line in ddl.splitlines())
        print(f"\n{ddl} ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_bin;")
        for index in sorted(table.indexes, key=lambda item: item.name):
            print(f"{CreateIndex(index).compile(dialect=mysql)};")


if __name__ == "__main__":
    main()
