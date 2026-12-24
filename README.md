# Chuyên Gia Cây Cảnh AI — Hỏi–Đáp Giọng Nói Avatar Lip-Sync (Kiến trúc Lai)

Ứng dụng hỏi–đáp giọng nói thời gian thực chuyên sâu lĩnh vực **Chăm sóc cây cảnh** (hoa lá, cây kiểng, bonsai, hoa lan, sen đá, mai vàng, hoa giấy, hoa hồng, mẹo trồng cây), thiết kế theo **kiến trúc Lai (Hybrid)** để tối ưu chi phí:
- **Lớp 0 (0 đồng):** Video FAQ dựng sẵn (`frontend/assets/faq_01.mp4` .. `faq_05.mp4`) + bảng số liệu chi tiết phát tức thì khi bấm nút hoặc khớp từ khóa, **không gọi LiveKit/Simli**.
- **Lớp 1 (Thời gian thực):** Kết nối **LiveKit + Gemini Live API + Simli AvatarSession**, hỗ trợ ngắt lời tự nhiên (barge-in), hỗ trợ **cả chế độ gõ chữ (`USER_TEXT`) cho PC không có Micro**, tách luồng lời nói (2–3 câu ngắn kèm phụ đề trực tiếp `TRANSCRIPT`) và thẻ dữ liệu JSON (`DETAIL_CARD` qua Data Channel), tự dự phòng `AUDIO_ONLY` khi Simli quá tải/hết hạn mức và tự ngắt sau **25 giây im lặng**.
- **Kho tri thức chuyên ngành (`backend/data/knowledge_sample.json`):** Gồm **30 chủ đề chuyên sâu** về chăm sóc cây cảnh & mẹo trồng cây (mai vàng, hoa giấy, hoa hồng, sứ thái, sen đá, hoa lan, bonsai, kiểng cổ, phòng máy lạnh, thủy sinh, nhân giống, phân hữu cơ nhà bếp, mẹo tự nhiên, xử lý theo mùa, cấp cứu cháy phân, sâu bệnh, pH đất, vắng nhà/du lịch, chọn chậu...).
- **Bản đóng gói đơn độc lập (`index.html`):** Giao diện điện thoại mặc định (Mobile-First, hiển thị khung điện thoại gọn đẹp trên PC), nhúng sẵn CSS/JS + 5 FAQ + 30 chủ đề tri thức + 6 video MP4 Base64 — mở dùng được ngay trên điện thoại, `file://`, GitHub Pages hoặc Cloudflare Pages.

---

## Cấu trúc thư mục

```text
cay-canh-avatar-qa/
├── index.html                      # Bản đóng gói 1 tệp đơn (giao diện điện thoại mặc định)
├── build_standalone.py             # Script đóng gói lại index.html khi sửa dữ liệu/UI
├── backend/
│   ├── token_server.py             # FastAPI cấp JWT TTL 15 phút + /health + /api/config + /api/rag/search
│   ├── agent.py                    # LiveKit Agent (Gemini Live + Simli + RAG tool + USER_TEXT + TRANSCRIPT)
│   ├── rag_service.py              # Tra cứu tri thức 2 chế độ: local / supabase
│   ├── data/knowledge_sample.json  # 30 mục tri thức chuyên sâu chăm sóc cây cảnh & mẹo trồng cây
│   ├── requirements.txt
│   ├── .env.example
│   └── Dockerfile                  # Đóng gói sẵn cho Render / Fly.io / Railway
├── frontend/
│   ├── index.html, styles.css, app.js  # Web thuần HTML/CSS/JS + livekit-client CDN
│   ├── faq_config.json                 # 5 câu hỏi FAQ Lớp 0
│   └── assets/                         # idle_loop.mp4 + faq_01.mp4 .. faq_05.mp4
└── README.md
```

---

## Hướng dẫn chạy thử ngay (4 bước)

### Bước 1: Điền cấu hình `.env`
Mở terminal tại thư mục `backend/`, sao chép file mẫu và điền khóa API thật:

