# docseek 核心闭环实现设计

> 日期：2026-07-13
> 状态：已确认，待实现
> 基于：product-spec.md v1.0

---

## 一、确认需求

| 项 | 确认内容 |
|---|---|
| **目标** | 实现 docseek 完整应用，核心闭环优先 |
| **范围** | 系统配置 + 知识库/文档管理 + RAG 对话（流式输出 + 引用原文） |
| **API** | 火山引擎 Ark API（OpenAI 兼容），deepseek-v4-pro（Chat）+ doubao-embedding-vision（Embedding） |
| **Python** | 3.8.10 严格版本，虚拟环境隔离，兼容 Win7 SP1 |
| **前端** | 现有 HTML 原型 + Alpine.js（CDN 引入） |
| **后端** | Flask + LanceDB + PyMuPDF + httpx |
| **端口** | 9527 |

### 不在本期范围

- P1 全局搜索
- PyInstaller 打包（后续单独处理）
- 暗色模式
- 对话导出
- 多用户/权限

---

## 二、架构方案：模块化 Flask 应用

后端按职责拆分为 6 个模块，Flask 同时服务 HTML 页面、JSON API 和 SSE 流式输出。

### 项目结构

```
docseek/
├── app.py                # Flask 入口：路由定义 + SSE 流式 + 启动逻辑
├── config.py             # 配置管理：读写 config.json，连接测试
├── db.py                 # LanceDB 封装：建表/删除/插入向量/相似检索
├── indexing.py           # 文档索引流水线：解析->分块->向量化->入库
├── rag.py                # RAG 引擎：查询向量化->检索->拼提示词->流式生成
├── document.py           # 文档管理：上传/删除/状态跟踪
├── requirements.txt      # Python 3.8.10 兼容依赖
├── config.json           # 运行时配置（gitignore，不提交）
├── data/                 # 运行时数据
│   ├── lancedb/          # LanceDB 向量数据
│   ├── uploads/          # 上传的文档文件
│   └── conversations.json # 对话历史
├── static/               # 前端静态资源
│   ├── css/app.css       # 从原型提取的样式
│   └── js/app.js         # Alpine.js 组件 + 交互逻辑
└── templates/            # Jinja2 模板（从 pages/ 适配）
    ├── chat.html          # 主对话页（基于 chat-simple-v2.html）
    ├── settings.html      # 设置页
    └── about.html         # 关于页
```

### 模块职责

| 模块 | 职责 | 对外接口 |
|------|------|---------|
| `app.py` | Flask 路由、页面渲染、API 端点、SSE 流式 | 路由注册，启动入口 |
| `config.py` | 读写本地配置、连接测试 | `load_config()`, `save_config()`, `test_connection()` |
| `db.py` | LanceDB 操作封装 | `create_kb()`, `delete_kb()`, `insert_chunks()`, `search()`, `delete_doc()` |
| `indexing.py` | 文档解析+分块+向量化+入库 | `index_document(file_path, kb_id)` |
| `rag.py` | RAG 检索+对话生成 | `chat(query, history, kb_id)` -> SSE generator |
| `document.py` | 文档CRUD+状态管理 | `upload()`, `list_docs()`, `delete_doc()` |

---

## 三、API 端点设计

```
页面路由
  GET  /                    -> 主对话页
  GET  /settings            -> 设置页
  GET  /about               -> 关于页

配置管理
  GET  /api/config          -> 获取当前配置（API Key 脱敏返回）
  POST /api/config          -> 保存配置
  POST /api/config/test     -> 测试 API 连接（返回连通状态 + 模型信息）

知识库管理
  GET  /api/kb              -> 知识库列表（含文档数、更新时间）
  POST /api/kb              -> 创建知识库 { name }
  DELETE /api/kb/<id>       -> 删除知识库及其所有文档和向量

文档管理
  GET  /api/documents?kb=<id>  -> 当前知识库文档列表（含索引状态）
  POST /api/documents/upload    -> 上传文档（multipart/form-data，支持批量）
  DELETE /api/documents/<id>    -> 删除文档及其向量索引

对话管理
  GET  /api/conversations?kb=<id>  -> 对话历史列表
  POST /api/conversations          -> 新建对话 { kb_id, title }
  DELETE /api/conversations/<id>   -> 删除对话
  GET  /api/conversations/<id>/messages -> 获取对话消息记录

RAG 对话（核心）
  POST /api/chat            -> 发送消息，SSE 流式返回
                               请求: { conversation_id, kb_id, message }
                               响应: text/event-stream
                               事件类型:
                                 data: {"type":"references","data":[...]}    # 引用片段
                                 data: {"type":"token","data":"你"}          # 流式 token
                                 data: {"type":"done","data":""}             # 完成
  POST /api/chat/stop       -> 中断当前生成

状态
  GET  /api/status          -> API 连接状态 + 模型名 + 文档数 + 索引进度
```

### 设计要点

