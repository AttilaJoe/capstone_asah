"""Buat akun aplikasi pertama. Jalankan dari folder backend:
python -m app.scripts.create_user --username admin --full-name "Administrator"
Password diminta secara interaktif dan tidak disimpan dalam argumen terminal.
"""
import argparse
import getpass

from sqlalchemy import text

from app.core.database import SessionLocal
from app.core.security import hash_password


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--username", required=True)
    parser.add_argument("--full-name", required=True)
    args = parser.parse_args()

    password = getpass.getpass("Password akun: ")
    confirm = getpass.getpass("Ulangi password: ")
    if len(password) < 10:
        raise SystemExit("Password minimal 10 karakter.")
    if password != confirm:
        raise SystemExit("Konfirmasi password tidak cocok.")

    with SessionLocal.begin() as db:
        exists = db.execute(
            text("SELECT 1 FROM app.users WHERE username=:username"),
            {"username": args.username.strip()},
        ).first()
        if exists:
            raise SystemExit("Username sudah digunakan.")
        db.execute(
            text("""
                INSERT INTO app.users (username, password_hash, full_name, is_active)
                VALUES (:username, :password_hash, :full_name, true)
            """),
            {
                "username": args.username.strip(),
                "password_hash": hash_password(password),
                "full_name": args.full_name.strip(),
            },
        )
    print("Akun berhasil dibuat.")


if __name__ == "__main__":
    main()
