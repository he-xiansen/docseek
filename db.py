"""LanceDB 封装：知识库管理 + 向量存储 + 相似检索"""
import json
import uuid
from pathlib import Path

import lancedb

DB_DIR = Path(__file__).parent / "data" / "lancedb"
KB_META_FILE = Path(__file__).parent / "data" / "kb_meta.json"


def _get_db():
    """获取 LanceDB 连接"""
    DB_DIR.mkdir(parents=True, exist_ok=True)
    return lancedb.connect(str(DB_DIR))


def _table_name(kb_id):
    """知识库 ID 转表名"""
    return f"kb_{kb_id}"


def _load_kb_meta():
    """加载知识库元数据"""
    if KB_META_FILE.exists():
        try:
            with open(KB_META_FILE, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            return {}
    return {}


def _save_kb_meta(meta):
    """保存知识库元数据"""
    KB_META_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(KB_META_FILE, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)


def create_kb(name):
    """创建知识库，返回知识库对象"""
    kb_id = uuid.uuid4().hex[:12]
    db = _get_db()
    tbl = db.create_table(
        _table_name(kb_id),
        data=[{"id": "__meta__", "doc_id": "", "chunk_text": "",
               "vector": [0.0] * 1024, "chunk_index": 0}],
    )
    tbl.delete("id = '__meta__'")
    # 保存元数据
    meta = _load_kb_meta()
    from datetime import datetime
    meta[kb_id] = {"name": name, "created_at": datetime.now().isoformat()}
    _save_kb_meta(meta)
    return {"id": kb_id, "name": name}


def delete_kb(kb_id):
    """删除知识库及其向量表"""
    db = _get_db()
    tbl_name = _table_name(kb_id)
    try:
        db.drop_table(tbl_name)
    except Exception:
        pass
    # 删除元数据
    meta = _load_kb_meta()
    if kb_id in meta:
        del meta[kb_id]
        _save_kb_meta(meta)
    return True


def list_kb():
    """列出所有知识库"""
    db = _get_db()
    meta = _load_kb_meta()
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
        kb_name = meta.get(kb_id, {}).get("name", kb_id)
        kbs.append({"id": kb_id, "name": kb_name, "doc_count": count})
    return kbs


def insert_chunks(kb_id, doc_id, chunks, vectors):
    """插入文档块及向量"""
    db = _get_db()
    try:
        tbl = db.open_table(_table_name(kb_id))
    except Exception:
        return 0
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
    try:
        tbl = db.open_table(_table_name(kb_id))
    except Exception:
        return []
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
    try:
        tbl = db.open_table(_table_name(kb_id))
        tbl.delete(f"doc_id = '{doc_id}'")
    except Exception:
        pass
    return True
