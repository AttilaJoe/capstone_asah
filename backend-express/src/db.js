import pg from "pg";
import { config } from "./config.js";

const { Pool } = pg;
export const pool = new Pool({
  connectionString: config.databaseUrl,
  ssl: /localhost|127\\.0\\.0\\.1/.test(config.databaseUrl)
    ? undefined
    : { rejectUnauthorized: false },
  max: 5,
  idleTimeoutMillis: 30_000,
  connectionTimeoutMillis: 10_000,
});

export async function checkDatabase() {
  const requiredTables = [
    "users", "pengepul", "pabrik", "pembelian", "lots",
    "kloter_pengeringan", "kloter_pengeringan_lots",
    "kloter_penggilingan", "kloter_penggilingan_lots",
    "hasil_produksi", "penjualan", "mutasi_stok",
    "biaya_operasional", "audit_logs", "schema_migrations",
  ];
  const expressions = requiredTables.map((name, index) =>
    `to_regclass('app.${name}') AS t${index}`).join(", ");
  const { rows } = await pool.query(`SELECT ${expressions}`);
  const missing = requiredTables.filter((_, index) => rows[0][`t${index}`] === null);
  if (missing.length) {
    const error = new Error(`Schema app belum lengkap: ${missing.join(", ")}`);
    error.code = "DATABASE_SCHEMA_INCOMPLETE";
    throw error;
  }
  return true;
}
