import { pool } from "../db.js";
import { decodeAccessToken } from "../security.js";
import { error } from "../responses.js";

export async function requireAuth(req, res, next) {
  const [scheme, token] = (req.headers.authorization || "").split(" ");
  if (scheme?.toLowerCase() !== "bearer" || !token) {
    return res.status(401).json(error("Sesi berakhir. Silakan masuk lagi.", "UNAUTHORIZED"));
  }
  try {
    const payload = decodeAccessToken(token);
    const userId = Number(payload.sub);
    if (!Number.isSafeInteger(userId)) throw new Error("Invalid subject");
    const { rows } = await pool.query(
      "SELECT id, username, full_name, is_active FROM app.users WHERE id = $1",
      [userId],
    );
    const user = rows[0];
    if (!user || !user.is_active) {
      return res.status(401).json(error("Akun tidak aktif atau tidak ditemukan.", "UNAUTHORIZED"));
    }
    req.user = user;
    return next();
  } catch {
    return res.status(401).json(error("Token tidak valid atau sudah kedaluwarsa.", "UNAUTHORIZED"));
  }
}
