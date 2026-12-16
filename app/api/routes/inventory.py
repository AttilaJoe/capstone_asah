from datetime import date
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.responses import error, success

router = APIRouter(tags=["Produksi dan persediaan"])
_STOCK_LOCK_ID = 728194631


def _raise(code_status: int, message: str, code: str, details=None):
    raise HTTPException(status_code=code_status, detail=error(message, code, details))


def _num(value) -> float:
    return float(value or 0)


def _one(db: Session, sql: str, params: dict | None = None):
    row = db.execute(text(sql), params or {}).mappings().first()
    return dict(row) if row else None


def _rows(db: Session, sql: str, params: dict | None = None):
    return [dict(x) for x in db.execute(text(sql), params or {}).mappings().all()]


def _stock(db: Session) -> float:
    produced = db.execute(text("SELECT COALESCE(SUM(berat_beras),0) FROM hasil_produksi")).scalar_one()
    sold = db.execute(text("SELECT COALESCE(SUM(berat_beras),0) FROM penjualan")).scalar_one()
    return _num(produced) - _num(sold)


def _lock_stock(db: Session):
    # Semua operasi yang mengubah stok mengambil lock transaksi yang sama agar dua penjualan
    # bersamaan tidak sama-sama lolos dari pemeriksaan stok.
    db.execute(text("SELECT pg_advisory_xact_lock(:lock_id)"), {"lock_id": _STOCK_LOCK_ID})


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


class ProductionBody(BaseModel):
    kloter_penggilingan_id: int
    tanggal_produksi: date
    berat_beras: float = Field(gt=0)
    catatan: str = ""


class SaleBody(BaseModel):
    tanggal: date
    pabrik_id: int
    berat_beras: float = Field(gt=0)
    harga_per_kg: float = Field(gt=0)
    catatan: str = ""


def _production(db: Session, item_id: int):
    row = _one(db, """
      SELECT id,kloter_penggilingan_id,tanggal_produksi,berat_beras,catatan
      FROM hasil_produksi WHERE id=:id
    """, {"id": item_id})
    if row:
        for key in ("id", "kloter_penggilingan_id"): row[key] = int(row[key])
        row["berat_beras"] = _num(row["berat_beras"])
    return row


def _sale(db: Session, item_id: int):
    row = _one(db, """
      SELECT id,tanggal,pabrik_id,berat_beras,harga_per_kg,total_penjualan,catatan
      FROM penjualan WHERE id=:id
    """, {"id": item_id})
    if row:
        row["id"] = int(row["id"]); row["pabrik_id"] = int(row["pabrik_id"])
        for key in ("berat_beras","harga_per_kg","total_penjualan"): row[key] = _num(row[key])
    return row


