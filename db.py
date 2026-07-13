"""LanceDB 封装：知识库管理 + 向量存储 + 相似检索"""
import os
import uuid
from pathlib import Path

import lancedb

DB_DIR = Path(__file__).parent / "data" / "lancedb"


def _get_db():
    """获取 LanceDB 连接"""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    return lancedb.connect(str(DB_DIR))


def _table_name(kb_id):
    """知识库 ID 转表名"""
    return f"kb_{kb_id}"


def create_kb(name):
    """创建知识库，返回知识库对象"""
    kb_id = uuid.uuid4().hex[:12]
    db = _get_db()
    tbl = db.create_table(
        _table_name(kb_id),
        data=[{"id": "__meta__", "doc_id": "", "chunk_text": "",
               "vector": [0.0] * 1024, "chunk_index": 0}],
    )
    # 删除占位行
    tbl.delete("id = '__meta__'")
    return {"id": kb_id, "name": name}


def delete_kb(kb_id):
    """删除知识库及其向量表"""
    db = _get_db()
    tbl_name = _table_name(kb_id)
    try:
        db.drop_table(tbl_name)
    except Exception:
        pass
    return True


def list_kb():
    """列出所有知识库"""
    db = _get_db()
    names = db.table_names()
    kbs = []
    for name in names:
        # 表名格式: kb_<id>
        kb_id = name.replace("kb_", "", 1) if name.startswith("kb_") else name
        try:
            tbl = db.open_table(name)
            count = tbl.count_rows()
        except Exception:
            count = 0
        kbs.append({"id": kb_id, "name": kb_id, "doc_count": count})
    return kbs


def insert_chunks(kb_id, doc_id, chunks, vectors):
    """插入文档块及向量"""
    db = _get_db()
    tbl = db.open_table(_table_name(kb_id))
    rows = []
    for i, (chunk, vec) in enumerate(zip(chunks, vectors)):
        rows.append({
            "id": f"{doc_id}_{i}",
            "doc_id": doc_id,
            "chunk_text": chunk,
            "vector": vec,
            "chunk_index": i,
        })
    tbl.add(rows)
    return len(rows)


def search(kb_id, query_vector, top_k=5):
    """向量相似检索"""
    db = _get_db()
    tbl = db.open_table(_table_name(kb_id))
    results = (
        tbl.search(query_vector)
        .metric("cosine")
        .limit(top_k)
        .to_list()
    )
    return [
        {
            "chunk_text": r["chunk_text"],
            "doc_id": r["doc_id"],
            "chunk_index": r["chunk_index"],
            "score": r.get("_distance", 0),
        }
        for r in results
    ]


def delete_doc_chunks(kb_id, doc_id):
    """删除文档的所有向量块"""
    db = _get_db()
    tbl = db.open_table(_table_name(kb_id))
    tbl.delete(f"doc_id = '{doc_id}'")
    return True


def _get_embedding_dim():
    """获取向量维度（默认 1024，首次写入后 LanceDB 自动推断）"""
    return 1024
