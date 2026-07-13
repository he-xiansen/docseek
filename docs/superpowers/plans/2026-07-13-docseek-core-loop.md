# docseek 核心闭环实现计划

> **面向 AI 代理的工作者：** 必需子技能：使用 superpowers:subagent-driven-development（推荐）或 superpowers:executing-plans 逐任务实现此计划。步骤使用复选框（`- [ ]`）语法来跟踪进度。

**目标：** 实现 docseek 核心闭环——系统配置、知识库/文档管理、RAG 对话（流式输出 + 引用原文）。

**架构：** 模块化 Flask 应用，6 个 Python 模块（app/config/db/indexing/rag/document），Jinja2 模板 + Alpine.js 前端，LanceDB 嵌入式向量存储，对接火山引擎 Ark API。

**技术栈：** Python 3.8.10 + Flask 2.3.3 + LanceDB 0.6.13 + httpx 0.27.2 + PyMuPDF 1.23.8 + Alpine.js CDN

---

## 文件清单

| 文件 | 操作 | 职责 |
|------|------|------|
| `requirements.txt` | 创建 | Python 依赖声明 |
| `config.py` | 创建 | 配置读写 + 连接测试 |
| `db.py` | 创建 | LanceDB 封装 |
| `document.py` | 创建 | 文档 CRUD + 状态跟踪 |
| `indexing.py` | 创建 | 文档解析→分块→向量化→入库 |
| `rag.py` | 创建 | RAG 检索 + 流式对话生成 |
| `app.py` | 创建 | Flask 入口 + 路由 + SSE |
| `static/css/app.css` | 创建 | 从原型提取的样式 |
| `static/js/app.js` | 创建 | Alpine.js 组件 + 交互逻辑 |
| `templates/chat.html` | 创建 | 主对话页（基于 chat-simple-v2.html） |
| `templates/settings.html` | 创建 | 设置页（基于 settings.html） |
| `templates/about.html` | 创建 | 关于页（基于 about.html） |

---

### 任务 1：搭建开发环境

**文件：**
- 创建：`requirements.txt`

- [ ] **步骤 1：确认 Python 3.8.10 虚拟环境**

```powershell
python --version
```
预期输出：`Python 3.8.10`

如果当前不是 3.8.10，需要先安装该版本，然后创建虚拟环境：

```powershell
# 假设 Python 3.8.10 安装在指定路径
C:\Python38\python.exe -m venv .venv
.\.venv\Scripts\Activate.ps1
```

- [ ] **步骤 2：创建 requirements.txt**

```txt
Flask==2.3.3
httpx==0.27.2
lancedb==0.6.13
PyMuPDF==1.23.8
python-docx==1.1.0
langchain-text-splitters==0.2.0
```

- [ ] **步骤 3：安装依赖**

```powershell
pip install -r requirements.txt
```

验证：

```powershell
python -c "import flask; import httpx; import lancedb; import fitz; import docx; import langchain_text_splitters; print('All imports OK')"
```

预期输出：`All imports OK`

- [ ] **步骤 4：创建运行时目录结构**

```powershell
New-Item -ItemType Directory -Force -Path "data/lancedb", "data/uploads", "templates", "static/css", "static/js"
```

- [ ] **步骤 5：Commit**

```powershell
git add requirements.txt
git commit -m "chore: 搭建 Python 3.8.10 开发环境与依赖声明"
```

---

### 任务 2：配置管理模块

**文件：**
- 创建：`config.py`

- [ ] **步骤 1：编写 config.py**

```python
"""配置管理：读写 config.json，连接测试"""
import json
import os
from pathlib import Path

import httpx

CONFIG_FILE = Path(__file__).parent / "config.json"

DEFAULT_CONFIG = {
    "api_base_url": "",
    "api_key": "",
    "embedding_model": "doubao-embedding-vision",
    "chat_model": "deepseek-v4-pro",
    "history_turns": 5,
}


def load_config():
    """加载配置，文件不存在时返回默认配置"""
    if CONFIG_FILE.exists():
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg = json.load(f)
        # 补齐缺失的默认字段
        for k, v in DEFAULT_CONFIG.items():
            if k not in cfg:
                cfg[k] = v
        return cfg
    return dict(DEFAULT_CONFIG)


def save_config(cfg):
    """保存配置到 config.json"""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def test_connection(cfg=None):
    """测试 API 连接，返回 (ok, message, models)"""
    if cfg is None:
        cfg = load_config()

    base_url = cfg.get("api_base_url", "").rstrip("/")
    api_key = cfg.get("api_key", "")

    if not base_url:
        return False, "API 地址未配置", None

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    try:
        # 尝试获取模型列表来验证连接
        resp = httpx.get(
            f"{base_url}/models",
            headers=headers,
            timeout=10.0,
        )
        if resp.status_code == 200:
            data = resp.json()
            models = [m.get("id", "") for m in data.get("data", [])]
            return True, "已连接", models
        elif resp.status_code == 401:
            return False, "API Key 无效 (401)", None
        else:
            # 某些 OpenAI 兼容 API 可能不支持 /models，尝试用 embeddings 端点验证
            try:
                resp2 = httpx.post(
                    f"{base_url}/embeddings",
                    json={"model": cfg.get("embedding_model", ""),
                          "input": ["test"]},
                    headers=headers,
                    timeout=10.0,
                )
                if resp2.status_code in (200, 400):  # 400 表示模型名可能不对但 API 可达
                    return True, "已连接（模型接口可达）", None
                return False, f"API 不可达 ({resp2.status_code})", None
            except Exception:
                return False, f"API 不可达 ({resp.status_code})", None
    except httpx.ConnectError:
        return False, "无法连接到 API 地址", None
    except httpx.TimeoutException:
        return False, "连接超时", None
    except Exception as e:
        return False, f"连接失败: {str(e)}", None
```

