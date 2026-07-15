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

        // -- 首次配置向导 --
        showSetupWizard: false, wizardStep: 1,
        wizardConfig: {
            api_base_url: '',
            api_key: '',
            chat_model: '',
            embedding_model: '',
            keep_all_history: true,
            history_turns: 10,
            top_k: 5,
            temperature: 0.7,
            embed_use_custom: 'reuse',
            embed_base_url: '',
            embed_api_key: '',
        },
        wizardSaving: false,
        wizardError: '',

        // -- 初始化 --
        async init() {
            await this.loadKbList();
            this.checkSetupWizard();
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
                    if (this.indexingCount > 0 || data.data.waiting_count > 0) {
                        await this.loadDocuments();
                    }
                }
            } catch (e) { /* ignore */ }
        },

        // -- 首次配置向导 --
        async checkSetupWizard() {
            try {
                const res = await fetch('/api/config/edit');
                const data = await res.json();
                if (data.ok) {
                    const cfg = data.data;
                    if (!cfg.api_base_url || !cfg.api_key) {
                        this.showSetupWizard = true;
                        this.wizardStep = 1;
                        this.wizardConfig.api_base_url = cfg.api_base_url || '';
                        this.wizardConfig.api_key = cfg.api_key || '';
                        this.wizardConfig.chat_model = cfg.chat_model || '';
                        this.wizardConfig.embedding_model = cfg.embedding_model || '';
                        this.wizardConfig.keep_all_history = cfg.keep_all_history !== false;
                        this.wizardConfig.history_turns = cfg.history_turns || 10;
                        this.wizardConfig.embed_use_custom = cfg.embed_use_custom || 'reuse';
                        this.wizardConfig.embed_base_url = cfg.embed_base_url || '';
                        this.wizardConfig.embed_api_key = cfg.embed_api_key || '';
                    }
                }
            } catch (e) {
                this.showSetupWizard = true;
                this.wizardStep = 1;
            }
        },

        async saveSetupWizard() {
            this.wizardSaving = true;
            this.wizardError = '';
            try {
                const res = await fetch('/api/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.wizardConfig),
                });
                const data = await res.json();
                if (!data.ok) {
                    this.wizardError = data.error || '保存失败';
                    this.wizardSaving = false;
                    return;
                }
                const testRes = await fetch('/api/config/test', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.wizardConfig),
                });
                const testData = await testRes.json();
                if (!testData.ok) {
                    this.wizardError = '连接测试失败，请检查配置。配置已保存，可稍后在设置中修改。';
                    this.showSetupWizard = false;
                } else {
                    this.showSetupWizard = false;
                }
            } catch (e) {
                this.wizardError = '网络错误：' + e.message;
            }
            this.wizardSaving = false;
        },

        wizardNext() {
            this.wizardStep = 2;
        },

        skipSetupWizard() {
            this.showSetupWizard = false;
            this.wizardStep = 1;
        },
    };
}

function settingsPage() {
    return {
        config: {
            api_base_url: '',
            api_key: '',
            embedding_model: '',
            chat_model: 'deepseek-v4-pro',
            keep_all_history: true,
            history_turns: 10,
            top_k: 5,
            temperature: 0.7,
            embed_use_custom: 'reuse',
            embed_base_url: '',
            embed_api_key: '',
        },
        // 对话测试
        testChatResult: '',
        testChatOk: null,
        testChatLoading: false,
        testChatMs: null,
        testModels: [],
        // 嵌入测试
        testEmbedResult: '',
        testEmbedOk: null,
        testEmbedLoading: false,
        // UI
        showApiKey: false,
        showEmbedKey: false,
        // 通用
        dirty: false,
        _savedConfig: null,
        _observer: null,

        async init() {
            await this.loadConfig();
            this._savedConfig = JSON.stringify(this.config);
            this.$watch('config', () => {
                if (this._savedConfig !== null) {
                    this.dirty = JSON.stringify(this.config) !== this._savedConfig;
                }
            }, { deep: true });
            // 等 Alpine 渲染完成后启动 scrollspy
            this.$nextTick(() => { this._initScrollspy(); });
        },

        async loadConfig() {
            try {
                const res = await fetch('/api/config/edit');
                const data = await res.json();
                if (data.ok) {
                    this.config = data.data;
                    this._savedConfig = JSON.stringify(this.config);
                }
            } catch (e) { console.error('loadConfig:', e); }
        },

        async save() {
            if (!this.dirty) return;
            try {
                const res = await fetch('/api/config', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.config),
                });
                const data = await res.json();
                if (data.ok) {
                    this.dirty = false;
                    this._savedConfig = JSON.stringify(this.config);
                } else {
                    alert('保存失败: ' + (data.error || '未知错误'));
                }
            } catch (e) {
                alert('保存失败: ' + e.message);
            }
        },

        async testChatConnection() {
            this.testChatResult = '';
            this.testChatOk = null;
            this.testChatLoading = true;
            this.testChatMs = null;
            this.testModels = [];
            try {
                const res = await fetch('/api/config/test', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.config),
                });
                const data = await res.json();
                if (data.ok && data.data) {
                    this.testChatResult = data.data.message || '已连接';
                    this.testChatOk = true;
                    this.testChatMs = data.data.chat_ms || null;
                    this.testModels = data.data.models || [];
                } else {
                    this.testChatResult = data.data ? data.data.message : '连接失败';
                    this.testChatOk = false;
                }
            } catch (e) {
                this.testChatResult = '测试失败: ' + e.message;
                this.testChatOk = false;
            }
            this.testChatLoading = false;
        },

        async testEmbedConnection() {
            this.testEmbedResult = '';
            this.testEmbedOk = null;
            this.testEmbedLoading = true;
            try {
                const res = await fetch('/api/config/test-embed', {
                    method: 'POST',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(this.config),
                });
                const data = await res.json();
                if (data.ok && data.data) {
                    this.testEmbedResult = data.data.message || '已连接';
                    this.testEmbedOk = true;
                } else {
                    this.testEmbedResult = data.data ? data.data.message : '连接失败';
                    this.testEmbedOk = false;
                }
            } catch (e) {
                this.testEmbedResult = '测试失败: ' + e.message;
                this.testEmbedOk = false;
            }
            this.testEmbedLoading = false;
        },

        _initScrollspy() {
            // 获取所有 section card 和对应的侧边栏链接
            const sections = document.querySelectorAll('.card[id]');
            const links = document.querySelectorAll('.sidebar-subnav a[data-section]');
            if (!sections.length || !links.length) return;

            const linkMap = {};
            links.forEach(a => { linkMap[a.dataset.section] = a; });

            const observer = new IntersectionObserver((entries) => {
                entries.forEach(entry => {
                    if (entry.isIntersecting) {
                        const id = entry.target.id;
                        links.forEach(a => a.classList.remove('active'));
                        if (linkMap[id]) linkMap[id].classList.add('active');
                    }
                });
            }, { rootMargin: '-20% 0px -60% 0px', threshold: 0 });

            sections.forEach(s => observer.observe(s));
            this._observer = observer;
        },
    };
}
