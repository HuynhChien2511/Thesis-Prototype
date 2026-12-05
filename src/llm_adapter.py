"""
Unified LLM & Vision Adapter (Sprint 6 - Giải quyết Điểm nghẽn 5):
Hợp nhất cấu hình, API key, timeout/retry và client SDK cho cả:
  - Phân hệ RAG (LangChain Chat/Embeddings)
  - Phân hệ Thị giác Multimodal VQA (google.genai)
"""
import os
import threading
from typing import Any, Optional


class UnifiedLLMAdapter:
    """Bộ điều phối tập trung duy nhất cho toàn bộ lời gọi LLM & Vision SDK trong dự án."""

    def __init__(
        self,
        provider: Optional[str] = None,
        timeout_sec: float = 25.0,
        max_retries: int = 2,
    ):
        from src import config as cfg

        self.cfg = cfg
        self.provider = (provider or cfg.LLM_PROVIDER or "gemini").lower()
        self.timeout_sec = float(timeout_sec)
        self.max_retries = int(max_retries)
        self._vision_client = None
        self._vision_lock = threading.Lock()

    def resolve_google_api_key(self) -> str:
        api_key = self.cfg.GOOGLE_API_KEY or os.getenv("GEMINI_API_KEY", "")
        if not api_key:
            raise ValueError("Chưa tìm thấy GOOGLE_API_KEY trong file .env!")
        return api_key

    def create_embedding_model(self):
        """Khởi tạo Embedding model chuẩn theo LLM_PROVIDER."""
        if self.provider == "gemini":
            from langchain_google_genai import GoogleGenerativeAIEmbeddings

            return GoogleGenerativeAIEmbeddings(
                model=self.cfg.GEMINI_EMBEDDING_MODEL,
                google_api_key=self.resolve_google_api_key(),
            )
        if self.provider == "openai":
            from langchain_openai import OpenAIEmbeddings

            if not self.cfg.OPENAI_API_KEY:
                raise ValueError("Chưa tìm thấy OPENAI_API_KEY trong file .env!")
            return OpenAIEmbeddings(
                model=self.cfg.OPENAI_EMBEDDING_MODEL,
                openai_api_key=self.cfg.OPENAI_API_KEY,
            )
        if self.provider == "ollama":
            from langchain_community.embeddings import OllamaEmbeddings

            return OllamaEmbeddings(
                base_url=self.cfg.OLLAMA_BASE_URL,
                model=self.cfg.OLLAMA_EMBEDDING_MODEL,
            )
        raise ValueError(f"Không hỗ trợ LLM_PROVIDER: {self.provider}")

    def create_chat_model(
        self,
        temperature: float = 0.1,
        max_output_tokens: Optional[int] = 240,
    ):
        """Khởi tạo LLM Chat model kèm cơ chế chống treo timeout, giới hạn output & tắt thinking thừa."""
        if self.provider == "gemini":
            from langchain_google_genai import ChatGoogleGenerativeAI

            model_name = str(self.cfg.GEMINI_MODEL or "")
            model_lower = model_name.lower()
            kwargs = {
                "model": model_name,
                "google_api_key": self.resolve_google_api_key(),
                "temperature": temperature,
                "timeout": self.timeout_sec,
                "max_retries": self.max_retries,
            }
            if max_output_tokens is not None and max_output_tokens > 0:
                kwargs["max_output_tokens"] = int(max_output_tokens)
            if "gemini-2.5" in model_lower:
                kwargs["thinking_budget"] = 0
            elif "gemini-3" in model_lower or "latest" in model_lower:
                kwargs["reasoning_effort"] = "minimal"

            return ChatGoogleGenerativeAI(**kwargs)
        if self.provider == "openai":
            from langchain_openai import ChatOpenAI

            if not self.cfg.OPENAI_API_KEY:
                raise ValueError("Chưa tìm thấy OPENAI_API_KEY trong file .env!")
            return ChatOpenAI(
                model=self.cfg.OPENAI_MODEL,
                openai_api_key=self.cfg.OPENAI_API_KEY,
                temperature=temperature,
                timeout=self.timeout_sec,
                max_retries=self.max_retries,
            )
        if self.provider == "ollama":
            from langchain_community.chat_models import ChatOllama

            return ChatOllama(
                base_url=self.cfg.OLLAMA_BASE_URL,
                model=self.cfg.OLLAMA_MODEL,
                temperature=temperature,
            )
        raise ValueError(f"Không hỗ trợ LLM_PROVIDER: {self.provider}")

    def get_vision_client(self, client_override: Optional[Any] = None):
        """Trả về client google.genai dùng chung (Thread-safe), tôn trọng mock override khi test."""
        if client_override is not None:
            return client_override
        with self._vision_lock:
            if self._vision_client is None:
                from google import genai

                self._vision_client = genai.Client(api_key=self.resolve_google_api_key())
            return self._vision_client

    def ask_multimodal_vision(
        self,
        jpeg_bytes: bytes,
        question: str,
        system_instruction: str,
        temperature: float = 0.2,
        client_override: Optional[Any] = None,
    ) -> str:
        """Gửi ảnh JPEG + câu hỏi qua google.genai SDK tập trung."""
        from google.genai import types

        client = self.get_vision_client(client_override=client_override)
        response = client.models.generate_content(
            model=self.cfg.GEMINI_MODEL,
            contents=[
                types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                question,
            ],
            config=types.GenerateContentConfig(
                system_instruction=system_instruction,
                temperature=temperature,
                max_output_tokens=240,
            ),
        )
        return response.text.strip() if getattr(response, "text", None) else ""