- [ ] **步骤 2：验证——创建临时测试**

```powershell
python -c "
import json
from config import load_config, save_config, test_connection

# 测试默认配置
cfg = load_config()
print('Default config:', json.dumps(cfg, ensure_ascii=False))

# 测试保存和加载
cfg['api_base_url'] = 'https://test.example.com/v1'
save_config(cfg)
cfg2 = load_config()
assert cfg2['api_base_url'] == 'https://test.example.com/v1'
print('Save/Load: PASS')

# 清理
import os; os.remove('config.json')
"
```

预期输出：所有断言通过。

- [ ] **步骤 3：Commit**

```powershell
git add config.py
git commit -m "feat: 添加配置管理模块（读写/连接测试）"
```

---

### 任务 3：LanceDB 向量数据库封装

**文件：**
- 创建：`db.py`

- [ ] **步骤 1：编写 db.py**

```python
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
```

- [ ] **步骤 2：验证——基本操作测试**

```powershell
python -c "
from db import create_kb, delete_kb, list_kb
kb = create_kb('测试库')
print('KB created:', kb)
kbs = list_kb()
assert len(kbs) > 0
print('List KBs: OK, count =', len(kbs))
delete_kb(kb['id'])
print('Delete KB: OK')
"
```

预期输出：所有操作成功。

- [ ] **步骤 3：Commit**

```powershell
git add db.py
git commit -m "feat: 添加 LanceDB 向量数据库封装模块"
```

---

### 任务 4：文档管理模块

**文件：**
- 创建：`document.py`

- [ ] **步骤 1：编写 document.py**

```python
"""文档管理：上传/删除/列表/状态跟踪"""
import os
import uuid
import json
from pathlib import Path

UPLOAD_DIR = Path(__file__).parent / "data" / "uploads"
META_FILE = Path(__file__).parent / "data" / "documents.json"

ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt", ".md"}
MAX_FILE_SIZE = 50 * 1024 * 1024  # 50MB


def _ensure_dirs():
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)


def _load_meta():
    if META_FILE.exists():
        with open(META_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return {}


def _save_meta(meta):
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

    from datetime import datetime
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

    meta = _load_meta()
    meta[doc_id] = doc
    _save_meta(meta)

    return doc


def list_docs(kb_id):
    """列出指定知识库的文档"""
    meta = _load_meta()
    docs = [d for d in meta.values() if d["kb_id"] == kb_id]
    # 更新时间倒序
    docs.sort(key=lambda d: d["uploaded_at"], reverse=True)
    return docs


def get_doc(doc_id):
    """获取单个文档信息"""
    meta = _load_meta()
    return meta.get(doc_id)


def update_doc_status(doc_id, status, error=""):
    """更新文档索引状态"""
    meta = _load_meta()
    if doc_id in meta:
        meta[doc_id]["status"] = status
        meta[doc_id]["error"] = error
        _save_meta(meta)
    return True


def delete_doc(doc_id):
    """删除文档及其文件"""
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
```

- [ ] **步骤 2：验证——基本操作测试**

```powershell
python -c "
from document import validate_file, _load_meta, _save_meta

# 测试验证
ok, err = validate_file('test.pdf', 1000)
assert ok, f'Expected ok, got {err}'
print('PDF valid: OK')

ok, err = validate_file('test.exe', 1000)
assert not ok
print('EXE rejected: OK')

ok, err = validate_file('test.pdf', 60 * 1024 * 1024)
assert not ok
print('Oversize rejected: OK')

print('All validation tests passed')
"
```

预期输出：所有测试通过。

- [ ] **步骤 3：Commit**

```powershell
git add document.py
git commit -m "feat: 添加文档管理模块（上传/验证/状态跟踪）"
```

---

### 任务 5：文档索引模块

**文件：**
- 创建：`indexing.py`

- [ ] **步骤 1：编写 indexing.py**

```python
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
```

- [ ] **步骤 2：验证——分块逻辑**

```powershell
python -c "
from langchain_text_splitters import RecursiveCharacterTextSplitter
splitter = RecursiveCharacterTextSplitter(
    chunk_size=500, chunk_overlap=64,
    separators=['\n\n', '\n', '。', '.', '，', ' ', '']
)
text = '第一段落。\n\n第二段落。\n\n第三段落。' * 50
chunks = splitter.split_text(text)
print(f'Chunks: {len(chunks)}')
assert len(chunks) > 0
# 验证 chunk 大小
for c in chunks[:3]:
    print(f'  chunk ({len(c)} chars): {c[:50]}...')
    assert len(c) <= 550  # 略超可接受
print('Chunk splitting: OK')
"
```

预期输出：分块正常。

- [ ] **步骤 3：Commit**

```powershell
git add indexing.py
git commit -m "feat: 添加文档索引模块（解析/分块/向量化/入库）"
```

---

### 任务 6：RAG 对话引擎

**文件：**
- 创建：`rag.py`

- [ ] **步骤 1：编写 rag.py**