- 所有 API 返回统一 JSON 格式：`{ "ok": bool, "data": ..., "error": ... }`
- SSE 流式输出通过 Flask `Response(generator, mimetype='text/event-stream')` 实现
- 引用片段在流式 token 之前先发送，前端先渲染引用再逐字显示回答
- 文档上传后立即返回，索引在后台异步进行，前端轮询 `/api/status` 获取索引进度

---

## 四、核心数据流

### 4.1 文档索引流水线（上传时触发）

```
用户拖拽/选择文件
  │
  ▼
document.upload() -> 保存文件到 data/uploads/，记录元数据（状态=等待中）
  │
  ▼
indexing.index_document() -> 状态=索引中
  │
  ├─ 1. 解析文档
  │     PDF  -> PyMuPDF 提取文本
  │     DOCX -> python-docx 提取段落
  │     TXT  -> 直接读取
  │     MD   -> 直接读取（保留标记）
  │
  ├─ 2. 文本分块
  │     chunk_size=500, chunk_overlap=64
  │     分隔符优先级: \n\n -> \n -> 。 -> . -> ， -> 空格
  │
  ├─ 3. 调用 Ark Embedding API 批量向量化
  │     POST {api_base}/embeddings
  │     { model: "doubao-embedding-vision", input: [chunk1, chunk2, ...] }
  │     每批最多 64 个 chunk
  │
  ├─ 4. 写入 LanceDB
  │     db.insert_chunks(kb_id, doc_id, chunks, vectors)
  │     每条记录: { id, doc_id, chunk_text, vector, chunk_index }
  │
  ▼
状态=已完成（或失败+错误信息）
```

### 4.2 RAG 对话流水线（提问时触发）

```
用户输入问题
  │
  ▼
POST /api/chat { conversation_id, kb_id, message }
  │
  ▼
rag.chat()
  │
  ├─ 1. 查询向量化
  │     POST {api_base}/embeddings
  │     { model: "doubao-embedding-vision", input: [用户问题] }
  │
  ├─ 2. LanceDB 向量检索 top_k=5
  │     db.search(kb_id, query_vector, top_k=5)
  │     返回: [{ chunk_text, doc_id, chunk_index, score }, ...]
  │
  ├─ 3. 先发送引用片段（SSE event: references）
  │     前端立即渲染引用列表
  │
  ├─ 4. 拼接提示词
  │     system: "你是文档助手，根据以下文档片段回答问题..."
  │     context: 检索到的 5 个文档片段
  │     history: 对话历史（最近 N 轮，N 由 config.history_turns 控制，默认 5）
  │     user: 用户问题
  │
  ├─ 5. 调用 Ark Chat API（流式）
  │     POST {api_base}/chat/completions
  │     { model: "deepseek-v4-pro", messages: [...], stream: true }
  │
  ├─ 6. 逐 token 转发 SSE（event: token）
  │     前端逐字显示回答
  │
  ▼
完成（event: done）-> 保存对话记录到 conversations.json
```

### 4.3 对话历史管理

对话历史存储在 `data/conversations.json`：

```json
[
  {
    "id": "conv_xxx",
    "kb_id": "kb_xxx",
    "title": "首条提问前20字...",
    "created_at": "2026-07-13T...",
    "messages": [
      { "role": "user", "content": "..." },
      { "role": "assistant", "content": "...", "references": [...] }
    ]
  }
]
```

对话历史轮数可通过设置页配置（`config.history_turns`，默认 5）。拼接提示词时取 `messages[-(history_turns * 2):]`，即最近 N 轮（1 轮 = 1 问 + 1 答）。

---

## 五、前端适配方案

### 整体策略

将现有 HTML 原型转为 Jinja2 模板，CSS 提取到静态文件，用 Alpine.js 驱动交互。

### 文件映射

```
pages/chat-simple-v2.html  ->  templates/chat.html   (Jinja2 模板)
pages/settings.html        ->  templates/settings.html
pages/about.html           ->  templates/about.html
内联 <style>               ->  static/css/app.css
新增                       ->  static/js/app.js       (Alpine.js 组件)
```

### Alpine.js 组件设计

**1. 侧边栏组件 `sidebar()`**

状态：
- `kbList`: 知识库列表
- `currentKb`: 当前选中知识库
- `conversations`: 对话历史列表
- `documents`: 文档列表（含索引状态）
- `isDragging`: 拖拽上传状态

行为：
- `selectKb(id)` -> 切换知识库，刷新文档和对话列表
- `createKb()` -> 弹窗输入名称，POST 创建
- `deleteKb(id)` -> 确认后 DELETE
- `uploadFiles()` -> 拖拽/点击上传，POST multipart
- `deleteDoc(id)` -> 删除文档
- `selectConv(id)` -> 切换对话
- `newConversation()` -> 新建对话
- `deleteConv(id)` -> 删除对话
- 轮询 `/api/status` -> 更新索引状态徽章

**2. 对话区组件 `chat()`**

状态：
- `messages`: 当前对话的消息列表
- `inputValue`: 输入框文本
- `isStreaming`: 是否正在流式输出
- `currentReferences`: 当前回答的引用列表

