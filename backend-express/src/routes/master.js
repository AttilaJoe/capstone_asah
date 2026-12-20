import { Router } from "express";
import { pool } from "../db.js";
import { requireAuth } from "../middleware/auth.js";
import { success, error } from "../responses.js";

const router = Router();
router.use(requireAuth);

const definitions = {
  pengepul: { hasStatus: true, label: "Pengepul" },
  pabrik: { hasStatus: false, label: "Pabrik" },
};

function validateContact(body) {
  const issues = [];
  if (typeof body?.nama !== "string" || !body.nama.trim() || body.nama.trim().length > 150)
    issues.push({ field: "nama", message: "Nama wajib diisi (maksimal 150 karakter)" });
  for (const field of ["alamat", "no_telepon"]) {
    if (body?.[field] !== undefined && typeof body[field] !== "string")
      issues.push({ field, message: "Nilai harus berupa teks" });
  }
  return issues;
}

function shape(row, includeStatus) {
  const item = {
    id: Number(row.id),
    nama: row.nama,
    alamat: row.alamat,
    no_telepon: row.no_telepon,
  };
  if (includeStatus) item.status = row.status;
  return item;
}

for (const [table, definition] of Object.entries(definitions)) {
  const columns = definition.hasStatus
    ? "id, nama, alamat, no_telepon, status"
    : "id, nama, alamat, no_telepon";

  router.get(`/${table}`, async (_req, res, next) => {
    try {
      const { rows } = await pool.query(`SELECT ${columns} FROM app.${table} ORDER BY nama, id`);
      return res.json(success(`Data ${table} berhasil diambil`, rows.map((row) => shape(row, definition.hasStatus))));
    } catch (err) { return next(err); }
  });

  router.get(`/${table}/:itemId`, async (req, res, next) => {
    try {
      const { rows } = await pool.query(`SELECT ${columns} FROM app.${table} WHERE id = $1`, [req.params.itemId]);
      if (!rows[0]) return res.status(404).json(error(`${definition.label} tidak ditemukan`, "NOT_FOUND"));
      return res.json(success(`Detail ${table} berhasil diambil`, shape(rows[0], definition.hasStatus)));
    } catch (err) { return next(err); }
  });

  router.post(`/${table}`, async (req, res, next) => {
    const issues = validateContact(req.body);
    if (issues.length) return res.status(422).json(error("Data tidak valid", "VALIDATION_ERROR", issues));
    try {
      const { nama, alamat = "", no_telepon = "" } = req.body;
      const { rows } = await pool.query(
        `INSERT INTO app.${table} (nama, alamat, no_telepon) VALUES ($1, $2, $3) RETURNING ${columns}`,
        [nama.trim(), alamat, no_telepon],
      );
      return res.status(201).json(success(`${definition.label} berhasil ditambahkan`, shape(rows[0], definition.hasStatus)));
    } catch (err) { return next(err); }
  });

  router.put(`/${table}/:itemId`, async (req, res, next) => {
    const issues = validateContact(req.body);
    if (issues.length) return res.status(422).json(error("Data tidak valid", "VALIDATION_ERROR", issues));
    try {
      const { nama, alamat = "", no_telepon = "" } = req.body;
      const { rows } = await pool.query(
        `UPDATE app.${table} SET nama=$1, alamat=$2, no_telepon=$3, updated_at=now() WHERE id=$4 RETURNING ${columns}`,
        [nama.trim(), alamat, no_telepon, req.params.itemId],
      );
      if (!rows[0]) return res.status(404).json(error(`${definition.label} tidak ditemukan`, "NOT_FOUND"));
      return res.json(success(`${definition.label} berhasil diperbarui`, shape(rows[0], definition.hasStatus)));
    } catch (err) { return next(err); }
  });

  router.delete(`/${table}/:itemId`, async (req, res, next) => {
    try {
      const result = await pool.query(`DELETE FROM app.${table} WHERE id=$1`, [req.params.itemId]);
      if (!result.rowCount) return res.status(404).json(error(`${definition.label} tidak ditemukan`, "NOT_FOUND"));
      return res.json(success(`${definition.label} berhasil dihapus`, null));
    } catch (err) {
      if (err.code === "23503") return res.status(409).json(error(`${definition.label} sudah digunakan pada transaksi dan tidak dapat dihapus.`, "CONFLICT"));
      return next(err);
    }
  });
}

export default router;
