import { Router } from "express";
import { pool } from "../db.js";
import { verifyPassword, createAccessToken } from "../security.js";
import { success, error } from "../responses.js";
import { requireAuth } from "../middleware/auth.js";

const router = Router();

router.post("/login", async (req, res, next) => {
  try {
    const { username, password } = req.body ?? {};
    const issues = [];
    if (typeof username !== "string" || username.trim().length < 1 || username.trim().length > 100)
      issues.push({ field: "username", message: "String harus berisi 1 sampai 100 karakter" });
    if (typeof password !== "string" || password.length < 1 || password.length > 256)
      issues.push({ field: "password", message: "String harus berisi 1 sampai 256 karakter" });
    if (issues.length) return res.status(422).json(error("Data tidak valid", "VALIDATION_ERROR", issues));

    const { rows } = await pool.query(
      "SELECT id, username, full_name, password_hash, is_active FROM app.users WHERE username = $1 LIMIT 1",
      [username.trim()],
    );
    const user = rows[0];
    if (!user || !user.is_active || !(await verifyPassword(password, user.password_hash))) {
      return res.status(401).json(error("Username atau password salah.", "INVALID_CREDENTIALS"));
    }
    const token = createAccessToken(Number(user.id), user.username);
    return res.json(success("Login berhasil", {
      user: { id: Number(user.id), username: user.username },
      access_token: token,
      token_type: "bearer",
    }));
  } catch (err) {
    return next(err);
  }
});

router.post("/logout", requireAuth, (_req, res) =>
  res.json(success("Logout berhasil", null)));

router.get("/me", requireAuth, (req, res) =>
  res.json(success("Data pengguna berhasil diambil", {
    id: Number(req.user.id), username: req.user.username,
  })));

export default router;
