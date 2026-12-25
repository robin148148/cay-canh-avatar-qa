# ============================================================
# Dockerfile đóng gói Backend (Render / Fly.io / Railway)
#
# Lưu ý triển khai 2 dịch vụ từ cùng 1 image này:
#  1. Dịch vụ Web (Token Server): dùng lệnh CMD mặc định bên dưới.
#  2. Dịch vụ Worker (LiveKit Agent): ghi đè Start Command thành:
#       python agent.py start
# ============================================================
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8000

WORKDIR /app

# Cài đặt thư viện hệ thống tối thiểu cho kết nối mạng & WebRTC/LiveKit
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# Cài đặt phụ thuộc Python trước để tận dụng Docker cache
COPY requirements.txt .
RUN pip install --upgrade pip && pip install -r requirements.txt

# Sao chép toàn bộ mã nguồn backend và dữ liệu mẫu
COPY token_server.py agent.py rag_service.py phuyen_rag.py ./
COPY data ./data

EXPOSE 8000

# Khởi chạy FastAPI Token Server theo cổng nền tảng (Render/Railway/Fly cung cấp biến $PORT)
CMD ["sh", "-c", "uvicorn token_server:app --host 0.0.0.0 --port ${PORT:-8000}"]