```powershell
cd D:\Anti\cay-canh-avatar-qa\backend
copy .env.example .env
```

Điền tối thiểu các khóa sau vào `backend/.env`:
- `LIVEKIT_URL`, `LIVEKIT_API_KEY`, `LIVEKIT_API_SECRET` (lấy tại LiveKit Cloud)
- `GEMINI_API_KEY` (lấy tại Google AI Studio)
- `SIMLI_API_KEY`, `SIMLI_FACE_ID` (tùy chọn — nếu bỏ trống hoặc hết hạn mức, hệ thống tự chuyển mượt sang `AUDIO_ONLY`)
- `RAG_MODE=local` (mặc định chạy ngay trên 30 chủ đề JSON, không cần Supabase)

### Bước 2: Chạy `token_server.py`
Mở cửa sổ terminal thứ nhất tại `backend/`:

```powershell
cd D:\Anti\cay-canh-avatar-qa\backend
.\venv\Scripts\python.exe token_server.py
```

Kiểm tra nhanh sức khỏe máy chủ tại: `http://127.0.0.1:8000/health` (trả `200 OK`, `knowledge_count: 30`).

### Bước 3: Chạy `agent.py`
Mở cửa sổ terminal thứ hai tại `backend/`:

```powershell
cd D:\Anti\cay-canh-avatar-qa\backend
.\venv\Scripts\python.exe agent.py dev
```

*(Khi triển khai production, dùng `python agent.py start`.)*

### Bước 4: Mở giao diện Frontend để thử nghiệm
Mở cửa sổ terminal thứ ba tại thư mục gốc dự án để dùng bản đóng gói `index.html`:

```powershell
cd D:\Anti\cay-canh-avatar-qa
python -m http.server 5500 --bind 127.0.0.1
```

Truy cập `http://127.0.0.1:5500` trên trình duyệt:
- Bấm 5 nút câu hỏi **Lớp 0** để kiểm thử video MP4 + bảng số liệu chi phí **0 đồng**.
- Bấm **“🤖 Kết nối Avatar AI”** để kết nối phòng LiveKit:
  - Trên điện thoại/máy có Micro: nói trực tiếp bằng giọng nói tiếng Việt.
  - Trên PC không có Micro: app tự chuyển sang chế độ **gõ chữ (`USER_TEXT`)**, gửi câu hỏi để Avatar Simli đọc miệng và hiện phụ đề + bảng số liệu.
- Tự động ngắt sau **25 giây im lặng** để khóa chi phí.

---

## Đóng gói lại, triển khai & mở rộng

- **Cập nhật bản đơn `index.html` sau khi sửa dữ liệu hoặc giao diện:**
  ```powershell
  .\backend\venv\Scripts\python.exe build_standalone.py
  ```
- **Backend (Render / Fly.io / Railway):** Build từ `backend/Dockerfile`. Tạo 2 dịch vụ từ cùng image:
  1. Web Service (Token Server): dùng lệnh mặc định `uvicorn token_server:app --host 0.0.0.0 --port ${PORT:-8000}`.
  2. Background Worker (LiveKit Agent): ghi đè Start Command thành `python agent.py start`.
- **Frontend (GitHub Pages / Cloudflare Pages):** Tải `index.html` (hoặc nguyên thư mục `frontend/`) lên hosting tĩnh. Trên giao diện có sẵn mục **“⚙️ Địa chỉ máy chủ Backend”** (hỗ trợ `?backend=https://...`) để trỏ tới URL HTTPS của Token Server.
- **Nâng cấp RAG lên Supabase (`pgvector`):** Đổi `RAG_MODE=supabase`, điền `SUPABASE_URL`, `SUPABASE_KEY` và tạo bảng + hàm SQL `match_plant_knowledge_hybrid` theo chú thích sẵn ở đầu file `backend/rag_service.py`.
- **Thay video Avatar thật:** Thay thế các file `idle_loop.mp4`, `faq_01.mp4` .. `faq_05.mp4` trong `frontend/assets/` (chuẩn H.264, `512x512`, `faststart`) rồi chạy lại `build_standalone.py`.