```python
"""RAG 引擎：查询向量化 -> 检索 -> 拼提示词 -> 流式生成"""
import json
from pathlib import Path

import httpx

from config import load_config
from db import search as vector_search

CONV_FILE = Path(__file__).parent / "data" / "conversations.json"
_stop_flags = set()  # 停止标志集合，key: conversation_id

SYSTEM_PROMPT = (
    "你是一个专业的文档助手。请根据以下提供的文档片段回答用户的问题。\n"
    "规则：\n"
    "1. 如果文档片段中包含答案，请引用具体内容来回答。\n"
    "2. 如果文档片段中没有相关信息，请明确告知用户。\n"
    "3. 回答要简洁、准确，使用中文。\n"
    "4. 如果文档片段包含引用编号，请在回答中提及。"
)


def _load_conversations():
    if CONV_FILE.exists():
        with open(CONV_FILE, "r", encoding="utf-8") as f:
            return json.load(f)
    return []


def _save_conversations(convs):
    CONV_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(CONV_FILE, "w", encoding="utf-8") as f:
        json.dump(convs, f, ensure_ascii=False, indent=2)


def _embed_query(query, cfg):
    """向量化查询"""
    client = httpx.Client(timeout=30.0)
    base_url = cfg["api_base_url"].rstrip("/")
    headers = {}
    if cfg.get("api_key"):
        headers["Authorization"] = f"Bearer {cfg['api_key']}"

    payload = {
        "model": cfg["embedding_model"],
        "input": [query],
    }
    resp = client.post(
        f"{base_url}/embeddings",
        json=payload,
        headers=headers,
    )
    client.close()

    if resp.status_code != 200:
        raise RuntimeError(f"Embedding API 错误 ({resp.status_code})")

    data = resp.json()
    return data["data"][0]["embedding"]


def _build_messages(context_chunks, history_messages, user_query, history_turns):
    """构建 Chat API messages"""
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    # 拼入检索到的文档上下文
    if context_chunks:
        context_text = "\n\n---\n\n".join(
            f"[片段 {i + 1}]\n{c['chunk_text']}"
            for i, c in enumerate(context_chunks)
        )
        messages.append({
            "role": "system",
            "content": f"以下是从文档中检索到的相关片段：\n\n{context_text}",
        })

    # 拼入对话历史（最近 N 轮）
    if history_messages and history_turns > 0:
        recent = history_messages[-(history_turns * 2):]
        messages.extend(recent)

    # 拼入当前问题
    messages.append({"role": "user", "content": user_query})

    return messages


def chat(conversation_id, kb_id, message, conv_manager):
    """RAG 对话生成器，yield SSE 事件"""
    cfg = load_config()
    history_turns = cfg.get("history_turns", 5)

    try:
        # 1. 查询向量化
        query_vector = _embed_query(message, cfg)

        # 2. 向量检索
        references = vector_search(kb_id, query_vector, top_k=5)

        # 3. 发送引用片段
        yield {
            "type": "references",
            "data": [
                {
                    "chunk_text": r["chunk_text"][:200],
                    "doc_id": r["doc_id"],
                    "score": r.get("score", 0),
                }
                for r in references
            ],
        }

        # 4. 拼提示词
        history = conv_manager.get_messages(conversation_id)
        messages = _build_messages(references, history, message, history_turns)

        # 5. 调用 Chat API（流式）
        base_url = cfg["api_base_url"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if cfg.get("api_key"):
            headers["Authorization"] = f"Bearer {cfg['api_key']}"

        payload = {
            "model": cfg["chat_model"],
            "messages": messages,
            "stream": True,
            "temperature": 0.7,
            "max_tokens": 2048,
        }

        full_answer = ""
        with httpx.stream(
            "POST",
            f"{base_url}/chat/completions",
            json=payload,
            headers=headers,
            timeout=120.0,
        ) as resp:
            if resp.status_code != 200:
                yield {"type": "error",
                       "data": f"Chat API 错误 ({resp.status_code}): {resp.text[:200]}"}
                return

            for line in resp.iter_lines():
                # 检查停止标志
                if conversation_id in _stop_flags:
                    _stop_flags.discard(conversation_id)
                    yield {"type": "done", "data": full_answer}
                    return

                if line.startswith("data: "):
                    data_str = line[6:]
                    if data_str == "[DONE]":
                        break
                    try:
                        data = json.loads(data_str)
                        choices = data.get("choices", [])
                        if choices:
                            delta = choices[0].get("delta", {})
                            content = delta.get("content", "")
                            if content:
                                full_answer += content
                                yield {"type": "token", "data": content}
                    except json.JSONDecodeError:
                        continue

        yield {"type": "done", "data": full_answer}

    except Exception as e:
        yield {"type": "error", "data": str(e)}


def stop_chat(conversation_id):
    """标记对话停止"""
    _stop_flags.add(conversation_id)


class ConversationManager:
    """对话历史管理器"""

    def __init__(self):
        self._convs = _load_conversations()

    def _persist(self):
        _save_conversations(self._convs)

    def list(self, kb_id):
        return sorted(
            [c for c in self._convs if c["kb_id"] == kb_id],
            key=lambda c: c.get("created_at", ""),
            reverse=True,
        )

    def create(self, kb_id, title):
        import uuid
        from datetime import datetime
        conv = {
            "id": uuid.uuid4().hex[:12],
            "kb_id": kb_id,
            "title": title[:50],
            "created_at": datetime.now().isoformat(),
            "messages": [],
        }
        self._convs.append(conv)
        self._persist()
        return conv

    def delete(self, conv_id):
        self._convs = [c for c in self._convs if c["id"] != conv_id]
        self._persist()
        return True

    def get_messages(self, conv_id):
        for c in self._convs:
            if c["id"] == conv_id:
                return c.get("messages", [])
        return []

    def add_message(self, conv_id, role, content, references=None):
        msg = {"role": role, "content": content}
        if references:
            msg["references"] = references
        for c in self._convs:
            if c["id"] == conv_id:
                # 自动生成标题（首条用户消息）
                if not c.get("title") and role == "user":
                    c["title"] = content[:50]
                c["messages"].append(msg)
                self._persist()
                return True
        return False

    def get(self, conv_id):
        for c in self._convs:
            if c["id"] == conv_id:
                return c
        return None
```

