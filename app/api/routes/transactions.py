from datetime import date
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.responses import error, success

router = APIRouter(tags=["Operasional"])


def _raise(status_code: int, message: str, code: str, details=None):
    raise HTTPException(status_code=status_code, detail=error(message, code, details))


def _number(value) -> float:
    return float(value or 0)


def _rows(db: Session, query: str, params: dict | None = None):
    return [dict(row) for row in db.execute(text(query), params or {}).mappings().all()]


def _one(db: Session, query: str, params: dict | None = None):
    row = db.execute(text(query), params or {}).mappings().first()
    return dict(row) if row else None


def _purchase_detail(db: Session, purchase_id: int):
    p = _one(db, """
        SELECT id, tanggal, tipe_nota, total_berat_gabah, total_pembelian, catatan
        FROM pembelian WHERE id=:id
    """, {"id": purchase_id})
    if not p:
        return None
    p["id"] = int(p["id"])
    p["total_berat_gabah"] = _number(p["total_berat_gabah"])
    p["total_pembelian"] = _number(p["total_pembelian"])
    p["lots"] = _rows(db, """
        SELECT id, pengepul_id, berat_awal AS berat_gabah, harga_per_kg, total_harga
        FROM lots WHERE pembelian_id=:id ORDER BY id
    """, {"id": purchase_id})
    for lot in p["lots"]:
        lot["id"] = int(lot["id"])
        lot["pengepul_id"] = int(lot["pengepul_id"])
        for key in ("berat_gabah", "harga_per_kg", "total_harga"):
            lot[key] = _number(lot[key])
    return p


class PurchaseLine(BaseModel):
    pengepul_id: int
    berat_gabah: float = Field(gt=0)
    harga_per_kg: float = Field(gt=0)


class PurchaseBody(BaseModel):
    tanggal: date
    tipe_nota: Literal["tunggal", "gabungan"]
    pengepul: list[PurchaseLine] = Field(min_length=1)
    catatan: str = ""


class BatchLine(BaseModel):
    lot_id: int
    berat_digunakan: float = Field(gt=0)


class BatchBody(BaseModel):
    tanggal_mulai: date
    lots: list[BatchLine] = Field(min_length=1)
    catatan: str = ""


def _validate_purchase(body: PurchaseBody):
    issues = []
    if body.tanggal > date.today():
        issues.append({"field": "tanggal", "message": "Tanggal tidak boleh di masa depan"})
    if body.tipe_nota == "tunggal" and len(body.pengepul) != 1:
        issues.append({"field": "tipe_nota", "message": "Nota tunggal harus memiliki tepat satu baris pengepul"})
    if body.tipe_nota == "gabungan" and len(body.pengepul) < 2:
        issues.append({"field": "tipe_nota", "message": "Nota gabungan harus memiliki minimal dua baris pengepul"})
    ids = [line.pengepul_id for line in body.pengepul]
    if len(ids) != len(set(ids)):
        issues.append({"field": "pengepul", "message": "Pengepul yang sama tidak boleh dicatat dua kali dalam satu nota"})
    if issues:
        _raise(422, "Data tidak valid", "VALIDATION_ERROR", issues)


def _insert_purchase(db: Session, body: PurchaseBody, user_id: int):
    total_weight = sum(line.berat_gabah for line in body.pengepul)
    total_cost = sum(line.berat_gabah * line.harga_per_kg for line in body.pengepul)
    row = _one(db, """
        INSERT INTO pembelian (tanggal, tipe_nota, total_berat_gabah, total_pembelian, catatan, created_by)
        VALUES (:tanggal, :tipe, :weight, :cost, :catatan, :user_id)
        RETURNING id
    """, {"tanggal": body.tanggal, "tipe": body.tipe_nota, "weight": total_weight,
          "cost": total_cost, "catatan": body.catatan, "user_id": user_id})
    purchase_id = int(row["id"])
    for line in body.pengepul:
        exists = _one(db, "SELECT id FROM pengepul WHERE id=:id AND status='aktif'", {"id": line.pengepul_id})
        if not exists:
            _raise(422, "Data tidak valid", "VALIDATION_ERROR", [
                {"field": "pengepul_id", "message": f"Pengepul dengan ID {line.pengepul_id} tidak ditemukan atau tidak aktif"}
            ])
        line_cost = line.berat_gabah * line.harga_per_kg
        db.execute(text("""
            INSERT INTO lots
              (pembelian_id, pengepul_id, tanggal_masuk, berat_awal, berat_tersedia, harga_per_kg, total_harga)
            VALUES (:purchase_id, :supplier_id, :tanggal, :weight, :weight, :price, :cost)
        """), {"purchase_id": purchase_id, "supplier_id": line.pengepul_id, "tanggal": body.tanggal,
               "weight": line.berat_gabah, "price": line.harga_per_kg, "cost": line_cost})
    return purchase_id


