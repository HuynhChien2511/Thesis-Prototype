"""
Unified LLM & Vision Adapter (Sprint 6 - Giải quyết Điểm nghẽn 5):
Hợp nhất cấu hình, API key, timeout/retry và client SDK cho cả:
  - Phân hệ RAG (LangChain Chat/Embeddings)
  - Phân hệ Thị giác Multimodal VQA (google.genai)
"""
import os
import threading
from typing import Any, Optional


_PLACEHOLDER_KEYS = frozenset({
    "",
    "none",
    "null",
    "your_gemini_api_key_here",
    "your_openai_api_key_here",
    "your_tavily_api_key_here",
})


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
        self.provider = (provider or cfg.LLM_PROVIDER or "gemini").strip().lower()
        self.timeout_sec = float(timeout_sec)
        self.max_retries = int(max_retries)
        self._vision_client = None
        self._vision_lock = threading.Lock()

    def resolve_google_api_key(self) -> str:
        raw_cfg = str(self.cfg.GOOGLE_API_KEY or "").strip()
        api_key = raw_cfg if raw_cfg.lower() not in _PLACEHOLDER_KEYS else os.getenv("GEMINI_API_KEY", "").strip()
        if api_key.lower() in _PLACEHOLDER_KEYS:
            raise ValueError("Chưa cấu hình GOOGLE_API_KEY hợp lệ trong file .env!")
        return api_key

    def resolve_openai_api_key(self) -> str:
        api_key = str(self.cfg.OPENAI_API_KEY or "").strip()
        if api_key.lower() in _PLACEHOLDER_KEYS:
            raise ValueError("Chưa cấu hình OPENAI_API_KEY hợp lệ trong file .env!")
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

            return OpenAIEmbeddings(
                model=self.cfg.OPENAI_EMBEDDING_MODEL,
                openai_api_key=self.resolve_openai_api_key(),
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

            oa_kwargs = {
                "model": self.cfg.OPENAI_MODEL,
                "openai_api_key": self.resolve_openai_api_key(),
                "temperature": temperature,
                "timeout": self.timeout_sec,
                "max_retries": self.max_retries,
            }
            if max_output_tokens is not None and max_output_tokens > 0:
                oa_kwargs["max_tokens"] = int(max_output_tokens)
            return ChatOpenAI(**oa_kwargs)
        if self.provider == "ollama":
            base_url = str(self.cfg.OLLAMA_BASE_URL or "http://localhost:11434").rstrip("/")
            try:
                from langchain_ollama import ChatOllama

                ol_kwargs = {
                    "base_url": base_url,
                    "model": self.cfg.OLLAMA_MODEL,
                    "temperature": temperature,
                    "client_kwargs": {"timeout": self.timeout_sec},
                }
                if max_output_tokens is not None and max_output_tokens > 0:
                    ol_kwargs["num_predict"] = int(max_output_tokens)
                return ChatOllama(**ol_kwargs)
            except ImportError:
                from langchain_openai import ChatOpenAI

                fb_kwargs = {
                    "model": self.cfg.OLLAMA_MODEL,
                    "base_url": f"{base_url}/v1",
                    "api_key": "ollama",
                    "temperature": temperature,
                    "timeout": self.timeout_sec,
                    "max_retries": self.max_retries,
                }
                if max_output_tokens is not None and max_output_tokens > 0:
                    fb_kwargs["max_tokens"] = int(max_output_tokens)
                return ChatOpenAI(**fb_kwargs)
        raise ValueError(f"Không hỗ trợ LLM_PROVIDER: {self.provider}")

    def get_vision_client(self, client_override: Optional[Any] = None):
        """Trả về client google.genai dùng chung (Thread-safe), tôn trọng mock override khi test."""
        if client_override is not None:
            return client_override
        with self._vision_lock:
            if self._vision_client is None:
                from google import genai
                from google.genai import types

                timeout_ms = max(1000, int(self.timeout_sec * 1000))
                try:
                    self._vision_client = genai.Client(
                        api_key=self.resolve_google_api_key(),
                        http_options=types.HttpOptions(timeout=timeout_ms),
                    )
                except TypeError:
                    self._vision_client = genai.Client(api_key=self.resolve_google_api_key())
            return self._vision_client

    def ask_multimodal_vision(
        self,
        jpeg_bytes: bytes,
        question: str,
        system_instruction: str,
        temperature: float = 0.2,
        client_override: Optional[Any] = None,
        max_output_tokens: int = 240,
    ) -> str:
        """Gửi ảnh JPEG + câu hỏi qua Vision SDK tập trung (có timeout, thinking_config & multi-provider)."""
        if client_override is None and self.provider in ("openai", "ollama"):
            import base64
            from langchain_core.messages import HumanMessage, SystemMessage

            chat = self.create_chat_model(temperature=temperature, max_output_tokens=max_output_tokens)
            b64_img = base64.b64encode(jpeg_bytes).decode("ascii")
            resp = chat.invoke([
                SystemMessage(content=system_instruction),
                HumanMessage(content=[
                    {"type": "text", "text": question},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_img}"}},
                ]),
            ])
            return str(getattr(resp, "content", "") or "").strip()

        from google.genai import types

        client = self.get_vision_client(client_override=client_override)
        model_name = str(self.cfg.GEMINI_MODEL or "")
        model_lower = model_name.lower()
        cfg_kwargs = {
            "system_instruction": system_instruction,
            "temperature": temperature,
            "max_output_tokens": int(max_output_tokens),
        }
        thinking_cls = getattr(types, "ThinkingConfig", None)
        if thinking_cls is not None:
            try:
                if "gemini-2.5" in model_lower:
                    cfg_kwargs["thinking_config"] = thinking_cls(thinking_budget=0)
                elif "gemini-3" in model_lower or "latest" in model_lower:
                    cfg_kwargs["thinking_config"] = thinking_cls(thinking_level="MINIMAL")
            except (TypeError, ValueError):
                pass
        try:
            gen_cfg = types.GenerateContentConfig(**cfg_kwargs)
        except TypeError:
            cfg_kwargs.pop("thinking_config", None)
            gen_cfg = types.GenerateContentConfig(**cfg_kwargs)

        attempts = 1 if client_override is not None else max(1, self.max_retries)
        last_exc: Optional[Exception] = None
        for attempt in range(attempts):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[
                        types.Part.from_bytes(data=jpeg_bytes, mime_type="image/jpeg"),
                        question,
                    ],
                    config=gen_cfg,
                )
                return response.text.strip() if getattr(response, "text", None) else ""
            except Exception as exc:
                last_exc = exc
                msg = str(exc).lower()
                if "thinking" in msg and "thinking_config" in cfg_kwargs:
                    cfg_kwargs.pop("thinking_config", None)
                    gen_cfg = types.GenerateContentConfig(**cfg_kwargs)
                    continue
                is_transient = any(tok in msg for tok in ("timeout", "timed out", "503", "429", "unavailable", "connection"))
                if not is_transient or attempt + 1 >= attempts:
                    raise
        if last_exc is not None:
            raise last_exc
        return ""
