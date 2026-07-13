"""文档管理：上传/删除/列表/状态跟踪"""
import os
import uuid
import json
import threading
from datetime import datetime
from pathlib import Path

UPLOAD_DIR = Path(__file__).parent / "data" / "uploads"
META_FILE = Path(__file__).parent / "data" / "documents.json"

ALLOWED_EXTENSIONS = [".pdf", ".docx", ".txt", ".md"]
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB

_meta_lock = threading.RLock()


def _ensure_dirs():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _load_meta():
    if META_FILE.exists():
        try:
            with open(META_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_meta(meta):
    with _meta_lock:
        META_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(META_FILE, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)


def validate_file(filename, filesize):
    """验证文件格式和大小，返回 (ok, error_message)"""
    ext = os.path.splitext(filename)[1].lower()
    if ext not in ALLOWED_EXTENSIONS:
        return False, f"不支持的格式: {ext}，支持 {', '.join(ALLOWED_EXTENSIONS)}"
    if filesize > MAX_FILE_SIZE:
        return False, "文件超过 50MB 限制"
    return True, ""


def upload(file_storage, kb_id):
    """上传文件，返回文档记录"""
    _ensure_dirs()

    filename = file_storage.filename
    filesize = len(file_storage.read())
    file_storage.seek(0)

    ok, err = validate_file(filename, filesize)
    if not ok:
        raise ValueError(err)

    doc_id = uuid.uuid4().hex[:12]
    saved_name = f"{doc_id}_{filename}"
    save_path = UPLOAD_DIR / saved_name
    file_storage.save(str(save_path))

    doc = {
        "id": doc_id,
        "kb_id": kb_id,
        "filename": filename,
        "filepath": str(save_path),
        "size": filesize,
        "status": "waiting",  # waiting / indexing / done / failed
        "error": "",
        "uploaded_at": datetime.now().isoformat(),
    }

    with _meta_lock:
        meta = _load_meta()
        meta[doc_id] = doc
        _save_meta(meta)

    return doc


def list_docs(kb_id):
    """列出指定知识库的文档"""
    meta = _load_meta()
    docs = [d for d in meta.values() if d["kb_id"] == kb_id]
    # 上传时间倒序
    docs.sort(key=lambda d: d["uploaded_at"], reverse=True)
    return docs


def get_doc(doc_id):
    """获取单个文档信息"""
    meta = _load_meta()
    return meta.get(doc_id)


def update_doc_status(doc_id, status, error=""):
    """更新文档索引状态"""
    with _meta_lock:
        meta = _load_meta()
        if doc_id in meta:
            meta[doc_id]["status"] = status
            meta[doc_id]["error"] = error
            _save_meta(meta)
            return True
        return False


def delete_doc(doc_id):
    """删除文档及其文件"""
    with _meta_lock:
        meta = _load_meta()
        if doc_id in meta:
            doc = meta[doc_id]
            # 删除物理文件
            filepath = doc.get("filepath", "")
            if filepath and os.path.exists(filepath):
                os.remove(filepath)
            del meta[doc_id]
            _save_meta(meta)
            return True
        return False