def _batch_detail(db: Session, batch_id: int, kind: str):
    table = "kloter_pengeringan" if kind == "pengeringan" else "kloter_penggilingan"
    join = "kloter_pengeringan_lots" if kind == "pengeringan" else "kloter_penggilingan_lots"
    batch = _one(db, f"""
        SELECT id, tanggal_mulai, status, total_berat_gabah, catatan
        FROM {table} WHERE id=:id
    """, {"id": batch_id})
    if not batch:
        return None
    lines = _rows(db, f"""
        SELECT lot_id, berat_digunakan FROM {join}
        WHERE {table}_id=:id ORDER BY id
    """, {"id": batch_id})
    batch["id"] = int(batch["id"])
    batch["total_berat_gabah"] = _number(batch["total_berat_gabah"])
    batch["lots"] = [{"lot_id": int(x["lot_id"]), "berat_digunakan": _number(x["berat_digunakan"])} for x in lines]
    batch["jumlah_lot"] = len(lines)
    return batch


def _validate_batch_lines(body: BatchBody):
    ids = [line.lot_id for line in body.lots]
    if len(ids) != len(set(ids)):
        _raise(422, "Data tidak valid", "VALIDATION_ERROR", [
            {"field": "lots", "message": "Lot yang sama tidak boleh dipilih lebih dari satu kali"}
        ])
    if body.tanggal_mulai > date.today():
        _raise(422, "Data tidak valid", "VALIDATION_ERROR", [
            {"field": "tanggal_mulai", "message": "Tanggal tidak boleh di masa depan"}
        ])


def _insert_batch(db: Session, body: BatchBody, user_id: int, kind: str):
    table = "kloter_pengeringan" if kind == "pengeringan" else "kloter_penggilingan"
    join = "kloter_pengeringan_lots" if kind == "pengeringan" else "kloter_penggilingan_lots"
    fk = f"{table}_id"
    total = sum(line.berat_digunakan for line in body.lots)
    batch = _one(db, f"""
        INSERT INTO {table} (tanggal_mulai, status, total_berat_gabah, catatan, created_by)
        VALUES (:tanggal, 'berlangsung', :total, :catatan, :user_id)
        RETURNING id
    """, {"tanggal": body.tanggal_mulai, "total": total, "catatan": body.catatan, "user_id": user_id})
    batch_id = int(batch["id"])

    # Ambil row lock seluruh lot dalam urutan ID konsisten untuk menghindari
    # deadlock saat dua kloter memakai beberapa lot yang sama.
    locked_lots = {}
    for lot_id in sorted(line.lot_id for line in body.lots):
        lot = _one(db, "SELECT id, berat_tersedia FROM lots WHERE id=:id FOR UPDATE", {"id": lot_id})
        if lot:
            locked_lots[lot_id] = lot

    for line in body.lots:
        lot = locked_lots.get(line.lot_id)
        if not lot:
            _raise(422, "Data tidak valid", "VALIDATION_ERROR", [
                {"field": "lots", "message": f"Lot {line.lot_id} tidak ditemukan"}
            ])
        if kind == "pengeringan":
            available = _number(lot["berat_tersedia"])
            if line.berat_digunakan > available:
                _raise(422, "Data tidak valid", "VALIDATION_ERROR", [
                    {"field": "lots", "message": f"Berat lot {line.lot_id} melebihi sisa tersedia ({available} kg)"}
                ])
            db.execute(text("UPDATE lots SET berat_tersedia=berat_tersedia-:weight, updated_at=now() WHERE id=:id"),
                       {"weight": line.berat_digunakan, "id": line.lot_id})
        else:
            dried = db.execute(text("""
                SELECT COALESCE(SUM(berat_digunakan),0) FROM kloter_pengeringan_lots WHERE lot_id=:id
            """), {"id": line.lot_id}).scalar_one()
            milled = db.execute(text("""
                SELECT COALESCE(SUM(berat_digunakan),0) FROM kloter_penggilingan_lots WHERE lot_id=:id
            """), {"id": line.lot_id}).scalar_one()
            remaining_dried = _number(dried) - _number(milled)
            if line.berat_digunakan > remaining_dried:
                _raise(422, "Data tidak valid", "VALIDATION_ERROR", [
                    {"field": "lots", "message": f"Lot {line.lot_id} belum memiliki berat kering yang cukup (tersedia {remaining_dried} kg)"}
                ])
        db.execute(text(f"""
            INSERT INTO {join} ({fk}, lot_id, berat_digunakan)
            VALUES (:batch_id, :lot_id, :weight)
        """), {"batch_id": batch_id, "lot_id": line.lot_id, "weight": line.berat_digunakan})
    return batch_id



