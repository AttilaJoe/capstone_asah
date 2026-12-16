import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import settings
from app.core.database import get_db
from app.core.responses import error, success

router = APIRouter(prefix="/ai", tags=["Layanan AI"])
AI_PREFIX = "/v1"
SIMULATION_WARNING = (
    "DATA SIMULASI: hasil model menggunakan data sintetis dan bukan catatan transaksi "
    "asli UD Untung Lestari. Gunakan sebagai bahan pertimbangan, bukan kepastian."
)


class PredictionBody(BaseModel):
    pengepul: str = Field(min_length=1)
    harga_beli_kg: float = Field(gt=0)


class Offer(BaseModel):
    pengepul: str = Field(min_length=1)
    harga_beli_kg: float = Field(gt=0)


class RankingBody(BaseModel):
    penawaran: list[Offer] | None = None
    urut: str | None = "biaya"
    top_k: int | None = Field(default=None, ge=1, le=100)


class ExplanationBody(BaseModel):
    hasil: dict


def _raise(status_code: int, message: str, code: str, details=None):
    raise HTTPException(status_code=status_code, detail=error(message, code, details))


def _request(method: str, path: str, payload: dict | None = None):
    url = settings.ai_service_url.rstrip("/") + path
    try:
        with httpx.Client(timeout=settings.ai_service_timeout_seconds) as client:
            response = client.request(method, url, json=payload)
    except httpx.TimeoutException:
        raise
    except httpx.HTTPError:
        raise
    try:
        data = response.json()
    except ValueError:
        data = {}
    return response, data


def _simulation_metadata(data: dict) -> dict:
    result = dict(data) if isinstance(data, dict) else {"result": data}
    result.setdefault("data_basis", "sintetis")
    if result.get("data_basis") in {"sintetis", "synthetic", "synthetic_data"}:
        result.setdefault("peringatan", SIMULATION_WARNING)
    return result


def _map_ai_validation(data: dict):
    raw = data.get("kesalahan") or data.get("errors") or data.get("detail")
    details = []
    if isinstance(raw, list):
        for item in raw:
            if isinstance(item, dict):
                details.append({
                    "field": str(item.get("kolom") or item.get("field") or item.get("loc") or "input"),
                    "message": str(item.get("pesan") or item.get("message") or item.get("msg") or "Nilai tidak valid"),
                })
    elif isinstance(raw, str):
        details.append({"field": "input", "message": raw})
    _raise(422, str(data.get("message") or "Data AI tidak valid"), "VALIDATION_ERROR", details)


def _proxy(method: str, path: str, payload: dict | None = None):
    try:
        response, data = _request(method, path, payload)
    except (httpx.TimeoutException, httpx.HTTPError):
        _raise(503, "Layanan AI sedang tidak tersedia.", "AI_SERVICE_UNAVAILABLE", None)
    if response.status_code == 422:
        _map_ai_validation(data if isinstance(data, dict) else {})
    if response.status_code >= 500 or response.status_code == 404:
        _raise(503, "Layanan AI sedang tidak tersedia.", "AI_SERVICE_UNAVAILABLE", None)
    if not response.is_success:
        _raise(503, "Layanan AI gagal memproses permintaan.", "AI_SERVICE_UNAVAILABLE", None)
    if not isinstance(data, dict):
        _raise(503, "Format respons layanan AI tidak valid.", "AI_INVALID_RESPONSE", None)
    return _simulation_metadata(data)


@router.get("/health")
def ai_health(_: dict = Depends(get_current_user)):
    data = _proxy("GET", "/health")
    return success("Layanan AI tersedia", data)


@router.get("/pengepul")
def ai_pengepul(_: dict = Depends(get_current_user)):
    data = _proxy("GET", f"{AI_PREFIX}/pengepul")
    return success("Daftar pengepul model berhasil diambil", data)


@router.post("/prediksi-rendemen")
def predict_yield(body: PredictionBody, _: dict = Depends(get_current_user)):
    data = _proxy("POST", f"{AI_PREFIX}/prediksi-rendemen", body.model_dump())
    return success("Prediksi rendemen berhasil dibuat", data)


@router.post("/peringkat-pengepul")
def rank_suppliers(body: RankingBody, _: dict = Depends(get_current_user)):
    data = _proxy("POST", f"{AI_PREFIX}/peringkat-pengepul", body.model_dump())
    return success("Peringkat pengepul berhasil dibuat", data)


@router.post("/penjelasan")
def explain_result(body: ExplanationBody, _: dict = Depends(get_current_user)):
    # Kontrak FE mengharuskan endpoint penjelasan selalu mengembalikan 200,
    # termasuk ketika Gen AI atau service AI sedang gagal.
    try:
        data = _proxy("POST", f"{AI_PREFIX}/penjelasan", body.model_dump())
        if "penjelasan" not in data:
            raise ValueError("Missing explanation text")
    except Exception:
        data = {
            "penjelasan": (
                "Penjelasan otomatis sementara tidak tersedia. Hasil yang ditampilkan "
                "tetap merupakan DATA SIMULASI; silakan tinjau angka dan peringatannya "
                "secara langsung sebelum mengambil keputusan."
            ),
            "sumber": "template",
            "data_basis": "sintetis",
        }
    return success("Penjelasan hasil berhasil disiapkan", _simulation_metadata(data))