行为：
- `send()` -> POST /api/chat，建立 SSE 连接
- `handleSSE()` -> 解析事件：references -> 渲染引用列表；token -> 追加到当前回答；done -> 结束流式
- `stop()` -> POST /api/chat/stop，中断生成
- Enter 发送 / Shift+Enter 换行

**3. 设置页组件 `settings()`**

状态：
- `config`: 当前配置表单（含 history_turns）
- `testResult`: 连接测试结果

行为：
- `loadConfig()` -> GET /api/config 填充表单
- `save()` -> POST /api/config 保存
- `testConnection()` -> POST /api/config/test 显示结果

### 前端与原型的关系

- **保留**：现有 HTML 结构、CSS 样式、设计体系（陶土色、Newsreader/Lora/Poppins 字体、圆角、阴影）
- **移除**：原型中的静态假数据（替换为 Alpine.js 动态绑定）
- **新增**：`x-data`、`x-for`、`x-text`、`@click` 等 Alpine.js 指令绑定真实数据
- **CDN 引入**：页面 `<head>` 中加 `<script src="https://unpkg.com/alpinejs" defer></script>`

---

## 六、配置管理

### config.json 结构

```json
{
  "api_base_url": "https://ark.cn-beijing.volces.com/api/plan/v3",
  "api_key": "ark-xxx",
  "embedding_model": "doubao-embedding-vision",
  "chat_model": "deepseek-v4-pro",
  "history_turns": 5
}
```

### 设置页可配置项

| 配置项 | 说明 | 默认值 |
|--------|------|--------|
| API 基础地址 | OpenAI 兼容 API 的 base URL | - |
| API Key | 认证密钥（可选） | - |
| Embedding 模型名 | Embedding 模型标识 | doubao-embedding-vision |
| Chat 模型名 | 对话模型标识 | deepseek-v4-pro |
| 对话历史轮数 | 多轮对话携带的历史上下文轮数 | 5 |

- 配置存储在 `config.json`，持久化保存
- 设置页支持连接测试按钮，验证 API 是否可达
- 后续启动时自动加载已保存的配置

---

## 七、错误处理与边界情况

### 错误处理策略

| 场景 | 处理方式 | 用户可见反馈 |
|------|---------|------------|
| API 不可达 | config.test_connection() 捕获连接超时/拒绝 | 设置页显示红灯 + 错误信息 |
| API Key 无效 | API 返回 401 | 底部状态栏红灯 + "认证失败" |
| Embedding 失败 | indexing 捕获异常，文档标记为"索引失败" | 文档列表状态标签变红 + 错误原因 |
| Chat 流式中断 | SSE 连接断开，前端检测到后标记结束 | 对话区显示"回答中断" |
| 文件格式不支持 | upload 时校验后缀 | 上传区提示"不支持的格式" |
| 文件超 50MB | upload 时校验大小 | 上传区提示"文件超过 50MB 限制" |
| 文件解析失败 | indexing 捕获，标记"索引失败" | 文档列表显示"解析失败" |
| LanceDB 操作失败 | 捕获异常返回错误 JSON | 前端 toast 提示 |
| 对话历史为空 | rag 正常处理，context 仅含检索结果 | 无特殊提示，正常回答 |

### 关键边界情况

**1. 空知识库提问**
- 用户未上传任何文档就提问
- 检索结果为空 -> 仍调用 Chat API，但 context 为空
- 回答中不包含引用

**2. 索引未完成时提问**
- 文档刚上传，还在索引中
- 已索引的部分可检索，未完成的部分不可检索
- 不阻塞用户提问

**3. 大文件分块**
- 10MB PDF 可能产生上千个 chunk
- Embedding API 批量调用，每批最多 64 个 chunk
- 索引进度实时更新："索引中 3/15 批"

**4. 并发上传**
- 多个文件同时上传，各自独立进入索引队列
- 用 ThreadPoolExecutor 限制并发索引数为 2，避免 API 过载

**5. SSE 断线重连**
- 核心闭环阶段不做自动重连
- 流式中断后，已接收的部分回答保留，用户可重新提问

---

## 八、依赖版本（Python 3.8.10 兼容）

```
Flask==2.3.3
httpx==0.27.2
lancedb==0.6.13
PyMuPDF==1.23.8
python-docx==1.1.0
langchain-text-splitters==0.2.0
```

> 注：`langchain-text-splitters` 0.3.x 需要 Python 3.9+，故降级到 0.2.0 适配 3.8。实现时会验证实际兼容性。

---

## 九、非功能要求（沿用 PRD）

| 指标 | 目标 |
|------|------|
| 文档索引速度 | 10MB PDF 在 30 秒内完成解析+索引 |
| 检索延迟 | < 2 秒（从提问到首个 token 返回） |
| 流式首字延迟 | < 3 秒 |
| 内存占用 | 常驻 < 300MB |
| 启动时间 | < 3 秒 |
