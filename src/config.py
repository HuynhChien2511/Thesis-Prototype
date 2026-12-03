import os
import sys
import warnings
from pathlib import Path

# Bỏ qua cảnh báo lấy mẫu cố định vô hại từ thư viện langchain_google_genai
warnings.filterwarnings("ignore", category=UserWarning, module="langchain_google_genai")

# Đảm bảo in tiếng Việt UTF-8 chuẩn trên Windows
if sys.stdout.encoding != 'utf-8':
    try:
        sys.stdout.reconfigure(encoding='utf-8')
        sys.stderr.reconfigure(encoding='utf-8')
    except AttributeError:
        pass

try:
    from dotenv import load_dotenv
    PROTOTYPE_DIR = Path(__file__).resolve().parent.parent
    ENV_FILE = PROTOTYPE_DIR / ".env"
    if ENV_FILE.exists():
        load_dotenv(ENV_FILE, override=True)
    else:
        load_dotenv(PROTOTYPE_DIR / ".env.example")
except ImportError:
    PROTOTYPE_DIR = Path(__file__).resolve().parent.parent

# Đường dẫn thư mục dữ liệu và vector db
DATA_DIR = PROTOTYPE_DIR / "data"
VECTOR_DB_DIR = PROTOTYPE_DIR / "vector_db"

DATA_DIR.mkdir(parents=True, exist_ok=True)
VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)

# Cấu hình LLM Provider: "gemini", "openai", "ollama"
LLM_PROVIDER = os.getenv("LLM_PROVIDER", "gemini").lower()

# Google Gemini Configuration
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY", "")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-flash-lite-latest")
GEMINI_EMBEDDING_MODEL = os.getenv("GEMINI_EMBEDDING_MODEL", "models/gemini-embedding-001")

# OpenAI Configuration
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
OPENAI_MODEL = os.getenv("OPENAI_MODEL", "gpt-4o-mini")
OPENAI_EMBEDDING_MODEL = os.getenv("OPENAI_EMBEDDING_MODEL", "text-embedding-3-small")

# Ollama Configuration
OLLAMA_BASE_URL = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen2.5:7b")
OLLAMA_EMBEDDING_MODEL = os.getenv("OLLAMA_EMBEDDING_MODEL", "bge-m3")

# RAG parameters
CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", "800"))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", "150"))
SIMILARITY_THRESHOLD = float(os.getenv("SIMILARITY_THRESHOLD", "0.70"))
RAG_RETRIEVAL_CACHE_SIZE = int(os.getenv("RAG_RETRIEVAL_CACHE_SIZE", "128"))
RAG_RETRIEVAL_CACHE_TTL_SEC = float(os.getenv("RAG_RETRIEVAL_CACHE_TTL_SEC", "3600.0"))
RAG_RESPONSE_CACHE_SIZE = int(os.getenv("RAG_RESPONSE_CACHE_SIZE", "64"))
RAG_RESPONSE_CACHE_TTL_SEC = float(os.getenv("RAG_RESPONSE_CACHE_TTL_SEC", "1800.0"))

# Audio & STT Settings
AUDIO_SAMPLE_RATE = int(os.getenv("AUDIO_SAMPLE_RATE", "16000"))
AUDIO_CHANNELS = int(os.getenv("AUDIO_CHANNELS", "1"))
AUDIO_INPUT_DEVICE = os.getenv("AUDIO_INPUT_DEVICE", "").strip() or None
WHISPER_MODEL = os.getenv("WHISPER_MODEL", os.getenv("STT_MODEL", "small"))
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", os.getenv("STT_DEVICE", "cuda"))
WHISPER_COMPUTE_TYPE = os.getenv("WHISPER_COMPUTE_TYPE", "float16")
WHISPER_BEAM_SIZE = int(os.getenv("WHISPER_BEAM_SIZE", "2"))
WHISPER_VAD_FILTER = os.getenv("WHISPER_VAD_FILTER", "false").lower() in ("true", "1", "yes")
TTS_VOICE = os.getenv("TTS_VOICE", "vi-VN-HoaiMyNeural")
TTS_RATE = os.getenv("TTS_RATE", "+0%")
TTS_PITCH = os.getenv("TTS_PITCH", "+0Hz")
TTS_ENGINE = os.getenv("TTS_ENGINE", "hybrid").lower()  # "hybrid" (mặc định), "edge" (online), "local" (offline)

