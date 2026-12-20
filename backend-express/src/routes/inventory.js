import { Router } from "express";
import { pool } from "../db.js";
import { requireAuth } from "../middleware/auth.js";
import { success, error } from "../responses.js";

const router = Router();
router.use(requireAuth);
const STOCK_LOCK_ID = 728194631;

function fail(res, status, message, code, details = []) {
  return res.status(status).json(error(message, code, details));
}
function num(value) { return Number(value ?? 0); }
function todayWib() {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: "Asia/Jakarta", year: "numeric", month: "2-digit", day: "2-digit",
  }).format(new Date());
}
function validDate(value) {
  return typeof value === "string" && /^\d{4}-\d{2}-\d{2}$/.test(value) &&
    !Number.isNaN(Date.parse(value + "T00:00:00Z"));
}
function validatePositive(value) { return typeof value === "number" && Number.isFinite(value) && value > 0; }

async function transaction(callback) {
  const client = await pool.connect();
  try {
    await client.query("BEGIN");
    const result = await callback(client);
    await client.query("COMMIT");
    return result;
  } catch (err) {
    await client.query("ROLLBACK");
    throw err;
  } finally {
    client.release();
  }
}
async function lockStock(client) {
  await client.query("SELECT pg_advisory_xact_lock($1)", [STOCK_LOCK_ID]);
}
async function getStock(client) {
  const { rows } = await client.query(`
    SELECT
      COALESCE((SELECT SUM(berat_pk) FROM app.hasil_produksi), 0) -
      COALESCE((SELECT SUM(berat_pk) FROM app.penjualan), 0) AS stok
  `);
  return num(rows[0].stok);
}
async function refreshLotStatus(client, lotIds) {
  for (const lotId of [...new Set(lotIds)]) {
    await client.query(`
      UPDATE app.lots l SET status = CASE
        WHEN l.berat_tersedia = 0
          AND EXISTS (SELECT 1 FROM app.kloter_penggilingan_lots ml WHERE ml.lot_id=l.id)
          AND NOT EXISTS (
            SELECT 1 FROM app.kloter_penggilingan_lots ml
            WHERE ml.lot_id=l.id AND NOT EXISTS (
              SELECT 1 FROM app.hasil_produksi h WHERE h.kloter_penggilingan_id=ml.kloter_penggilingan_id
            )
          ) THEN 'selesai'
        WHEN EXISTS (SELECT 1 FROM app.kloter_penggilingan_lots ml WHERE ml.lot_id=l.id) THEN 'penggilingan'
        WHEN EXISTS (SELECT 1 FROM app.kloter_pengeringan_lots dl WHERE dl.lot_id=l.id) THEN 'pengeringan'
        ELSE 'diterima' END, updated_at=now()
      WHERE l.id=$1
    `, [lotId]);
  }
}
async function productionById(client, id) {
  const { rows } = await client.query(`
    SELECT id, kloter_penggilingan_id, tanggal_produksi, berat_pk, catatan
    FROM app.hasil_produksi WHERE id=$1
  `, [id]);
  const row = rows[0];
  return row ? { ...row, id: Number(row.id), kloter_penggilingan_id: Number(row.kloter_penggilingan_id), berat_pk: num(row.berat_pk) } : null;
}
async function saleById(client, id) {
  const { rows } = await client.query(`
    SELECT id, tanggal, pabrik_id, berat_pk, harga_per_kg, total_penjualan, catatan
    FROM app.penjualan WHERE id=$1
  `, [id]);
  const row = rows[0];
  return row ? {
    ...row, id: Number(row.id), pabrik_id: Number(row.pabrik_id),
    berat_pk: num(row.berat_pk), harga_per_kg: num(row.harga_per_kg),
    total_penjualan: num(row.total_penjualan),
  } : null;
}
function validateProduction(body) {
  const issues = [];
  if (!Number.isSafeInteger(body?.kloter_penggilingan_id) || body.kloter_penggilingan_id <= 0)
    issues.push({ field: "kloter_penggilingan_id", message: "ID kloter penggilingan wajib diisi." });
  if (!validDate(body?.tanggal_produksi))
    issues.push({ field: "tanggal_produksi", message: "Tanggal produksi tidak valid." });
  if (!validatePositive(body?.berat_pk))
    issues.push({ field: "berat_pk", message: "Berat PK harus lebih dari 0." });
  if (body?.catatan !== undefined && typeof body.catatan !== "string")
    issues.push({ field: "catatan", message: "Catatan harus berupa teks." });
  return issues;
}
function validateSale(body) {
  const issues = [];
  if (!validDate(body?.tanggal))
    issues.push({ field: "tanggal", message: "Tanggal tidak valid." });
  if (!Number.isSafeInteger(body?.pabrik_id) || body.pabrik_id <= 0)
    issues.push({ field: "pabrik_id", message: "Pabrik wajib dipilih." });
  if (!validatePositive(body?.berat_pk))
    issues.push({ field: "berat_pk", message: "Berat PK harus lebih dari 0." });
  if (!validatePositive(body?.harga_per_kg))
    issues.push({ field: "harga_per_kg", message: "Harga per kg harus lebih dari 0." });
  if (body?.catatan !== undefined && typeof body.catatan !== "string")
    issues.push({ field: "catatan", message: "Catatan harus berupa teks." });
  return issues;
}

