"""
Module nạp và vector hóa tài liệu hành chính công vào ChromaDB (Sprint 1 - Não bộ).
"""
import gc
import sys
import shutil
from pathlib import Path
from typing import List

# Thêm thư mục prototype vào sys.path
PROTOTYPE_DIR = Path(__file__).resolve().parent.parent.parent
if str(PROTOTYPE_DIR) not in sys.path:
    sys.path.append(str(PROTOTYPE_DIR))

from langchain_core.documents import Document
from langchain_text_splitters import RecursiveCharacterTextSplitter
from langchain_chroma import Chroma
from langchain_community.document_loaders import (
    TextLoader,
    PyPDFLoader,
)

from src.config import (
    DATA_DIR,
    VECTOR_DB_DIR,
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    get_embedding_model,
)

def load_all_documents() -> List[Document]:
    """Quét và đọc tất cả các file .txt, .pdf, .docx trong thư mục data/."""
    docs: List[Document] = []
    
    if not DATA_DIR.exists():
        print(f"[!] Thư mục dữ liệu không tồn tại: {DATA_DIR}")
        return docs

    for file_path in DATA_DIR.glob("*.*"):
        ext = file_path.suffix.lower()
        try:
            if ext == ".txt":
                loader = TextLoader(str(file_path), encoding="utf-8")
                loaded = loader.load()
            elif ext == ".pdf":
                loader = PyPDFLoader(str(file_path))
                loaded = loader.load()
            elif ext == ".docx":
                try:
                    from langchain_community.document_loaders import Docx2txtLoader
                    loader = Docx2txtLoader(str(file_path))
                    loaded = loader.load()
                except ImportError:
                    import docx
                    doc_obj = docx.Document(str(file_path))
                    paragraphs = [p.text.strip() for p in doc_obj.paragraphs if p.text and p.text.strip()]
                    loaded = [Document(page_content="\n".join(paragraphs), metadata={"source": str(file_path)})]
            else:
                continue
            
            # Gắn thêm metadata tên file ngắn gọn để trích dẫn
            for d in loaded:
                d.metadata["source_file"] = file_path.name
            docs.extend(loaded)
            print(f"[+] Đã đọc: {file_path.name} ({len(loaded)} trang/đoạn)")
        except Exception as e:
            print(f"[-] Lỗi khi đọc file {file_path.name}: {e}")

    return docs


def extract_document_header(doc: Document) -> str:
    """Trích xuất tên thủ tục chuẩn từ dòng đầu tài liệu hoặc metadata source_file."""
    content = (doc.page_content or "").strip()
    for line in content.splitlines():
        clean_line = line.strip()
        if not clean_line:
            continue
        if clean_line.upper().startswith("QUY ĐỊNH THỦ TỤC HÀNH CHÍNH:"):
            title = clean_line.split(":", 1)[1].strip()
            if title:
                return title
        return clean_line[:120]

    src_name = str(doc.metadata.get("source_file", "") or doc.metadata.get("source", ""))
    if src_name:
        stem = Path(src_name).stem.replace("thu_tuc_", "").replace("_", " ").strip()
        return stem.title()
    return "Thủ tục hành chính công"


def extract_legal_basis(doc: Document) -> str:
    """Trích xuất dòng căn cứ pháp lý (VD: '(Ban hành kèm theo Luật/Nghị định...)') ở đầu tài liệu."""
    content = (doc.page_content or "").strip()
    non_empty = [ln.strip() for ln in content.splitlines() if ln.strip()]
    for line in non_empty[:5]:
        if line.lower().startswith("(ban hành"):
            return line[:180]
    return ""


def split_administrative_documents(docs: List[Document]) -> List[Document]:
    """
    Tách đoạn thông minh theo cấu trúc Điều/Khoản/Mục của văn bản hành chính Việt Nam
    kèm Contextual Header Prepension ([THỦ TỤC: ...] + căn cứ pháp lý) chống 'Lost in Chunking' (Điểm nghẽn 3).
    """
    text_splitter = RecursiveCharacterTextSplitter(
        separators=[
            r"\nĐiều ",      # Ưu tiên ngắt theo từng Điều luật
            r"\nKhoản ",     # Ngắt theo Khoản
            r"\n\d+\.\s+",   # Ngắt theo mục đánh số 1. 2. 3. ...
            r"\n\n",         # Ngắt theo đoạn văn đôi
            r"\n",           # Ngắt theo dòng
            r" "             # Ngắt theo từ
        ],
        chunk_size=CHUNK_SIZE,
        chunk_overlap=CHUNK_OVERLAP,
        length_function=len,
        is_separator_regex=True
    )

    chunks: List[Document] = []
    for doc in docs:
        header = extract_document_header(doc)
        legal_basis = extract_legal_basis(doc)
        doc_chunks = text_splitter.split_documents([doc])
        for chunk in doc_chunks:
            chunk.metadata["procedure_title"] = header
            if legal_basis:
                chunk.metadata["legal_basis"] = legal_basis
            body = chunk.page_content.lstrip()
            upper_head = body[:40].upper()
            if not upper_head.startswith("QUY ĐỊNH THỦ TỤC") and not upper_head.startswith("[THỦ TỤC:"):
                if legal_basis and not body.startswith(legal_basis):
                    chunk.page_content = f"[THỦ TỤC: {header}]\n{legal_basis}\n{body}"
                else:
                    chunk.page_content = f"[THỦ TỤC: {header}]\n{body}"
            chunks.append(chunk)

    print(f"[+] Tổng số chunks được tạo (đã gắn Contextual Header): {len(chunks)}")
    return chunks