# Web Search Fallback Settings (Tavily Search API)
ENABLE_WEB_SEARCH_FALLBACK = os.getenv("ENABLE_WEB_SEARCH_FALLBACK", "true").lower() in ("true", "1", "yes")
TAVILY_API_KEY = os.getenv("TAVILY_API_KEY", "")

# Vision Settings (Computer Vision & YOLOv8)
VISION_ENABLED = os.getenv("VISION_ENABLED", "true").lower() in ("true", "1", "yes")
CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))
CAMERA_WIDTH = int(os.getenv("CAMERA_WIDTH", "640"))
CAMERA_HEIGHT = int(os.getenv("CAMERA_HEIGHT", "480"))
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
YOLO_DEVICE = os.getenv("YOLO_DEVICE", "0")  # "0" for CUDA GPU, "cpu" for CPU
YOLO_IMGSZ = int(os.getenv("YOLO_IMGSZ", "320"))
PERSON_CONFIDENCE_THRESHOLD = float(os.getenv("PERSON_CONFIDENCE_THRESHOLD", "0.5"))
PROACTIVE_GREETING_ENABLED = os.getenv("PROACTIVE_GREETING_ENABLED", "true").lower() in ("true", "1", "yes")
PROACTIVE_GREETING_RATIO = float(os.getenv("PROACTIVE_GREETING_RATIO", "0.20"))  # bbox area / frame area
PROACTIVE_COOLDOWN_SEC = float(os.getenv("PROACTIVE_COOLDOWN_SEC", "20.0"))

# ROS 2 IPC Bridge Settings (Sprint 5 - Heterogeneous Windows AI <-> WSL 2 ROS 2)
ROS_BRIDGE_ENABLED = os.getenv("ROS_BRIDGE_ENABLED", "true").lower() in ("true", "1", "yes")
ROS_BRIDGE_HOST = os.getenv("ROS_BRIDGE_HOST", "127.0.0.1")
ROS_BRIDGE_PORT = int(os.getenv("ROS_BRIDGE_PORT", "8765"))
ROS_BRIDGE_AUTO_START = os.getenv("ROS_BRIDGE_AUTO_START", "false").lower() in ("true", "1", "yes")

# Sprint 6: Persistent SQLite Sessions, Full-Duplex Barge-in & Proactive Suggestions
SESSION_DB_PATH = Path(os.getenv("SESSION_DB_PATH", str(DATA_DIR / "dialogue_sessions.sqlite3")))
FULL_DUPLEX_BARGE_IN_ENABLED = os.getenv("FULL_DUPLEX_BARGE_IN_ENABLED", "true").lower() in ("true", "1", "yes")
PROACTIVE_SUGGESTION_ENABLED = os.getenv("PROACTIVE_SUGGESTION_ENABLED", "true").lower() in ("true", "1", "yes")
PROACTIVE_VOICE_SUGGESTION = os.getenv("PROACTIVE_VOICE_SUGGESTION", "false").lower() in ("true", "1", "yes")

_DEFAULT_LLM_ADAPTER = None


def get_llm_adapter():
    """Trả về thể hiện UnifiedLLMAdapter dùng chung cho RAG và Vision VQA (Điểm nghẽn 5)."""
    global _DEFAULT_LLM_ADAPTER
    from src.llm_adapter import UnifiedLLMAdapter

    if _DEFAULT_LLM_ADAPTER is None or _DEFAULT_LLM_ADAPTER.provider != LLM_PROVIDER:
        _DEFAULT_LLM_ADAPTER = UnifiedLLMAdapter(provider=LLM_PROVIDER)
    return _DEFAULT_LLM_ADAPTER


def get_embedding_model():
    """Khởi tạo Embedding model thông qua UnifiedLLMAdapter."""
    return get_llm_adapter().create_embedding_model()


def get_llm_model(temperature: float = 0.1):
    """Khởi tạo LLM Chat model thông qua UnifiedLLMAdapter."""
    return get_llm_adapter().create_chat_model(temperature=temperature)


def get_vision_client():
    """Trả về Gemini Vision client dùng chung thông qua UnifiedLLMAdapter."""
    return get_llm_adapter().get_vision_client()