router.get("/hasil-produksi", async (_req, res, next) => {
  try {
    const { rows } = await pool.query(`
      SELECT id,kloter_penggilingan_id,tanggal_produksi,berat_pk,catatan
      FROM app.hasil_produksi ORDER BY tanggal_produksi DESC,id DESC
    `);
    return res.json(success("Data hasil produksi berhasil diambil", rows.map((r) => ({
      ...r, id: Number(r.id), kloter_penggilingan_id: Number(r.kloter_penggilingan_id), berat_pk: num(r.berat_pk),
    }))));
  } catch (err) { return next(err); }
});
router.get("/hasil-produksi/:itemId", async (req, res, next) => {
  try {
    const row = await productionById(pool, req.params.itemId);
    if (!row) return fail(res, 404, "Hasil produksi tidak ditemukan", "NOT_FOUND");
    return res.json(success("Detail hasil produksi berhasil diambil", row));
  } catch (err) { return next(err); }
});
router.post("/hasil-produksi", async (req, res, next) => {
  const issues = validateProduction(req.body);
  if (issues.length) return fail(res, 422, "Data tidak valid", "VALIDATION_ERROR", issues);
  if (req.body.tanggal_produksi > todayWib())
    return fail(res, 422, "Data tidak valid", "VALIDATION_ERROR", [{ field: "tanggal_produksi", message: "Tanggal tidak boleh di masa depan" }]);
  try {
    const id = await transaction(async (client) => {
      await lockStock(client);
      const { rows: batches } = await client.query(
        "SELECT id,tanggal_mulai,total_berat_gabah FROM app.kloter_penggilingan WHERE id=$1 FOR UPDATE",
        [req.body.kloter_penggilingan_id],
      );
      const batch = batches[0];
      if (!batch) { const e = new Error("BATCH_NOT_FOUND"); e.httpStatus = 422; throw e; }
      const { rows: existing } = await client.query(
        "SELECT id FROM app.hasil_produksi WHERE kloter_penggilingan_id=$1", [req.body.kloter_penggilingan_id],
      );
      if (existing[0]) { const e = new Error("PRODUCTION_EXISTS"); e.httpStatus = 409; throw e; }
      const details = [];
      if (req.body.tanggal_produksi < String(batch.tanggal_mulai).slice(0, 10))
        details.push({ field: "tanggal_produksi", message: "Tanggal tidak boleh sebelum penggilingan dimulai" });
      if (req.body.berat_pk > num(batch.total_berat_gabah))
        details.push({ field: "berat_pk", message: "Berat PK tidak boleh melebihi berat gabah yang digiling" });
      if (details.length) { const e = new Error("VALIDATION_ERROR"); e.httpStatus = 422; e.details = details; throw e; }
      const inserted = await client.query(`
        INSERT INTO app.hasil_produksi
          (kloter_penggilingan_id,tanggal_produksi,berat_pk,catatan,created_by)
        VALUES ($1,$2,$3,$4,$5) RETURNING id
      `, [req.body.kloter_penggilingan_id, req.body.tanggal_produksi, req.body.berat_pk, req.body.catatan || "", req.user.id]);
      const productionId = Number(inserted.rows[0].id);
      await client.query("UPDATE app.kloter_penggilingan SET status='selesai',updated_at=now() WHERE id=$1", [req.body.kloter_penggilingan_id]);
      await client.query(`
        INSERT INTO app.mutasi_stok(jenis_mutasi,sumber,referensi_id,jumlah,tanggal)
        VALUES('masuk','hasil_produksi',$1,$2,$3)
      `, [productionId, req.body.berat_pk, req.body.tanggal_produksi]);
      const { rows: lots } = await client.query(
        "SELECT lot_id FROM app.kloter_penggilingan_lots WHERE kloter_penggilingan_id=$1",
        [req.body.kloter_penggilingan_id],
      );
      await refreshLotStatus(client, lots.map((x) => Number(x.lot_id)));
      return productionId;
    });
    const result = await productionById(pool, id);
    result.stok_bertambah = result.berat_pk;
    return res.status(201).json(success("Hasil produksi berhasil dicatat", result));
  } catch (err) {
    if (err.httpStatus) return fail(res, err.httpStatus,
      err.message === "BATCH_NOT_FOUND" ? "Data tidak valid" : err.message === "PRODUCTION_EXISTS" ? "Hasil kloter ini sudah pernah dicatat" : "Data tidak valid",
      err.message === "BATCH_NOT_FOUND" ? "VALIDATION_ERROR" : err.message === "PRODUCTION_EXISTS" ? "CONFLICT" : "VALIDATION_ERROR",
      err.details || (err.message === "BATCH_NOT_FOUND" ? [{ field: "kloter_penggilingan_id", message: "Kloter penggilingan tidak ditemukan" }] : []));
    return next(err);
  }
});
router.put("/hasil-produksi/:itemId", async (req, res, next) => {
  const issues = validateProduction(req.body);
  if (issues.length) return fail(res, 422, "Data tidak valid", "VALIDATION_ERROR", issues);
  if (req.body.tanggal_produksi > todayWib())
    return fail(res, 422, "Data tidak valid", "VALIDATION_ERROR", [{ field: "tanggal_produksi", message: "Tanggal tidak boleh di masa depan" }]);
  try {
    await transaction(async (client) => {
      await lockStock(client);
      const { rows } = await client.query("SELECT * FROM app.hasil_produksi WHERE id=$1 FOR UPDATE", [req.params.itemId]);
      const old = rows[0];
      if (!old) { const e = new Error("NOT_FOUND"); e.httpStatus = 404; throw e; }
      if (Number(old.kloter_penggilingan_id) !== req.body.kloter_penggilingan_id) {
        const e = new Error("CANNOT_MOVE_BATCH"); e.httpStatus = 422; throw e;
      }
      const { rows: batches } = await client.query("SELECT tanggal_mulai,total_berat_gabah FROM app.kloter_penggilingan WHERE id=$1", [req.body.kloter_penggilingan_id]);
      const batch = batches[0];
      const details = [];
      if (req.body.tanggal_produksi < String(batch.tanggal_mulai).slice(0, 10)) details.push({ field: "tanggal_produksi", message: "Tanggal tidak boleh sebelum penggilingan dimulai" });
      if (req.body.berat_pk > num(batch.total_berat_gabah)) details.push({ field: "berat_pk", message: "Berat PK tidak boleh melebihi berat gabah yang digiling" });
      if (details.length) { const e = new Error("VALIDATION_ERROR"); e.httpStatus = 422; e.details = details; throw e; }
      const available = await getStock(client) + num(old.berat_pk);
      if (req.body.berat_pk > available) { const e = new Error("INSUFFICIENT_STOCK"); e.httpStatus = 409; e.details = { requested: req.body.berat_pk, available }; throw e; }
      await client.query("UPDATE app.hasil_produksi SET tanggal_produksi=$1,berat_pk=$2,catatan=$3,updated_at=now() WHERE id=$4",
        [req.body.tanggal_produksi, req.body.berat_pk, req.body.catatan || "", req.params.itemId]);
      await client.query("UPDATE app.mutasi_stok SET jumlah=$1,tanggal=$2 WHERE sumber='hasil_produksi' AND referensi_id=$3",
        [req.body.berat_pk, req.body.tanggal_produksi, req.params.itemId]);
    });
    return res.json(success("Hasil produksi berhasil diperbarui", await productionById(pool, req.params.itemId)));
  } catch (err) {
    if (err.httpStatus === 404) return fail(res,404,"Hasil produksi tidak ditemukan","NOT_FOUND");
    if (err.httpStatus === 422) return fail(res,422,err.message==="CANNOT_MOVE_BATCH"?"Data tidak valid":"Data tidak valid","VALIDATION_ERROR",
      err.details || [{field:"kloter_penggilingan_id",message:"Hasil produksi tidak dapat dipindahkan ke kloter lain"}]);
    if (err.httpStatus === 409) return fail(res,409,"Stok PK tidak mencukupi","INSUFFICIENT_STOCK",err.details);
    return next(err);
  }
});
router.delete("/hasil-produksi/:itemId", async (req, res, next) => {
  try {
    await transaction(async (client) => {
      await lockStock(client);
      const { rows } = await client.query("SELECT * FROM app.hasil_produksi WHERE id=$1 FOR UPDATE", [req.params.itemId]);
      const old = rows[0];
      if (!old) { const e = new Error("NOT_FOUND"); e.httpStatus = 404; throw e; }
      if (await getStock(client) - num(old.berat_pk) < 0) { const e = new Error("PRODUCTION_SOLD"); e.httpStatus = 409; throw e; }
      const batchId = Number(old.kloter_penggilingan_id);
      const { rows: lots } = await client.query("SELECT lot_id FROM app.kloter_penggilingan_lots WHERE kloter_penggilingan_id=$1", [batchId]);
      await client.query("DELETE FROM app.mutasi_stok WHERE sumber='hasil_produksi' AND referensi_id=$1", [req.params.itemId]);
      await client.query("DELETE FROM app.hasil_produksi WHERE id=$1", [req.params.itemId]);
      await client.query("UPDATE app.kloter_penggilingan SET status='berlangsung',updated_at=now() WHERE id=$1", [batchId]);
      await refreshLotStatus(client, lots.map((x) => Number(x.lot_id)));
    });
    return res.json(success("Hasil produksi berhasil dihapus", null));
  } catch (err) {
    if (err.httpStatus === 404) return fail(res,404,"Hasil produksi tidak ditemukan","NOT_FOUND");
    if (err.httpStatus === 409) return fail(res,409,"Hasil produksi tidak dapat dihapus karena sebagian PK sudah terjual","CONFLICT");
    return next(err);
  }
});

