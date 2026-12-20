import express from "express";
import cors from "cors";
import helmet from "helmet";
import { config } from "./config.js";
import { checkDatabase } from "./db.js";
import { success, error } from "./responses.js";
import authRouter from "./routes/auth.js";
import masterRouter from "./routes/master.js";
import aiRouter from "./routes/ai.js";
import inventoryRouter from "./routes/inventory.js";
import transactionsRouter from "./routes/transactions.js";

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
app.use("/api/v1", masterRouter);
app.use("/api/v1/ai", aiRouter);
app.use("/api/v1", inventoryRouter);
app.use("/api/v1", transactionsRouter);

app.use((req, res) => res.status(404).json(error("Endpoint tidak ditemukan.", "NOT_FOUND")));

app.use((err, _req, res, _next) => {
  if (err.message === "Origin tidak diizinkan oleh CORS") {
    return res.status(403).json(error("Origin tidak diizinkan.", "CORS_ERROR"));
  }
  console.error(err);
  return res.status(500).json(error("Terjadi kesalahan pada server.", "INTERNAL_SERVER_ERROR"));
});
