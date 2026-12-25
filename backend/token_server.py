"""
FastAPI Token Server cho Ứng dụng Hỏi–Đáp Giọng Nói Avatar Lip-Sync (Chăm sóc Cây cảnh).

Chức năng chính:
- `GET  /health`         : Kiểm tra sức khỏe hệ thống (trả 200 OK).
- `GET  /api/config`     : Trả cấu hình an toàn (không lộ API secret) cho Frontend.
- `POST /api/token`      : Cấp LiveKit JWT Token thời hạn ngắn (TTL mặc định 15 phút).
- `GET  /api/token`      : Hỗ trợ gọi GET tương đương để tiện kiểm thử nhanh.
- `GET  /api/rag/search` : Kiểm thử trực tiếp dịch vụ tra cứu tri thức (`rag_service`).

Chạy trực tiếp:
    python token_server.py
Hoặc qua uvicorn:
    uvicorn token_server:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import datetime
import logging
import os
import secrets
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from livekit import api as lk_api
from pydantic import BaseModel, Field

from rag_service import PlantRAGService
from phuyen_rag import PhuYenRAGService

# Nạp biến môi trường từ file backend/.env (nếu có)
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=ENV_PATH)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("caycanh.token_server")

# ============================================================
# CẤU HÌNH BẢO MẬT & THỜI HẠN TOKEN (ĐIỀU CHỈNH TRONG .env)
# ============================================================
TOKEN_TTL_MINUTES = max(1, min(60, int(os.getenv("TOKEN_TTL_MINUTES", "15"))))
TOKEN_SERVER_PORT = int(os.getenv("PORT", os.getenv("TOKEN_SERVER_PORT", "8000")))

# Lưu ý Production: Thay "*" bằng danh sách domain Frontend cụ thể trong .env,
# ví dụ: ALLOWED_ORIGINS=https://ten-ban.github.io,https://caycanh.pages.dev
raw_origins = os.getenv("ALLOWED_ORIGINS", "*").strip()
ALLOWED_ORIGINS = [o.strip() for o in raw_origins.split(",") if o.strip()] or ["*"]


def _is_configured(value: str | None) -> bool:
    """Kiểm tra biến môi trường đã được điền giá trị thật (không phải chuỗi mẫu)."""
    if not value:
        return False
    lowered = value.strip().lower()
    if not lowered:
        return False
    placeholders = ("your_", "your-", "example.com", "placeholder", "changeme")
    return not any(p in lowered for p in placeholders)


# Khởi tạo ứng dụng FastAPI
app = FastAPI(
    title="Cay Canh AI — LiveKit Token Server",
    description="Cấp JWT Token ngắn hạn (TTL 15 phút) và cung cấp API kiểm tra hệ thống cho Avatar Lip-Sync Lai.",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_credentials=(ALLOWED_ORIGINS != ["*"]),
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
)

# Khởi tạo dịch vụ RAG đa lĩnh vực (dùng chung 1 máy chủ Railway)
rag_service = PlantRAGService()
phuyen_rag = PhuYenRAGService()


def _normalize_domain(raw: str | None) -> str:
    """Chuẩn hóa định danh ngữ cảnh: cay-canh hoặc dulich-phuyen."""
    val = (raw or "").strip().lower()
    if val in ("dulich-phuyen", "phuyen", "phu-yen", "dulich"):
        return "dulich-phuyen"
    return "cay-canh"


class TokenRequest(BaseModel):
    """Dữ liệu yêu cầu cấp LiveKit Token từ Frontend."""

    room_name: str | None = Field(default=None, description="Tên phòng LiveKit (tự sinh nếu bỏ trống)")
    participant_name: str | None = Field(default=None, description="Tên hiển thị của người dùng")
    identity: str | None = Field(default=None, description="Định danh duy nhất trong phòng")
    domain: str | None = Field(default="cay-canh", description="Ngữ cảnh: cay-canh hoặc dulich-phuyen")


def _mint_livekit_token(
    room_name: str | None = None,
    participant_name: str | None = None,
    identity: str | None = None,
    domain: str | None = "cay-canh",
) -> dict[str, Any]:
    """Sinh LiveKit JWT AccessToken có TTL ngắn hạn (mặc định 15 phút)."""
    livekit_url = os.getenv("LIVEKIT_URL", "").strip()
    api_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    api_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()

    if not (_is_configured(livekit_url) and _is_configured(api_key) and _is_configured(api_secret)):
        raise HTTPException(
            status_code=503,
            detail=(
                "Chưa cấu hình LIVEKIT_URL, LIVEKIT_API_KEY hoặc LIVEKIT_API_SECRET trong backend/.env. "
                "Vui lòng sao chép backend/.env.example thành backend/.env và điền khóa LiveKit hợp lệ."
            ),
        )

    norm_domain = _normalize_domain(domain)
    room_prefix = "phuyen" if norm_domain == "dulich-phuyen" else "caycanh"
    default_name = "Du khách Phú Yên" if norm_domain == "dulich-phuyen" else "Người yêu cây"

    safe_room = (room_name or "").strip() or f"{room_prefix}-{secrets.token_hex(4)}"
    safe_identity = (identity or "").strip() or f"user-{secrets.token_hex(4)}"
    safe_name = (participant_name or "").strip() or default_name

    ttl = datetime.timedelta(minutes=TOKEN_TTL_MINUTES)
    expires_at = datetime.datetime.now(datetime.timezone.utc) + ttl

    # Cấp quyền tối thiểu cần thiết cho phiên hỏi–đáp 2 chiều
    grants = lk_api.VideoGrants(
        room_join=True,
        room=safe_room,
        can_publish=True,
        can_subscribe=True,
        can_publish_data=True,
    )

    access_token = (
        lk_api.AccessToken(api_key, api_secret)
        .with_identity(safe_identity)
        .with_name(safe_name)
        .with_grants(grants)
        .with_ttl(ttl)
    )

    jwt_token = access_token.to_jwt()
    logger.info(
        "Đã cấp JWT TTL %d phút cho domain=%s room=%s identity=%s",
        TOKEN_TTL_MINUTES,
        norm_domain,
        safe_room,
        safe_identity,
    )

    return {
        "token": jwt_token,
        "url": livekit_url,
        "domain": norm_domain,
        "room_name": safe_room,
        "identity": safe_identity,
        "participant_name": safe_name,
        "ttl_seconds": int(ttl.total_seconds()),
        "expires_at": expires_at.isoformat(),
    }


@app.get("/health")
async def health_check() -> dict[str, Any]:
    """API kiểm tra sức khỏe hệ thống."""
    return {
        "status": "ok",
        "service": "cay-canh-avatar-token-server",
        "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "rag_mode": rag_service.mode,
        "knowledge_count": rag_service.knowledge_count,
        "phuyen_places_count": phuyen_rag.places_count,
        "supported_domains": ["cay-canh", "dulich-phuyen"],
        "livekit_configured": (
            _is_configured(os.getenv("LIVEKIT_URL"))
            and _is_configured(os.getenv("LIVEKIT_API_KEY"))
            and _is_configured(os.getenv("LIVEKIT_API_SECRET"))
        ),
        "gemini_configured": _is_configured(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
        "simli_configured": (
            _is_configured(os.getenv("SIMLI_API_KEY"))
            and _is_configured(os.getenv("SIMLI_FACE_ID"))
        ),
    }


@app.get("/api/config")
async def get_config() -> dict[str, Any]:
    """API trả thông tin cấu hình công khai (không lộ API secret)."""
    livekit_url = os.getenv("LIVEKIT_URL", "").strip()
    return {
        "domain": "Chăm sóc cây cảnh (hoa lá, cây kiểng, bonsai, hoa lan)",
        "language": "vi-VN",
        "livekit_url": livekit_url if _is_configured(livekit_url) else "",
        "rag_mode": rag_service.mode,
        "token_ttl_minutes": TOKEN_TTL_MINUTES,
        "knowledge_count": rag_service.knowledge_count,
        "allowed_origins": ALLOWED_ORIGINS,
        "services": {
            "livekit_ready": (
                _is_configured(livekit_url)
                and _is_configured(os.getenv("LIVEKIT_API_KEY"))
                and _is_configured(os.getenv("LIVEKIT_API_SECRET"))
            ),
            "gemini_ready": _is_configured(os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")),
            "simli_ready": (
                _is_configured(os.getenv("SIMLI_API_KEY"))
                and _is_configured(os.getenv("SIMLI_FACE_ID"))
            ),
            "supabase_ready": (
                _is_configured(os.getenv("SUPABASE_URL"))
                and _is_configured(os.getenv("SUPABASE_KEY"))
            ),
        },
    }


@app.post("/api/token")
async def create_token_post(payload: TokenRequest | None = None) -> dict[str, Any]:
    """Cấp JWT Token kết nối phòng LiveKit (khuyến nghị gọi POST từ Frontend)."""
    req = payload or TokenRequest()
    return _mint_livekit_token(
        room_name=req.room_name,
        participant_name=req.participant_name,
        identity=req.identity,
        domain=req.domain,
    )


@app.get("/api/token")
async def create_token_get(
    room_name: str | None = Query(default=None),
    participant_name: str | None = Query(default=None),
    identity: str | None = Query(default=None),
    domain: str | None = Query(default="cay-canh"),
) -> dict[str, Any]:
    """Cấp JWT Token kết nối phòng LiveKit qua GET (tiện kiểm thử trên trình duyệt)."""
    return _mint_livekit_token(
        room_name=room_name,
        participant_name=participant_name,
        identity=identity,
        domain=domain,
    )


@app.get("/api/rag/search")
async def search_knowledge(q: str = Query(..., min_length=1, description="Câu hỏi về chăm sóc cây cảnh")) -> dict[str, Any]:
    """Endpoint kiểm thử trực tiếp mô-đun tra cứu tri thức RAG."""
    return await rag_service.search(q)


@app.get("/api/phuyen/search")
async def search_phuyen(q: str = Query(..., min_length=1, description="Câu hỏi du lịch Phú Yên")) -> dict[str, Any]:
    """Endpoint kiểm thử tra cứu 360 địa điểm & cẩm nang Phú Yên."""
    return await phuyen_rag.search(q)


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "token_server:app",
        host="0.0.0.0",
        port=TOKEN_SERVER_PORT,
        reload=False,
    )