- [ ] **步骤 2：验证——结构导入**

```powershell
python -c "
from rag import ConversationManager
cm = ConversationManager()
conv = cm.create('test_kb', '测试对话')
assert conv['id']
print('ConversationManager: OK, conv_id =', conv['id'])
cm.delete(conv['id'])
print('Delete conversation: OK')
"
```

预期输出：所有操作成功。

- [ ] **步骤 3：Commit**

```powershell
git add rag.py
git commit -m "feat: 添加 RAG 对话引擎（检索/提示词/流式生成/对话管理）"
```

---

### 任务 7：Flask 入口与路由

**文件：**
- 创建：`app.py`

- [ ] **步骤 1：编写 app.py**

```python
"""Flask 入口：路由定义 + SSE 流式 + 启动逻辑"""
import json

from flask import (
    Flask, render_template, request, jsonify, Response, stream_with_context,
)

from config import load_config, save_config, test_connection
from db import create_kb, delete_kb, list_kb, delete_doc_chunks
from document import upload, list_docs, delete_doc, update_doc_status
from indexing import start_indexing
from rag import chat, stop_chat, ConversationManager

app = Flask(__name__)
conv_manager = ConversationManager()

# ===== 页面路由 =====

@app.route("/")
def page_chat():
    return render_template("chat.html")


@app.route("/settings")
def page_settings():
    return render_template("settings.html")


@app.route("/about")
def page_about():
    return render_template("about.html")


# ===== 配置管理 =====

@app.route("/api/config", methods=["GET"])
def api_get_config():
    cfg = load_config()
    # API Key 脱敏
    if cfg.get("api_key"):
        cfg["api_key"] = cfg["api_key"][:8] + "****" if len(cfg["api_key"]) > 8 else "****"
    return jsonify({"ok": True, "data": cfg})


@app.route("/api/config", methods=["POST"])
def api_save_config():
    cfg = request.get_json()
    if not cfg:
        return jsonify({"ok": False, "error": "配置数据为空"}), 400
    # 如果 API Key 未修改（仍为脱敏值），保留原有 Key
    if cfg.get("api_key", "").endswith("****"):
        old_cfg = load_config()
        cfg["api_key"] = old_cfg.get("api_key", "")
    save_config(cfg)
    return jsonify({"ok": True, "data": cfg})


@app.route("/api/config/test", methods=["POST"])
def api_test_config():
    cfg = request.get_json() or load_config()
    ok, message, models = test_connection(cfg)
    return jsonify({"ok": ok, "data": {"message": message, "models": models}})


# ===== 知识库管理 =====

@app.route("/api/kb", methods=["GET"])
def api_list_kb():
    kbs = list_kb()
    return jsonify({"ok": True, "data": kbs})


@app.route("/api/kb", methods=["POST"])
def api_create_kb():
    data = request.get_json()
    name = data.get("name", "").strip()
    if not name:
        return jsonify({"ok": False, "error": "知识库名称不能为空"}), 400
    kb = create_kb(name)
    return jsonify({"ok": True, "data": kb})


@app.route("/api/kb/<kb_id>", methods=["DELETE"])
def api_delete_kb(kb_id):
    delete_kb(kb_id)
    return jsonify({"ok": True})


# ===== 文档管理 =====

@app.route("/api/documents", methods=["GET"])
def api_list_docs():
    kb_id = request.args.get("kb", "")
    if not kb_id:
        return jsonify({"ok": False, "error": "缺少知识库 ID"}), 400
    docs = list_docs(kb_id)
    return jsonify({"ok": True, "data": docs})


@app.route("/api/documents/upload", methods=["POST"])
def api_upload_docs():
    kb_id = request.form.get("kb_id", "")
    if not kb_id:
        return jsonify({"ok": False, "error": "缺少知识库 ID"}), 400

    files = request.files.getlist("files")
    if not files:
        return jsonify({"ok": False, "error": "没有选择文件"}), 400

    results = []
    for f in files:
        try:
            doc = upload(f, kb_id)
            start_indexing(doc["id"], kb_id)
            results.append({"ok": True, "data": doc})
        except ValueError as e:
            results.append({"ok": False, "error": str(e), "filename": f.filename})

    return jsonify({"ok": True, "data": results})


@app.route("/api/documents/<doc_id>", methods=["DELETE"])
def api_delete_doc(doc_id):
    from document import get_doc
    doc = get_doc(doc_id)
    if doc:
        kb_id = doc.get("kb_id", "")
        if kb_id:
            delete_doc_chunks(kb_id, doc_id)
    delete_doc(doc_id)
    return jsonify({"ok": True})


# ===== 对话管理 =====

@app.route("/api/conversations", methods=["GET"])
def api_list_conversations():
    kb_id = request.args.get("kb", "")
    if not kb_id:
        return jsonify({"ok": False, "error": "缺少知识库 ID"}), 400
    convs = conv_manager.list(kb_id)
    return jsonify({"ok": True, "data": convs})


@app.route("/api/conversations", methods=["POST"])
def api_create_conversation():
    data = request.get_json()
    kb_id = data.get("kb_id", "")
    title = data.get("title", "新对话")
    if not kb_id:
        return jsonify({"ok": False, "error": "缺少知识库 ID"}), 400
    conv = conv_manager.create(kb_id, title)
    return jsonify({"ok": True, "data": conv})


@app.route("/api/conversations/<conv_id>", methods=["DELETE"])
def api_delete_conversation(conv_id):
    conv_manager.delete(conv_id)
    return jsonify({"ok": True})


@app.route("/api/conversations/<conv_id>/messages", methods=["GET"])
def api_get_messages(conv_id):
    messages = conv_manager.get_messages(conv_id)
    return jsonify({"ok": True, "data": messages})


# ===== RAG 对话 =====

@app.route("/api/chat", methods=["POST"])
def api_chat():
    data = request.get_json()
    conversation_id = data.get("conversation_id", "")
    kb_id = data.get("kb_id", "")
    message = (data.get("message", "") or "").strip()

    if not message:
        return jsonify({"ok": False, "error": "消息不能为空"}), 400
    if not kb_id:
        return jsonify({"ok": False, "error": "缺少知识库 ID"}), 400

    # 如果没有对话 ID，自动创建
    if not conversation_id:
        conv = conv_manager.create(kb_id, message[:50])
        conversation_id = conv["id"]

    # 保存用户消息
    conv_manager.add_message(conversation_id, "user", message)

    def generate():
        full_answer = ""
        references_data = []
        try:
            for event in chat(conversation_id, kb_id, message, conv_manager):
                if event["type"] == "references":
                    references_data = event["data"]
                elif event["type"] == "token":
                    full_answer += event["data"]
                elif event["type"] == "done":
                    # done 事件的 data 也是完整回答
                    if not full_answer and event["data"]:
                        full_answer = event["data"]
                elif event["type"] == "error":
                    yield f"data: {json.dumps({'type': 'error', 'data': event['data']}, ensure_ascii=False)}\n\n"
                    return

                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"

            # 保存 AI 回答
            if full_answer:
                conv_manager.add_message(
                    conversation_id, "assistant", full_answer,
                    references=references_data,
                )

            # 追加 conversation_id 给前端
            yield f"data: {json.dumps({'type': 'meta', 'data': {'conversation_id': conversation_id}}, ensure_ascii=False)}\n\n"

        except GeneratorExit:
            pass

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.route("/api/chat/stop", methods=["POST"])
def api_stop_chat():
    data = request.get_json() or {}
    conv_id = data.get("conversation_id", "")
    if conv_id:
        stop_chat(conv_id)
    return jsonify({"ok": True})


# ===== 状态 =====

@app.route("/api/status", methods=["GET"])
def api_status():
    cfg = load_config()
    ok, msg, _ = test_connection(cfg)

    # 统计索引进度
    from document import _load_meta
    meta = _load_meta()
    indexing_count = sum(1 for d in meta.values() if d.get("status") == "indexing")
    waiting_count = sum(1 for d in meta.values() if d.get("status") == "waiting")

    return jsonify({
        "ok": True,
        "data": {
            "api_connected": ok,
            "api_message": msg,
            "chat_model": cfg.get("chat_model", ""),
            "embedding_model": cfg.get("embedding_model", ""),
            "indexing_count": indexing_count,
            "waiting_count": waiting_count,
        },
    })


# ===== 启动 =====

if __name__ == "__main__":
    print("docseek 启动中...")
    print("打开浏览器访问 http://localhost:9527")
    app.run(host="127.0.0.1", port=9527, debug=False, threaded=True)
```