@router.get("/hasil-produksi")
def list_production(_: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    rows = _rows(db, """
      SELECT id,kloter_penggilingan_id,tanggal_produksi,berat_beras,catatan
      FROM hasil_produksi ORDER BY tanggal_produksi DESC,id DESC
    """)
    for row in rows:
        row["id"] = int(row["id"]); row["kloter_penggilingan_id"] = int(row["kloter_penggilingan_id"])
        row["berat_beras"] = _num(row["berat_beras"])
    return success("Data hasil produksi berhasil diambil", rows)


@router.get("/hasil-produksi/{item_id}")
def get_production(item_id: int, _: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    result = _production(db, item_id)
    if not result:
        _raise(404, "Hasil produksi tidak ditemukan", "NOT_FOUND", None)
    return success("Detail hasil produksi berhasil diambil", result)


@router.post("/hasil-produksi", status_code=201)
def create_production(body: ProductionBody, user: dict = Depends(get_current_user), db: Session = Depends(get_db)):
    try:
        _lock_stock(db)
        batch = _one(db, "SELECT id,tanggal_mulai,total_berat_gabah FROM kloter_penggilingan WHERE id=:id FOR UPDATE",
                     {"id": body.kloter_penggilingan_id})
        if not batch: _raise(422, "Data tidak valid", "VALIDATION_ERROR", [{"field":"kloter_penggilingan_id","message":"Kloter penggilingan tidak ditemukan"}])
        if _one(db, "SELECT id FROM hasil_produksi WHERE kloter_penggilingan_id=:id", {"id":body.kloter_penggilingan_id}):
            _raise(409, "Hasil kloter ini sudah pernah dicatat", "CONFLICT", None)
        issues=[]
        if body.tanggal_produksi < batch["tanggal_mulai"]:
            issues.append({"field":"tanggal_produksi","message":"Tanggal tidak boleh sebelum penggilingan dimulai"})
        if body.tanggal_produksi > date.today():
            issues.append({"field":"tanggal_produksi","message":"Tanggal tidak boleh di masa depan"})
        if body.berat_beras > _num(batch["total_berat_gabah"]):
            issues.append({"field":"berat_beras","message":"Berat beras tidak boleh melebihi berat gabah yang digiling"})
        if issues: _raise(422,"Data tidak valid","VALIDATION_ERROR",issues)
        row = _one(db, """
          INSERT INTO hasil_produksi (kloter_penggilingan_id,tanggal_produksi,berat_beras,catatan,created_by)
          VALUES (:batch_id,:tanggal,:weight,:catatan,:user_id)
          RETURNING id
        """, {"batch_id":body.kloter_penggilingan_id,"tanggal":body.tanggal_produksi,
              "weight":body.berat_beras,"catatan":body.catatan,"user_id":int(user["id"])})
        production_id=int(row["id"])
        db.execute(text("UPDATE kloter_penggilingan SET status='selesai',updated_at=now() WHERE id=:id"),
                   {"id":body.kloter_penggilingan_id})
        db.execute(text("""
          INSERT INTO mutasi_stok(jenis_mutasi,sumber,referensi_id,jumlah,tanggal)
          VALUES('masuk','hasil_produksi',:ref,:jumlah,:tanggal)
        """), {"ref":production_id,"jumlah":body.berat_beras,"tanggal":body.tanggal_produksi})
        batch_lots=_rows(db,"SELECT lot_id FROM kloter_penggilingan_lots WHERE kloter_penggilingan_id=:id",
                         {"id":body.kloter_penggilingan_id})
        _refresh_lot_status(db,[int(x["lot_id"]) for x in batch_lots])
        db.commit()
    except Exception:
        db.rollback(); raise
    result=_production(db,production_id)
    result["stok_bertambah"]=result["berat_beras"]
    return success("Hasil produksi berhasil dicatat",result)


@router.put("/hasil-produksi/{item_id}")
def update_production(item_id:int,body:ProductionBody, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        _lock_stock(db)
        old=_one(db,"SELECT * FROM hasil_produksi WHERE id=:id FOR UPDATE",{"id":item_id})
        if not old:_raise(404,"Hasil produksi tidak ditemukan","NOT_FOUND",None)
        if int(old["kloter_penggilingan_id"]) != body.kloter_penggilingan_id:
            _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"kloter_penggilingan_id","message":"Hasil produksi tidak dapat dipindahkan ke kloter lain"}])
        batch=_one(db,"SELECT tanggal_mulai,total_berat_gabah FROM kloter_penggilingan WHERE id=:id",
                   {"id":body.kloter_penggilingan_id})
        issues=[]
        if body.tanggal_produksi < batch["tanggal_mulai"]: issues.append({"field":"tanggal_produksi","message":"Tanggal tidak boleh sebelum penggilingan dimulai"})
        if body.tanggal_produksi > date.today(): issues.append({"field":"tanggal_produksi","message":"Tanggal tidak boleh di masa depan"})
        if body.berat_beras > _num(batch["total_berat_gabah"]): issues.append({"field":"berat_beras","message":"Berat beras tidak boleh melebihi berat gabah yang digiling"})
        if issues:_raise(422,"Data tidak valid","VALIDATION_ERROR",issues)
        available=_stock(db)+_num(old["berat_beras"])
        if body.berat_beras>available:
            _raise(409,"Stok beras tidak mencukupi","INSUFFICIENT_STOCK",{"requested":body.berat_beras,"available":available})
        db.execute(text("""
          UPDATE hasil_produksi SET tanggal_produksi=:tanggal,berat_beras=:weight,catatan=:catatan,updated_at=now()
          WHERE id=:id
        """),{"id":item_id,"tanggal":body.tanggal_produksi,"weight":body.berat_beras,"catatan":body.catatan})
        db.execute(text("""
          UPDATE mutasi_stok SET jumlah=:weight,tanggal=:tanggal
          WHERE sumber='hasil_produksi' AND referensi_id=:id
        """),{"id":item_id,"weight":body.berat_beras,"tanggal":body.tanggal_produksi})
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Hasil produksi berhasil diperbarui",_production(db,item_id))


