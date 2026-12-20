import express from "express";
import cors from "cors";
import helmet from "helmet";
import { config } from "./config.js";
import { checkDatabase } from "./db.js";
import { success, error } from "./responses.js";
import authRouter from "./routes/auth.js";
import { requireAuth } from "./middleware/auth.js";

export const app = express();
app.disable("x-powered-by");
app.use(helmet());
app.use(cors({
  origin(origin, callback) {
    if (!origin || config.corsOrigins.includes(origin)) return callback(null, true);
    return callback(new Error("Origin tidak diizinkan oleh CORS"));
  },
  credentials: true,
}));
app.use(express.json({ limit: "1mb" }));

app.get("/", (_req, res) =>
  res.json(success("UD Untung Lestari API aktif", { version: "0.1.0", docs: "/docs" })));

app.get("/health", async (_req, res) => {
  try {
    await checkDatabase();
    return res.json(success("API dan database tersedia", { status: "ok", database: "connected" }));
  } catch {
    return res.status(503).json(error("Database tidak dapat dihubungi.", "DATABASE_UNAVAILABLE"));
  }
});

app.use("/api/v1/auth", authRouter);

// Temporary authenticated placeholder while route modules are ported.
// Remove once all production route groups have been implemented.
app.get("/api/v1/__migration_status", requireAuth, (_req, res) =>
  res.json(success("Express backend migration in progress", { complete: false })));

app.use((req, res) => res.status(404).json(error("Endpoint tidak ditemukan.", "NOT_FOUND")));

app.use((err, _req, res, _next) => {
  if (err.message === "Origin tidak diizinkan oleh CORS") {
    return res.status(403).json(error("Origin tidak diizinkan.", "CORS_ERROR"));
  }
  console.error(err);
  return res.status(500).json(error("Terjadi kesalahan pada server.", "INTERNAL_SERVER_ERROR"));
});