def _refresh_lot_status(db: Session, lot_ids: list[int]):
    for lot_id in set(lot_ids):
        db.execute(text("""
          UPDATE lots l SET status = CASE
            WHEN l.berat_tersedia = 0
              AND EXISTS (SELECT 1 FROM kloter_penggilingan_lots ml WHERE ml.lot_id=l.id)
              AND NOT EXISTS (
                SELECT 1 FROM kloter_penggilingan_lots ml
                WHERE ml.lot_id=l.id AND NOT EXISTS (
                  SELECT 1 FROM hasil_produksi h WHERE h.kloter_penggilingan_id=ml.kloter_penggilingan_id
                )
              ) THEN 'selesai'
            WHEN EXISTS (SELECT 1 FROM kloter_penggilingan_lots ml WHERE ml.lot_id=l.id) THEN 'penggilingan'
            WHEN EXISTS (SELECT 1 FROM kloter_pengeringan_lots dl WHERE dl.lot_id=l.id) THEN 'pengeringan'
            ELSE 'diterima' END, updated_at=now()
          WHERE l.id=:id
        """), {"id": lot_id})


def _refresh_drying_status(db: Session):
    db.execute(text("""
      UPDATE kloter_pengeringan d SET status = CASE WHEN NOT EXISTS (
        SELECT 1 FROM kloter_pengeringan_lots dl
        WHERE dl.kloter_pengeringan_id=d.id AND
          (SELECT COALESCE(SUM(ml.berat_digunakan),0) FROM kloter_penggilingan_lots ml WHERE ml.lot_id=dl.lot_id)
          < (SELECT COALESCE(SUM(dl2.berat_digunakan),0) FROM kloter_pengeringan_lots dl2 WHERE dl2.lot_id=dl.lot_id)
      ) THEN 'selesai' ELSE 'berlangsung' END, updated_at=now()
    """))