- [ ] **步骤 2：验证——启动服务**

```powershell
python -c "
from app import app
client = app.test_client()

# 测试页面路由
resp = client.get('/')
assert resp.status_code == 200
print('GET /: OK')

resp = client.get('/settings')
assert resp.status_code == 200
print('GET /settings: OK')

resp = client.get('/about')
assert resp.status_code == 200
print('GET /about: OK')

# 测试配置 API
resp = client.get('/api/config')
data = resp.get_json()
assert data['ok']
print('GET /api/config: OK')

# 测试知识库 API
resp = client.post('/api/kb', json={'name': '测试库'})
data = resp.get_json()
assert data['ok']
kb_id = data['data']['id']
print(f'POST /api/kb: OK, id={kb_id}')

resp = client.get('/api/kb')
data = resp.get_json()
assert data['ok']
print(f'GET /api/kb: OK, count={len(data[\"data\"])}')

# 测试状态 API
resp = client.get('/api/status')
data = resp.get_json()
assert data['ok']
print('GET /api/status: OK')

# 测试对话 API
resp = client.post('/api/conversations', json={'kb_id': kb_id, 'title': 'test'})
data = resp.get_json()
assert data['ok']
conv_id = data['data']['id']
print(f'POST /api/conversations: OK, id={conv_id}')

resp = client.delete(f'/api/conversations/{conv_id}')
data = resp.get_json()
assert data['ok']
print('DELETE /api/conversations: OK')

# 清理
resp = client.delete(f'/api/kb/{kb_id}')
data = resp.get_json()
assert data['ok']
print('DELETE /api/kb: OK')

print()
print('All API tests passed!')
"
```

预期输出：所有测试通过。

- [ ] **步骤 3：Commit**

```powershell
git add app.py
git commit -m "feat: 添加 Flask 入口（路由/SSE/所有 API 端点）"
```

---

### 任务 8：前端模板——主对话页

**文件：**
- 创建：`templates/chat.html`
- 创建：`static/css/app.css`
- 创建：`static/js/app.js`

- [ ] **步骤 1：从原型提取 CSS 到 app.css**

读取 `pages/chat-simple-v2.html`，将其 `<style>` 块内容完整提取到 `static/css/app.css`。不改动任何样式规则。

具体操作：读取文件，提取 `<style id="theme-vars">` 和之后的 `<style>` 块，合并写入 `static/css/app.css`。

