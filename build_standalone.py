"""
Đóng gói toàn bộ Frontend (HTML/CSS/JS + FAQ JSON + Knowledge JSON + 6 video MP4 Base64)
thành 1 tệp đơn độc lập duy nhất: D:\\Anti\\cay-canh-avatar-qa\\index.html

Mở trực tiếp được bằng file://, trên điện thoại, hoặc tải lên hosting tĩnh bất kỳ.
"""

from __future__ import annotations

import base64
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
ASSETS = FRONTEND / "assets"
KNOWLEDGE_PATH = ROOT / "backend" / "data" / "knowledge_sample.json"
OUT_PATH = ROOT / "index.html"


def build() -> None:
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    css = (FRONTEND / "styles.css").read_text(encoding="utf-8")
    js = (FRONTEND / "app.js").read_text(encoding="utf-8")
    faqs = json.loads((FRONTEND / "faq_config.json").read_text(encoding="utf-8"))
    knowledge = json.loads(KNOWLEDGE_PATH.read_text(encoding="utf-8"))

    # Nhúng 6 video MP4 dạng Base64 Data URI để phát tức thì kể cả qua file://
    media_map: dict[str, str] = {}
    for mp4_name in ["idle_loop.mp4", "faq_01.mp4", "faq_02.mp4", "faq_03.mp4", "faq_04.mp4", "faq_05.mp4"]:
        mp4_path = ASSETS / mp4_name
        if not mp4_path.exists():
            raise FileNotFoundError(f"Thiếu file video: {mp4_path}")
        b64 = base64.b64encode(mp4_path.read_bytes()).decode("ascii")
        media_map[f"assets/{mp4_name}"] = f"data:video/mp4;base64,{b64}"

    embedded_script = (
        "<script>\n"
        f"window.EMBEDDED_FAQS = {json.dumps(faqs, ensure_ascii=False)};\n"
        f"window.EMBEDDED_KNOWLEDGE = {json.dumps(knowledge, ensure_ascii=False)};\n"
        f"window.EMBEDDED_MEDIA = {json.dumps(media_map, ensure_ascii=False)};\n"
        "</script>\n"
    )

    # Nhúng CSS inline
    html = html.replace(
        '<link rel="stylesheet" href="styles.css" />',
        f"<style>\n{css}\n</style>",
    )

    # Nhúng dữ liệu + app.js inline
    html = html.replace(
        '<script src="app.js"></script>',
        f"{embedded_script}<script>\n{js}\n</script>",
    )

    OUT_PATH.write_text(html, encoding="utf-8")
    size_kb = OUT_PATH.stat().st_size / 1024
    print(f"BUILT_STANDALONE_OK: {OUT_PATH} ({size_kb:.1f} KB, {len(media_map)} MP4 embedded)")


if __name__ == "__main__":
    build()
