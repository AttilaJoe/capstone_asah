from datetime import date
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.core.responses import error, success

router = APIRouter(tags=["Riwayat, biaya, dokumen"])


def _raise(code_status: int, message: str, code: str, details=None):
    raise HTTPException(status_code=code_status, detail=error(message, code, details))


def _num(value) -> float:
    return float(value or 0)


class ExpenseBody(BaseModel):
    tanggal: date
    jenis_biaya: str = Field(min_length=1, max_length=120)
    jumlah: float = Field(gt=0)
    keterangan: str = ""

    @field_validator("jenis_biaya")
    @classmethod
    def jenis_tidak_boleh_kosong(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Jenis biaya wajib diisi")
        return value


@router.get("/biaya-operasional")
def list_expenses(_:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    rows=[dict(x) for x in db.execute(text("""
      SELECT id,tanggal,jenis_biaya,jumlah,keterangan
      FROM biaya_operasional ORDER BY tanggal DESC,id DESC
    """)).mappings().all()]
    for row in rows:
        row["id"]=int(row["id"]);row["jumlah"]=_num(row["jumlah"])
    return success("Data biaya berhasil diambil",rows)


@router.post("/biaya-operasional",status_code=201)
def create_expense(body:ExpenseBody,user:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    if body.tanggal>date.today():
        _raise(422,"Data tidak valid","VALIDATION_ERROR",[{"field":"tanggal","message":"Tanggal tidak boleh di masa depan"}])
    row=db.execute(text("""
      INSERT INTO biaya_operasional(tanggal,jenis_biaya,jumlah,keterangan,created_by)
      VALUES(:tanggal,:jenis,:jumlah,:keterangan,:user_id)
      RETURNING id,tanggal,jenis_biaya,jumlah,keterangan
    """),{"tanggal":body.tanggal,"jenis":body.jenis_biaya.strip(),"jumlah":body.jumlah,
          "keterangan":body.keterangan,"user_id":int(user["id"])}).mappings().one()
    db.commit()
    result=dict(row);result["id"]=int(result["id"]);result["jumlah"]=_num(result["jumlah"])
    return success("Biaya berhasil dicatat",result)


@router.get("/riwayat")
def transaction_history(
    tanggal_mulai:date|None=None,
    tanggal_akhir:date|None=None,
    jenis_transaksi:str|None=None,
    page:int=Query(1,ge=1),
    limit:int=Query(10,ge=1,le=100),
    _:dict=Depends(get_current_user),
    db:Session=Depends(get_db),
):
    params={"mulai":tanggal_mulai,"akhir":tanggal_akhir}
    date_filter="(:mulai IS NULL OR t.tanggal>=:mulai) AND (:akhir IS NULL OR t.tanggal<=:akhir)"
    # UNION menghasilkan satu bentuk riwayat yang seragam sesuai tipe FE.
    rows=db.execute(text(f"""
      SELECT * FROM (
        SELECT 'pembelian'::text AS jenis_transaksi,p.id AS referensi_id,p.tanggal,
          COALESCE(string_agg(DISTINCT s.nama, ', '),'Pembelian') AS keterangan,
          p.total_berat_gabah AS berat,p.total_pembelian AS nilai
        FROM pembelian p LEFT JOIN lots l ON l.pembelian_id=p.id
        LEFT JOIN pengepul s ON s.id=l.pengepul_id
        GROUP BY p.id
        UNION ALL
        SELECT 'pengeringan',d.id,d.tanggal_mulai,
          'Kloter pengeringan #'||d.id::text,d.total_berat_gabah,NULL::numeric
        FROM kloter_pengeringan d
        UNION ALL
        SELECT 'penggilingan',m.id,m.tanggal_mulai,
          'Kloter penggilingan #'||m.id::text,m.total_berat_gabah,NULL::numeric
        FROM kloter_penggilingan m
        UNION ALL
        SELECT 'hasil_produksi',h.id,h.tanggal_produksi,
          'Hasil PK dari kloter #'||h.kloter_penggilingan_id::text,h.berat_pk AS berat_pk,NULL::numeric
        FROM hasil_produksi h
        UNION ALL
        SELECT 'penjualan',j.id,j.tanggal,COALESCE(f.nama,'Penjualan'),
          j.berat_pk AS berat_pk,j.total_penjualan
        FROM penjualan j LEFT JOIN pabrik f ON f.id=j.pabrik_id
        UNION ALL
        SELECT 'biaya',b.id,b.tanggal,b.jenis_biaya||CASE WHEN b.keterangan='' THEN '' ELSE ' · '||b.keterangan END,
          NULL::numeric,b.jumlah
        FROM biaya_operasional b
      ) t
      WHERE {date_filter} AND (:jenis IS NULL OR t.jenis_transaksi=:jenis)
      ORDER BY t.tanggal DESC,t.referensi_id DESC
      LIMIT :limit OFFSET :offset
    """),{**params,"jenis":jenis_transaksi,"limit":limit,"offset":(page-1)*limit}).mappings().all()
    result=[]
    for row in rows:
        result.append({
          "jenis_transaksi":row["jenis_transaksi"],"referensi_id":int(row["referensi_id"]),
          "tanggal":str(row["tanggal"]),"keterangan":row["keterangan"],
          "berat":_num(row["berat"]) if row["berat"] is not None else None,
          "nilai":_num(row["nilai"]) if row["nilai"] is not None else None,
        })
    return success("Riwayat berhasil diambil",result)


def _pdf(lines:list[str])->bytes:
    def esc(value:str)->str:
        value=value.encode("latin-1","replace").decode("latin-1")
        return value.replace("\\","\\\\").replace("(","\\(").replace(")","\\)")
    stream="BT\n/F1 12 Tf\n50 790 Td\n16 TL\n"
    for line in lines:
        stream+=f"({esc(line)}) Tj\nT*\n"
    stream+="ET"
    objects=[
      "<< /Type /Catalog /Pages 2 0 R >>",
      "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
      "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
      f"<< /Length {len(stream.encode('latin-1'))} >>\nstream\n{stream}\nendstream",
      "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf=b"%PDF-1.4\n"; offsets=[0]
    for i,obj in enumerate(objects,1):
        offsets.append(len(pdf));pdf+=f"{i} 0 obj\n{obj}\nendobj\n".encode("latin-1")
    xref=len(pdf);pdf+=f"xref\n0 {len(objects)+1}\n0000000000 65535 f \n".encode()
    for offset in offsets[1:]:pdf+=f"{offset:010d} 00000 n \n".encode()
    pdf+=f"trailer\n<< /Size {len(objects)+1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF".encode()
    return pdf


def _pdf_response(lines:list[str],filename:str):
    return Response(
      content=_pdf(lines),media_type="application/pdf",
      headers={"Content-Disposition":f'attachment; filename="{filename}"'}
    )


@router.get("/dokumen/pembelian/{item_id}/nota")
def purchase_note(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    purchase=db.execute(text("""
      SELECT id,tanggal,tipe_nota,total_berat_gabah,total_pembelian
      FROM pembelian WHERE id=:id
    """),{"id":item_id}).mappings().first()
    if not purchase:_raise(404,"Pembelian tidak ditemukan","NOT_FOUND",None)
    lines=db.execute(text("""
      SELECT s.nama,l.berat_awal,l.harga_per_kg,l.total_harga
      FROM lots l JOIN pengepul s ON s.id=l.pengepul_id
      WHERE l.pembelian_id=:id ORDER BY l.id
    """),{"id":item_id}).mappings().all()
    body=["UD UNTUNG LESTARI - NOTA PEMBELIAN GABAH",
          f"Nomor: {purchase['id']} | Tanggal: {purchase['tanggal']} | Jenis: {purchase['tipe_nota']}",""]
    for line in lines:
        body.append(f"{line['nama']}: {_num(line['berat_awal']):,.2f} kg x Rp{_num(line['harga_per_kg']):,.0f} = Rp{_num(line['total_harga']):,.0f}")
    body += ["",f"Total berat: {_num(purchase['total_berat_gabah']):,.2f} kg",
             f"Total pembelian: Rp{_num(purchase['total_pembelian']):,.0f}",""]
    return _pdf_response(body,f"nota-pembelian-{item_id}.pdf")


def _sale_document(item_id:int,kind:str,db:Session):
    sale=db.execute(text("""
      SELECT j.id,j.tanggal,j.berat_pk AS berat_pk,j.harga_per_kg,j.total_penjualan,f.nama
      FROM penjualan j JOIN pabrik f ON f.id=j.pabrik_id WHERE j.id=:id
    """),{"id":item_id}).mappings().first()
    if not sale:_raise(404,"Penjualan tidak ditemukan","NOT_FOUND",None)
    if kind=="invoice":
        lines=["UD UNTUNG LESTARI - INVOICE",f"Nomor: {sale['id']} | Tanggal: {sale['tanggal']}",
          f"Pelanggan: {sale['nama']}",f"Padi pecah kulit (PK): {_num(sale['berat_pk']):,.2f} kg",
          f"Harga per kg: Rp{_num(sale['harga_per_kg']):,.0f}",
          f"Total: Rp{_num(sale['total_penjualan']):,.0f}"]
        filename=f"invoice-penjualan-{item_id}.pdf"
    else:
        lines=["UD UNTUNG LESTARI - SURAT JALAN",f"Nomor: {sale['id']} | Tanggal: {sale['tanggal']}",
          f"Penerima: {sale['nama']}",f"Barang: Padi pecah kulit (PK)",f"Jumlah: {_num(sale['berat_pk']):,.2f} kg",
          "Tanda tangan penerima: __________________"]
        filename=f"surat-jalan-{item_id}.pdf"
    return _pdf_response(lines,filename)


@router.get("/dokumen/penjualan/{item_id}/invoice")
def sales_invoice(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    return _sale_document(item_id,"invoice",db)


@router.get("/dokumen/penjualan/{item_id}/surat-jalan")
def delivery_note(item_id:int, _:dict=Depends(get_current_user),db:Session=Depends(get_db)):
    return _sale_document(item_id,"surat-jalan",db)
