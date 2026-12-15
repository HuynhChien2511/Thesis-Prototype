import io
import os
import sys
import threading
import warnings
from pathlib import Path
from typing import Optional

# Bỏ qua cảnh báo lấy mẫu cố định vô hại từ thư viện langchain_google_genai
warnings.filterwarnings("ignore", category=UserWarning, module="langchain_google_genai")

# Đảm bảo in tiếng Việt UTF-8 chuẩn trên Windows (an toàn khi chạy headless / pythonw)
if getattr(sys.stdout, "encoding", None) != "utf-8":
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8")
        if hasattr(sys.stderr, "reconfigure"):
            sys.stderr.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError, io.UnsupportedOperation, OSError):
        pass

PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
try:
    from dotenv import load_dotenv
    ENV_FILE = PROTOTYPE_DIR / ".env"
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=True)
except ImportError:
    pass


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return int(str(raw).strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    try:
        return float(str(raw).strip())
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not str(raw).strip():
        return default
    return str(raw).strip().lower() in ("true", "1", "yes", "on")

# Đường dẫn thư mục dữ liệu và vector db
DATA_DIR = PROTOTYPE_DIR / "data"
VECTOR_DB_DIR = PROTOTYPE_DIR / "vector_db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)

# Cấu hình LLM Provider: "gemini", "openai", "ollama"
LLM_PROVIDER = (os.getenv("LLM_PROVIDER") or "gemini").strip().lower()

# Google Gemini Configuration
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "").strip()
GEMINI_MODEL = (os.getenv("GEMINI_MODEL") or "gemini-3.1-flash-lite").strip()
GEMINI_EMBEDDING_MODEL = (os.getenv("GEMINI_EMBEDDING_MODEL") or "models/gemini-embedding-001").strip()

# OpenAI Configuration
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "").strip()
OPENAI_MODEL = (os.getenv("OPENAI_MODEL") or "gpt-4o-mini").strip()
OPENAI_EMBEDDING_MODEL = (os.getenv("OPENAI_EMBEDDING_MODEL") or "text-embedding-3-small").strip()

# Ollama Configuration
OLLAMA_BASE_URL = (os.getenv("OLLAMA_BASE_URL") or "http://localhost:11434").strip()
OLLAMA_MODEL = (os.getenv("OLLAMA_MODEL") or "qwen2.5:7b").strip()
OLLAMA_EMBEDDING_MODEL = (os.getenv("OLLAMA_EMBEDDING_MODEL") or "bge-m3").strip()

# RAG parameters
CHUNK_SIZE = _env_int("CHUNK_SIZE", 800)
CHUNK_OVERLAP = _env_int("CHUNK_OVERLAP", 150)
SIMILARITY_THRESHOLD = _env_float("SIMILARITY_THRESHOLD", 0.72)
RAG_RETRIEVAL_CACHE_SIZE = _env_int("RAG_RETRIEVAL_CACHE_SIZE", 128)
RAG_RETRIEVAL_CACHE_TTL_SEC = _env_float("RAG_RETRIEVAL_CACHE_TTL_SEC", 3600.0)
RAG_RESPONSE_CACHE_SIZE = _env_int("RAG_RESPONSE_CACHE_SIZE", 64)
RAG_RESPONSE_CACHE_TTL_SEC = _env_float("RAG_RESPONSE_CACHE_TTL_SEC", 1800.0)

# Audio & STT Settings
AUDIO_SAMPLE_RATE = _env_int("AUDIO_SAMPLE_RATE", 16000)
AUDIO_CHANNELS = _env_int("AUDIO_CHANNELS", 1)
AUDIO_INPUT_DEVICE = os.getenv("AUDIO_INPUT_DEVICE", "").strip() or None
WHISPER_MODEL = (os.getenv("WHISPER_MODEL") or os.getenv("STT_MODEL") or "small").strip()
WHISPER_DEVICE = (os.getenv("WHISPER_DEVICE") or os.getenv("STT_DEVICE") or "cuda").strip()
WHISPER_COMPUTE_TYPE = (os.getenv("WHISPER_COMPUTE_TYPE") or "float16").strip()
WHISPER_BEAM_SIZE = _env_int("WHISPER_BEAM_SIZE", 3)
WHISPER_VAD_FILTER = _env_bool("WHISPER_VAD_FILTER", True)
TTS_VOICE = (os.getenv("TTS_VOICE") or "vi-VN-HoaiMyNeural").strip()
TTS_RATE = (os.getenv("TTS_RATE") or "+0%").strip()
TTS_PITCH = (os.getenv("TTS_PITCH") or "+0Hz").strip()
TTS_ENGINE = (os.getenv("TTS_ENGINE") or "hybrid").strip().lower()

# Web Search Fallback Settings (Tavily Search API)
ENABLE_WEB_SEARCH_FALLBACK = _env_bool("ENABLE_WEB_SEARCH_FALLBACK", True)
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "").strip()