```powershell
# 验证
python -c "
import re
with open('pages/chat-simple-v2.html', 'r', encoding='utf-8') as f:
    html = f.read()

# 找到所有 style 块
styles = re.findall(r'<style[^>]*>(.*?)</style>', html, re.DOTALL)
print(f'Found {len(styles)} style blocks')

# 提取并写入
combined = '\n\n'.join(styles)
with open('static/css/app.css', 'w', encoding='utf-8') as f:
    f.write(combined)
print(f'CSS extracted: {len(combined)} chars')
print('Done')
"
```

- [ ] **步骤 2：创建 chat.html 模板**

基于 `pages/chat-simple-v2.html`，做以下修改：
- `<style>` 块替换为 `<link rel="stylesheet" href="/static/css/app.css">`
- `<head>` 中添加 `<script defer src="https://unpkg.com/alpinejs@3.14.1/dist/cdn.min.js"></script>`
- `<head>` 中添加 `<script defer src="/static/js/app.js"></script>`
- 文件的 `<body>` 标签添加 `x-data="app"` 或保持现有结构
- 静态内容（假对话数据、假文档列表）替换为 Alpine.js 动态绑定

由于 chat.html 体积较大，以下是关键修改要点：

```html
<!DOCTYPE html>
<html lang="zh-CN" class="light">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>docseek · 主对话页</title>
    <link rel="stylesheet" href="/static/css/app.css">
    <script defer src="https://unpkg.com/alpinejs@3.14.1/dist/cdn.min.js"></script>
    <script defer src="/static/js/app.js"></script>
</head>
<body x-data="docseekApp()" x-init="init()">
    <!-- 原型 HTML 结构不变，替换数据为 Alpine 绑定 -->
    ...
</body>
```

- [ ] **步骤 3：编写 Alpine.js 组件 app.js**

```javascript
function docseekApp() {
    return {
        // -- 全局状态 --
        kbList: [],
        currentKb: { id: '', name: '' },
        conversations: [],
        currentConv: null,
        documents: [],
        messages: [],
        inputValue: '',
        isStreaming: false,
        currentReferences: [],
        streamingAnswer: '',
        indexingCount: 0,
        searchQuery: '',
        apiConnected: false,
        apiMessage: '',
        showKbModal: false,
        newKbName: '',

        // -- 初始化 --
        async init() {
            await this.loadKbList();
            this.pollStatus();
            setInterval(() => this.pollStatus(), 5000);
        },

        // -- 知识库 --
        async loadKbList() {
            try {
                const res = await fetch('/api/kb');
                const data = await res.json();
                if (data.ok) this.kbList = data.data;
            } catch (e) { console.error('loadKbList:', e); }
        },

        async selectKb(id) {
            this.currentKb = this.kbList.find(k => k.id === id) || { id, name: '' };
            await Promise.all([this.loadConversations(), this.loadDocuments()]);
        },

        async createKb() {
            if (!this.newKbName.trim()) return;
            try {
                const res = await fetch('/api/kb', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ name: this.newKbName.trim() }),
                });
                const data = await res.json();
                if (data.ok) {
                    await this.loadKbList();
                    this.newKbName = '';
                    this.showKbModal = false;
                    await this.selectKb(data.data.id);
                }
            } catch (e) { console.error('createKb:', e); }
        },

        async deleteKb(id) {
            if (!confirm('确定要删除该知识库及其所有文档吗？')) return;
            try {
                await fetch(`/api/kb/${id}`, { method: 'DELETE' });
                if (this.currentKb.id === id) {
                    this.currentKb = { id: '', name: '' };
                    this.messages = [];
                    this.currentConv = null;
                }
                await this.loadKbList();
            } catch (e) { console.error('deleteKb:', e); }
        },

        // -- 对话管理 --
        async loadConversations() {
            if (!this.currentKb.id) return;
            try {
                const res = await fetch(`/api/conversations?kb=${this.currentKb.id}`);
                const data = await res.json();
                if (data.ok) this.conversations = data.data;
            } catch (e) { console.error('loadConversations:', e); }
        },

        async selectConv(id) {
            this.currentConv = this.conversations.find(c => c.id === id);
            if (this.currentConv) {
                try {
                    const res = await fetch(`/api/conversations/${id}/messages`);
                    const data = await res.json();
                    if (data.ok) this.messages = data.data;
                } catch (e) { console.error('loadMessages:', e); }
            }
        },

        async newConversation() {
            if (!this.currentKb.id) return;
            try {
                const res = await fetch('/api/conversations', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({ kb_id: this.currentKb.id, title: '新对话' }),
                });
                const data = await res.json();
                if (data.ok) {
                    await this.loadConversations();
                    this.currentConv = data.data;
                    this.messages = [];
                    this.currentReferences = [];
                    this.streamingAnswer = '';
                }
            } catch (e) { console.error('newConversation:', e); }
        },

        async deleteConv(id) {
            if (!confirm('确定要删除该对话吗？')) return;
            try {
                await fetch(`/api/conversations/${id}`, { method: 'DELETE' });
                if (this.currentConv && this.currentConv.id === id) {
                    this.currentConv = null;
                    this.messages = [];
                }
                await this.loadConversations();
            } catch (e) { console.error('deleteConv:', e); }
        },

        // -- 文档管理 --
        async loadDocuments() {
            if (!this.currentKb.id) return;
            try {
                const res = await fetch(`/api/documents?kb=${this.currentKb.id}`);
                const data = await res.json();
                if (data.ok) this.documents = data.data;
            } catch (e) { console.error('loadDocuments:', e); }
        },

        async uploadFiles(event) {
            if (!this.currentKb.id) return;
            const files = event.target.files;
            if (!files.length) return;

            const formData = new FormData();
            formData.append('kb_id', this.currentKb.id);
            for (const f of files) formData.append('files', f);

            try {
                const res = await fetch('/api/documents/upload', {
                    method: 'POST',
                    body: formData,
                });
                const data = await res.json();
                if (data.ok) await this.loadDocuments();
            } catch (e) { console.error('uploadFiles:', e); }
        },

        async deleteDoc(id) {
            if (!confirm('确定要删除该文档吗？')) return;
            try {
                await fetch(`/api/documents/${id}`, { method: 'DELETE' });
                await this.loadDocuments();
            } catch (e) { console.error('deleteDoc:', e); }
        },

        // -- 对话 --
        async sendMessage() {
            const msg = this.inputValue.trim();
            if (!msg || this.isStreaming || !this.currentKb.id) return;

            this.inputValue = '';
            this.currentReferences = [];
            this.streamingAnswer = '';

            // 添加用户消息
            this.messages.push({ role: 'user', content: msg });

            // 添加 AI 占位
            const aiIndex = this.messages.length;
            this.messages.push({ role: 'assistant', content: '', references: [] });

            this.isStreaming = true;

            try {
                const convId = this.currentConv ? this.currentConv.id : '';
                const res = await fetch('/api/chat', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify({
                        conversation_id: convId,
                        kb_id: this.currentKb.id,
                        message: msg,
                    }),
                });

                const reader = res.body.getReader();
                const decoder = new TextDecoder();
                let buffer = '';

                while (true) {
                    const { done, value } = await reader.read();
                    if (done) break;

                    buffer += decoder.decode(value, { stream: true });
                    const lines = buffer.split('\n');
                    buffer = lines.pop() || '';

                    for (const line of lines) {
                        if (line.startsWith('data: ')) {
                            try {
                                const event = JSON.parse(line.slice(6));
                                if (event.type === 'references') {
                                    this.messages[aiIndex].references = event.data;
                                    this.currentReferences = event.data;
                                } else if (event.type === 'token') {
                                    this.messages[aiIndex].content += event.data;
                                } else if (event.type === 'error') {
                                    this.messages[aiIndex].content = '[错误] ' + event.data;
                                } else if (event.type === 'meta') {
                                    // 更新 conversation_id
                                    const convIdFromServer = event.data.conversation_id;
                                    await this.loadConversations();
                                    this.currentConv = this.conversations.find(
                                        c => c.id === convIdFromServer
                                    );
                                }
                            } catch (e) { /* ignore parse errors */ }
                        }
                    }
                }
            } catch (e) {
                this.messages[aiIndex].content += '\n[连接中断]';
            } finally {
                this.isStreaming = false;
            }
        },

        stopStreaming() {
            if (!this.isStreaming) return;
            const convId = this.currentConv ? this.currentConv.id : '';
            fetch('/api/chat/stop', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ conversation_id: convId }),
            });
            this.isStreaming = false;
        },

        handleKeydown(event) {
            if (event.key === 'Enter' && !event.shiftKey) {
                event.preventDefault();
                this.sendMessage();
            }
        },

        // -- 状态 --
        async pollStatus() {
            try {
                const res = await fetch('/api/status');
                const data = await res.json();
                if (data.ok) {
                    this.apiConnected = data.data.api_connected;
                    this.apiMessage = data.data.api_message;
                    this.indexingCount = data.data.indexing_count;
                    // 如果有索引进度变化，刷新文档列表
                    if (this.indexingCount > 0 || data.data.waiting_count > 0) {
                        await this.loadDocuments();
                    }
                }
            } catch (e) { /* ignore */ }
        },
    };
}
```

