"""
Mô-đun tra cứu tri thức Du lịch Phú Yên (PhuYenRAGService).

Kết hợp:
1. Kho 360 địa điểm thực tế từ Phú Yên Atlas (`data/phuyen_places.json`).
2. 6 bài cẩm nang chuẩn hóa (lịch trình 2N1Đ, 3N2Đ, đặc sản, thời tiết/mùa đẹp,
   di chuyển, top điểm biểu tượng) cho các câu hỏi tổng quát.

Thuật toán tìm kiếm tiếng Việt bỏ dấu có tăng trọng số theo:
- Ý định danh mục (ẩm thực/hải sản, cà phê, khách sạn/resort, tham quan, ăn chơi).
- Ý định khu vực (9 huyện/thị xã/TP tại Phú Yên).
- Khớp trực tiếp tên địa danh nổi tiếng.
"""

from __future__ import annotations

import json
import logging
import re
import unicodedata
from pathlib import Path
from typing import Any

logger = logging.getLogger("phuyen.rag")

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_PLACES_PATH = BASE_DIR / "data" / "phuyen_places.json"

VI_STOPWORDS = {
    "la", "va", "cua", "cho", "voi", "cac", "nhung", "mot", "nhu", "the", "nao",
    "thi", "ma", "hay", "hoac", "khi", "trong", "ngoai", "tren", "duoi", "nay",
    "kia", "co", "khong", "duoc", "bi", "se", "dang", "da", "rat", "lam", "sao",
    "gi", "hoi", "minh", "ban", "toi", "em", "anh", "chi", "bac", "chu", "coi",
    "ve", "o", "tai", "tu", "den", "nen", "can", "phai", "bao", "nhieu", "it",
    "muon", "di", "xem", "tim", "goi", "y", "phu", "yen", "du", "lich", "cho",
    "ngon", "dep", "nhat", "gan", "dau", "nao", "nhi", "nhe", "a", "voi",
}

CATEGORY_INTENTS: list[tuple[str, list[str]]] = [
    (
        "Nhà hàng / Quán ăn",
        [
            "hai san", "quan an", "nha hang", "an uong", "an trua", "an toi", "an sang",
            "an gi", "dac san", "mat ca ngu", "so huyet", "banh canh", "com ga",
            "banh hoi", "banh xeo", "cha dong", "tom hum", "oc", "mon ngon", "bun ca",
            "goi ca", "nem nuong", "buffet", "lau", "nuong", "an vat",
        ],
    ),
    (
        "Cà phê",
        [
            "ca phe", "cafe", "coffee", "tra sua", "tiem tra", "view bien", "quan nuoc",
            "do uong", "banh ngot", "check in quan", "song ao",
        ],
    ),
    (
        "Khách sạn / Resort",
        [
            "khach san", "resort", "homestay", "villa", "nha nghi", "luu tru", "o dau",
            "nghi duong", "dat phong", "cho o", "khach san view bien", "bungalow",
        ],
    ),
    (
        "Điểm tham quan",
        [
            "tham quan", "dia diem", "thang canh", "di dau", "bai bien", "ganh da dia",
            "mui dien", "bai mon", "bai xep", "thap nghinh phong", "thap nhan",
            "dam o loan", "hon yen", "mang lang", "vung ro", "nhat tu son",
            "cu lao mai nha", "van hoa", "vinh xuan dai", "thac", "chua", "hai dang",
        ],
    ),
    (
        "Ăn chơi & Giải trí",
        [
            "an choi", "giai tri", "vui choi", "buoi toi", "di dem", "cho dem",
            "bar", "pub", "lounge", "karaoke", "trai nghiem", "hoat dong", "cam trai",
        ],
    ),
]

DISTRICT_INTENTS: list[tuple[str, list[str]]] = [
    ("TP. Tuy Hòa", ["tuy hoa", "nghinh phong", "thap nhan", "duong doc lap"]),
    ("Huyện Tuy An", ["tuy an", "ganh da dia", "dam o loan", "mang lang", "hon yen", "bai xep", "xa an hai", "xa an chan"]),
    ("TX. Sông Cầu", ["song cau", "xuan dai", "bai om", "bai rang", "nhat tu son", "cu lao", "tu nham", "bai san ho", "xuan hai", "xuan canh"]),
    ("TX. Đông Hòa", ["dong hoa", "mui dien", "bai mon", "vung ro", "hoa xuan nam", "dai lanh", "deo ca"]),
    ("Huyện Sông Hinh", ["song hinh", "song ba"]),
    ("Huyện Đồng Xuân", ["dong xuan", "la hai", "thac vuc hom", "phu mo"]),
    ("Huyện Sơn Hòa", ["son hoa", "van hoa", "cao nguyen van hoa", "nha tho bac ho"]),
    ("Huyện Phú Hòa", ["phu hoa", "luong van chanh", "thanh ho"]),
    ("Huyện Tây Hòa", ["tay hoa", "nui da bia", "dong cam", "hoa thinh"]),
]

