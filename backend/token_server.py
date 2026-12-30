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
import httpx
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


# Danh sách model OpenRouter cho chế độ Chat chữ dự phòng:
# Ưu tiên :free ($0) trước, rơi xuống model trả phí siêu rẻ để đảm bảo 100% hoạt động.
DEFAULT_OPENROUTER_MODELS = (
    "openrouter/free",
    "google/gemma-4-31b-it:free",
    "google/gemini-2.5-flash-lite",
    "openai/gpt-4o-mini",
)

CAYCANH_CHAT_SYSTEM_PROMPT = (
    "Bạn là chuyên gia tư vấn chăm sóc cây cảnh người Việt (hoa lá, cây kiểng, cây nội thất, bonsai, hoa lan, mai vàng, sen đá). "
    "Xưng 'mình' hoặc 'em', gọi người dùng là 'bác' hoặc 'bạn' ấm áp, gần gũi. "
    "Trả lời tiếng Việt ngắn gọn, rõ ràng, thực tế, dễ làm theo (có thể chia gạch đầu dòng ngắn gọn). "
    "Ưu tiên sử dụng dữ liệu chuyên ngành được cung cấp bên dưới nếu có."
)

PHUYEN_CHAT_SYSTEM_PROMPT = (
    "Bạn là hướng dẫn viên du lịch bản địa Phú Yên thân thiện, am hiểu địa điểm tham quan, quán hải sản, đặc sản xứ Nẫu, "
    "quán cà phê đẹp, khách sạn và lịch trình di chuyển. "
    "Xưng 'em', gọi người dùng là 'bác' hoặc 'anh chị' ấm áp, tôn trọng. "
    "Trả lời tiếng Việt ngắn gọn, thực tế, ưu tiên sử dụng danh sách địa điểm được cung cấp bên dưới nếu có."
)


class ChatHistoryMessage(BaseModel):
    role: str = Field(..., description="user hoặc assistant")
    content: str = Field(..., min_length=1, max_length=2000)


class TextChatRequest(BaseModel):
    """Yêu cầu hỏi–đáp bằng chữ (chế độ dự phòng qua OpenRouter)."""

    message: str = Field(..., min_length=1, max_length=1500, description="Câu hỏi của người dùng")
    domain: str | None = Field(default="cay-canh", description="Ngữ cảnh: cay-canh hoặc dulich-phuyen")
    history: list[ChatHistoryMessage] = Field(default_factory=list, description="Lịch sử hội thoại gần nhất (tối đa 6 lượt)")


async def _call_openrouter_chat(
    messages: list[dict[str, str]],
    api_key: str,
) -> tuple[str, str]:
    """Gọi OpenRouter theo chuỗi model dự phòng (:free -> trả phí siêu rẻ)."""
    raw_models = os.getenv("OPENROUTER_CHAT_MODELS", "").strip()
    models = (
        [m.strip() for m in raw_models.split(",") if m.strip()]
        if raw_models
        else list(DEFAULT_OPENROUTER_MODELS)
    )
    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/robin148148/cay-canh-avatar-qa",
        "X-Title": "Chuyen Gia Cay Canh - Chat Du Phong",
    }

    last_err = "Không thể kết nối OpenRouter."
    async with httpx.AsyncClient(timeout=45.0) as client:
        for model_id in models:
            try:
                resp = await client.post(
                    url,
                    headers=headers,
                    json={
                        "model": model_id,
                        "messages": messages,
                        "temperature": 0.4,
                        "max_tokens": 700,
                    },
                )
                if resp.status_code != 200:
                    last_err = f"{model_id} trả HTTP {resp.status_code}: {resp.text[:200]}"
                    logger.warning("OpenRouter fallback lỗi: %s", last_err)
                    continue
                body = resp.json()
                choices = body.get("choices") or []
                reply = ""
                if choices and isinstance(choices[0], dict):
                    reply = str((choices[0].get("message") or {}).get("content") or "").strip()
                if not reply:
                    last_err = f"{model_id} trả nội dung rỗng"
                    continue
                served = str(body.get("model") or model_id)
                return reply, served
            except Exception as exc:
                last_err = f"{model_id}: {exc}"
                logger.warning("OpenRouter exception: %s", last_err)
                continue

    raise RuntimeError(last_err)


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
        "openrouter_configured": _is_configured(os.getenv("OPENROUTER_API_KEY")),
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
            "openrouter_ready": _is_configured(os.getenv("OPENROUTER_API_KEY")),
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


