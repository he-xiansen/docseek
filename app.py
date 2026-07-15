"""Flask 入口：路由定义 + SSE 流式 + 启动逻辑"""
import json

from flask import (
    Flask, render_template, request, jsonify, Response, stream_with_context,
)

from config import load_config, save_config, test_connection
from db import create_kb, delete_kb, list_kb, delete_doc_chunks
from document import upload, list_docs, delete_doc, get_doc
import httpx
from indexing import start_indexing
from rag import chat, stop_chat, ConversationManager

app = Flask(__name__)
app.config["TEMPLATES_AUTO_RELOAD"] = True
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
    if cfg.get("embed_api_key"):
        cfg["embed_api_key"] = cfg["embed_api_key"][:8] + "****" if len(cfg["embed_api_key"]) > 8 else "****"
    return jsonify({"ok": True, "data": cfg})


@app.route("/api/config/edit", methods=["GET"])
def api_get_config_for_edit():
    """设置页编辑用：返回真实配置，便于查看和修改密钥。仅本地单用户使用。"""
    return jsonify({"ok": True, "data": load_config()})


@app.route("/api/config", methods=["POST"])
def api_save_config():
    cfg = request.get_json(silent=True)
    if not cfg:
        return jsonify({"ok": False, "error": "配置数据为空"}), 400
    old_cfg = load_config()
    # 如果 API Key 未修改（仍为脱敏值），保留原有 Key
    if cfg.get("api_key", "").endswith("****"):
        cfg["api_key"] = old_cfg.get("api_key", "")
    if cfg.get("embed_api_key", "").endswith("****"):
        cfg["embed_api_key"] = old_cfg.get("embed_api_key", "")
    save_config(cfg)
    return jsonify({"ok": True, "data": cfg})


@app.route("/api/config/test", methods=["POST"])
def api_test_config():
    cfg = request.get_json() or load_config()
    ok, message, models, chat_ms = test_connection(cfg)
    return jsonify({"ok": ok, "data": {"message": message, "models": models, "chat_ms": chat_ms}})


# ===== 知识库管理 =====

@app.route("/api/kb", methods=["GET"])
def api_list_kb():
    kbs = list_kb()
    return jsonify({"ok": True, "data": kbs})


@app.route("/api/kb", methods=["POST"])
def api_create_kb():
    data = request.get_json(silent=True) or {}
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
    data = request.get_json(silent=True) or {}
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
    data = request.get_json(silent=True) or {}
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
                    yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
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
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'data': f'服务器内部错误: {str(e)}'}, ensure_ascii=False)}\n\n"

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


@app.route("/api/config/test-embed", methods=["POST"])
def api_test_embed_config():
    """单独测试嵌入服务连接"""
    cfg = request.get_json() or load_config()
    from config import get_embedding_config
    import time

    base_url, api_key = get_embedding_config(cfg)
    model = cfg.get("embedding_model", "")

    if not base_url:
        return jsonify({"ok": False, "data": {"message": "嵌入服务地址未配置"}})
    if not model:
        return jsonify({"ok": False, "data": {"message": "嵌入模型名称未配置"}})

    headers = {}
    if api_key:
        headers["Authorization"] = f"Bearer {api_key}"

    try:
        t0 = time.time()
        resp = httpx.post(
            f"{base_url}/embeddings",
            json={"model": model, "input": ["test"]},
            headers=headers,
            timeout=15.0,
        )
        embed_ms = int((time.time() - t0) * 1000)
        if resp.status_code == 401:
            return jsonify({"ok": False, "data": {"message": "嵌入服务 API Key 无效 (401)"}})
        if resp.status_code in (200, 400):
            return jsonify({"ok": True, "data": {"message": f"嵌入服务可达 · {embed_ms} ms"}})
        return jsonify({"ok": False, "data": {"message": f"嵌入服务异常 ({resp.status_code})"}})
    except httpx.ConnectError:
        return jsonify({"ok": False, "data": {"message": "无法连接到嵌入服务地址"}})
    except httpx.TimeoutException:
        return jsonify({"ok": False, "data": {"message": "嵌入服务连接超时"}})
    except Exception as e:
        return jsonify({"ok": False, "data": {"message": f"连接失败: {str(e)}"}})


# ===== 状态 =====

@app.route("/api/status", methods=["GET"])
def api_status():
    cfg = load_config()
    ok, msg, _, _ = test_connection(cfg)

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