FAMOUS_LANDMARKS: list[str] = [
    "ganh da dia",
    "mui dien",
    "bai mon",
    "bai xep",
    "thap nghinh phong",
    "thap nhan",
    "dam o loan",
    "hon yen",
    "nha tho mang lang",
    "vung ro",
    "nhat tu son",
    "cu lao mai nha",
    "cao nguyen van hoa",
    "vinh xuan dai",
    "zannier",
    "stelia",
    "sala tuy hoa",
    "rosa alba",
]

CURATED_GUIDES: list[dict[str, Any]] = [
    {
        "id": "guide-lich-trinh-2n1d",
        "title": "Lịch trình Phú Yên 2 ngày 1 đêm",
        "keywords": ["lich trinh 2 ngay", "2n1d", "2 ngay 1 dem", "lich trinh", "di 2 ngay", "ke hoach", "tu tuc", "tham quan 2 ngay"],
        "voice_summary": (
            "Đi Phú Yên 2 ngày 1 đêm, ngày đầu bác đi tuyến Bắc gồm Nhà thờ Mằng Lăng, Gành Đá Đĩa, ăn sò huyết Đầm Ô Loan rồi ngắm chiều ở Bãi Xép. "
            "Ngày hai đi tuyến Nam đón bình minh Mũi Điện, ghé vịnh Vũng Rô và chiều dạo Tháp Nghinh Phong. "
            "Em đã hiện bảng lịch trình kèm các điểm nổi bật ngay trên màn hình để bác bấm xem bản đồ ạ."
        ),
        "content": (
            "Ngày 1 (Tuyến Bắc Phú Yên — khoảng 70 km khứ hồi từ Tuy Hòa): "
            "Sáng ghé Nhà thờ Mằng Lăng cổ kính, sau đó tham quan Gành Đá Đĩa độc đáo. "
            "Trưa thưởng thức sò huyết, hải sản tươi trên Đầm Ô Loan. Chiều tắm biển và chụp ảnh ở Bãi Xép — phim trường Hoa Vàng Trên Cỏ Xanh. "
            "Tối dạo Tháp Nghinh Phong, ăn mắt cá ngừ đại dương và bánh canh hẹ tại trung tâm Tuy Hòa.\n\n"
            "Ngày 2 (Tuyến Nam Phú Yên — khoảng 75 km khứ hồi): "
            "Sáng sớm đón bình minh tại Hải đăng Mũi Điện — Bãi Môn, sau đó ngắm cảnh vịnh Vũng Rô lịch sử. "
            "Trưa về Tuy Hòa ăn cơm gà, mua đặc sản bò một nắng, muối kiến vàng rồi chiều ghé Tháp Nhạn trước khi ra sân bay hoặc ga."
        ),
        "table_data": {
            "columns": ["Thời gian", "Tuyến đường", "Điểm dừng chính", "Gợi ý ẩm thực"],
            "rows": [
                ["Ngày 1 — Sáng", "Bắc Phú Yên", "Nhà thờ Mằng Lăng, Gành Đá Đĩa", "Bánh hỏi lòng heo Hòa Đa"],
                ["Ngày 1 — Trưa/Chiều", "Tuy An → Tuy Hòa", "Đầm Ô Loan, Bãi Xép", "Sò huyết, cua huỳnh đế Ô Loan"],
                ["Ngày 1 — Tối", "TP. Tuy Hòa", "Tháp Nghinh Phong, phố biển", "Mắt cá ngừ đại dương, bánh canh hẹ"],
                ["Ngày 2 — Sáng", "Nam Phú Yên", "Mũi Điện, Bãi Môn, Vũng Rô", "Bánh mì / bún cá sáng Tuy Hòa"],
                ["Ngày 2 — Trưa/Chiều", "TP. Tuy Hòa", "Tháp Nhạn, mua quà đặc sản", "Cơm gà Phú Yên, chả dông"],
            ],
        },
        "suggested_names": ["Gành Đá Đĩa", "Mũi Điện", "Tháp Nghinh Phong", "Bãi Xép"],
    },
    {
        "id": "guide-lich-trinh-3n2d",
        "title": "Lịch trình Phú Yên 3 ngày 2 đêm",
        "keywords": ["lich trinh 3 ngay", "3n2d", "3 ngay 2 dem", "di 3 ngay", "lich trinh dai"],
        "voice_summary": (
            "Với 3 ngày 2 đêm, hai ngày đầu bác đi trọn tuyến Bắc Gành Đá Đĩa — Đầm Ô Loan và tuyến Nam Mũi Điện — Vũng Rô. "
            "Ngày thứ ba bác thong thả khám phá Hòn Yến, Vịnh Xuân Đài ở Sông Cầu hoặc lên Cao nguyên Vân Hòa mát mẻ. "
            "Các điểm gợi ý đã hiện trên màn hình để bác bấm xem vị trí trực tiếp ạ."
        ),
        "content": (
            "Ngày 1: Tuyến Bắc (Nhà thờ Mằng Lăng – Gành Đá Đĩa – Đầm Ô Loan – Bãi Xép – Tháp Nghinh Phong buổi tối).\n"
            "Ngày 2: Tuyến Nam (Đón bình minh Mũi Điện – Bãi Môn – Vịnh Vũng Rô – chiều cà phê biển Tuy Hòa & Tháp Nhạn).\n"
            "Ngày 3: Chọn 1 trong 2 nhánh nhẹ nhàng — (1) Biển đảo phía Bắc: Hòn Yến, Nhất Tự Sơn, Vịnh Xuân Đài (Sông Cầu); "
            "hoặc (2) Không khí mát mẻ vùng cao: Cao nguyên Vân Hòa, Nhà thờ Bác Hồ."
        ),
        "table_data": {
            "columns": ["Ngày", "Khu vực", "Hoạt động chính", "Lưu ý"],
            "rows": [
                ["Ngày 1", "Huyện Tuy An", "Mằng Lăng, Gành Đá Đĩa, Đầm Ô Loan, Bãi Xép", "Mang nón, nước uống, kem chống nắng"],
                ["Ngày 2", "TX. Đông Hòa & Tuy Hòa", "Mũi Điện, Bãi Môn, Vũng Rô, Tháp Nhạn", "Xuất phát sớm ~5h00 nếu đón bình minh"],
                ["Ngày 3", "Sông Cầu / Sơn Hòa", "Vịnh Xuân Đài, Nhất Tự Sơn hoặc Cao nguyên Vân Hòa", "Chiều về mua đặc sản bò một nắng, cá ngừ"],
            ],
        },
        "suggested_names": ["Gành Đá Đĩa", "Đầm Ô Loan", "Hòn Yến", "Vịnh Xuân Đài"],
    },
    {
        "id": "guide-dac-san",
        "title": "Đặc sản Phú Yên nhất định phải thử",
        "keywords": ["dac san", "mon ngon", "an gi", "am thuc", "mat ca ngu", "so huyet", "banh canh he", "com ga", "banh hoi", "cha dong", "qua dac san"],
        "voice_summary": (
            "Đến Phú Yên bác nhất định phải thử mắt cá ngừ đại dương hầm thuốc bắc, sò huyết Đầm Ô Loan, bánh canh hẹ và cơm gà Phú Yên ạ. "
            "Ngoài ra bánh hỏi lòng heo Hòa Đa ăn sáng cũng rất nổi tiếng và dễ ăn. "
            "Em đã chọn sẵn các quán ngon thực tế ngay trên màn hình để bác bấm xem bản đồ và chỉ đường nhé."
        ),
        "content": (
            "Ẩm thực xứ Nẫu nổi tiếng tươi ngon, giá rất dễ chịu. Nhóm món nổi bật nhất gồm: "
            "Mắt cá ngừ đại dương (đặc sản độc nhất tại Tuy Hòa), Sò huyết Đầm Ô Loan (thịt dày, ngọt béo), "
            "Bánh canh hẹ (chả cá chiên thơm, nước thanh), Cơm gà Phú Yên (gạo nấu nước luộc gà vàng ươm, ăn kèm hành tím chua ngọt), "
            "Bánh hỏi lòng heo Hòa Đa và đặc sản mua về làm quà như bò một nắng chấm muối kiến vàng."
        ),
        "table_data": {
            "columns": ["Món đặc sản", "Khu vực nổi tiếng", "Giờ ngon nhất", "Ghi chú"],
            "rows": [
                ["Mắt cá ngừ đại dương", "TP. Tuy Hòa", "Chiều & tối", "Hầm thố đất cùng thuốc bắc, tiêu xanh"],
                ["Sò huyết Đầm Ô Loan", "Huyện Tuy An", "Trưa & chiều", "Nướng mỡ hành hoặc hấp sả tươi"],
                ["Bánh canh hẹ", "TP. Tuy Hòa", "Sáng & chiều", "Nước ngọt thanh, nhiều hẹ xanh, chả cá"],
                ["Cơm gà Phú Yên", "TP. Tuy Hòa", "Trưa & tối", "Cơm tơi vàng, kèm hành tím ngâm"],
                ["Bánh hỏi lòng heo", "Hòa Đa (Tuy An)", "Buổi sáng", "Dùng kèm nước mắm tỏi ớt pha ngọt"],
            ],
        },
        "suggested_categories": ["Nhà hàng / Quán ăn"],
        "suggested_keywords": ["ca ngu", "so huyet", "banh canh", "com ga", "hai san", "o loan"],
    },
    {
        "id": "guide-thoi-tiet",
        "title": "Thời tiết & mùa đẹp đi Phú Yên",
        "keywords": ["thoi tiet", "mua nao", "thang may", "mua dep", "mua mua", "khi nao di", "nang mua", "nhiet do", "du bao", "bao"],
        "voice_summary": (
            "Mùa đẹp nhất để đi Phú Yên là từ tháng 1 đến tháng 8, trời nắng ráo, biển xanh trong và ít mưa bão, đặc biệt tháng 3 đến tháng 7 chụp ảnh rất đẹp. "
            "Từ tháng 9 đến tháng 12 thường có mưa rào và sóng lớn, bác nên theo dõi radar thời tiết trước khi ra biển đảo. "
            "Bác có thể bấm vào từng điểm trên bản đồ Phú Yên Atlas để xem thời tiết thực tế tại đó ạ."
        ),
        "content": (
            "Phú Yên có hai mùa rõ rệt:\n"
            "• Mùa nắng (tháng 1 – tháng 8): Thời tiết đẹp nhất năm, bầu trời trong xanh, biển êm rất thuận tiện tắm biển, tham quan Gành Đá Đĩa, Mũi Điện, Hòn Yến, Cù Lao Mái Nhà. Cao điểm đẹp nhất là tháng 3 – tháng 7.\n"
            "• Mùa mưa (tháng 9 – tháng 12): Thường có mưa lớn và gió mùa, đôi khi có áp thấp nhiệt đới. Nên hạn chế đi đảo xa và ưu tiên kiểm tra thời tiết trực tiếp trên từng thẻ địa điểm của Phú Yên Atlas."
        ),
        "table_data": {
            "columns": ["Giai đoạn", "Thời tiết", "Đánh giá", "Gợi ý trang phục / lưu ý"],
            "rows": [
                ["Tháng 1 – 2", "Mát mẻ, nắng nhẹ", "Rất dễ chịu", "Áo khoác mỏng buổi sáng sớm"],
                ["Tháng 3 – 7", "Nắng đẹp, biển xanh êm", "Đẹp nhất năm", "Nón rộng vành, kính râm, kem chống nắng"],
                ["Tháng 8", "Nắng ấm, ít mưa", "Khá đẹp", "Tránh giờ trưa quá gắt 11h–14h"],
                ["Tháng 9 – 12", "Mưa rào, sóng lớn", "Cần lưu ý", "Xem dự báo mưa & radar Windy trước khi đi"],
            ],
        },
        "suggested_names": ["Mũi Điện", "Gành Đá Đĩa", "Bãi Xép", "Tháp Nghinh Phong"],
    },
    {
        "id": "guide-di-chuyen",
        "title": "Cách di chuyển đến & đi lại tại Phú Yên",
        "keywords": ["di chuyen", "di lai", "phuong tien", "san bay", "ga tuy hoa", "tau hoa", "xe may", "o to", "taxi", "khoang cach", "bao xa"],
        "voice_summary": (
            "Bác có thể bay thẳng tới sân bay Tuy Hòa hoặc đi tàu hỏa tới ga Tuy Hòa, cả hai đều rất gần trung tâm thành phố. "
            "Từ trung tâm Tuy Hòa đi Gành Đá Đĩa ở phía Bắc hay Mũi Điện ở phía Nam đều khoảng 35 km, đường ven biển rất đẹp và dễ đi. "
            "Em đã hiện bảng khoảng cách và các điểm mốc ngay trên màn hình để bác tiện sắp xếp ạ."
        ),
        "content": (
            "• Đến Phú Yên: Sân bay Tuy Hòa (cách trung tâm ~10 km), Ga Tuy Hòa (ngay trung tâm TP. Tuy Hòa) hoặc xe khách giường nằm tuyến Quốc lộ 1A.\n"
            "• Đi lại tại Phú Yên: Gia đình và người lớn tuổi nên thuê ô tô riêng hoặc đi taxi/xe công nghệ cho khỏe; nhóm trẻ có thể thuê xe máy (~120.000–150.000đ/ngày). Các tuyến đường chính đều trải nhựa bằng phẳng, cảnh biển đẹp."
        ),
        "table_data": {
            "columns": ["Chặng đường", "Khoảng cách", "Thời gian dự kiến", "Ghi chú"],
            "rows": [
                ["Sân bay Tuy Hòa → Trung tâm", "~10 km", "15–20 phút", "Taxi / xe đưa đón"],
                ["Tuy Hòa → Gành Đá Đĩa (Bắc)", "~35 km", "50–60 phút", "Kết hợp Mằng Lăng, Đầm Ô Loan"],
                ["Tuy Hòa → Mũi Điện (Nam)", "~35 km", "50–60 phút", "Đường ven biển Phước Tân – Bãi Ngà rất đẹp"],
                ["Tuy Hòa → TX. Sông Cầu", "~45 km", "60–75 phút", "Gần Vịnh Xuân Đài, Nhất Tự Sơn"],
                ["Tuy Hòa → Cao nguyên Vân Hòa", "~40 km", "60 phút", "Đường đèo thoai thoải, mát mẻ"],
            ],
        },
        "suggested_names": ["Tháp Nghinh Phong", "Gành Đá Đĩa", "Mũi Điện", "Vịnh Vũng Rô"],
    },
    {
        "id": "guide-diem-dep",
        "title": "Top điểm tham quan nổi tiếng nhất Phú Yên",
        "keywords": ["diem dep", "noi tieng", "bieu tuong", "check in", "di dau choi", "canh dep", "nen di dau", "tham quan gi", "hoa vang co xanh"],
        "voice_summary": (
            "Bốn điểm biểu tượng không thể bỏ lỡ ở Phú Yên là Gành Đá Đĩa độc nhất vô nhị, Hải đăng Mũi Điện đón bình minh sớm, Tháp Nghinh Phong bên biển và Bãi Xép xanh mướt ạ. "
            "Nếu còn thời gian, bác ghé thêm Đầm Ô Loan, Nhà thờ Mằng Lăng hoặc Vịnh Vũng Rô rất đẹp. "
            "Các địa điểm đã hiện trên màn hình, bác bấm vào là bản đồ tự phóng tới ngay ạ."
        ),
        "content": (
            "Phú Yên nổi tiếng với vẻ đẹp hoang sơ, biển xanh và những công trình đá tự nhiên hiếm có. "
            "Tuyến Bắc quy tụ Gành Đá Đĩa, Nhà thờ Mằng Lăng, Đầm Ô Loan, Hòn Yến và Bãi Xép. "
            "Trung tâm Tuy Hòa có Tháp Nghinh Phong và Tháp Nhạn cổ. "
            "Tuyến Nam nổi bật với Mũi Điện – Bãi Môn và Vịnh Vũng Rô."
        ),
        "table_data": {
            "columns": ["Địa điểm", "Khu vực", "Thời điểm đẹp", "Nét đặc trưng"],
            "rows": [
                ["Gành Đá Đĩa", "Huyện Tuy An", "Sáng sớm / chiều", "Cột đá bazan hình lục giác xếp chồng sát biển"],
                ["Mũi Điện – Bãi Môn", "TX. Đông Hòa", "Bình minh", "Đón ánh nắng sớm đầu tiên trên đất liền"],
                ["Tháp Nghinh Phong", "TP. Tuy Hòa", "Chiều & tối", "Biểu tượng kiến trúc lấy cảm hứng từ Gành Đá Đĩa"],
                ["Bãi Xép", "Tuy An / Tuy Hòa", "Sáng / chiều", "Bãi cỏ xanh trên ghềnh đá — cảnh phim nổi tiếng"],
                ["Đầm Ô Loan", "Huyện Tuy An", "Trưa / hoàng hôn", "Vựa sò huyết ngon nổi tiếng & cảnh mặt đầm êm"],
            ],
        },
        "suggested_names": ["Gành Đá Đĩa", "Mũi Điện", "Tháp Nghinh Phong", "Bãi Xép"],
    },
]