@router.delete("/hasil-produksi/{item_id}")
def delete_production(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        _lock_stock(db)
        old=_one(db,"SELECT * FROM hasil_produksi WHERE id=:id FOR UPDATE",{"id":item_id})
        if not old:_raise(404,"Hasil produksi tidak ditemukan","NOT_FOUND",None)
        if _stock(db)-_num(old["berat_beras"]) < 0:
            _raise(409,"Hasil produksi tidak dapat dihapus karena sebagian beras sudah terjual","CONFLICT",None)
        batch_id=int(old["kloter_penggilingan_id"])
        lot_rows=_rows(db,"SELECT lot_id FROM kloter_penggilingan_lots WHERE kloter_penggilingan_id=:id",{"id":batch_id})
        db.execute(text("DELETE FROM mutasi_stok WHERE sumber='hasil_produksi' AND referensi_id=:id"),{"id":item_id})
        db.execute(text("DELETE FROM hasil_produksi WHERE id=:id"),{"id":item_id})
        db.execute(text("UPDATE kloter_penggilingan SET status='berlangsung',updated_at=now() WHERE id=:id"),{"id":batch_id})
        _refresh_lot_status(db,[int(x["lot_id"]) for x in lot_rows])
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Hasil produksi berhasil dihapus",None)


@router.get("/stok")
def get_stock(_:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    return success("Data stok berhasil diambil",{"produk":"Beras","satuan":"kg","stok_tersedia":_stock(db)})


@router.get("/stok/mutasi")
def list_stock_movements(_:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=_rows(db,"""
      SELECT id,jenis_mutasi,sumber,referensi_id,jumlah,tanggal
      FROM mutasi_stok ORDER BY tanggal DESC,id DESC
    """)
    for row in rows:
        row["id"]=int(row["id"]);row["referensi_id"]=int(row["referensi_id"]);row["jumlah"]=_num(row["jumlah"])
    return success("Riwayat mutasi berhasil diambil",rows)


@router.get("/penjualan")
def list_sales(_:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=_rows(db,"""
      SELECT id,tanggal,pabrik_id,berat_beras,harga_per_kg,total_penjualan
      FROM penjualan ORDER BY tanggal DESC,id DESC
    """)
    for row in rows:
        row["id"]=int(row["id"]);row["pabrik_id"]=int(row["pabrik_id"])
        for key in ("berat_beras","harga_per_kg","total_penjualan"):row[key]=_num(row[key])
    return success("Data penjualan berhasil diambil",rows)


@router.get("/penjualan/{item_id}")
def get_sale(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    data=_sale(db,item_id)
    if not data:_raise(404,"Penjualan tidak ditemukan","NOT_FOUND",None)
    return success("Detail penjualan berhasil diambil",data)


@router.post("/penjualan",status_code=201)
def create_sale(body:SaleBody,user:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        _lock_stock(db)
        if body.tanggal>date.today():_raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"tanggal","message":"Tanggal tidak boleh di masa depan"}])
        if not _one(db,"SELECT id FROM pabrik WHERE id=:id",{"id":body.pabrik_id}):
            _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"pabrik_id","message":"Pabrik tidak ditemukan"}])
        available=_stock(db)
        if body.berat_beras>available:
            _raise(409,"Stok beras tidak mencukupi","INSUFFICIENT_STOCK",{"requested":body.berat_beras,"available":available})
        total=body.berat_beras*body.harga_per_kg
        row=_one(db,"""
          INSERT INTO penjualan(tanggal,pabrik_id,berat_beras,harga_per_kg,total_penjualan,catatan,created_by)
          VALUES(:tanggal,:pabrik,:weight,:price,:total,:catatan,:user_id) RETURNING id
        """,{"tanggal":body.tanggal,"pabrik":body.pabrik_id,"weight":body.berat_beras,"price":body.harga_per_kg,
             "total":total,"catatan":body.catatan,"user_id":int(user["id"])})
        sale_id=int(row["id"])
        db.execute(text("""
          INSERT INTO mutasi_stok(jenis_mutasi,sumber,referensi_id,jumlah,tanggal)
          VALUES('keluar','penjualan',:ref,:jumlah,:tanggal)
        """),{"ref":sale_id,"jumlah":body.berat_beras,"tanggal":body.tanggal})
        db.commit()
    except Exception:
        db.rollback();raise
    result=_sale(db,sale_id)
    result["stok_tersisa"]=_stock(db)
    return success("Penjualan berhasil dicatat",result)