def build_vector_store():
    """Quy trình chính: Nạp tài liệu -> Tách chunk -> Tạo Chroma Vector Store."""
    print("=" * 60)
    print("[1/3] Bắt đầu nạp tài liệu từ thư mục:", DATA_DIR)
    docs = load_all_documents()
    if not docs:
        print("[!] Không tìm thấy tài liệu nào trong thư mục data/!")
        return None

    print("[2/3] Băm nhỏ tài liệu theo cấu trúc pháp lý...")
    chunks = split_administrative_documents(docs)

    print("[3/3] Đang nhúng vector (Embedding) và lưu vào ChromaDB...")
    embedding_fn = get_embedding_model()
    
    # Sao lưu dự phòng vector_db cũ ở thư mục ngang hàng (không bao giờ lồng vào trong vector_db/)
    backup_dir = VECTOR_DB_DIR.parent / f".{VECTOR_DB_DIR.name}.bak"
    has_existing = VECTOR_DB_DIR.exists() and any(VECTOR_DB_DIR.iterdir())
    if has_existing:
        has_backup = False
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)
        try:
            shutil.copytree(VECTOR_DB_DIR, backup_dir)
            has_backup = True
        except Exception as bak_err:
            shutil.rmtree(backup_dir, ignore_errors=True)
            print(f"[!] Không thể tạo bản sao lưu vector_db trước khi rebuild ({bak_err}).")

        removed_dir = False
        try:
            print(f"[*] Đang dọn dẹp thư mục cơ sở dữ liệu tại: {VECTOR_DB_DIR}")
            shutil.rmtree(VECTOR_DB_DIR)
            VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)
            removed_dir = True
        except Exception as rm_err:
            print(f"[!] Chưa xóa trực tiếp được thư mục ({rm_err}), thử xóa collection & giải phóng cache Chroma...")

        if not removed_dir:
            client = None
            try:
                import chromadb
                client = chromadb.PersistentClient(path=str(VECTOR_DB_DIR))
                try:
                    client.delete_collection("langchain")
                    print("[*] Đã xóa sạch collection 'langchain' cũ trong ChromaDB.")
                except Exception as del_err:
                    print(f"[!] Lưu ý khi xóa collection cũ: {del_err}")
                try:
                    client.clear_system_cache()
                except Exception as cache_err:
                    print(f"[!] Lưu ý khi xóa cache Chroma: {cache_err}")
            except Exception as cli_err:
                print(f"[!] Không mở được Chroma PersistentClient để dọn collection ({cli_err}).")
            finally:
                if client is not None:
                    del client
                gc.collect()
            try:
                shutil.rmtree(VECTOR_DB_DIR)
                VECTOR_DB_DIR.mkdir(parents=True, exist_ok=True)
            except Exception as e:
                print(f"[!] Cảnh báo không thể xóa thư mục ({e}), collection mới vẫn sẽ được tạo lại.")

    # Tạo persistent vector store với không gian độ đo Cosine chuẩn xác
    try:
        vector_store = Chroma.from_documents(
            documents=chunks,
            embedding=embedding_fn,
            persist_directory=str(VECTOR_DB_DIR),
            collection_metadata={"hnsw:space": "cosine"},
        )
    except Exception:
        if has_existing and has_backup and backup_dir.exists():
            print(f"[!] Lỗi khi tạo Vector Store mới, đang khôi phục từ bản sao lưu {backup_dir.name}...")
            shutil.rmtree(VECTOR_DB_DIR, ignore_errors=True)
            try:
                if VECTOR_DB_DIR.exists():
                    shutil.copytree(backup_dir, VECTOR_DB_DIR, dirs_exist_ok=True)
                    shutil.rmtree(backup_dir, ignore_errors=True)
                else:
                    shutil.move(str(backup_dir), str(VECTOR_DB_DIR))
            except Exception as restore_err:
                print(f"[!] Lỗi khôi phục bản sao lưu vector_db: {restore_err}")
        raise
    else:
        if backup_dir.exists():
            shutil.rmtree(backup_dir, ignore_errors=True)

    print(f"[SUCCESS] Đã lưu cơ sở dữ liệu Vector bền vững tại: {VECTOR_DB_DIR}")
    print("=" * 60)
    return vector_store


if __name__ == "__main__":
    build_vector_store()