@app.post("/api/chat")
async def text_chat_fallback(req: TextChatRequest) -> dict[str, Any]:
    """
    Chế độ Chat chữ dự phòng qua OpenRouter + RAG cục bộ.
    Hoạt động độc lập khi người dùng không bật micro hoặc khi Gemini Live / LiveKit / Simli gián đoạn.
    """
    question = req.message.strip()
    if not question:
        raise HTTPException(status_code=400, detail="Vui lòng nhập câu hỏi.")

    norm_domain = _normalize_domain(req.domain)
    rag_context = ""
    detail_card: dict[str, Any] | None = None
    rag_found = False

    try:
        if norm_domain == "dulich-phuyen":
            rag_res = await phuyen_rag.search(question)
            rag_found = bool(rag_res.get("found"))
            if rag_found:
                rag_context = str(rag_res.get("voice_summary") or "")
                places = rag_res.get("places") or []
                if places:
                    lines = [
                        f"- {p.get('name', '')} ({p.get('district', '')}): {p.get('summary', '')}"
                        for p in places[:5]
                    ]
                    rag_context = (rag_context + "\n" + "\n".join(lines)).strip()
                    detail_card = {
                        "title": f"Gợi ý Phú Yên: {question}",
                        "summary": str(rag_res.get("voice_summary") or ""),
                        "content": "\n".join(lines),
                        "source_ref": "Cẩm nang Phú Yên Atlas",
                    }
        else:
            rag_res = await rag_service.search(question)
            top = rag_res.get("top_match")
            top_score = float(top.get("score") or 0.0) if isinstance(top, dict) else 0.0
            # Chỉ gắn thẻ RAG khi độ khớp thực sự cao (>= 0.35), tránh khớp nhầm từ đồng âm
            if bool(rag_res.get("found")) and isinstance(top, dict) and top_score >= 0.35:
                rag_found = True
                detail_card = top
                rag_context = (
                    f"Tiêu đề: {top.get('title', '')}\n"
                    f"Tóm tắt: {top.get('summary', '')}\n"
                    f"Chi tiết: {top.get('content', '')}\n"
                    f"Nguồn: {top.get('source_ref', '')}"
                ).strip()
    except Exception as exc:
        logger.warning("RAG search failed during /api/chat: %s", exc)

    openrouter_key = os.getenv("OPENROUTER_API_KEY", "").strip()
    if not _is_configured(openrouter_key):
        if detail_card:
            return {
                "reply": str(detail_card.get("summary") or detail_card.get("content") or ""),
                "model": "local-rag",
                "domain": norm_domain,
                "rag_found": True,
                "detail_card": detail_card,
            }
        raise HTTPException(
            status_code=503,
            detail="Chế độ Chat chữ dự phòng chưa được cấu hình OPENROUTER_API_KEY trên máy chủ.",
        )

    system_prompt = (
        PHUYEN_CHAT_SYSTEM_PROMPT if norm_domain == "dulich-phuyen" else CAYCANH_CHAT_SYSTEM_PROMPT
    )
    if rag_context:
        system_prompt += f"\n\n--- DỮ LIỆU TRA CỨU CHUYÊN NGÀNH ---\n{rag_context}"

    messages: list[dict[str, str]] = [{"role": "system", "content": system_prompt}]
    for item in req.history[-6:]:
        role = "assistant" if item.role == "assistant" else "user"
        messages.append({"role": role, "content": item.content.strip()})
    messages.append({"role": "user", "content": question})

    try:
        reply, served_model = await _call_openrouter_chat(messages, openrouter_key)
        logger.info("OpenRouter /api/chat OK (domain=%s, model=%s)", norm_domain, served_model)
        return {
            "reply": reply,
            "model": served_model,
            "domain": norm_domain,
            "rag_found": rag_found,
            "detail_card": detail_card,
        }
    except Exception as exc:
        logger.error("OpenRouter /api/chat failed: %s", exc)
        if detail_card:
            return {
                "reply": str(detail_card.get("summary") or detail_card.get("content") or ""),
                "model": "local-rag-fallback",
                "domain": norm_domain,
                "rag_found": True,
                "detail_card": detail_card,
            }
        raise HTTPException(
            status_code=502,
            detail="Hệ thống Chat chữ dự phòng đang tạm bận. Bác vui lòng thử lại sau ít giây nhé.",
        )


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(
        "token_server:app",
        host="0.0.0.0",
        port=TOKEN_SERVER_PORT,
        reload=False,
    )
