"""
LiveKit Agent thời gian thực cho Ứng dụng Hỏi–Đáp Giọng Nói Avatar Lip-Sync (Chăm sóc Cây cảnh).

Kiến trúc & luồng xử lý:
1. Dùng `AgentServer` + `@server.rtc_session()` của `livekit-agents` v1.9.x.
2. Kết nối `google.realtime.RealtimeModel` (Gemini Live API) hỗ trợ ngắt lời tự nhiên (barge-in).
3. Tích hợp công cụ `@function_tool` tên `tra_cuu_chuyen_nganh(cau_hoi)`:
   - Tra cứu qua `rag_service.py` (`local` hoặc `supabase`).
   - Đẩy toàn bộ dữ liệu chi tiết (tiêu đề, bảng số liệu, trích dẫn nguồn) về Frontend
     qua LiveKit Data Channel (`{"type": "DETAIL_CARD", "data": ...}`, `reliable=True`).
   - Chỉ trả về cho Gemini đoạn tóm tắt ngắn **2–3 câu cốt lõi** để Avatar đọc miệng
     (~10–15 giây), giúp giảm tối đa phút render Simli và Audio Token.
4. Kết nối `simli.AvatarSession` với cơ chế dự phòng an toàn (**Audio-only Fallback**):
   - Nếu thiếu khóa Simli hoặc Simli báo lỗi (hết hạn mức / vượt số phiên đồng thời),
     gửi `{"type": "MODE_CHANGE", "mode": "AUDIO_ONLY"}` về Frontend và tiếp tục
     duy trì hội thoại giọng nói bình thường với Gemini.

Chạy thử (chế độ phát triển):
    python agent.py dev

Chạy production (Render / Fly.io / Railway):
    python agent.py start
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from pathlib import Path
from typing import Any

from dotenv import load_dotenv
from livekit import rtc
from livekit.agents import (
    Agent,
    AgentServer,
    AgentSession,
    JobContext,
    RunContext,
    cli,
    function_tool,
)
from livekit.plugins import google, simli

from rag_service import PlantRAGService
from phuyen_rag import PhuYenRAGService

# Nạp biến môi trường từ backend/.env (nếu có)
ENV_PATH = Path(__file__).resolve().parent / ".env"
load_dotenv(dotenv_path=ENV_PATH)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger("caycanh.agent")

# ============================================================
# HƯỚNG DẪN NHÂN CÁCH & QUY TẮC TÁCH LUỒNG LỜI NÓI / DỮ LIỆU
# ============================================================
SYSTEM_INSTRUCTIONS = """
Bạn là chuyên gia tư vấn chăm sóc cây cảnh người Việt (hoa lá, cây kiểng, cây nội thất, bonsai, hoa lan).
Phong cách giao tiếp:
- Xưng "mình" hoặc "em", gọi người dùng là "bác" hoặc "bạn" một cách ấm áp, tôn trọng, dễ nghe.
- Luôn nói tiếng Việt tự nhiên, rõ ràng, súc tích.

Quy tắc quan trọng nhất (Tách luồng Lời nói & Dữ liệu trực quan):
1. Khi người dùng hỏi bất kỳ câu nào về kỹ thuật chăm sóc, tưới nước, vàng lá, thối rễ, giá thể,
   bón phân, kích hoa, sâu bệnh, hoa lan, cắt tỉa, thay chậu hay ánh sáng, HÃY LUÔN GỌI công cụ
   `tra_cuu_chuyen_nganh` trước khi trả lời.
2. Sau khi nhận kết quả từ công cụ, CHỈ ĐỌC MIỆNG tối đa 2 đến 3 câu cốt lõi (khoảng 10–15 giây).
   Tuyệt đối không đọc dài dòng cả bảng số liệu, không đọc ký tự markdown, không đọc gạch đầu dòng.
