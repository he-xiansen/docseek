"""RAG 引擎：查询向量化 -> 检索 -> 拼提示词 -> 流式生成"""
import json
import threading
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
    from config import get_embedding_config
    with httpx.Client(timeout=30.0) as client:
        base_url, api_key = get_embedding_config(cfg)
        headers = {}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"

        payload = {
            "model": cfg["embedding_model"],
            "input": [query],
        }
        resp = client.post(
            f"{base_url}/embeddings",
            json=payload,
            headers=headers,
        )

        if resp.status_code != 200:
            raise RuntimeError(f"Embedding API 错误 ({resp.status_code})")

        data = resp.json()
        return data["data"][0]["embedding"]


def _build_messages(context_chunks, history_messages, user_query, keep_all_history, history_turns):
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

    # 拼入对话历史
    if history_messages:
        if keep_all_history:
            recent = [
                {"role": m["role"], "content": m["content"]}
                for m in history_messages
            ]
        elif history_turns > 0:
            recent = [
                {"role": m["role"], "content": m["content"]}
                for m in history_messages[-(history_turns * 2):]
            ]
        else:
            recent = []
        messages.extend(recent)

    # 拼入当前问题
    messages.append({"role": "user", "content": user_query})

    return messages


def chat(conversation_id, kb_id, message, conv_manager):
    """RAG 对话生成器，yield SSE 事件"""
    cfg = load_config()
    keep_all_history = cfg.get("keep_all_history", True)
    history_turns = cfg.get("history_turns", 10)

    try:
        # 1. 查询向量化
        query_vector = _embed_query(message, cfg)

        # 2. 向量检索
        top_k = cfg.get("top_k", 5)
        references = vector_search(kb_id, query_vector, top_k=top_k)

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
        messages = _build_messages(references, history, message, keep_all_history, history_turns)

        # 5. 调用 Chat API（流式）
        base_url = cfg["api_base_url"].rstrip("/")
        headers = {"Content-Type": "application/json"}
        if cfg.get("api_key"):
            headers["Authorization"] = f"Bearer {cfg['api_key']}"

        payload = {
            "model": cfg["chat_model"],
            "messages": messages,
            "stream": True,
            "temperature": cfg.get("temperature", 0.7),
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
                body = resp.read().decode(errors="replace")
                yield {"type": "error",
                       "data": f"Chat API 错误 ({resp.status_code}): {body[:200]}"}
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
        self._lock = threading.Lock()

    def _persist(self):
        _save_conversations(self._convs)

    def list(self, kb_id):
        with self._lock:
            return sorted(
                [c for c in self._convs if c["kb_id"] == kb_id],
                key=lambda c: c.get("created_at", ""),
                reverse=True,
            )

    def create(self, kb_id, title):
        with self._lock:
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
        with self._lock:
            self._convs = [c for c in self._convs if c["id"] != conv_id]
            self._persist()
            return True

    def get_messages(self, conv_id):
        with self._lock:
            for c in self._convs:
                if c["id"] == conv_id:
                    return c.get("messages", [])
            return []

    def add_message(self, conv_id, role, content, references=None):
        with self._lock:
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
        with self._lock:
            for c in self._convs:
                if c["id"] == conv_id:
                    return c
            return None