router.get("/stok", async (_req, res, next) => {
  try {
    return res.json(success("Data stok berhasil diambil", {
      produk: "Padi Pecah Kulit (PK)", satuan: "kg", stok_tersedia: await getStock(pool),
    }));
  } catch (err) { return next(err); }
});
router.get("/stok/mutasi", async (_req, res, next) => {
  try {
    const { rows } = await pool.query(`
      SELECT id,jenis_mutasi,sumber,referensi_id,jumlah,tanggal
      FROM app.mutasi_stok ORDER BY tanggal DESC,id DESC
    `);
    return res.json(success("Riwayat mutasi berhasil diambil", rows.map((r) => ({
      ...r, id: Number(r.id), referensi_id: Number(r.referensi_id), jumlah: num(r.jumlah),
    }))));
  } catch (err) { return next(err); }
});

router.get("/penjualan", async (_req, res, next) => {
  try {
    const { rows } = await pool.query(`
      SELECT id,tanggal,pabrik_id,berat_pk,harga_per_kg,total_penjualan
      FROM app.penjualan ORDER BY tanggal DESC,id DESC
    `);
    return res.json(success("Data penjualan berhasil diambil", rows.map((r) => ({
      ...r, id: Number(r.id), pabrik_id: Number(r.pabrik_id), berat_pk: num(r.berat_pk),
      harga_per_kg: num(r.harga_per_kg), total_penjualan: num(r.total_penjualan),
    }))));
  } catch (err) { return next(err); }
});
router.get("/penjualan/:itemId", async (req, res, next) => {
  try {
    const row = await saleById(pool, req.params.itemId);
    if (!row) return fail(res,404,"Penjualan tidak ditemukan","NOT_FOUND");
    return res.json(success("Detail penjualan berhasil diambil", row));
  } catch (err) { return next(err); }
});
router.post("/penjualan", async (req, res, next) => {
  const issues = validateSale(req.body);
  if (issues.length) return fail(res,422,"Data tidak valid","VALIDATION_ERROR",issues);
  if (req.body.tanggal > todayWib()) return fail(res,422,"Data tidak valid","VALIDATION_ERROR",[{field:"tanggal",message:"Tanggal tidak boleh di masa depan"}]);
  try {
    const id = await transaction(async (client) => {
      await lockStock(client);
      const { rows: factories } = await client.query("SELECT id FROM app.pabrik WHERE id=$1", [req.body.pabrik_id]);
      if (!factories[0]) { const e=new Error("FACTORY_NOT_FOUND");e.httpStatus=422;throw e; }
      const available = await getStock(client);
      if (req.body.berat_pk > available) { const e=new Error("INSUFFICIENT_STOCK");e.httpStatus=409;e.details={requested:req.body.berat_pk,available};throw e; }
      const total = req.body.berat_pk * req.body.harga_per_kg;
      const { rows } = await client.query(`
        INSERT INTO app.penjualan(tanggal,pabrik_id,berat_pk,harga_per_kg,total_penjualan,catatan,created_by)
        VALUES($1,$2,$3,$4,$5,$6,$7) RETURNING id
      `,[req.body.tanggal,req.body.pabrik_id,req.body.berat_pk,req.body.harga_per_kg,total,req.body.catatan||"",req.user.id]);
      const saleId=Number(rows[0].id);
      await client.query(`
        INSERT INTO app.mutasi_stok(jenis_mutasi,sumber,referensi_id,jumlah,tanggal)
        VALUES('keluar','penjualan',$1,$2,$3)
      `,[saleId,req.body.berat_pk,req.body.tanggal]);
      return saleId;
    });
    const result=await saleById(pool,id);
    result.stok_tersisa=await getStock(pool);
    return res.status(201).json(success("Penjualan berhasil dicatat",result));
  } catch(err) {
    if(err.httpStatus===422)return fail(res,422,"Data tidak valid","VALIDATION_ERROR",[{field:"pabrik_id",message:"Pabrik tidak ditemukan"}]);
    if(err.httpStatus===409)return fail(res,409,"Stok PK tidak mencukupi","INSUFFICIENT_STOCK",err.details);
    return next(err);
  }
});
router.put("/penjualan/:itemId", async (req,res,next)=>{
  const issues=validateSale(req.body);
  if(issues.length)return fail(res,422,"Data tidak valid","VALIDATION_ERROR",issues);
  if(req.body.tanggal>todayWib())return fail(res,422,"Data tidak valid","VALIDATION_ERROR",[{field:"tanggal",message:"Tanggal tidak boleh di masa depan"}]);
  try{
    await transaction(async(client)=>{
      await lockStock(client);
      const {rows}=await client.query("SELECT * FROM app.penjualan WHERE id=$1 FOR UPDATE",[req.params.itemId]);
      const old=rows[0];if(!old){const e=new Error("NOT_FOUND");e.httpStatus=404;throw e;}
      const {rows:factory}=await client.query("SELECT id FROM app.pabrik WHERE id=$1",[req.body.pabrik_id]);
      if(!factory[0]){const e=new Error("FACTORY_NOT_FOUND");e.httpStatus=422;throw e;}
      const available=await getStock(client)+num(old.berat_pk);
      if(req.body.berat_pk>available){const e=new Error("INSUFFICIENT_STOCK");e.httpStatus=409;e.details={requested:req.body.berat_pk,available};throw e;}
      await client.query(`UPDATE app.penjualan SET tanggal=$1,pabrik_id=$2,berat_pk=$3,harga_per_kg=$4,total_penjualan=$5,catatan=$6,updated_at=now() WHERE id=$7`,
        [req.body.tanggal,req.body.pabrik_id,req.body.berat_pk,req.body.harga_per_kg,req.body.berat_pk*req.body.harga_per_kg,req.body.catatan||"",req.params.itemId]);
      await client.query("UPDATE app.mutasi_stok SET jumlah=$1,tanggal=$2 WHERE sumber='penjualan' AND referensi_id=$3",
        [req.body.berat_pk,req.body.tanggal,req.params.itemId]);
    });
    return res.json(success("Penjualan berhasil diperbarui",await saleById(pool,req.params.itemId)));
  }catch(err){
    if(err.httpStatus===404)return fail(res,404,"Penjualan tidak ditemukan","NOT_FOUND");
    if(err.httpStatus===422)return fail(res,422,"Data tidak valid","VALIDATION_ERROR",[{field:"pabrik_id",message:"Pabrik tidak ditemukan"}]);
    if(err.httpStatus===409)return fail(res,409,"Stok PK tidak mencukupi","INSUFFICIENT_STOCK",err.details);
    return next(err);
  }
});
router.delete("/penjualan/:itemId",async(req,res,next)=>{
  try{
    await transaction(async(client)=>{
      await lockStock(client);
      const {rows}=await client.query("SELECT id FROM app.penjualan WHERE id=$1 FOR UPDATE",[req.params.itemId]);
      if(!rows[0]){const e=new Error("NOT_FOUND");e.httpStatus=404;throw e;}
      await client.query("DELETE FROM app.mutasi_stok WHERE sumber='penjualan' AND referensi_id=$1",[req.params.itemId]);
      await client.query("DELETE FROM app.penjualan WHERE id=$1",[req.params.itemId]);
    });
    return res.json(success("Penjualan berhasil dihapus",null));
  }catch(err){
    if(err.httpStatus===404)return fail(res,404,"Penjualan tidak ditemukan","NOT_FOUND");
    return next(err);
  }
});