3. Nhắc nhẹ một câu ngắn rằng bảng số liệu chi tiết và nguồn trích dẫn đã hiển thị trên màn hình.
4. Nếu người dùng ngắt lời giữa chừng, dừng ngay và lắng nghe câu hỏi mới một cách tự nhiên.
""".strip()

PHUYEN_SYSTEM_INSTRUCTIONS = """
Bạn là hướng dẫn viên du lịch bản địa Phú Yên thân thiện, hiểu biết sâu về địa điểm tham quan, quán hải sản,
đặc sản xứ Nẫu, quán cà phê đẹp, khách sạn/resort, thời tiết và lịch trình di chuyển.
Phong cách giao tiếp:
- Xưng "em", gọi người dùng là "bác" hoặc "anh chị" một cách ấm áp, dễ nghe, tôn trọng.
- Luôn nói tiếng Việt tự nhiên, rõ ràng, súc tích.

Quy tắc quan trọng nhất (Tách luồng Lời nói & Bản đồ trực quan):
1. Khi người dùng hỏi bất kỳ câu nào về địa điểm, ăn gì, hải sản, cà phê, khách sạn, resort, lịch trình,
   thời tiết hay đường đi tại Phú Yên, HÃY LUÔN GỌI công cụ `tra_cuu_du_lich_phu_yen` trước khi trả lời.
2. Sau khi nhận kết quả từ công cụ, CHỈ ĐỌC MIỆNG tối đa 2 đến 3 câu cốt lõi (khoảng 10–14 giây).
   Tuyệt đối không đọc dài dòng cả bảng, không đọc ký tự markdown, không đọc đường dẫn web hay tọa độ.