- [ ] **步骤 4：创建完整的 chat.html**

将 `pages/chat-simple-v2.html` 复制为 `templates/chat.html`，做以下替换：
- `<head>` 中的 `<style>` 块替换为 CSS link + Alpine.js + app.js 引用
- `<body>` 添加 `x-data="docseekApp()" x-init="init()"`
- 知识库列表部分用 `x-for="kb in kbList"` 绑定
- 对话列表部分用 `x-for="conv in conversations"` 绑定
- 文档列表部分用 `x-for="doc in documents"` 绑定
- 对话区用 `x-for="msg in messages"` 绑定
- 输入框绑定 `x-model="inputValue"` `@keydown.enter="handleKeydown"`
- 发送按钮绑定 `@click="sendMessage"` `:disabled="isStreaming || !inputValue"`

```powershell
# 从原型复制
Copy-Item "pages/chat-simple-v2.html" "templates/chat.html"
```

- [ ] **步骤 5：验证——启动完整服务**

```powershell
# 创建临时配置文件用于测试
python -c "
import json
with open('config.json', 'w') as f:
    json.dump({
        'api_base_url': 'https://ark.cn-beijing.volces.com/api/plan/v3',
        'api_key': '',
        'embedding_model': 'doubao-embedding-vision',
        'chat_model': 'deepseek-v4-pro',
        'history_turns': 5,
    }, f)
"

# 启动开发服务器（后台）
python app.py
```

然后验证 `http://localhost:9527` 可访问。

- [ ] **步骤 6：Commit**

```powershell
git add static/css/app.css static/js/app.js templates/chat.html
git commit -m "feat: 添加主对话页（Alpine.js 前端）"
```

---

### 任务 9：前端模板——设置页与关于页

**文件：**
- 修改：`templates/settings.html`（基于 `pages/settings.html`）
- 修改：`templates/about.html`（基于 `pages/about.html`）

- [ ] **步骤 1：创建设置页模板**

复制 `pages/settings.html` 为 `templates/settings.html`，做以下修改：
- `<style>` 块替换为 `<link rel="stylesheet" href="/static/css/app.css">`
- `<head>` 添加 Alpine.js + app.js 脚本
- 表单绑定 `x-data="settingsPage()"`，输入用 `x-model` 绑定