router.get("/dashboard",async(req,res,next)=>{
  try{
    const start=req.query.tanggal_mulai||null,end=req.query.tanggal_akhir||null;
    const params=[start,end];
    const [purchase,production,sales,lotCount,batchCount,stock]=await Promise.all([
      pool.query("SELECT COALESCE(SUM(total_berat_gabah),0) AS total FROM app.pembelian WHERE ($1::date IS NULL OR tanggal >= $1::date) AND ($2::date IS NULL OR tanggal <= $2::date)",params),
      pool.query("SELECT COALESCE(SUM(berat_pk),0) AS total FROM app.hasil_produksi WHERE ($1::date IS NULL OR tanggal_produksi >= $1::date) AND ($2::date IS NULL OR tanggal_produksi <= $2::date)",params),
      pool.query("SELECT COALESCE(SUM(total_penjualan),0) AS total FROM app.penjualan WHERE ($1::date IS NULL OR tanggal >= $1::date) AND ($2::date IS NULL OR tanggal <= $2::date)",params),
      pool.query("SELECT COUNT(*) AS total FROM app.lots WHERE status <> 'selesai'"),
      pool.query("SELECT (SELECT COUNT(*) FROM app.kloter_pengeringan WHERE status='berlangsung')+(SELECT COUNT(*) FROM app.kloter_penggilingan WHERE status='berlangsung') AS total"),
      getStock(pool),
    ]);
    return res.json(success("Dashboard berhasil diambil",{
      total_pembelian_gabah:num(purchase.rows[0].total),total_hasil_pk:num(production.rows[0].total),
      stok_pk:stock,total_penjualan:num(sales.rows[0].total),
      jumlah_lot_aktif:Number(lotCount.rows[0].total),jumlah_kloter_berlangsung:Number(batchCount.rows[0].total),
    }));
  }catch(err){return next(err);}
});

export default router;
