"""
Mô-đun tra cứu tri thức chuyên ngành Chăm sóc Cây cảnh (RAG Service).

Hỗ trợ 2 chế độ theo biến môi trường RAG_MODE:
1. `local` (mặc định): Tìm kiếm lai từ khóa + ngữ nghĩa nhẹ (không dấu/có dấu,
   tách đơn từ, cụm 2 từ và n-gram ký tự) trực tiếp trên `data/knowledge_sample.json`.
2. `supabase`: Truy vấn Hybrid Search (Vector + Keyword) trên Supabase pgvector
   thông qua RPC `match_plant_knowledge_hybrid`, tự động dự phòng về `local`
   nếu thiếu cấu hình hoặc lỗi kết nối.

---------------------------------------------------------------------------
GỢI Ý HÀM SQL MẪU TRÊN SUPABASE (pgvector + Full-Text Search)
---------------------------------------------------------------------------
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS plant_knowledge (
  id TEXT PRIMARY KEY,
  title TEXT NOT NULL,
  keywords TEXT[] DEFAULT '{}',
  summary_voice TEXT NOT NULL,
  content TEXT NOT NULL,
  source_ref TEXT NOT NULL,
  table_data JSONB,
  embedding vector(768),
  fts tsvector GENERATED ALWAYS AS (
    to_tsvector('simple', coalesce(title, '') || ' ' || coalesce(content, ''))
  ) STORED
);

CREATE INDEX IF NOT EXISTS plant_knowledge_embedding_idx
  ON plant_knowledge USING hnsw (embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS plant_knowledge_fts_idx
  ON plant_knowledge USING gin (fts);

CREATE OR REPLACE FUNCTION match_plant_knowledge_hybrid(
  query_text TEXT,
  query_embedding vector(768) DEFAULT NULL,
  match_count INT DEFAULT 3
)
RETURNS TABLE (
  id TEXT, title TEXT, summary_voice TEXT, content TEXT,
  source_ref TEXT, table_data JSONB, score FLOAT
)
LANGUAGE sql AS $$
  WITH scored AS (
    SELECT
      pk.id, pk.title, pk.summary_voice, pk.content, pk.source_ref, pk.table_data,
      (
        CASE WHEN query_embedding IS NOT NULL AND pk.embedding IS NOT NULL
             THEN 0.65 * (1 - (pk.embedding <=> query_embedding))
             ELSE 0.0
        END
        + 0.35 * ts_rank_cd(pk.fts, plainto_tsquery('simple', query_text))
      ) AS score
    FROM plant_knowledge pk
  )
  SELECT * FROM scored
  ORDER BY score DESC
  LIMIT match_count;
$$;
---------------------------------------------------------------------------
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger("caycanh.rag")

# ============================================================
# CẤU HÌNH MẶC ĐỊNH
# ============================================================
BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DATA_PATH = BASE_DIR / "data" / "knowledge_sample.json"

# Ngưỡng điểm tối thiểu để coi là tìm thấy mục phù hợp ở chế độ local
MIN_LOCAL_SCORE = 0.08

# Từ dừng tiếng Việt phổ biến để giảm nhiễu khi tính tương đồng ngữ nghĩa nhẹ
VI_STOPWORDS = {
    "la", "va", "cua", "cho", "voi", "cac", "nhung", "mot", "nhu", "the", "nao",
    "thi", "ma", "hay", "hoac", "khi", "trong", "ngoai", "tren", "duoi", "nay",
    "kia", "co", "khong", "duoc", "bi", "se", "dang", "da", "rat", "lam", "sao",
    "gi", "hoi", "minh", "ban", "toi", "em", "anh", "chi", "bac", "chu", "coi",
    "ve", "o", "tai", "tu", "den", "nen", "can", "phai", "bao", "lau", "may",
    "nhieu", "it", "cay", "canh",
}


def strip_accents(text: str) -> str:
    """Chuẩn hóa tiếng Việt về chữ thường không dấu để khớp ổn định."""
    if not text:
        return ""
    text = text.replace("đ", "d").replace("Đ", "D")
    normalized = unicodedata.normalize("NFD", text)
    stripped = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    stripped = stripped.lower()
    stripped = re.sub(r"[^a-z0-9\s]", " ", stripped)
    return re.sub(r"\s+", " ", stripped).strip()


def tokenize(text: str, drop_stopwords: bool = True) -> list[str]:
    """Tách đơn từ từ văn bản tiếng Việt đã bỏ dấu."""
    tokens = strip_accents(text).split()
    if drop_stopwords:
        filtered = [t for t in tokens if len(t) > 1 and t not in VI_STOPWORDS]
        return filtered if filtered else tokens
    return tokens


def build_bigrams(tokens: list[str]) -> set[str]:
    """Tạo tập cụm 2 từ liên tiếp (bigram) để bắt tốt từ ghép tiếng Việt."""
    if len(tokens) < 2:
        return set()
    return {f"{tokens[i]} {tokens[i + 1]}" for i in range(len(tokens) - 1)}


def char_ngrams(text: str, n: int = 3) -> Counter[str]:
    """Sinh n-gram ký tự phục vụ tính tương đồng cosine nhẹ."""
    clean = strip_accents(text).replace(" ", "_")
    if len(clean) < n:
        return Counter([clean]) if clean else Counter()
    return Counter(clean[i : i + n] for i in range(len(clean) - n + 1))


def cosine_similarity(a: Counter[str], b: Counter[str]) -> float:
    """Tính độ tương đồng cosine giữa hai vector tần suất."""
    if not a or not b:
        return 0.0
    common = set(a.keys()) & set(b.keys())
    if not common:
        return 0.0
    dot = sum(a[k] * b[k] for k in common)
    norm_a = math.sqrt(sum(v * v for v in a.values()))
    norm_b = math.sqrt(sum(v * v for v in b.values()))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


def make_short_summary(text: str, max_sentences: int = 3, max_chars: int = 360) -> str:
    """Cắt ngắn văn bản thành tối đa 2-3 câu gọn gàng để Avatar đọc miệng."""
    cleaned = re.sub(r"\s+", " ", (text or "").strip())
    if not cleaned:
        return ""
    parts = re.split(r"(?<=[.!?])\s+", cleaned)
    selected = " ".join(parts[:max_sentences]).strip()
    if len(selected) <= max_chars:
        return selected
    return selected[:max_chars].rsplit(" ", 1)[0].rstrip(",;:") + "."


class PlantRAGService:
    """Dịch vụ tra cứu tri thức chăm sóc cây cảnh hỗ trợ 2 chế độ: local & supabase."""

    def __init__(
        self,
        mode: str | None = None,
        data_path: Path | str | None = None,
        supabase_url: str | None = None,
        supabase_key: str | None = None,
        gemini_api_key: str | None = None,
    ) -> None:
        # Đọc chế độ vận hành từ biến môi trường RAG_MODE (mặc định: local)
        raw_mode = (mode or os.getenv("RAG_MODE", "local")).strip().lower()
        self.mode = raw_mode if raw_mode in {"local", "supabase"} else "local"
        self.data_path = Path(data_path) if data_path else DEFAULT_DATA_PATH
        self.supabase_url = (supabase_url or os.getenv("SUPABASE_URL", "")).rstrip("/")
        self.supabase_key = (supabase_key or os.getenv("SUPABASE_KEY", "")).strip()
        self.gemini_api_key = (
            gemini_api_key
            or os.getenv("GEMINI_API_KEY")
            or os.getenv("GOOGLE_API_KEY")
            or ""
        ).strip()

        self._documents: list[dict[str, Any]] = []
        self._index: list[dict[str, Any]] = []
        self._load_local_documents()

    def _load_local_documents(self) -> None:
        """Nạp và tiền xử lý dữ liệu JSON cục bộ để truy vấn tức thời (<5 ms)."""
        if not self.data_path.exists():
            logger.warning("Không tìm thấy file tri thức mẫu: %s", self.data_path)
            self._documents = []
            self._index = []
            return

        with self.data_path.open("r", encoding="utf-8") as f:
            data = json.load(f)

        self._documents = data if isinstance(data, list) else []
        self._index = []
        for doc in self._documents:
            title = str(doc.get("title", ""))
            content = str(doc.get("content", ""))
            keywords = [str(k) for k in doc.get("keywords", [])]
            keywords_norm = [strip_accents(k) for k in keywords if strip_accents(k)]
            title_norm = strip_accents(title)
            combined_text = f"{title} {' '.join(keywords)} {content}"

            tokens = tokenize(combined_text, drop_stopwords=True)
            title_tokens = set(tokenize(title, drop_stopwords=True))
            self._index.append(
                {
                    "doc": doc,
                    "title_norm": title_norm,
                    "keywords_norm": keywords_norm,
                    "token_set": set(tokens),
                    "token_counts": Counter(tokens),
                    "title_tokens": title_tokens,
                    "bigrams": build_bigrams(tokenize(f"{title} {' '.join(keywords)}", drop_stopwords=False)),
                    "char_vec": char_ngrams(combined_text, n=3),
                    "title_char_vec": char_ngrams(f"{title} {' '.join(keywords)}", n=3),
                }
            )
        logger.info("Đã nạp %d mục tri thức cây cảnh từ %s", len(self._documents), self.data_path)

    @property
    def knowledge_count(self) -> int:
        return len(self._documents)

    def _format_doc(self, doc: dict[str, Any], score: float) -> dict[str, Any]:
        """Chuẩn hóa định dạng trả về của 1 mục tri thức."""
        summary_voice = str(doc.get("summary_voice", "")).strip()
        content = str(doc.get("content", "")).strip()
        if not summary_voice:
            summary_voice = make_short_summary(content, max_sentences=3)
        return {
            "id": str(doc.get("id", "")),
            "title": str(doc.get("title", "")),
            "summary": summary_voice,
            "content": content,
            "source_ref": str(doc.get("source_ref", "Cẩm nang Chăm sóc Cây cảnh AI")),
            "table_data": doc.get("table_data"),
            "score": round(float(score), 4),
        }

    def search_local(self, query: str, top_k: int = 3) -> dict[str, Any]:
        """Tìm kiếm lai từ khóa + ngữ nghĩa nhẹ trên kho JSON cục bộ."""
        q_norm = strip_accents(query)
        q_tokens = tokenize(query, drop_stopwords=True)
        q_token_set = set(q_tokens)
        q_bigrams = build_bigrams(tokenize(query, drop_stopwords=False))
        q_char_vec = char_ngrams(query, n=3)
        q_token_vec = Counter(q_tokens)

        scored: list[tuple[float, dict[str, Any]]] = []
        for item in self._index:
            doc = item["doc"]

            # 1) Điểm khớp cụm từ khóa chuyên ngành (quan trọng nhất)
            kw_score = 0.0
            for kw in item["keywords_norm"]:
                if kw in q_norm:
                    kw_score += 0.45 if " " in kw else 0.25
                elif q_norm and q_norm in kw and len(q_norm) >= 4:
                    kw_score += 0.25
            kw_score = min(kw_score, 1.0)

            # 2) Điểm trùng cụm 2 từ trong tiêu đề / từ khóa
            bigram_overlap = (
                len(q_bigrams & item["bigrams"]) / max(len(q_bigrams), 1)
                if q_bigrams
                else 0.0
            )

            # 3) Điểm trùng đơn từ (ưu tiên tiêu đề)
            title_overlap = (
                len(q_token_set & item["title_tokens"]) / max(len(q_token_set), 1)
                if q_token_set
                else 0.0
            )
            token_cos = cosine_similarity(q_token_vec, item["token_counts"])

            # 4) Điểm tương đồng ký tự 3-gram (bền vững khi lỗi chính tả hoặc thiếu dấu)
            char_sim_title = cosine_similarity(q_char_vec, item["title_char_vec"])
            char_sim_body = cosine_similarity(q_char_vec, item["char_vec"])

            total = (
                0.42 * kw_score
                + 0.18 * bigram_overlap
                + 0.16 * title_overlap
                + 0.10 * token_cos
                + 0.09 * char_sim_title
                + 0.05 * char_sim_body
            )
            if total > 0.0:
                scored.append((total, doc))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        top_items = [self._format_doc(doc, score) for score, doc in scored[:top_k] if score >= MIN_LOCAL_SCORE]

        if not top_items:
            fallback_voice = (
                "Mình chưa tìm thấy mục hướng dẫn khớp hoàn toàn trong kho dữ liệu cây cảnh hiện có. "
                "Bạn có thể cho mình biết rõ tên cây, vị trí đặt và triệu chứng lá hoặc đất để mình tư vấn sát hơn nhé."
            )
            return {
                "found": False,
                "mode": "local",
                "query": query,
                "top_match": None,
                "related": [],
                "voice_summary": fallback_voice,
            }

        top_match = top_items[0]
        related = [{"id": it["id"], "title": it["title"], "score": it["score"]} for it in top_items[1:]]
        return {
            "found": True,
            "mode": "local",
            "query": query,
            "top_match": top_match,
            "related": related,
            "voice_summary": top_match["summary"],
        }

    async def _embed_query_gemini(self, query: str) -> list[float] | None:
        """Tạo vector embedding bằng Gemini API (nếu có khóa) cho chế độ supabase."""
        if not self.gemini_api_key or "your_" in self.gemini_api_key.lower():
            return None
        url = (
            "https://generativelanguage.googleapis.com/v1beta/"
            "models/text-embedding-004:embedContent"
        )
        payload = {
            "model": "models/text-embedding-004",
            "content": {"parts": [{"text": query}]},
        }
        try:
            async with httpx.AsyncClient(timeout=8.0) as client:
                resp = await client.post(
                    url,
                    params={"key": self.gemini_api_key},
                    json=payload,
                )
                resp.raise_for_status()
                values = resp.json().get("embedding", {}).get("values")
                return values if isinstance(values, list) else None
        except Exception as exc:
            logger.warning("Không tạo được embedding Gemini cho truy vấn Supabase: %s", exc)
            return None

    async def search_supabase(self, query: str, top_k: int = 3) -> dict[str, Any]:
        """Truy vấn Hybrid Search (Vector + Keyword) qua Supabase pgvector RPC."""
        if (
            not self.supabase_url
            or not self.supabase_key
            or "your-project" in self.supabase_url.lower()
            or "your_supabase" in self.supabase_key.lower()
        ):
            logger.warning(
                "RAG_MODE=supabase nhưng thiếu SUPABASE_URL/SUPABASE_KEY hợp lệ — tự động dự phòng về chế độ local."
            )
            res = self.search_local(query, top_k=top_k)
            res["mode"] = "local_fallback"
            return res

        embedding = await self._embed_query_gemini(query)
        rpc_url = f"{self.supabase_url}/rest/v1/rpc/match_plant_knowledge_hybrid"
        headers = {
            "apikey": self.supabase_key,
            "Authorization": f"Bearer {self.supabase_key}",
            "Content-Type": "application/json",
        }
        body: dict[str, Any] = {
            "query_text": query,
            "query_embedding": embedding,
            "match_count": top_k,
        }

        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(rpc_url, headers=headers, json=body)
                resp.raise_for_status()
                rows = resp.json()
        except Exception as exc:
            logger.warning("Lỗi gọi Supabase RPC Hybrid Search (%s) — dự phòng về chế độ local.", exc)
            res = self.search_local(query, top_k=top_k)
            res["mode"] = "local_fallback"
            return res

        if not isinstance(rows, list) or not rows:
            res = self.search_local(query, top_k=top_k)
            res["mode"] = "supabase_empty_fallback"
            return res

        top_items = [self._format_doc(r, float(r.get("score", 0.0))) for r in rows]
        top_match = top_items[0]
        related = [{"id": it["id"], "title": it["title"], "score": it["score"]} for it in top_items[1:]]
        return {
            "found": True,
            "mode": "supabase",
            "query": query,
            "top_match": top_match,
            "related": related,
            "voice_summary": top_match["summary"],
        }

    async def search(self, query: str, top_k: int = 3) -> dict[str, Any]:
        """Hàm tra cứu chính: tự động định tuyến theo RAG_MODE."""
        clean_query = (query or "").strip()
        if not clean_query:
            return {
                "found": False,
                "mode": self.mode,
                "query": "",
                "top_match": None,
                "related": [],
                "voice_summary": "Bạn hãy nêu câu hỏi về cây cảnh để mình tra cứu giúp nhé.",
            }
        if self.mode == "supabase":
            return await self.search_supabase(clean_query, top_k=top_k)
        return self.search_local(clean_query, top_k=top_k)