# Vision Settings (Computer Vision & YOLOv8)
VISION_ENABLED = _env_bool("VISION_ENABLED", True)
CAMERA_INDEX = _env_int("CAMERA_INDEX", 0)
CAMERA_WIDTH = _env_int("CAMERA_WIDTH", 640)
CAMERA_HEIGHT = _env_int("CAMERA_HEIGHT", 480)
def _resolve_yolo_model_path() -> str:
    env_path = os.getenv("YOLO_MODEL_PATH")
    if env_path:
        p = Path(env_path)
        if p.is_absolute() and p.exists():
            return str(p)
        if (PROTOTYPE_DIR / p).exists():
            return str(PROTOTYPE_DIR / p)
        if (PROTOTYPE_DIR.parent / p).exists():
            return str(PROTOTYPE_DIR.parent / p)
        if p.exists():
            return str(p)
    # Tìm kiếm tự động ở các vị trí khả dĩ
    candidate_1 = PROTOTYPE_DIR / "yolov8n.pt"
    candidate_2 = PROTOTYPE_DIR.parent / "yolov8n.pt"
    candidate_3 = PROTOTYPE_DIR.parent / "archive" / "yolov8n.pt"
    for cand in (candidate_1, candidate_2, candidate_3):
        if cand.exists():
            return str(cand)
    return str(candidate_1)

YOLO_MODEL_PATH = _resolve_yolo_model_path()
YOLO_DEVICE = (os.getenv("YOLO_DEVICE") or "cpu").strip()  # Mặc định cpu nhường VRAM cho Whisper CUDA
YOLO_IMGSZ = _env_int("YOLO_IMGSZ", 320)
PERSON_CONFIDENCE_THRESHOLD = _env_float("PERSON_CONFIDENCE_THRESHOLD", 0.5)
PROACTIVE_GREETING_ENABLED = _env_bool("PROACTIVE_GREETING_ENABLED", True)
PROACTIVE_GREETING_RATIO = _env_float("PROACTIVE_GREETING_RATIO", 0.20)  # bbox area / frame area
PROACTIVE_COOLDOWN_SEC = _env_float("PROACTIVE_COOLDOWN_SEC", 20.0)

# ROS 2 IPC Bridge Settings (Sprint 5 - Heterogeneous Windows AI <-> WSL 2 ROS 2)
ROS_BRIDGE_ENABLED = _env_bool("ROS_BRIDGE_ENABLED", True)
ROS_BRIDGE_HOST = (os.getenv("ROS_BRIDGE_HOST") or "127.0.0.1").strip()
ROS_BRIDGE_PORT = _env_int("ROS_BRIDGE_PORT", 8765)
ROS_BRIDGE_AUTO_START = _env_bool("ROS_BRIDGE_AUTO_START", False)

# Sprint 6: Persistent SQLite Sessions, Full-Duplex Barge-in & Proactive Suggestions
SESSION_DB_PATH = Path(os.getenv("SESSION_DB_PATH") or str(DATA_DIR / "dialogue_sessions.sqlite3"))
FULL_DUPLEX_BARGE_IN_ENABLED = _env_bool("FULL_DUPLEX_BARGE_IN_ENABLED", True)
PROACTIVE_SUGGESTION_ENABLED = _env_bool("PROACTIVE_SUGGESTION_ENABLED", True)
PROACTIVE_VOICE_SUGGESTION = _env_bool("PROACTIVE_VOICE_SUGGESTION", False)

_DEFAULT_LLM_ADAPTER = None
_LLM_ADAPTER_LOCK = threading.Lock()


def get_llm_adapter():
    """Trả về thể hiện UnifiedLLMAdapter dùng chung cho RAG và Vision VQA (Thread-safe)."""
    global _DEFAULT_LLM_ADAPTER
    from src.llm_adapter import UnifiedLLMAdapter

    with _LLM_ADAPTER_LOCK:
        if _DEFAULT_LLM_ADAPTER is None or _DEFAULT_LLM_ADAPTER.provider != LLM_PROVIDER:
            _DEFAULT_LLM_ADAPTER = UnifiedLLMAdapter(provider=LLM_PROVIDER)
        return _DEFAULT_LLM_ADAPTER


def get_embedding_model():
    """Khởi tạo Embedding model thông qua UnifiedLLMAdapter."""
    return get_llm_adapter().create_embedding_model()


def get_llm_model(temperature: float = 0.1, max_output_tokens: Optional[int] = 240):
    """Khởi tạo LLM Chat model thông qua UnifiedLLMAdapter."""
    return get_llm_adapter().create_chat_model(
        temperature=temperature,
        max_output_tokens=max_output_tokens,
    )


def get_vision_client():
    """Trả về Gemini Vision client dùng chung thông qua UnifiedLLMAdapter."""
    return get_llm_adapter().get_vision_client()