def strip_accents(text: str) -> str:
    """Chuẩn hóa tiếng Việt về chữ thường không dấu."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    stripped = stripped.lower()
    stripped = re.sub(r"[^a-z0-9\s]", " ", stripped)
    return re.sub(r"\s+", " ", stripped).strip()


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    tokens = strip_accents(text).split()
    if drop_stopwords:
        filtered = [t for t in tokens if len(t) > 1 and t not in VI_STOPWORDS]
        return filtered if filtered else tokens
    return tokens


def build_bigrams(tokens: list[str]) -> set[str]:
    if len(tokens) < 2:
        return set()
    return {f"{tokens[i]} {tokens[i + 1]}" for i in range(len(tokens) - 1)}


def _safe_str(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _clean_tagline(place: dict[str, Any]) -> str:
    """Ưu tiên mô tả highlights đầy đủ thay vì tagline ngắn bị cắt."""
    highlights = _safe_str(place.get("highlights"))
    tagline = _safe_str(place.get("tagline"))
    if highlights:
        return highlights
    return tagline


def _compact_place(place: dict[str, Any]) -> dict[str, Any]:
    lat = place.get("lat")
    lng = place.get("lng")
    gmaps_url = _safe_str(place.get("gmaps_url"))
    if not gmaps_url and lat is not None and lng is not None:
        gmaps_url = f"https://maps.google.com/?q={lat},{lng}"

    must_try = place.get("must_try")
    if isinstance(must_try, list):
        must_try_clean = [str(x).strip() for x in must_try if str(x).strip()][:3]
    else:
        must_try_clean = []

    return {
        "id": _safe_str(place.get("id")),
        "name": _safe_str(place.get("name")),
        "category": _safe_str(place.get("category")),
        "subcategory": _safe_str(place.get("subcategory")),
        "district": _safe_str(place.get("district")),
        "address": _safe_str(place.get("address")),
        "lat": lat,
        "lng": lng,
        "rating": place.get("rating"),
        "review_count": place.get("review_count"),
        "price_range": _safe_str(place.get("price_range")),
        "hours": _safe_str(place.get("hours")),
        "phone": _safe_str(place.get("phone")),
        "tagline": _clean_tagline(place),
        "must_try": must_try_clean,
        "best_time": _safe_str(place.get("best_time")),
        "image_url": _safe_str(place.get("image_url")),
        "gmaps_url": gmaps_url,
    }


def _short_highlight(place: dict[str, Any]) -> str:
    must_try = place.get("must_try")
    if isinstance(must_try, list) and must_try:
        return str(must_try[0]).strip()
    sub = _safe_str(place.get("subcategory"))
    if sub:
        return sub
    return _clean_tagline(place)[:80]


def _short_hours_or_price(place: dict[str, Any]) -> str:
    hours = _safe_str(place.get("hours"))
    price = _safe_str(place.get("price_range"))
    parts = [p for p in (hours, price) if p and p.lower() != "none"]
    return " · ".join(parts[:2]) if parts else "Đang cập nhật"


class PhuYenRAGService:
    """Dịch vụ tra cứu 360 địa điểm Phú Yên + 6 cẩm nang tổng quan."""

    def __init__(self, data_path: Path | None = None) -> None:
        self.data_path = Path(data_path) if data_path else DEFAULT_PLACES_PATH
        self._places: list[dict[str, Any]] = []
        self._index: list[dict[str, Any]] = []
        self._guide_index: list[dict[str, Any]] = []
        self._load_data()

    @property
    def places_count(self) -> int:
        return len(self._places)

    def _load_data(self) -> None:
        if not self.data_path.exists():
            logger.warning("Không tìm thấy file dữ liệu Phú Yên tại: %s", self.data_path)
            self._places = []
            self._index = []
        else:
            try:
                raw = json.loads(self.data_path.read_text(encoding="utf-8"))
                items = raw.get("places", raw) if isinstance(raw, dict) else raw
                if not isinstance(items, list):
                    items = []
                self._places = [it for it in items if isinstance(it, dict) and it.get("name")]
            except Exception as exc:
                logger.error("Lỗi đọc dữ liệu Phú Yên %s: %s", self.data_path, exc)
                self._places = []

            self._index = []
            for p in self._places:
                name_norm = strip_accents(_safe_str(p.get("name")))
                cat_norm = strip_accents(_safe_str(p.get("category")))
                sub_norm = strip_accents(_safe_str(p.get("subcategory")))
                dist_norm = strip_accents(_safe_str(p.get("district")))
                addr_norm = strip_accents(_safe_str(p.get("address")))
                tags_norm = " ".join(strip_accents(str(t)) for t in (p.get("tags") or []))
                must_norm = " ".join(strip_accents(str(m)) for m in (p.get("must_try") or []))
                body_norm = strip_accents(
                    " ".join(
                        [
                            _safe_str(p.get("highlights")),
                            _safe_str(p.get("tagline")),
                            sub_norm,
                            tags_norm,
                            must_norm,
                        ]
                    )
                )
                combined_tokens = tokenize(f"{name_norm} {sub_norm} {dist_norm} {tags_norm} {must_norm} {body_norm}")
                name_tokens = set(tokenize(name_norm, drop_stopwords=False))
                self._index.append(
                    {
                        "place": p,
                        "name_norm": name_norm,
                        "cat_norm": cat_norm,
                        "sub_norm": sub_norm,
                        "dist_norm": dist_norm,
                        "addr_norm": addr_norm,
                        "body_norm": body_norm,
                        "name_tokens": name_tokens,
                        "token_set": set(combined_tokens),
                        "bigrams": build_bigrams(tokenize(f"{name_norm} {sub_norm} {dist_norm} {body_norm}", drop_stopwords=False)),
                        "rating": float(p.get("rating") or 4.0),
                        "review_count": int(p.get("review_count") or 0),
                    }
                )

        self._guide_index = [
            {
                "guide": g,
                "keywords_norm": [strip_accents(kw) for kw in g.get("keywords", [])],
                "title_norm": strip_accents(g.get("title", "")),
            }
            for g in CURATED_GUIDES
        ]
        logger.info(
            "Đã nạp kho tri thức Du lịch Phú Yên: %d địa điểm + %d cẩm nang.",
            len(self._places),
            len(self._guide_index),
        )

    def _phrase_in(self, phrase: str, text_norm: str) -> bool:
        if not phrase or not text_norm:
            return False
        return bool(re.search(rf"\b{re.escape(phrase)}\b", text_norm))

    def _detect_categories(self, q_norm: str) -> set[str]:
        matched: set[str] = set()
        for cat_name, phrases in CATEGORY_INTENTS:
            for ph in phrases:
                if self._phrase_in(ph, q_norm):
                    matched.add(cat_name)
                    break
        return matched

    def _detect_districts(self, q_norm: str) -> set[str]:
        matched: set[str] = set()
        for dist_name, phrases in DISTRICT_INTENTS:
            for ph in phrases:
                if self._phrase_in(ph, q_norm):
                    matched.add(dist_name)
                    break
        return matched

    def _match_guide(self, q_norm: str) -> dict[str, Any] | None:
        best_guide: dict[str, Any] | None = None
        best_score = 0.0
        for item in self._guide_index:
            score = 0.0
            for kw in item["keywords_norm"]:
                if self._phrase_in(kw, q_norm):
                    score += 1.0 + (0.45 if " " in kw else 0.0)
            if score > best_score:
                best_score = score
                best_guide = item["guide"]

        # Chỉ ưu tiên cẩm nang khi khớp rõ (tránh át câu hỏi tìm quán cụ thể như "ăn hải sản ở Tuy Hòa")
        if best_guide and best_score >= 1.4:
            # Nếu người dùng hỏi cụ thể huyện + danh mục (vd "hải sản ở Tuy Hòa", "resort Sông Cầu")
            # thì ưu tiên trả về danh sách địa điểm thật thay vì cẩm nang chung.
            gid = best_guide.get("id", "")
            has_district = bool(self._detect_districts(q_norm))
            has_category = bool(self._detect_categories(q_norm))
            if gid == "guide-dac-san" and has_district and ("hai san" in q_norm or "quan" in q_norm or "nha hang" in q_norm):
                return None
            if gid == "guide-diem-dep" and has_district and has_category:
                return None
            return best_guide
        return None

    def _pick_places_for_guide(self, guide: dict[str, Any], top_k: int = 4) -> list[dict[str, Any]]:
        picked: list[dict[str, Any]] = []
        used_ids: set[str] = set()

        # Ưu tiên khớp theo tên gợi ý
        for target_name in guide.get("suggested_names", []):
            tn = strip_accents(target_name)
            best_match: dict[str, Any] | None = None
            best_rating = -1.0
            for entry in self._index:
                p = entry["place"]
                pid = _safe_str(p.get("id"))
                if pid in used_ids:
                    continue
                if tn in entry["name_norm"]:
                    if entry["rating"] > best_rating:
                        best_rating = entry["rating"]
                        best_match = p
            if best_match:
                picked.append(_compact_place(best_match))
                used_ids.add(_safe_str(best_match.get("id")))
            if len(picked) >= top_k:
                return picked

        # Bổ sung theo danh mục/từ khóa nếu cần (ví dụ: đặc sản)
        target_cats = set(guide.get("suggested_categories", []))
        target_kws = [strip_accents(k) for k in guide.get("suggested_keywords", [])]
        if target_cats or target_kws:
            candidates: list[tuple[float, dict[str, Any]]] = []
            for entry in self._index:
                p = entry["place"]
                pid = _safe_str(p.get("id"))
                if pid in used_ids:
                    continue
                if target_cats and p.get("category") not in target_cats:
                    continue
                sc = entry["rating"] * 0.5 + min(entry["review_count"], 1000) / 1000.0
                for kw in target_kws:
                    if kw in entry["name_norm"]:
                        sc += 2.2
                    elif kw in entry["body_norm"]:
                        sc += 1.0
                candidates.append((sc, p))
            candidates.sort(key=lambda x: x[0], reverse=True)
            for _, p in candidates:
                picked.append(_compact_place(p))
                used_ids.add(_safe_str(p.get("id")))
                if len(picked) >= top_k:
                    break

        return picked

    def _build_places_voice_summary(self, query: str, places: list[dict[str, Any]], matched_cats: set[str], matched_dists: set[str]) -> str:
        if not places:
            return (
                "Em chưa tìm thấy địa điểm khớp hoàn toàn với yêu cầu này trong Phú Yên Atlas. "
                "Bác thử nêu rõ hơn tên huyện như Tuy Hòa, Tuy An, Sông Cầu hoặc loại hình như hải sản, cà phê, resort nhé."
            )

        names = [p["name"] for p in places[:3] if p.get("name")]
        if len(names) == 1:
            list_txt = names[0]
        elif len(names) == 2:
            list_txt = f"{names[0]} và {names[1]}"
        else:
            list_txt = f"{names[0]}, {names[1]} và {names[2]}"

        area_txt = f" tại {next(iter(matched_dists))}" if matched_dists else " ở Phú Yên"
        if "Nhà hàng / Quán ăn" in matched_cats:
            lead = f"Gợi ý quán ngon phù hợp{area_txt} có {list_txt} ạ."
        elif "Cà phê" in matched_cats:
            lead = f"Mấy quán cà phê được đánh giá cao{area_txt} gồm {list_txt} ạ."
        elif "Khách sạn / Resort" in matched_cats:
            lead = f"Gợi ý chỗ nghỉ đẹp{area_txt} bác có thể xem {list_txt} ạ."
        else:
            lead = f"Gợi ý nổi bật{area_txt} theo câu hỏi của bác gồm {list_txt} ạ."

        first = places[0]
        extra_parts: list[str] = []
        if first.get("rating"):
            extra_parts.append(f"đạt {first['rating']} sao")
        if first.get("district"):
            extra_parts.append(f"ở {first['district']}")
        extra_sentence = f"Trong đó {first['name']} {' '.join(extra_parts)}. " if extra_parts else ""
        return f"{lead} {extra_sentence}Bác bấm vào thẻ địa điểm trên màn hình để xem vị trí trên bản đồ và chỉ đường nhé."

    def search_local(self, query: str, top_k: int = 4) -> dict[str, Any]:
        clean_query = (query or "").strip()
        if not clean_query:
            return {
                "found": False,
                "mode": "phuyen-local",
                "query": "",
                "top_match": None,
                "related": [],
                "voice_summary": "Bác muốn tìm điểm tham quan, quán hải sản, cà phê hay lịch trình ở Phú Yên ạ?",
            }

        q_norm = strip_accents(clean_query)
        q_tokens = tokenize(clean_query, drop_stopwords=True)
        q_token_set = set(q_tokens)
        q_bigrams = build_bigrams(tokenize(clean_query, drop_stopwords=False))
        matched_cats = self._detect_categories(q_norm)
        matched_dists = self._detect_districts(q_norm)

        # Kiểm tra khớp cẩm nang tổng quan trước (lịch trình, thời tiết, di chuyển, đặc sản chung)
        matched_guide = self._match_guide(q_norm)
        if matched_guide:
            places = self._pick_places_for_guide(matched_guide, top_k=top_k)
            return {
                "found": True,
                "mode": "phuyen-local",
                "query": clean_query,
                "top_match": {
                    "id": matched_guide["id"],
                    "title": matched_guide["title"],
                    "summary": matched_guide["voice_summary"],
                    "content": matched_guide["content"],
                    "source_ref": "Phú Yên Atlas — Cẩm nang & 360 địa điểm thực tế",
                    "table_data": matched_guide.get("table_data"),
                    "places": places,
                },
                "related": [
                    {"id": g["id"], "title": g["title"]}
                    for g in CURATED_GUIDES
                    if g["id"] != matched_guide["id"]
                ][:3],
                "voice_summary": matched_guide["voice_summary"],
            }

        # Nếu là câu hỏi địa điểm cụ thể: chấm điểm toàn bộ 360 địa điểm
        matched_landmarks = [lm for lm in FAMOUS_LANDMARKS if self._phrase_in(lm, q_norm)]
        scored: list[tuple[float, dict[str, Any]]] = []

        for entry in self._index:
            p = entry["place"]
            score = 0.0

            # 1) Khớp trực tiếp tên địa điểm hoặc địa danh nổi tiếng
            if q_norm and len(q_norm) >= 4 and q_norm in entry["name_norm"]:
                score += 6.0
            for lm in matched_landmarks:
                if lm in entry["name_norm"]:
                    score += 4.5
                elif lm in entry["body_norm"] or lm in entry["addr_norm"]:
                    score += 1.5

            # 2) Khớp danh mục (boost rất mạnh khi người dùng nói rõ ý định)
            if matched_cats:
                if p.get("category") in matched_cats:
                    score += 2.6
                else:
                    # Vẫn cho điểm nhẹ nếu thực sự trùng tên, còn không giảm nhiễu
                    if not any(lm in entry["name_norm"] for lm in matched_landmarks):
                        score -= 0.8

            # 3) Khớp khu vực huyện/TX/TP
            if matched_dists:
                if p.get("district") in matched_dists:
                    score += 2.4
                else:
                    score -= 0.4

            # 4) Khớp cụm 2 từ & đơn từ trên tên / mô tả / đặc sản
            if q_bigrams:
                bg_hits = len(q_bigrams & entry["bigrams"])
                score += min(bg_hits * 0.9, 2.7)

            if q_token_set:
                name_hits = len(q_token_set & entry["name_tokens"])
                body_hits = len(q_token_set & entry["token_set"])
                score += name_hits * 0.95 + body_hits * 0.35

            # 5) Ưu tiên địa điểm cụ thể chất lượng cao (rating & review_count)
            # Chỉ áp dụng bonus chất lượng khi đã có tín hiệu khớp
            if score > 0.35:
                quality_bonus = (entry["rating"] - 3.5) * 0.35 + min(entry["review_count"], 1500) / 2500.0
                score += max(0.0, quality_bonus)
                scored.append((score, p))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        top_places = [_compact_place(p) for _, p in scored[:top_k]]

        if not top_places:
            fallback_voice = (
                "Em chưa tìm thấy địa điểm khớp hoàn toàn trong Phú Yên Atlas. "
                "Bác có thể nêu tên khu vực như Tuy Hòa, Tuy An, Sông Cầu hoặc loại hình như hải sản, cà phê, resort để em gợi ý chuẩn hơn nhé."
            )
            return {
                "found": False,
                "mode": "phuyen-local",
                "query": clean_query,
                "top_match": None,
                "related": [],
                "voice_summary": fallback_voice,
            }

        table_rows = [
            [
                p["name"],
                p["district"] or "Phú Yên",
                _short_hours_or_price(p),
                _short_highlight(p),
            ]
            for p in top_places
        ]
        voice_summary = self._build_places_voice_summary(clean_query, top_places, matched_cats, matched_dists)

        title_parts = []
        if matched_cats:
            title_parts.append(" / ".join(sorted(matched_cats)))
        else:
            title_parts.append("Gợi ý địa điểm Phú Yên")
        if matched_dists:
            title_parts.append(" · ".join(sorted(matched_dists)))
        card_title = " — ".join(title_parts)

        return {
            "found": True,
            "mode": "phuyen-local",
            "query": clean_query,
            "top_match": {
                "id": f"places-{top_places[0]['id']}",
                "title": card_title,
                "summary": voice_summary,
                "content": f"Tìm thấy {len(top_places)} gợi ý nổi bật sát với câu hỏi \"{clean_query}\". Bấm \"Xem trên bản đồ\" để bay thẳng tới vị trí hoặc \"Chỉ đường\" để mở Google Maps.",
                "source_ref": "Phú Yên Atlas — 360 địa điểm thực tế",
                "table_data": {
                    "columns": ["Địa điểm", "Khu vực", "Giờ / Giá", "Điểm nổi bật"],
                    "rows": table_rows,
                },
                "places": top_places,
            },
            "related": [
                {"id": g["id"], "title": g["title"]}
                for g in CURATED_GUIDES[:3]
            ],
            "voice_summary": voice_summary,
        }

    async def search(self, query: str, top_k: int = 4) -> dict[str, Any]:
        return self.search_local(query, top_k=top_k)
