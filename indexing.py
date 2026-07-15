"""文档索引流水线：解析 -> 分块 -> 向量化 -> 入库"""
import logging
import os
from concurrent.futures import ThreadPoolExecutor

import fitz  # PyMuPDF
import docx
import httpx
from langchain_text_splitters import RecursiveCharacterTextSplitter

from config import load_config
from db import insert_chunks
from document import get_doc, update_doc_status

logger = logging.getLogger(__name__)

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
    with fitz.open(filepath) as doc:
        for page in doc:
            text = page.get_text()
            if text.strip():
                text_parts.append(text)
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
    from config import get_embedding_config
    all_vectors = []
    with httpx.Client(timeout=60.0) as client:
        base_url, api_key = get_embedding_config(cfg)
        headers = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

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

    return all_vectors


def index_document(doc_id, kb_id):
    """索引单个文档（在后台线程中执行）"""
    try:
        doc = get_doc(doc_id)
        if not doc:
            return

        filepath = doc["filepath"]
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

        # 4. 校验向量数量
        if len(vectors) != len(chunks):
            raise RuntimeError(f"向量数({len(vectors)})与分块数({len(chunks)})不一致")

        # 5. 入库
        inserted = insert_chunks(kb_id, doc_id, chunks, vectors)
        if inserted == 0:
            raise RuntimeError("入库失败：知识库表不存在或写入异常")

        update_doc_status(doc_id, "done")

    except Exception as e:
        logger.exception("索引失败 doc_id=%s", doc_id)
        update_doc_status(doc_id, "failed", str(e))


def start_indexing(doc_id, kb_id):
    """提交索引任务到线程池"""
    _executor.submit(index_document, doc_id, kb_id)
