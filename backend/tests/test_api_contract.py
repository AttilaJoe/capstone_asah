"""Smoke tests for the public API contract.

These tests intentionally do not connect to PostgreSQL. Database CRUD and transaction
integration tests must run separately against a disposable/test database.
"""
import os
import unittest

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql://test:test@127.0.0.1:5432/test_db",
)
os.environ.setdefault(
    "JWT_SECRET",
    "test-only-secret-that-is-long-enough-for-hs256",
)

from fastapi.testclient import TestClient

from app.main import app
from unittest.mock import patch


class ApiContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.client = TestClient(app)
        cls.openapi_paths = app.openapi()["paths"]

    def test_root_uses_success_envelope(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertIs(payload["success"], True)
        self.assertIn("message", payload)
        self.assertIn("data", payload)

    def test_frontend_routes_and_methods_exist(self):
        expected = {
            "/api/v1/auth/login": {"post"},
            "/api/v1/auth/logout": {"post"},
            "/api/v1/auth/me": {"get"},
            "/api/v1/pengepul": {"get", "post"},
            "/api/v1/pengepul/{item_id}": {"get", "put", "delete"},
            "/api/v1/pabrik": {"get", "post"},
            "/api/v1/pabrik/{item_id}": {"get", "put", "delete"},
            "/api/v1/pembelian": {"get", "post"},
            "/api/v1/pembelian/{item_id}": {"get", "put", "delete"},
            "/api/v1/lot": {"get"},
            "/api/v1/lot/{item_id}": {"get"},
            "/api/v1/riwayat/lot/{item_id}": {"get"},
            "/api/v1/kloter-pengeringan": {"get", "post"},
            "/api/v1/kloter-pengeringan/{item_id}": {"get", "put", "delete"},
            "/api/v1/kloter-penggilingan": {"get", "post"},
            "/api/v1/kloter-penggilingan/{item_id}": {"get", "put", "delete"},
            "/api/v1/hasil-produksi": {"get", "post"},
            "/api/v1/hasil-produksi/{item_id}": {"get", "put", "delete"},
            "/api/v1/stok": {"get"},
            "/api/v1/stok/mutasi": {"get"},
            "/api/v1/penjualan": {"get", "post"},
            "/api/v1/penjualan/{item_id}": {"get", "put", "delete"},
            "/api/v1/biaya-operasional": {"get", "post"},
            "/api/v1/dashboard": {"get"},
            "/api/v1/riwayat": {"get"},
            "/api/v1/dokumen/pembelian/{item_id}/nota": {"get"},
            "/api/v1/dokumen/penjualan/{item_id}/invoice": {"get"},
            "/api/v1/dokumen/penjualan/{item_id}/surat-jalan": {"get"},
            "/api/v1/ai/health": {"get"},
            "/api/v1/ai/pengepul": {"get"},
            "/api/v1/ai/prediksi-rendemen": {"post"},
            "/api/v1/ai/peringkat-pengepul": {"post"},
            "/api/v1/ai/penjelasan": {"post"},
        }
        actual_paths = set(self.openapi_paths)
        self.assertEqual(set(expected) - actual_paths, set(), "Some FE API paths are missing")
        for path, methods in expected.items():
            actual_methods = set(self.openapi_paths[path])
            self.assertEqual(
                methods - actual_methods,
                set(),
                f"Missing HTTP methods for {path}",
            )

    def test_product_weight_fields_use_pk_naming(self):
        schemas = self.client.get("/openapi.json").json()["components"]["schemas"]
        for schema_name in ("ProductionBody", "SaleBody"):
            properties = schemas[schema_name]["properties"]
            self.assertIn("berat_pk", properties)
            self.assertNotIn("berat_beras", properties)

    def test_health_reports_database_connection(self):
        with patch("app.main.check_database", return_value=True):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["database"], "connected")

    def test_health_reports_database_unavailable(self):
        with patch("app.main.check_database", side_effect=RuntimeError("unavailable")):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json()["error"]["code"], "DATABASE_UNAVAILABLE")

    def test_protected_route_returns_frontend_error_envelope(self):
        response = self.client.get("/api/v1/pengepul")
        self.assertEqual(response.status_code, 401)
        payload = response.json()
        self.assertIs(payload["success"], False)
        self.assertIn("message", payload)
        self.assertEqual(payload["error"]["code"], "UNAUTHORIZED")
        self.assertIn("details", payload["error"])

    def test_validation_error_uses_frontend_error_envelope(self):
        response = self.client.post("/api/v1/auth/login", json={})
        self.assertEqual(response.status_code, 422)
        payload = response.json()
        self.assertIs(payload["success"], False)
        self.assertEqual(payload["error"]["code"], "VALIDATION_ERROR")
        self.assertIsInstance(payload["error"]["details"], list)


if __name__ == "__main__":
    unittest.main()
