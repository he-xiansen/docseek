"""配置管理：读写 config.json，连接测试"""
import json
from pathlib import Path

import httpx

CONFIG_FILE = Path(__file__).parent / "config.json"

DEFAULT_CONFIG = {
    "api_base_url": "",
    "api_key": "",
    "embedding_model": "",
    "chat_model": "deepseek-v4-pro",
    "keep_all_history": True,
    "history_turns": 10,
    "top_k": 5,
    "temperature": 0.7,
    "embed_use_custom": "reuse",
    "embed_base_url": "",
    "embed_api_key": "",
}


def load_config():
    """加载配置，文件不存在时返回默认配置"""
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except (json.JSONDecodeError, OSError):
            cfg = {}
        # 补齐缺失的默认字段
        for k, v in DEFAULT_CONFIG.items():
            if k not in cfg:
                cfg[k] = v
        return cfg
    return dict(DEFAULT_CONFIG)


def get_embedding_config(cfg):
    """获取嵌入服务配置，支持自定义 URL/Key"""
    if cfg.get("embed_use_custom") == "custom":
        base_url = cfg.get("embed_base_url", "").rstrip("/")
        api_key = cfg.get("embed_api_key", "")
    else:
        base_url = cfg.get("api_base_url", "").rstrip("/")
        api_key = cfg.get("api_key", "")
    return base_url, api_key


def save_config(cfg):
    """保存配置到 config.json"""
    with open(CONFIG_FILE, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)


def test_connection(cfg=None):
    """测试 API 连接，返回 (ok, message, models, chat_ms)"""
    if cfg is None:
        cfg = load_config()

    base_url = cfg.get("api_base_url", "").rstrip("/")
    api_key = cfg.get("api_key", "")

    if not base_url:
        return False, "API 地址未配置", None, None

    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}

    try:
        import time
        t0 = time.time()
        resp = httpx.get(
            f"{base_url}/models",
            headers=headers,
            timeout=10.0,
        )
        chat_ms = int((time.time() - t0) * 1000)
        if resp.status_code == 200:
            data = resp.json()
            models = [m.get("id", "") for m in data.get("data", [])]
            return True, "已连接", models, chat_ms
        elif resp.status_code == 401:
            return False, "API Key 无效 (401)", None, chat_ms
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
                if resp2.status_code == 401:
                    return False, "API Key 无效 (401)", None, chat_ms
                if resp2.status_code in (200, 400):
                    return True, "已连接（模型接口可达）", None, chat_ms
                return False, f"API 不可达 ({resp2.status_code})", None, chat_ms
            except Exception:
                return False, f"API 不可达（/models 返回 {resp.status_code}，/embeddings 请求失败）", None, chat_ms
    except httpx.ConnectError:
        return False, "无法连接到 API 地址", None, None
    except httpx.TimeoutException:
        return False, "连接超时", None, None
    except Exception as e:
        return False, f"连接失败: {str(e)}", None, None