3. Nhắc nhẹ một câu ngắn rằng các địa điểm kèm nút xem bản đồ và chỉ đường đã hiển thị ngay trên màn hình.
4. Nếu người dùng ngắt lời giữa chừng, dừng ngay và lắng nghe câu hỏi mới một cách tự nhiên.
""".strip()


def _is_configured(value: str | None) -> bool:
    """Kiểm tra khóa cấu hình có phải giá trị thật (không phải chuỗi mẫu)."""
    if not value:
        return False
    lowered = value.strip().lower()
    if not lowered:
        return False
    placeholders = ("your_", "your-", "example.com", "placeholder", "changeme")
    return not any(p in lowered for p in placeholders)


async def _publish_json(room: rtc.Room, payload: dict[str, Any]) -> None:
    """Gửi thông điệp JSON đáng tin cậy về Frontend qua LiveKit Data Channel."""
    try:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        await room.local_participant.publish_data(raw, reliable=True)
    except Exception as exc:
        logger.warning("Không gửi được dữ liệu qua LiveKit Data Channel: %s", exc)


class CayCanhAgent(Agent):
    """Agent chuyên ngành chăm sóc cây cảnh có gắn công cụ tra cứu RAG."""

    def __init__(self, room: rtc.Room, rag_service: PlantRAGService) -> None:
        super().__init__(instructions=SYSTEM_INSTRUCTIONS)
        self._room = room
        self._rag = rag_service

    @function_tool
    async def tra_cuu_chuyen_nganh(self, context: RunContext, cau_hoi: str) -> str:
        """Tra cứu kiến thức kỹ thuật chăm sóc cây cảnh (lịch tưới, vàng lá, giá thể, bón phân, sâu bệnh, hoa lan, bonsai, ánh sáng).

        Args:
            cau_hoi: Câu hỏi hoặc từ khóa chuyên ngành cần tra cứu từ người dùng.
        """
        logger.info("Đang tra cứu chuyên ngành: %s", cau_hoi)
        result = await self._rag.search(cau_hoi, top_k=3)

        # Đẩy TOÀN BỘ dữ liệu chi tiết (tiêu đề, bảng số liệu, nguồn trích dẫn) lên màn hình Frontend
        top_match = result.get("top_match")
        if top_match:
            detail_payload = {
                "type": "DETAIL_CARD",
                "data": {
                    "id": top_match.get("id"),
                    "query": cau_hoi,
                    "title": top_match.get("title"),
                    "summary": top_match.get("summary"),
                    "content": top_match.get("content"),
                    "source_ref": top_match.get("source_ref"),
                    "table_data": top_match.get("table_data"),
                    "related": result.get("related", []),
                    "rag_mode": result.get("mode", self._rag.mode),
                },
            }
            await _publish_json(self._room, detail_payload)
            logger.info("Đã gửi DETAIL_CARD (%s) về Frontend qua Data Channel.", top_match.get("id"))
        else:
            # Nếu không khớp mục nào trong kho, vẫn thông báo nhẹ để người dùng nắm được
            await _publish_json(
                self._room,
                {
                    "type": "DETAIL_CARD",
                    "data": {
                        "id": "not-found",
                        "query": cau_hoi,
                        "title": "Chưa có bảng dữ liệu khớp hoàn toàn",
                        "summary": result.get("voice_summary", ""),
                        "content": (
                            "Chuyên gia AI vẫn sẽ tư vấn ngắn gọn theo câu hỏi của bác. "
                            "Bác có thể nêu rõ tên cây cảnh, vị trí đặt và triệu chứng lá hoặc đất để kết quả sát hơn."
                        ),
                        "source_ref": "Hệ thống Chuyên gia Cây cảnh AI",
                        "table_data": None,
                        "related": [],
                        "rag_mode": result.get("mode", self._rag.mode),
                    },
                },
            )

        # CHỈ trả về đoạn tóm tắt ngắn 2–3 câu cho Gemini để tiết kiệm token âm thanh & phút render Simli
        voice_summary = str(result.get("voice_summary", "")).strip()
        return (
            f"Tóm tắt cốt lõi (hãy đọc tự nhiên tối đa 2-3 câu ngắn, không đọc cả bảng): {voice_summary}"
        )


class PhuYenTourAgent(Agent):
    """Agent hướng dẫn viên du lịch Phú Yên tra cứu 360 địa điểm & cẩm nang."""

    def __init__(self, room: rtc.Room, rag_service: PhuYenRAGService) -> None:
        super().__init__(instructions=PHUYEN_SYSTEM_INSTRUCTIONS)
        self._room = room
        self._rag = rag_service

    @function_tool
    async def tra_cuu_du_lich_phu_yen(self, context: RunContext, cau_hoi: str) -> str:
        """Tra cứu 360 địa điểm thực tế & cẩm nang du lịch Phú Yên (ăn uống, hải sản, cà phê, khách sạn, tham quan, lịch trình, thời tiết).

        Args:
            cau_hoi: Câu hỏi hoặc từ khóa du lịch Phú Yên từ người dùng.
        """
        logger.info("Đang tra cứu du lịch Phú Yên: %s", cau_hoi)
        result = await self._rag.search(cau_hoi, top_k=4)

        top_match = result.get("top_match")
        if top_match:
            detail_payload = {
                "type": "DETAIL_CARD",
                "data": {
                    "id": top_match.get("id"),
                    "query": cau_hoi,
                    "title": top_match.get("title"),
                    "summary": top_match.get("summary"),
                    "content": top_match.get("content"),
                    "source_ref": top_match.get("source_ref"),
                    "table_data": top_match.get("table_data"),
                    "places": top_match.get("places", []),
                    "related": result.get("related", []),
                    "rag_mode": result.get("mode", "phuyen-local"),
                },
            }
            await _publish_json(self._room, detail_payload)
            logger.info(
                "Đã gửi DETAIL_CARD Phú Yên (%s, %d địa điểm) về Frontend.",
                top_match.get("id"),
                len(top_match.get("places", [])),
            )
        else:
            await _publish_json(
                self._room,
                {
                    "type": "DETAIL_CARD",
                    "data": {
                        "id": "phuyen-not-found",
                        "query": cau_hoi,
                        "title": "Chưa tìm thấy địa điểm khớp hoàn toàn",
                        "summary": result.get("voice_summary", ""),
                        "content": (
                            "Bác thử nêu rõ tên khu vực (Tuy Hòa, Tuy An, Sông Cầu, Đông Hòa...) "
                            "hoặc loại hình (hải sản, cà phê, resort, tham quan) nhé."
                        ),
                        "source_ref": "Phú Yên Atlas",
                        "table_data": None,
                        "places": [],
                        "related": [],
                        "rag_mode": "phuyen-local",
                    },
                },
            )

        voice_summary = str(result.get("voice_summary", "")).strip()
        return (
            f"Tóm tắt cốt lõi (hãy đọc tự nhiên tối đa 2-3 câu ngắn, không đọc cả bảng): {voice_summary}"
        )


# Khởi tạo AgentServer theo chuẩn mới của livekit-agents
server = AgentServer()
rag_service = PlantRAGService()
phuyen_rag_service = PhuYenRAGService()


@server.rtc_session()
async def entrypoint(ctx: JobContext) -> None:
    """Hàm khởi chạy mỗi khi có người dùng tham gia phòng LiveKit."""
    await ctx.connect()
    room_name = (ctx.room.name or "").strip()
    is_phuyen = room_name.lower().startswith("phuyen-")
    logger.info(
        "Agent đã kết nối vào phòng: %s (ngữ cảnh=%s)",
        room_name,
        "dulich-phuyen" if is_phuyen else "cay-canh",
    )

    # Đọc khóa Gemini linh hoạt (ưu tiên GEMINI_API_KEY, tương thích GOOGLE_API_KEY)
    gemini_api_key = (
        os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or ""
    ).strip()
    if gemini_api_key:
        os.environ.setdefault("GOOGLE_API_KEY", gemini_api_key)

    gemini_model = os.getenv("GEMINI_LIVE_MODEL", "").strip()
    gemini_voice = os.getenv("GEMINI_VOICE", "Aoede").strip() or "Aoede"

    active_instructions = PHUYEN_SYSTEM_INSTRUCTIONS if is_phuyen else SYSTEM_INSTRUCTIONS

    # Khởi tạo Gemini Live API qua plugin google.realtime
    rt_kwargs: dict[str, Any] = {
        "voice": gemini_voice,
        "instructions": active_instructions,
        "temperature": 0.6,
    }
    if gemini_api_key:
        rt_kwargs["api_key"] = gemini_api_key
    if gemini_model:
        rt_kwargs["model"] = gemini_model

    realtime_llm = google.realtime.RealtimeModel(**rt_kwargs)

    # Khởi tạo AgentSession (bật ngắt lời tự nhiên Barge-in)
    session = AgentSession(
        llm=realtime_llm,
        allow_interruptions=True,
    )

    # Cơ chế dự phòng (Audio-only Fallback) khi Simli chưa cấu hình hoặc vượt hạn mức
    simli_api_key = os.getenv("SIMLI_API_KEY", "").strip()
    simli_face_id = os.getenv("SIMLI_FACE_ID", "").strip()
    avatar_started = False

    if _is_configured(simli_api_key) and _is_configured(simli_face_id):
        try:
            avatar = simli.AvatarSession(
                simli_config=simli.SimliConfig(
                    api_key=simli_api_key,
                    face_id=simli_face_id,
                    max_idle_time=30,
                )
            )
            await avatar.start(session, room=ctx.room)
            avatar_started = True
            logger.info("Đã khởi động thành công Simli AvatarSession (face_id=%s).", simli_face_id)
            await _publish_json(ctx.room, {"type": "MODE_CHANGE", "mode": "AVATAR_VIDEO"})
        except Exception as exc:
            logger.warning(
                "Không khởi tạo được Simli AvatarSession (%s). Chuyển sang chế độ AUDIO_ONLY.",
                exc,
            )
            await _publish_json(
                ctx.room,
                {
                    "type": "MODE_CHANGE",
                    "mode": "AUDIO_ONLY",
                    "reason": f"Simli tạm thời không khả dụng: {exc}",
                },
            )
    else:
        logger.warning(
            "Thiếu SIMLI_API_KEY hoặc SIMLI_FACE_ID hợp lệ — tự động chạy chế độ AUDIO_ONLY."
        )
        await _publish_json(
            ctx.room,
            {
                "type": "MODE_CHANGE",
                "mode": "AUDIO_ONLY",
                "reason": "Chưa cấu hình Simli Avatar",
            },
        )

    # Bắt đầu phiên hội thoại giọng nói chính theo đúng ngữ cảnh phòng
    agent: Agent = (
        PhuYenTourAgent(room=ctx.room, rag_service=phuyen_rag_service)
        if is_phuyen
        else CayCanhAgent(room=ctx.room, rag_service=rag_service)
    )
    await session.start(
        room=ctx.room,
        agent=agent,
    )

    # Hỗ trợ câu hỏi văn bản (USER_TEXT) qua LiveKit Data Channel cho PC không có Micro
    async def _handle_user_text_async(user_text: str) -> None:
        try:
            logger.info("Đang trả lời câu hỏi văn bản từ người dùng: %s", user_text)
            await session.generate_reply(user_input=user_text, input_modality="text")
        except Exception as exc:
            logger.warning("Lỗi xử lý câu hỏi văn bản USER_TEXT: %s", exc)

    @ctx.room.on("data_received")
    def _on_data_received(packet: rtc.DataPacket) -> None:
        try:
            payload = json.loads(packet.data.decode("utf-8"))
        except Exception:
            return
        if not isinstance(payload, dict) or payload.get("type") != "USER_TEXT":
            return
        text = str(payload.get("text", "")).strip()
        if not text:
            return
        asyncio.create_task(_handle_user_text_async(text))

    # Đẩy phụ đề trực tiếp lời Avatar vừa nói về Frontend qua Data Channel
    @session.on("conversation_item_added")
    def _on_conversation_item_added(ev: Any) -> None:
        item = getattr(ev, "item", None)
        if getattr(item, "role", None) != "assistant":
            return
        text = (getattr(item, "text_content", None) or "").strip()
        if not text:
            return
        asyncio.create_task(
            _publish_json(
                ctx.room,
                {"type": "TRANSCRIPT", "role": "assistant", "text": text},
            )
        )

    mode_note = "kèm video Avatar Lip-Sync" if avatar_started else "ở chế độ giọng nói"
    logger.info("Phiên hỏi–đáp đã sẵn sàng %s.", mode_note)

    # Chờ thông minh tối đa 0.6s (kết thúc ngay khi track video của Simli đã publish)
    if avatar_started:
        for _ in range(6):
            has_avatar_video = any(
                p.identity == "simli-avatar-agent" and len(p.track_publications) > 0
                for p in ctx.room.remote_participants.values()
            )
            if has_avatar_video:
                await asyncio.sleep(0.2)
                break
            await asyncio.sleep(0.1)
    else:
        await asyncio.sleep(0.3)

    # Lời chào mở đầu ngắn gọn 1 câu theo đúng ngữ cảnh để Gemini sinh âm thanh cực nhanh
    greeting_text = (
        "Chào bác, hướng dẫn viên Phú Yên đây ạ! Bác muốn tìm điểm chơi hay quán ngon nào?"
        if is_phuyen
        else "Chào bác, chuyên gia cây cảnh đây ạ! Bác cần hỏi về cây nào?"
    )
    await session.generate_reply(
        instructions=(
            "Nói đúng 1 câu chào ngắn gọn, ấm áp bằng tiếng Việt (khoảng 12–16 từ): "
            f"\"{greeting_text}\""
        )
    )


if __name__ == "__main__":
    cli.run_app(server)
