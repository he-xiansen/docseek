"""文档索引流水线：解析 -> 分块 -> 向量化 -> 入库"""
import os
from concurrent.futures import ThreadPoolExecutor

import fitz  # PyMuPDF
import docx
import httpx
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import load_config
from db import insert_chunks
from document import get_doc, update_doc_status

# 分块参数
CHUNK_SIZE = 500
CHUNK_OVERLAP = 64
SEPARATORS = ["\n\n", "\n", "。", ".", "，", " ", ""]

# 每批最大 chunk 数（API 限制）
BATCH_SIZE = 64

# 索引线程池（并发数 2）
_executor = ThreadPoolExecutor(max_workers=2)


def _parse_pdf(filepath):
    """解析 PDF 文件，返回文本"""
    text_parts = []
    doc = fitz.open(filepath)
    for page in doc:
        text = page.get_text()
        if text.strip():
            text_parts.append(text)
    doc.close()
    return "\n".join(text_parts)


def _parse_docx(filepath):
    """解析 DOCX 文件，返回文本"""
    doc = docx.Document(filepath)
    return "\n".join(p.text for p in doc.paragraphs if p.text.strip())


def _parse_txt(filepath):
    """解析 TXT/MD 文件，返回文本"""
    with open(filepath, "r", encoding="utf-8", errors="ignore") as f:
        return f.read()


def _parse_document(filepath):
    """根据扩展名解析文档，返回文本"""
    ext = os.path.splitext(filepath)[1].lower()
    parsers = {
        ".pdf": _parse_pdf,
        ".docx": _parse_docx,
        ".txt": _parse_txt,
        ".md": _parse_txt,
    }
    parser = parsers.get(ext)
    if not parser:
        raise ValueError(f"不支持的文档格式: {ext}")
    return parser(filepath)


def _embed_chunks(chunks, cfg):
    """批量调用 Embedding API，返回向量列表"""
    client = httpx.Client(timeout=60.0)
    base_url = cfg["api_base_url"].rstrip("/")
    headers = {}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    all_vectors = []
    for i in range(0, len(chunks), BATCH_SIZE):
        batch = chunks[i:i + BATCH_SIZE]
        payload = {
            "model": cfg["embedding_model"],
            "input": batch,
        }
        resp = client.post(
            f"{base_url}/embeddings",
            json=payload,
            headers=headers,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Embedding API 错误 ({resp.status_code}): {resp.text[:200]}")

        data = resp.json()
        vectors = [item["embedding"] for item in sorted(data["data"], key=lambda x: x["index"])]
        all_vectors.extend(vectors)

    client.close()
    return all_vectors


def index_document(doc_id, kb_id):
    """索引单个文档（在后台线程中执行）"""
    doc = get_doc(doc_id)
    if not doc:
        return

    filepath = doc["filepath"]
    try:
        update_doc_status(doc_id, "indexing")

        # 1. 解析文档
        text = _parse_document(filepath)

        # 2. 分块
        splitter = RecursiveCharacterTextSplitter(
            chunk_size=CHUNK_SIZE,
            chunk_overlap=CHUNK_OVERLAP,
            separators=SEPARATORS,
        )
        chunks = splitter.split_text(text)

        if not chunks:
            update_doc_status(doc_id, "done")
            return

        # 3. 向量化
        cfg = load_config()
        vectors = _embed_chunks(chunks, cfg)

        # 4. 入库
        insert_chunks(kb_id, doc_id, chunks, vectors)

        update_doc_status(doc_id, "done")

    except Exception as e:
        update_doc_status(doc_id, "failed", str(e))


def start_indexing(doc_id, kb_id):
    """提交索引任务到线程池"""
    _executor.submit(index_document, doc_id, kb_id)
