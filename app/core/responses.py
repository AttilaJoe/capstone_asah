from typing import Any


def success(message: str, data: Any = None) -> dict:
    return {"success": True, "message": message, "data": data}


def error(message: str, code: str, details: Any = None) -> dict:
    return {
        "success": False,
        "message": message,
        "error": {"code": code, "details": [] if details is None else details},
    }
