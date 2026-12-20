import { Router } from "express";
import { pool } from "../db.js";
import { requireAuth } from "../middleware/auth.js";
import { success, error } from "../responses.js";

const router=Router();
router.use(requireAuth);
const todayWib=()=>new Intl.DateTimeFormat("en-CA",{timeZone:"Asia/Jakarta",year:"numeric",month:"2-digit",day:"2-digit"}).format(new Date());
const num=(v)=>Number(v??0);
const fail=(res,s,m,c,d=[])=>res.status(s).json(error(m,c,d));
const validDate=(v)=>typeof v==="string"&&/^\d{4}-\d{2}-\d{2}$/.test(v)&&!Number.isNaN(Date.parse(v+"T00:00:00Z"));
async function tx(fn){const c=await pool.connect();try{await c.query("BEGIN");const v=await fn(c);await c.query("COMMIT");return v;}catch(e){await c.query("ROLLBACK");throw e;}finally{c.release();}}
function validatePurchase(b){
 const d=[];
 if(!validDate(b?.tanggal))d.push({field:"tanggal",message:"Tanggal tidak valid"});
 else if(b.tanggal>todayWib())d.push({field:"tanggal",message:"Tanggal tidak boleh di masa depan"});
 if(!["tunggal","gabungan"].includes(b?.tipe_nota))d.push({field:"tipe_nota",message:"Tipe nota harus tunggal atau gabungan"});
 if(!Array.isArray(b?.pengepul)||b.pengepul.length<1)d.push({field:"pengepul",message:"Minimal satu pengepul harus dipilih"});
 else{
  if(b.tipe_nota==="tunggal"&&b.pengepul.length!==1)d.push({field:"tipe_nota",message:"Nota tunggal harus memiliki tepat satu baris pengepul"});
  if(b.tipe_nota==="gabungan"&&b.pengepul.length<2)d.push({field:"tipe_nota",message:"Nota gabungan harus memiliki minimal dua baris pengepul"});
  const ids=b.pengepul.map(x=>x?.pengepul_id);
  if(ids.some(x=>!Number.isSafeInteger(x)||x<=0))d.push({field:"pengepul",message:"ID pengepul tidak valid"});
  if(new Set(ids).size!==ids.length)d.push({field:"pengepul",message:"Pengepul yang sama tidak boleh dicatat dua kali dalam satu nota"});
  b.pengepul.forEach((x,i)=>{
   if(typeof x?.berat_gabah!=="number"||!Number.isFinite(x.berat_gabah)||x.berat_gabah<=0)d.push({field:`pengepul.${i}.berat_gabah`,message:"Berat gabah harus lebih dari 0"});
   if(typeof x?.harga_per_kg!=="number"||!Number.isFinite(x.harga_per_kg)||x.harga_per_kg<=0)d.push({field:`pengepul.${i}.harga_per_kg`,message:"Harga per kg harus lebih dari 0"});
  });
 }
 if(b?.catatan!==undefined&&typeof b.catatan!=="string")d.push({field:"catatan",message:"Catatan harus berupa teks"});
 return d;
}
async function purchaseDetail(q,id){
 const {rows}=await q.query("SELECT id,tanggal,tipe_nota,total_berat_gabah,total_pembelian,catatan FROM app.pembelian WHERE id=$1",[id]);
 if(!rows[0])return null;
 const p=rows[0];
 const lots=await q.query("SELECT id,pengepul_id,berat_awal AS berat_gabah,harga_per_kg,total_harga FROM app.lots WHERE pembelian_id=$1 ORDER BY id",[id]);
 return {...p,id:Number(p.id),total_berat_gabah:num(p.total_berat_gabah),total_pembelian:num(p.total_pembelian),
  lots:lots.rows.map(x=>({...x,id:Number(x.id),pengepul_id:Number(x.pengepul_id),berat_gabah:num(x.berat_gabah),harga_per_kg:num(x.harga_per_kg),total_harga:num(x.total_harga)}))};
}
async function insertLots(c,id,b){
 for(const line of b.pengepul){
  const {rows}=await c.query("SELECT id FROM app.pengepul WHERE id=$1 AND status='aktif'",[line.pengepul_id]);
  if(!rows[0]){const e=new Error("SUPPLIER_INACTIVE");e.field=line.pengepul_id;throw e;}
  const cost=line.berat_gabah*line.harga_per_kg;
  await c.query(`INSERT INTO app.lots(pembelian_id,pengepul_id,tanggal_masuk,berat_awal,berat_tersedia,harga_per_kg,total_harga)
    VALUES($1,$2,$3,$4,$4,$5,$6)`,[id,line.pengepul_id,b.tanggal,line.berat_gabah,line.harga_per_kg,cost]);
 }
}
router.get("/pembelian",async(_req,res,next)=>{
 try{const {rows}=await pool.query("SELECT id,tanggal,tipe_nota,total_berat_gabah,total_pembelian FROM app.pembelian ORDER BY tanggal DESC,id DESC");
 return res.json(success("Data pembelian berhasil diambil",rows.map(x=>({...x,id:Number(x.id),total_berat_gabah:num(x.total_berat_gabah),total_pembelian:num(x.total_pembelian)}))));}
 catch(e){return next(e);}
});
router.get("/pembelian/:itemId",async(req,res,next)=>{
 try{const data=await purchaseDetail(pool,req.params.itemId);if(!data)return fail(res,404,"Pembelian tidak ditemukan","NOT_FOUND");
 return res.json(success("Detail pembelian berhasil diambil",data));}catch(e){return next(e);}
});
router.post("/pembelian",async(req,res,next)=>{
 const issues=validatePurchase(req.body);if(issues.length)return fail(res,422,"Data tidak valid","VALIDATION_ERROR",issues);
 try{
  const id=await tx(async c=>{
   const b=req.body,weight=b.pengepul.reduce((s,x)=>s+x.berat_gabah,0),cost=b.pengepul.reduce((s,x)=>s+x.berat_gabah*x.harga_per_kg,0);
   const {rows}=await c.query(`INSERT INTO app.pembelian(tanggal,tipe_nota,total_berat_gabah,total_pembelian,catatan,created_by)
    VALUES($1,$2,$3,$4,$5,$6) RETURNING id`,[b.tanggal,b.tipe_nota,weight,cost,b.catatan||"",req.user.id]);
   const id=Number(rows[0].id);await insertLots(c,id,b);return id;
  });
  return res.status(201).json(success("Pembelian berhasil dicatat",await purchaseDetail(pool,id)));
 }catch(e){if(e.message==="SUPPLIER_INACTIVE")return fail(res,422,"Data tidak valid","VALIDATION_ERROR",[{field:"pengepul_id",message:`Pengepul dengan ID ${e.field} tidak ditemukan atau tidak aktif`}]);return next(e);}
});
router.put("/pembelian/:itemId",async(req,res,next)=>{
 const issues=validatePurchase(req.body);if(issues.length)return fail(res,422,"Data tidak valid","VALIDATION_ERROR",issues);
 try{
  await tx(async c=>{
   const {rows}=await c.query("SELECT id FROM app.pembelian WHERE id=$1 FOR UPDATE",[req.params.itemId]);
   if(!rows[0]){const e=new Error("NOT_FOUND");e.httpStatus=404;throw e;}
   const used=await c.query(`SELECT EXISTS(SELECT 1 FROM app.kloter_pengeringan_lots d JOIN app.lots l ON l.id=d.lot_id WHERE l.pembelian_id=$1) AS used`,[req.params.itemId]);
   if(used.rows[0].used){const e=new Error("PURCHASE_USED");e.httpStatus=409;throw e;}
   await c.query("DELETE FROM app.lots WHERE pembelian_id=$1",[req.params.itemId]);
   const b=req.body,weight=b.pengepul.reduce((s,x)=>s+x.berat_gabah,0),cost=b.pengepul.reduce((s,x)=>s+x.berat_gabah*x.harga_per_kg,0);
   await c.query("UPDATE app.pembelian SET tanggal=$1,tipe_nota=$2,total_berat_gabah=$3,total_pembelian=$4,catatan=$5,updated_at=now() WHERE id=$6",
    [b.tanggal,b.tipe_nota,weight,cost,b.catatan||"",req.params.itemId]);
   await insertLots(c,req.params.itemId,b);
  });
  return res.json(success("Pembelian berhasil diperbarui",await purchaseDetail(pool,req.params.itemId)));
 }catch(e){
  if(e.httpStatus===404)return fail(res,404,"Pembelian tidak ditemukan","NOT_FOUND");
  if(e.httpStatus===409)return fail(res,409,"Pembelian tidak dapat diubah","CONFLICT",[{field:"id",message:"Lot dari nota ini sudah masuk proses pengeringan"}]);
  if(e.message==="SUPPLIER_INACTIVE")return fail(res,422,"Data tidak valid","VALIDATION_ERROR",[{field:"pengepul",message:"Pengepul tidak ditemukan atau tidak aktif"}]);
  return next(e);
 }
});
router.delete("/pembelian/:itemId",async(req,res,next)=>{
 try{
  await tx(async c=>{
   const {rows}=await c.query("SELECT id FROM app.pembelian WHERE id=$1 FOR UPDATE",[req.params.itemId]);
   if(!rows[0]){const e=new Error("NOT_FOUND");e.httpStatus=404;throw e;}
   const used=await c.query("SELECT EXISTS(SELECT 1 FROM app.kloter_pengeringan_lots d JOIN app.lots l ON l.id=d.lot_id WHERE l.pembelian_id=$1) AS used",[req.params.itemId]);
   if(used.rows[0].used){const e=new Error("PURCHASE_USED");e.httpStatus=409;throw e;}
   await c.query("DELETE FROM app.lots WHERE pembelian_id=$1",[req.params.itemId]);
   await c.query("DELETE FROM app.pembelian WHERE id=$1",[req.params.itemId]);
  });
  return res.json(success("Pembelian berhasil dihapus",null));
 }catch(e){if(e.httpStatus===404)return fail(res,404,"Pembelian tidak ditemukan","NOT_FOUND");if(e.httpStatus===409)return fail(res,409,"Pembelian tidak dapat dihapus","CONFLICT");return next(e);}
});
async function lotHistory(q,id){
 const {rows}=await q.query("SELECT tanggal_masuk,status FROM app.lots WHERE id=$1",[id]);if(!rows[0])return null;
 const history=[{status:"diterima",tanggal:String(rows[0].tanggal_masuk).slice(0,10)}];
 const drying=await q.query(`SELECT DISTINCT d.tanggal_mulai FROM app.kloter_pengeringan d JOIN app.kloter_pengeringan_lots x ON x.kloter_pengeringan_id=d.id WHERE x.lot_id=$1 ORDER BY d.tanggal_mulai`,[id]);
 const milling=await q.query(`SELECT DISTINCT m.tanggal_mulai FROM app.kloter_penggilingan m JOIN app.kloter_penggilingan_lots x ON x.kloter_penggilingan_id=m.id WHERE x.lot_id=$1 ORDER BY m.tanggal_mulai`,[id]);
 for(const x of drying.rows)history.push({status:"pengeringan",tanggal:String(x.tanggal_mulai).slice(0,10)});
 for(const x of milling.rows)history.push({status:"penggilingan",tanggal:String(x.tanggal_mulai).slice(0,10)});
 const done=await q.query(`SELECT h.tanggal_produksi FROM app.hasil_produksi h JOIN app.kloter_penggilingan_lots x ON x.kloter_penggilingan_id=h.kloter_penggilingan_id WHERE x.lot_id=$1 ORDER BY h.tanggal_produksi DESC LIMIT 1`,[id]);
 if(done.rows[0]&&rows[0].status==="selesai")history.push({status:"selesai",tanggal:String(done.rows[0].tanggal_produksi).slice(0,10)});
 return history;
}
router.get("/lot",async(_req,res,next)=>{
 try{const {rows}=await pool.query("SELECT id,pembelian_id,pengepul_id,tanggal_masuk,berat_awal,berat_tersedia,status FROM app.lots ORDER BY tanggal_masuk DESC,id DESC");
 return res.json(success("Data lot berhasil diambil",rows.map(x=>({...x,id:Number(x.id),pembelian_id:Number(x.pembelian_id),pengepul_id:Number(x.pengepul_id),berat_awal:num(x.berat_awal),berat_tersedia:num(x.berat_tersedia)}))));}catch(e){return next(e);}
});
router.get("/lot/:itemId",async(req,res,next)=>{
 try{const {rows}=await pool.query("SELECT id,pembelian_id,pengepul_id,tanggal_masuk,berat_awal,berat_tersedia,status FROM app.lots WHERE id=$1",[req.params.itemId]);
 if(!rows[0])return fail(res,404,"Lot tidak ditemukan","NOT_FOUND");
 const x=rows[0];const history=await lotHistory(pool,req.params.itemId);
 return res.json(success("Detail lot berhasil diambil",{...x,id:Number(x.id),pembelian_id:Number(x.pembelian_id),pengepul_id:Number(x.pengepul_id),berat_awal:num(x.berat_awal),berat_tersedia:num(x.berat_tersedia),riwayat:history}));
 }catch(e){return next(e);}
});
router.get("/riwayat/lot/:itemId",async(req,res,next)=>{
 try{const riwayat=await lotHistory(pool,req.params.itemId);if(!riwayat)return fail(res,404,"Lot tidak ditemukan","NOT_FOUND");
 return res.json(success("Riwayat lot berhasil diambil",{lot_id:Number(req.params.itemId),riwayat}));}catch(e){return next(e);}
});
export default router;
