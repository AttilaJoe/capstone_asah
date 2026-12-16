from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.responses import error, success

router = APIRouter(tags=["Data master"])


class KontakBody(BaseModel):
    nama: str = Field(min_length=1, max_length=150)
    alamat: str = ""
    no_telepon: str = ""

    @field_validator("nama")
    @classmethod
    def nama_tidak_boleh_kosong(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Nama wajib diisi")
        return value


def _contact(row: dict, pengepul: bool = False) -> dict:
    data = {
        "id": int(row["id"]),
        "nama": row["nama"],
        "alamat": row["alamat"],
        "no_telepon": row["no_telepon"],
    }
    if pengepul:
        data["status"] = row["status"]
    return data


def _list_master(db: Session, table: str, pengepul: bool = False):
    columns = "id, nama, alamat, no_telepon, status" if pengepul else "id, nama, alamat, no_telepon"
    rows = db.execute(text(f"SELECT {columns} FROM {table} ORDER BY nama, id")).mappings().all()
    return [_contact(dict(row), pengepul) for row in rows]


@router.get("/pengepul")
def list_pengepul(_: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    return success("Data pengepul berhasil diambil", _list_master(db, "pengepul", True))



@router.get("/pengepul/{item_id}")
def get_pengepul(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text("SELECT id, nama, alamat, no_telepon, status FROM pengepul WHERE id=:id"),
        {"id": item_id},
    ).mappings().first()
    if not row:
        raise HTTPException(404, detail=error("Pengepul tidak ditemukan", "NOT_FOUND", None))
    return success("Detail pengepul berhasil diambil", _contact(dict(row), True))


@router.post("/pengepul", status_code=status.HTTP_201_CREATED)
def create_pengepul(body: KontakBody, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text("""
            INSERT INTO pengepul (nama, alamat, no_telepon)
            VALUES (:nama, :alamat, :no_telepon)
            RETURNING id, nama, alamat, no_telepon, status
        """),
        {"nama": body.nama.strip(), "alamat": body.alamat, "no_telepon": body.no_telepon},
    ).mappings().one()
    db.commit()
    return success("Pengepul berhasil ditambahkan", _contact(dict(row), True))


@router.put("/pengepul/{item_id}")
def update_pengepul(item_id: int, body: KontakBody, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text("""
            UPDATE pengepul SET nama=:nama, alamat=:alamat, no_telepon=:no_telepon, updated_at=now()
            WHERE id=:id RETURNING id, nama, alamat, no_telepon, status
        """),
        {"id": item_id, "nama": body.nama.strip(), "alamat": body.alamat, "no_telepon": body.no_telepon},
    ).mappings().first()
    if not row:
        db.rollback()
        raise HTTPException(404, detail=error("Pengepul tidak ditemukan", "NOT_FOUND", None))
    db.commit()
    return success("Pengepul berhasil diperbarui", _contact(dict(row), True))


@router.delete("/pengepul/{item_id}")
def delete_pengepul(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        result = db.execute(text("DELETE FROM pengepul WHERE id=:id"), {"id": item_id})
        if result.rowcount == 0:
            db.rollback()
            raise HTTPException(404, detail=error("Pengepul tidak ditemukan", "NOT_FOUND", None))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, detail=error("Pengepul sudah digunakan pada transaksi dan tidak dapat dihapus.", "CONFLICT", None))
    return success("Pengepul berhasil dihapus", None)


@router.get("/pabrik")
def list_pabrik(_: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    return success("Data pabrik berhasil diambil", _list_master(db, "pabrik"))



@router.get("/pabrik/{item_id}")
def get_pabrik(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text("SELECT id, nama, alamat, no_telepon FROM pabrik WHERE id=:id"),
        {"id": item_id},
    ).mappings().first()
    if not row:
        raise HTTPException(404, detail=error("Pabrik tidak ditemukan", "NOT_FOUND", None))
    return success("Detail pabrik berhasil diambil", _contact(dict(row)))


@router.post("/pabrik", status_code=status.HTTP_201_CREATED)
def create_pabrik(body: KontakBody, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text("""
            INSERT INTO pabrik (nama, alamat, no_telepon)
            VALUES (:nama, :alamat, :no_telepon)
            RETURNING id, nama, alamat, no_telepon
        """),
        {"nama": body.nama.strip(), "alamat": body.alamat, "no_telepon": body.no_telepon},
    ).mappings().one()
    db.commit()
    return success("Pabrik berhasil ditambahkan", _contact(dict(row)))


@router.put("/pabrik/{item_id}")
def update_pabrik(item_id: int, body: KontakBody, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = db.execute(
        text("""
            UPDATE pabrik SET nama=:nama, alamat=:alamat, no_telepon=:no_telepon, updated_at=now()
            WHERE id=:id RETURNING id, nama, alamat, no_telepon
        """),
        {"id": item_id, "nama": body.nama.strip(), "alamat": body.alamat, "no_telepon": body.no_telepon},
    ).mappings().first()
    if not row:
        db.rollback()
        raise HTTPException(404, detail=error("Pabrik tidak ditemukan", "NOT_FOUND", None))
    db.commit()
    return success("Pabrik berhasil diperbarui", _contact(dict(row)))


@router.delete("/pabrik/{item_id}")
def delete_pabrik(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        result = db.execute(text("DELETE FROM pabrik WHERE id=:id"), {"id": item_id})
        if result.rowcount == 0:
            db.rollback()
            raise HTTPException(404, detail=error("Pabrik tidak ditemukan", "NOT_FOUND", None))
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, detail=error("Pabrik sudah digunakan pada transaksi dan tidak dapat dihapus.", "CONFLICT", None))
    return success("Pabrik berhasil dihapus", None)
