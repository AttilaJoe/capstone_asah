import { Router } from "express";
import { config } from "../config.js";
import { requireAuth } from "../middleware/auth.js";
import { success, error } from "../responses.js";

const router = Router();
router.use(requireAuth);

const SIMULATION_WARNING =
  "DATA SIMULASI: hasil model merupakan contoh dan bukan catatan transaksi UD Untung Lestari. Gunakan sebagai bahan pertimbangan, bukan kepastian.";
let supplierCache = null;
let supplierCacheUntil = 0;

function withSimulationMetadata(value) {
  const data = value && typeof value === "object" && !Array.isArray(value)
    ? { ...value } : { result: value };
  data.data_basis ??= "sintetis";
  if (["sintetis", "synthetic", "synthetic_data"].includes(data.data_basis)) {
    data.peringatan ??= SIMULATION_WARNING;
  }
  return data;
}

function friendlyFieldMessage(field) {
  if (field.includes("harga_beli_kg")) return "Harga harus lebih dari Rp3.000 dan kurang dari Rp15.000 per kg.";
  if (field.includes("pengepul")) return "Pilih nama pengepul yang tersedia pada daftar model.";
  if (field.includes("top_k")) return "Jumlah hasil harus antara 1 dan 50.";
  if (field.includes("urut")) return "Pilih urutan biaya atau rendemen.";
  if (field.includes("penawaran")) return "Periksa kembali daftar harga tawaran. Setiap pengepul hanya boleh dicantumkan satu kali.";
  return "Periksa kembali isian yang dikirim.";
}

function mapValidationDetails(body) {
  const raw = body?.kesalahan || body?.errors || body?.detail;
  if (!Array.isArray(raw)) return [];
  return raw.filter((item) => item && typeof item === "object").map((item) => {
    const location = item.loc || item.kolom || item.field || [];
    const field = Array.isArray(location)
      ? location.filter((part) => !["body", "query"].includes(String(part))).join(".")
      : String(location);
    return { field: field || "input", message: friendlyFieldMessage(field) };
  });
}

async function requestModel(method, path, payload) {
  let response;
  try {
    response = await fetch(config.modelApiUrl + path, {
      method,
      headers: { "content-type": "application/json" },
      body: payload === undefined ? undefined : JSON.stringify(payload),
      signal: AbortSignal.timeout(config.aiServiceTimeoutMs),
    });
  } catch {
    const err = new Error("AI_SERVICE_UNAVAILABLE");
    err.status = 503;
    throw err;
  }

  let data = {};
  try { data = await response.json(); } catch { /* invalid JSON handled below */ }
  if (response.status === 422) {
    const err = new Error("VALIDATION_ERROR");
    err.status = 422;
    err.details = mapValidationDetails(data);
    throw err;
  }
  if (!response.ok || !data || typeof data !== "object" || Array.isArray(data)) {
    const err = new Error("AI_SERVICE_UNAVAILABLE");
    err.status = 503;
    throw err;
  }
  return withSimulationMetadata(data);
}

function handleAiError(err, res) {
  if (err.status === 422) {
    return res.status(422).json(error(
      "Periksa kembali data rekomendasi yang dimasukkan.",
      "VALIDATION_ERROR",
      err.details,
    ));
  }
  return res.status(503).json(error(
    "Layanan rekomendasi belum bisa dihubungi. Silakan coba lagi sebentar.",
    "AI_SERVICE_UNAVAILABLE",
  ));
}

router.get("/health", async (_req, res) => {
  try {
    return res.json(success("Layanan AI tersedia", await requestModel("GET", "/health")));
  } catch (err) { return handleAiError(err, res); }
});

router.get("/pengepul", async (_req, res) => {
  if (supplierCache && Date.now() < supplierCacheUntil) {
    return res.json(success("Daftar pengepul model berhasil diambil", supplierCache));
  }
  try {
    supplierCache = await requestModel("GET", "/v1/pengepul");
    supplierCacheUntil = Date.now() + 5 * 60 * 1000;
    return res.json(success("Daftar pengepul model berhasil diambil", supplierCache));
  } catch (err) { return handleAiError(err, res); }
});

router.post("/prediksi-rendemen", async (req, res) => {
  const body = req.body ?? {};
  const issues = [];
  if (typeof body.pengepul !== "string" || body.pengepul.length < 1)
    issues.push({ field: "pengepul", message: "Field wajib diisi." });
  if (typeof body.harga_beli_kg !== "number" || body.harga_beli_kg <= 3000 || body.harga_beli_kg >= 15000)
    issues.push({ field: "harga_beli_kg", message: friendlyFieldMessage("harga_beli_kg") });
  if (issues.length) return res.status(422).json(error("Data tidak valid", "VALIDATION_ERROR", issues));
  try {
    const data = await requestModel("POST", "/v1/predict-rendemen", body);
    return res.json(success("Prediksi rendemen berhasil dibuat", data));
  } catch (err) { return handleAiError(err, res); }
});

router.post("/peringkat-pengepul", async (req, res) => {
  const body = req.body ?? {};
  const issues = [];
  if (body.urut !== undefined && !["biaya", "rendemen"].includes(body.urut))
    issues.push({ field: "urut", message: friendlyFieldMessage("urut") });
  if (body.top_k !== undefined && body.top_k !== null &&
      (!Number.isInteger(body.top_k) || body.top_k < 1 || body.top_k > 50))
    issues.push({ field: "top_k", message: friendlyFieldMessage("top_k") });
  if (body.penawaran !== undefined && body.penawaran !== null && !Array.isArray(body.penawaran))
    issues.push({ field: "penawaran", message: friendlyFieldMessage("penawaran") });
  if (issues.length) return res.status(422).json(error("Data tidak valid", "VALIDATION_ERROR", issues));
  const payload = Object.fromEntries(Object.entries(body).filter(([, value]) => value !== null));
  try {
    const data = await requestModel("POST", "/v1/rank-pengepul", payload);
    return res.json(success("Peringkat pengepul berhasil dibuat", data));
  } catch (err) { return handleAiError(err, res); }
});

router.post("/penjelasan", async (req, res) => {
  try {
    const data = await requestModel("POST", "/v1/explain", req.body ?? {});
    if (typeof data.penjelasan !== "string") throw new Error("AI_SERVICE_UNAVAILABLE");
    return res.json(success("Penjelasan hasil berhasil disiapkan", data));
  } catch {
    return res.json(success("Penjelasan hasil berhasil disiapkan", withSimulationMetadata({
      penjelasan: "Penjelasan otomatis sementara belum tersedia. Hasil peringkat tetap dapat ditinjau dari angka, catatan, dan peringatan yang ditampilkan.",
      sumber: "template",
      data_basis: "sintetis",
      peringatan: SIMULATION_WARNING,
    })));
  }
});

export default router;