```powershell
Copy-Item "pages/settings.html" "templates/settings.html"
```

需要在 `static/js/app.js` 中追加：

```javascript
function settingsPage() {
    return {
        config: {
            api_base_url: '',
            api_key: '',
            embedding_model: 'doubao-embedding-vision',
            chat_model: 'deepseek-v4-pro',
            history_turns: 5,
        },
        testResult: '',
        testOk: null,

        async init() {
            await this.loadConfig();
        },

        async loadConfig() {
            try {
                const res = await fetch('/api/config');
                const data = await res.json();
                if (data.ok) this.config = data.data;
            } catch (e) { console.error('loadConfig:', e); }
        },

        async save() {
            try {
                const res = await fetch('/api/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.config),
                });
                const data = await res.json();
                if (data.ok) {
                    alert('配置已保存');
                } else {
                    alert('保存失败: ' + (data.error || '未知错误'));
                }
            } catch (e) {
                alert('保存失败: ' + e.message);
            }
        },

        async testConnection() {
            this.testResult = '正在测试...';
            this.testOk = null;
            try {
                const res = await fetch('/api/config/test', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.config),
                });
                const data = await res.json();
                if (data.ok && data.data) {
                    this.testResult = data.data.message;
                    this.testOk = true;
                } else {
                    this.testResult = data.data ? data.data.message : '测试失败';
                    this.testOk = false;
                }
            } catch (e) {
                this.testResult = '测试失败: ' + e.message;
                this.testOk = false;
            }
        },
    };
}
```

- [ ] **步骤 2：创建关于页模板**

```powershell
Copy-Item "pages/about.html" "templates/about.html"
```

做相同的基础修改（CSS link + 脚本引用），关于页内容为静态，无需 Alpine 数据绑定。

- [ ] **步骤 3：Commit**

```powershell
git add templates/settings.html templates/about.html static/js/app.js
git commit -m "feat: 添加设置页和关于页模板"
```

---

### 任务 10：集成测试与端到端验证

**文件：**
- 修改：`app.py`（如有问题修复）

- [ ] **步骤 1：全量 API 测试**

```powershell
python -c "
from app import app
client = app.test_client()
import json

print('=== docseek 全量 API 测试 ===')
print()

# 1. 页面路由
for path in ['/', '/settings', '/about']:
    resp = client.get(path)
    assert resp.status_code == 200, f'{path} failed'
    print(f'PAGE {path}: 200 OK')

# 2. 配置
resp = client.get('/api/config')
assert resp.get_json()['ok']
print('CONFIG GET: OK')

resp = client.post('/api/config', json={
    'api_base_url': 'https://test.com/v1',
    'api_key': 'sk-test123',
    'embedding_model': 'test-embed',
    'chat_model': 'test-chat',
    'history_turns': 3,
})
assert resp.get_json()['ok']
print('CONFIG POST: OK')

# 3. 知识库
resp = client.post('/api/kb', json={'name': '集成测试库'})
data = resp.get_json()
assert data['ok']
kb_id = data['data']['id']
print(f'KB CREATE: OK (id={kb_id})')

resp = client.get('/api/kb')
data = resp.get_json()
assert data['ok'] and len(data['data']) > 0
print(f'KB LIST: OK ({len(data[\"data\"])} KBs)')

# 4. 对话
resp = client.post('/api/conversations', json={'kb_id': kb_id, 'title': '集成测试'})
data = resp.get_json()
assert data['ok']
conv_id = data['data']['id']
print(f'CONV CREATE: OK (id={conv_id})')

resp = client.get(f'/api/conversations?kb={kb_id}')
data = resp.get_json()
assert data['ok']
print(f'CONV LIST: OK ({len(data[\"data\"])} convs)')

resp = client.get(f'/api/conversations/{conv_id}/messages')
data = resp.get_json()
assert data['ok']
print('CONV MESSAGES: OK')

resp = client.delete(f'/api/conversations/{conv_id}')
assert resp.get_json()['ok']
print('CONV DELETE: OK')

# 5. 状态
resp = client.get('/api/status')
data = resp.get_json()
assert data['ok']
print(f'STATUS: OK (api_connected={data[\"data\"][\"api_connected\"]})')

# 清理
resp = client.delete(f'/api/kb/{kb_id}')
assert resp.get_json()['ok']
print('KB DELETE: OK')

# 清理 config.json
import os
os.remove('config.json')

print()
print('=== ALL TESTS PASSED ===')
"
```

预期输出：`=== ALL TESTS PASSED ===`

- [ ] **步骤 2：验证文件完整性**

```powershell
python -c "
import os
required_files = [
    'requirements.txt',
    'config.py',
    'db.py',
    'document.py',
    'indexing.py',
    'rag.py',
    'app.py',
    'static/css/app.css',
    'static/js/app.js',
    'templates/chat.html',
    'templates/settings.html',
    'templates/about.html',
]
for f in required_files:
    exists = os.path.exists(f)
    size = os.path.getsize(f) if exists else 0
    status = f'{size}B' if size > 0 else 'EMPTY!'
    print(f'  {f}: {status}')
    assert exists and size > 0, f'{f} is missing or empty'
print('All files present and non-empty')
"
```

- [ ] **步骤 3：Commit**

```powershell
git add -A
git commit -m "test: 集成测试通过，核心闭环功能完成"
```

---

### 任务 11：最终提交

- [ ] **步骤 1：验证 git 状态**

```powershell
git status
git log --oneline -5
```

- [ ] **步骤 2：确认 config.json 已排除**

```powershell
# 确保 config.json 不会被提交
git status --short | Select-String "config.json"
# 应该为空
```