@router.put("/penjualan/{item_id}")
def update_sale(item_id:int,body:SaleBody, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        _lock_stock(db)
        old=_one(db,"SELECT * FROM penjualan WHERE id=:id FOR UPDATE",{"id":item_id})
        if not old:_raise(404,"Penjualan tidak ditemukan","NOT_FOUND",None)
        if body.tanggal>date.today():_raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"tanggal","message":"Tanggal tidak boleh di masa depan"}])
        if not _one(db,"SELECT id FROM pabrik WHERE id=:id",{"id":body.pabrik_id}):
            _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"pabrik_id","message":"Pabrik tidak ditemukan"}])
        available=_stock(db)+_num(old["berat_beras"])
        if body.berat_beras>available:
            _raise(409,"Stok beras tidak mencukupi","INSUFFICIENT_STOCK",{"requested":body.berat_beras,"available":available})
        db.execute(text("""
          UPDATE penjualan SET tanggal=:tanggal,pabrik_id=:pabrik,berat_beras=:weight,harga_per_kg=:price,
            total_penjualan=:total,catatan=:catatan,updated_at=now() WHERE id=:id
        """),{"id":item_id,"tanggal":body.tanggal,"pabrik":body.pabrik_id,"weight":body.berat_beras,
             "price":body.harga_per_kg,"total":body.berat_beras*body.harga_per_kg,"catatan":body.catatan})
        db.execute(text("""
          UPDATE mutasi_stok SET jumlah=:weight,tanggal=:tanggal
          WHERE sumber='penjualan' AND referensi_id=:id
        """),{"id":item_id,"weight":body.berat_beras,"tanggal":body.tanggal})
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Penjualan berhasil diperbarui",_sale(db,item_id))


@router.delete("/penjualan/{item_id}")
def delete_sale(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    try:
        _lock_stock(db)
        if not _one(db,"SELECT id FROM penjualan WHERE id=:id FOR UPDATE",{"id":item_id}):
            _raise(404,"Penjualan tidak ditemukan","NOT_FOUND",None)
        db.execute(text("DELETE FROM mutasi_stok WHERE sumber='penjualan' AND referensi_id=:id"),{"id":item_id})
        db.execute(text("DELETE FROM penjualan WHERE id=:id"),{"id":item_id})
        db.commit()
    except Exception:
        db.rollback();raise
    return success("Penjualan berhasil dihapus",None)


@router.get("/dashboard")
def dashboard(tanggal_mulai:date|None=None,tanggal_akhir:date|None=None,
              _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    params={"mulai":tanggal_mulai,"akhir":tanggal_akhir}
    where="(:mulai IS NULL OR tanggal >= :mulai) AND (:akhir IS NULL OR tanggal <= :akhir)"
    purchase=_num(db.execute(text(f"SELECT COALESCE(SUM(total_berat_gabah),0) FROM pembelian WHERE {where}"),params).scalar_one())
    production=_num(db.execute(text("""
      SELECT COALESCE(SUM(berat_beras),0) FROM hasil_produksi
      WHERE (:mulai IS NULL OR tanggal_produksi>=:mulai) AND (:akhir IS NULL OR tanggal_produksi<=:akhir)
    """),params).scalar_one())
    sales=_num(db.execute(text(f"SELECT COALESCE(SUM(total_penjualan),0) FROM penjualan WHERE {where}"),params).scalar_one())
    active_lots=int(db.execute(text("SELECT COUNT(*) FROM lots WHERE status<>'selesai'")).scalar_one())
    active_batches=int(db.execute(text("""
      SELECT (SELECT COUNT(*) FROM kloter_pengeringan WHERE status='berlangsung') +
             (SELECT COUNT(*) FROM kloter_penggilingan WHERE status='berlangsung')
    """)).scalar_one())
    return success("Dashboard berhasil diambil",{
      "total_pembelian_gabah":purchase,
      "total_hasil_beras":production,
      "stok_beras":_stock(db),
      "total_penjualan":sales,
      "jumlah_lot_aktif":active_lots,
      "jumlah_kloter_berlangsung":active_batches,
    })