@router.get("/pembelian")
def list_pembelian(_: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _rows(db, """
        SELECT id, tanggal, tipe_nota, total_berat_gabah, total_pembelian
        FROM pembelian ORDER BY tanggal DESC, id DESC
    """)
    for row in rows:
        row["id"] = int(row["id"])
        row["total_berat_gabah"] = _number(row["total_berat_gabah"])
        row["total_pembelian"] = _number(row["total_pembelian"])
    return success("Data pembelian berhasil diambil", rows)


@router.get("/pembelian/{item_id}")
def get_pembelian(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    data = _purchase_detail(db, item_id)
    if not data:
        _raise(404, "Pembelian tidak ditemukan", "NOT_FOUND", None)
    return success("Detail pembelian berhasil diambil", data)


@router.post("/pembelian", status_code=status.HTTP_201_CREATED)
def create_pembelian(body: PurchaseBody, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_purchase(body)
    try:
        item_id = _insert_purchase(db, body, int(user["id"]))
        db.commit()
    except Exception:
        db.rollback()
        raise
    return success("Pembelian berhasil dicatat", _purchase_detail(db, item_id))


@router.put("/pembelian/{item_id}")
def update_pembelian(item_id: int, body: PurchaseBody, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    _validate_purchase(body)
    try:
        old = _one(db, "SELECT id FROM pembelian WHERE id=:id FOR UPDATE", {"id": item_id})
        if not old:
            _raise(404, "Pembelian tidak ditemukan", "NOT_FOUND", None)
        used = db.execute(text("""
            SELECT EXISTS (
              SELECT 1 FROM kloter_pengeringan_lots d
              JOIN lots l ON l.id=d.lot_id WHERE l.pembelian_id=:id
            )
        """), {"id": item_id}).scalar_one()
        if used:
            _raise(409, "Pembelian tidak dapat diubah", "CONFLICT", [
                {"field": "id", "message": "Lot dari nota ini sudah masuk proses pengeringan"}
            ])
        db.execute(text("DELETE FROM lots WHERE pembelian_id=:id"), {"id": item_id})
        db.execute(text("""
            UPDATE pembelian SET tanggal=:tanggal, tipe_nota=:tipe, total_berat_gabah=:weight,
              total_pembelian=:cost, catatan=:catatan, updated_at=now()
            WHERE id=:id
        """), {"id": item_id, "tanggal": body.tanggal, "tipe": body.tipe_nota,
               "weight": sum(x.berat_gabah for x in body.pengepul),
               "cost": sum(x.berat_gabah*x.harga_per_kg for x in body.pengepul), "catatan": body.catatan})
        for line in body.pengepul:
            exists = _one(db, "SELECT id FROM pengepul WHERE id=:id AND status='aktif'", {"id": line.pengepul_id})
            if not exists:
                _raise(422, "Data tidak valid", "VALIDATION_ERROR", [{"field":"pengepul","message":"Pengepul tidak ditemukan atau tidak aktif"}])
            db.execute(text("""
                INSERT INTO lots (pembelian_id, pengepul_id, tanggal_masuk, berat_awal, berat_tersedia, harga_per_kg, total_harga)
                VALUES (:pid,:sid,:tanggal,:weight,:weight,:price,:cost)
            """), {"pid":item_id,"sid":line.pengepul_id,"tanggal":body.tanggal,"weight":line.berat_gabah,
                   "price":line.harga_per_kg,"cost":line.berat_gabah*line.harga_per_kg})
        db.commit()
    except Exception:
        db.rollback()
        raise
    return success("Pembelian berhasil diperbarui", _purchase_detail(db, item_id))


@router.delete("/pembelian/{item_id}")
def delete_pembelian(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        exists = _one(db, "SELECT id FROM pembelian WHERE id=:id FOR UPDATE", {"id":item_id})
        if not exists:
            _raise(404, "Pembelian tidak ditemukan", "NOT_FOUND", None)
        used = db.execute(text("""
            SELECT EXISTS (SELECT 1 FROM kloter_pengeringan_lots d JOIN lots l ON l.id=d.lot_id WHERE l.pembelian_id=:id)
        """), {"id":item_id}).scalar_one()
        if used:
            _raise(409, "Pembelian tidak dapat dihapus", "CONFLICT", None)
        db.execute(text("DELETE FROM lots WHERE pembelian_id=:id"), {"id":item_id})
        db.execute(text("DELETE FROM pembelian WHERE id=:id"), {"id":item_id})
        db.commit()
    except Exception:
        db.rollback()
        raise
    return success("Pembelian berhasil dihapus", None)


@router.get("/lot")
def list_lot(_: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _rows(db, """
        SELECT id, pembelian_id, pengepul_id, tanggal_masuk, berat_awal, berat_tersedia, status
        FROM lots ORDER BY tanggal_masuk DESC, id DESC
    """)
    for row in rows:
        row["id"] = int(row["id"]); row["pembelian_id"] = int(row["pembelian_id"]); row["pengepul_id"] = int(row["pengepul_id"])
        for key in ("berat_awal", "berat_tersedia"): row[key] = _number(row[key])
    return success("Data lot berhasil diambil", rows)


def _lot_history(db: Session, lot_id: int):
    purchase = _one(db, "SELECT tanggal_masuk,status FROM lots WHERE id=:id", {"id":lot_id})
    if not purchase:
        return None
    history = [{"status":"diterima","tanggal":str(purchase["tanggal_masuk"])}]
    drying = _rows(db, """
        SELECT DISTINCT d.tanggal_mulai FROM kloter_pengeringan d
        JOIN kloter_pengeringan_lots x ON x.kloter_pengeringan_id=d.id
        WHERE x.lot_id=:id ORDER BY d.tanggal_mulai
    """, {"id":lot_id})
    milling = _rows(db, """
        SELECT DISTINCT m.tanggal_mulai FROM kloter_penggilingan m
        JOIN kloter_penggilingan_lots x ON x.kloter_penggilingan_id=m.id
        WHERE x.lot_id=:id ORDER BY m.tanggal_mulai
    """, {"id":lot_id})
    for row in drying: history.append({"status":"pengeringan","tanggal":str(row["tanggal_mulai"])})
    for row in milling: history.append({"status":"penggilingan","tanggal":str(row["tanggal_mulai"])})
    completed = _one(db, """
        SELECT h.tanggal_produksi FROM hasil_produksi h
        JOIN kloter_penggilingan_lots x ON x.kloter_penggilingan_id=h.kloter_penggilingan_id
        WHERE x.lot_id=:id ORDER BY h.tanggal_produksi DESC LIMIT 1
    """, {"id":lot_id})
    if completed and purchase["status"] == "selesai":
        history.append({"status":"selesai","tanggal":str(completed["tanggal_produksi"])})
    return history


@router.get("/lot/{item_id}")
def get_lot(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    row = _one(db, """
        SELECT id,pembelian_id,pengepul_id,tanggal_masuk,berat_awal,berat_tersedia,status
        FROM lots WHERE id=:id
    """, {"id":item_id})
    if not row: _raise(404,"Lot tidak ditemukan","NOT_FOUND",None)
    for key in ("id","pembelian_id","pengepul_id"): row[key]=int(row[key])
    for key in ("berat_awal","berat_tersedia"): row[key]=_number(row[key])
    row["riwayat"] = _lot_history(db,item_id)
    return success("Detail lot berhasil diambil",row)


@router.get("/riwayat/lot/{item_id}")
def get_riwayat_lot(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    history = _lot_history(db,item_id)
    if history is None: _raise(404,"Lot tidak ditemukan","NOT_FOUND",None)
    return success("Riwayat lot berhasil diambil",{"lot_id":item_id,"riwayat":history})


@router.get("/kloter-pengeringan")
def list_pengeringan(_: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _rows(db, """
        SELECT d.id,d.tanggal_mulai,d.status,d.total_berat_gabah,
          (SELECT COUNT(*) FROM kloter_pengeringan_lots x WHERE x.kloter_pengeringan_id=d.id) AS jumlah_lot
        FROM kloter_pengeringan d ORDER BY d.tanggal_mulai DESC,d.id DESC
    """)
    for row in rows:
        row["id"]=int(row["id"]); row["total_berat_gabah"]=_number(row["total_berat_gabah"]); row["jumlah_lot"]=int(row["jumlah_lot"])
    return success("Data kloter pengeringan berhasil diambil",rows)


@router.get("/kloter-pengeringan/{item_id}")
def get_pengeringan(item_id:int, _:dict=Depends(get_current_user), db:Session=Depends(get_db)):
    data=_batch_detail(db,item_id,"pengeringan")
    if not data: _raise(404,"Kloter pengeringan tidak ditemukan","NOT_FOUND",None)
    return success("Detail kloter pengeringan berhasil diambil",data)


@router.post("/kloter-pengeringan",status_code=201)
def create_pengeringan(body:BatchBody,user:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    _validate_batch_lines(body)
    try:
        item_id=_insert_batch(db,body,int(user["id"]),"pengeringan")
        _refresh_lot_status(db, [x.lot_id for x in body.lots])
        _refresh_drying_status(db)
        db.commit()
    except Exception:
        db.rollback(); raise
    return success("Kloter pengeringan berhasil dibuat",_batch_detail(db,item_id,"pengeringan"))


@router.put("/kloter-pengeringan/{item_id}")
def update_pengeringan(item_id:int,body:BatchBody, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    _validate_batch_lines(body)
    try:
        batch_lock=_one(db,"SELECT id FROM kloter_pengeringan WHERE id=:id FOR UPDATE",{"id":item_id})
        if not batch_lock: _raise(404,"Kloter pengeringan tidak ditemukan","NOT_FOUND",None)
        current=_batch_detail(db,item_id,"pengeringan")
        lot_ids=sorted({x["lot_id"] for x in current["lots"]} | {x.lot_id for x in body.lots})
        for lot_id in lot_ids:
            if not _one(db,"SELECT id FROM lots WHERE id=:id FOR UPDATE",{"id":lot_id}):
                _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"lots","message":f"Lot {lot_id} tidak ditemukan"}])
        used=db.execute(text("""
          SELECT EXISTS(SELECT 1 FROM kloter_penggilingan_lots x
          JOIN kloter_pengeringan_lots d ON d.lot_id=x.lot_id
          WHERE d.kloter_pengeringan_id=:id)
        """),{"id":item_id}).scalar_one()
        if used: _raise(409,"Kloter tidak dapat diubah","CONFLICT",None)
        for line in current["lots"]:
            db.execute(text("UPDATE lots SET berat_tersedia=berat_tersedia+:w,updated_at=now() WHERE id=:id"),
                       {"w":line["berat_digunakan"],"id":line["lot_id"]})
        for line in body.lots:
            lot=_one(db,"SELECT id,berat_tersedia FROM lots WHERE id=:id FOR UPDATE",{"id":line.lot_id})
            if not lot or line.berat_digunakan>_number(lot["berat_tersedia"]):
                _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"lots","message":f"Berat lot {line.lot_id} melebihi sisa tersedia"}])
        db.execute(text("DELETE FROM kloter_pengeringan_lots WHERE kloter_pengeringan_id=:id"),{"id":item_id})
        db.execute(text("""
          UPDATE kloter_pengeringan SET tanggal_mulai=:tanggal,total_berat_gabah=:total,catatan=:catatan,updated_at=now()
          WHERE id=:id
        """),{"id":item_id,"tanggal":body.tanggal_mulai,"total":sum(x.berat_digunakan for x in body.lots),"catatan":body.catatan})
        for line in body.lots:
            db.execute(text("INSERT INTO kloter_pengeringan_lots(kloter_pengeringan_id,lot_id,berat_digunakan) VALUES(:bid,:lid,:w)"),
                       {"bid":item_id,"lid":line.lot_id,"w":line.berat_digunakan})
            db.execute(text("UPDATE lots SET berat_tersedia=berat_tersedia-:w,updated_at=now() WHERE id=:id"),
                       {"w":line.berat_digunakan,"id":line.lot_id})
        _refresh_lot_status(db, [x["lot_id"] for x in current["lots"]] + [x.lot_id for x in body.lots])
        _refresh_drying_status(db)
        db.commit()
    except Exception:
        db.rollback(); raise
    return success("Kloter pengeringan berhasil diperbarui",_batch_detail(db,item_id,"pengeringan"))


@router.delete("/kloter-pengeringan/{item_id}")
def delete_pengeringan(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        batch_lock=_one(db,"SELECT id FROM kloter_pengeringan WHERE id=:id FOR UPDATE",{"id":item_id})
        if not batch_lock: _raise(404,"Kloter pengeringan tidak ditemukan","NOT_FOUND",None)
        current=_batch_detail(db,item_id,"pengeringan")
        for lot_id in sorted(x["lot_id"] for x in current["lots"]):
            db.execute(text("SELECT id FROM lots WHERE id=:id FOR UPDATE"),{"id":lot_id})
        used=db.execute(text("""
          SELECT EXISTS(SELECT 1 FROM kloter_penggilingan_lots x
          JOIN kloter_pengeringan_lots d ON d.lot_id=x.lot_id
          WHERE d.kloter_pengeringan_id=:id)
        """),{"id":item_id}).scalar_one()
        if used: _raise(409,"Kloter pengeringan tidak dapat dihapus karena lot sudah digiling","CONFLICT",None)
        for line in current["lots"]:
            db.execute(text("UPDATE lots SET berat_tersedia=berat_tersedia+:w,updated_at=now() WHERE id=:id"),
                       {"w":line["berat_digunakan"],"id":line["lot_id"]})
        db.execute(text("DELETE FROM kloter_pengeringan_lots WHERE kloter_pengeringan_id=:id"),{"id":item_id})
        db.execute(text("DELETE FROM kloter_pengeringan WHERE id=:id"),{"id":item_id})
        _refresh_lot_status(db, [x["lot_id"] for x in current["lots"]])
        _refresh_drying_status(db)
        db.commit()
    except Exception:
        db.rollback(); raise
    return success("Kloter pengeringan berhasil dihapus",None)


@router.get("/kloter-penggilingan")
def list_penggilingan(_:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=_rows(db,"""
      SELECT m.id,m.tanggal_mulai,m.status,m.total_berat_gabah,
       (SELECT COUNT(*) FROM kloter_penggilingan_lots x WHERE x.kloter_penggilingan_id=m.id) AS jumlah_lot
      FROM kloter_penggilingan m ORDER BY m.tanggal_mulai DESC,m.id DESC
    """)
    for row in rows:
        row["id"]=int(row["id"]);row["total_berat_gabah"]=_number(row["total_berat_gabah"]);row["jumlah_lot"]=int(row["jumlah_lot"])
    return success("Data kloter penggilingan berhasil diambil",rows)


@router.get("/kloter-penggilingan/{item_id}")
def get_penggilingan(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    data=_batch_detail(db,item_id,"penggilingan")
    if not data:_raise(404,"Kloter penggilingan tidak ditemukan","NOT_FOUND",None)
    return success("Detail kloter penggilingan berhasil diambil",data)


@router.post("/kloter-penggilingan",status_code=201)
def create_penggilingan(body:BatchBody,user:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    _validate_batch_lines(body)
    try:
        item_id=_insert_batch(db,body,int(user["id"]),"penggilingan")
        _refresh_lot_status(db, [x.lot_id for x in body.lots])
        db.execute(text("""
          UPDATE kloter_pengeringan d SET status='selesai',updated_at=now()
          WHERE NOT EXISTS (
            SELECT 1 FROM kloter_pengeringan_lots dl
            WHERE dl.kloter_pengeringan_id=d.id
            AND NOT EXISTS (
              SELECT 1 FROM kloter_penggilingan_lots ml
              WHERE ml.lot_id=dl.lot_id
              GROUP BY ml.lot_id
              HAVING SUM(ml.berat_digunakan) >= (
                SELECT SUM(dl2.berat_digunakan) FROM kloter_pengeringan_lots dl2 WHERE dl2.lot_id=dl.lot_id
              )
            )
          )
        """))
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Kloter penggilingan berhasil dibuat",_batch_detail(db,item_id,"penggilingan"))


@router.put("/kloter-penggilingan/{item_id}")
def update_penggilingan(item_id:int,body:BatchBody, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    _validate_batch_lines(body)
    try:
        # Serialisasikan perubahan kloter dengan pencatatan hasil produksi,
        # yang juga mengunci baris kloter ini sebelum membuat hasil.
        batch_lock=_one(db,"SELECT id FROM kloter_penggilingan WHERE id=:id FOR UPDATE",{"id":item_id})
        if not batch_lock:_raise(404,"Kloter penggilingan tidak ditemukan","NOT_FOUND",None)
        current=_batch_detail(db,item_id,"penggilingan")
        if _one(db,"SELECT id FROM hasil_produksi WHERE kloter_penggilingan_id=:id",{"id":item_id}):
            _raise(409,"Kloter sudah memiliki hasil produksi","CONFLICT",None)
        # Kunci semua lot lama dan baru dalam urutan konsisten agar alokasi
        # gabah kering tidak dipakai bersamaan oleh transaksi lain.
        lot_ids=sorted({int(x["lot_id"]) for x in current["lots"]} | {line.lot_id for line in body.lots})
        for lot_id in lot_ids:
            if not _one(db,"SELECT id FROM lots WHERE id=:id FOR UPDATE",{"id":lot_id}):
                _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"lots","message":f"Lot {lot_id} tidak ditemukan"}])
        db.execute(text("DELETE FROM kloter_penggilingan_lots WHERE kloter_penggilingan_id=:id"),{"id":item_id})
        for line in body.lots:
            dried=_number(db.execute(text("SELECT COALESCE(SUM(berat_digunakan),0) FROM kloter_pengeringan_lots WHERE lot_id=:id"),{"id":line.lot_id}).scalar_one())
            milled=_number(db.execute(text("SELECT COALESCE(SUM(berat_digunakan),0) FROM kloter_penggilingan_lots WHERE lot_id=:id"),{"id":line.lot_id}).scalar_one())
            if line.berat_digunakan>dried-milled:
                _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"lots","message":f"Berat lot {line.lot_id} melebihi gabah kering yang tersedia"}])
            db.execute(text("INSERT INTO kloter_penggilingan_lots(kloter_penggilingan_id,lot_id,berat_digunakan) VALUES(:bid,:lid,:w)"),
                       {"bid":item_id,"lid":line.lot_id,"w":line.berat_digunakan})
        db.execute(text("""
          UPDATE kloter_penggilingan SET tanggal_mulai=:tanggal,total_berat_gabah=:total,catatan=:catatan,updated_at=now()
          WHERE id=:id
        """),{"id":item_id,"tanggal":body.tanggal_mulai,"total":sum(x.berat_digunakan for x in body.lots),"catatan":body.catatan})
        _refresh_lot_status(db, [x["lot_id"] for x in current["lots"]] + [x.lot_id for x in body.lots])
        _refresh_drying_status(db)
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Kloter penggilingan berhasil diperbarui",_batch_detail(db,item_id,"penggilingan"))


@router.delete("/kloter-penggilingan/{item_id}")
def delete_penggilingan(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        # Kunci baris kloter yang sama dengan endpoint pencatatan hasil produksi
        # supaya penghapusan tidak berlomba dengan pembuatan hasil produksi.
        batch_lock=_one(db,"SELECT id FROM kloter_penggilingan WHERE id=:id FOR UPDATE",{"id":item_id})
        if not batch_lock:
            _raise(404,"Kloter penggilingan tidak ditemukan","NOT_FOUND",None)
        current=_batch_detail(db,item_id,"penggilingan")
        for lot_id in sorted(x["lot_id"] for x in current["lots"]):
            db.execute(text("SELECT id FROM lots WHERE id=:id FOR UPDATE"),{"id":lot_id})
        if _one(db,"SELECT id FROM hasil_produksi WHERE kloter_penggilingan_id=:id",{"id":item_id}):
            _raise(409,"Kloter sudah memiliki hasil produksi. Hapus hasilnya terlebih dahulu.","CONFLICT",None)
        db.execute(text("DELETE FROM kloter_penggilingan_lots WHERE kloter_penggilingan_id=:id"),{"id":item_id})
        db.execute(text("DELETE FROM kloter_penggilingan WHERE id=:id"),{"id":item_id})
        _refresh_lot_status(db, [x["lot_id"] for x in current["lots"]])
        _refresh_drying_status(db)
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Kloter penggilingan berhasil dihapus",None)
