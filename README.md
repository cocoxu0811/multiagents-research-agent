# DataAnalyst AI — 工具型数据研究 Agent

基于 **LangGraph** 的工具型研究 Agent：由 Planner 制定结构化研究计划，Executor 逐步调用只读 SQL / 统计 / 图表工具，Verifier 负责重试与重规划，最终产出证据可回溯的分析报告。支持一个会话加载多个数据文件并跨文件 JOIN 分析。

## 架构概览

```
ingest → explore(数据目录) → plan(研究计划) → execute_step(工具调用) → verify
                                  ↑                                      │
                                  └────────── replan ←───────────────────┤
                                                                 synthesize(证据绑定 + 报告)
```

### 控制层

| 节点 | 职责 |
|------|------|
| **Explorer** | 构建会话级数据目录（所有文件的表、字段、类型、样本） |
| **Planner** | 根据目录和用户问题生成结构化计划：每步声明工具、参数、依赖（`input_from`）与预期证据 |
| **Executor** | 每次执行一个步骤；失败时用错误信息做有限次参数修复重试；完整输出存入 artifact，只回传摘要 |
| **Verifier** | 确定性校验：预算控制、失败路由（run_sql 失败触发重规划，上限受配置约束） |
| **Synthesizer** | 证据（step → artifact）绑定、自动补图表、生成带证据编号的 Markdown 报告 |

### 工具层

| 能力 | 工具 | 护栏 |
|------|------|------|
| 查询 | `run_sql` | 语句白名单（仅只读）、禁外部访问、超时、行数上限 |
| 统计 | `describe` / `correlation` / `group_compare`(Welch t 检验) / `trend` / `anomaly` | 固定实现，输出样本量与检验方法 |
| 可视化 | `build_chart` | 输入 artifact 引用，输出 ECharts spec |

### 技术亮点

- **会话级 DuckDB 工作区**: 一个会话的所有文件注册进同一内存连接，跨文件 JOIN 直接写在 SQL 里
- **强化 SQL 护栏**: 语句类型白名单 + `enable_external_access=false` + `lock_configuration` + 查询超时 + 行数截断
- **预算边界**: 最大步骤数、单步重试数、重规划次数、SQL 超时均可配置，图编译带 recursion_limit
- **上下文瘦身**: 工具完整输出存 artifact，LLM 只看结构化摘要，长循环不膨胀
- **证据可回溯**: 报告中的结论标注证据编号，对应具体步骤与 artifact
- **流式事件协议**: WebSocket 推送 `catalog / plan / step_start / step_end / replan / chart / report`

## 技术栈

**后端**: Python · FastAPI · LangGraph · DuckDB · pandas · scipy  
**前端**: Next.js 16 · React · Tailwind CSS · ECharts  
**LLM**: Minimax2.7 (OpenAI 兼容 API)  
**部署**: Docker Compose

## 快速开始

### 环境要求

- Python 3.12+
- Node.js 22+
- Minimax API Key

### 1. 后端

```bash
cd backend
cp .env.example .env
# 编辑 .env，填入 MINIMAX_API_KEY

pip install -r requirements.txt
uvicorn app.main:app --reload --reload-dir app --port 8000
```

### 2. 前端

```bash
cd frontend
npm install
npm run dev
```

打开 http://localhost:3000 即可使用。

### 3. Docker 一键启动

```bash
# 先配置 backend/.env
docker compose up --build
```

### 运行测试

```bash
cd backend
pytest tests/ -v
```

## 项目结构

```
multiagents/
├── backend/
│   ├── app/
│   │   ├── main.py                    # FastAPI 入口
│   │   ├── config.py                  # 配置（含研究预算参数）
│   │   ├── api/
│   │   │   ├── routes.py              # REST + WebSocket 端点
│   │   │   └── schemas.py             # Pydantic 模型
│   │   ├── agents/
│   │   │   └── llm.py                 # LLM 工厂
│   │   ├── research/
│   │   │   ├── state.py               # ResearchState 定义
│   │   │   ├── graph.py               # 研究图（核心编排）
│   │   │   ├── nodes.py               # explore/plan/execute/verify/synthesize
│   │   │   └── tools.py               # 工具层（SQL/统计/图表）
│   │   ├── tools/
│   │   │   ├── db_tools.py            # 上传预览用 DuckDB 工具
│   │   │   ├── analysis_tools.py      # pandas 统计工具
│   │   │   └── viz_tools.py           # ECharts spec 生成
│   │   └── services/
│   │       ├── workspace_service.py   # 会话级 DuckDB 工作区（多文件 + SQL 护栏）
│   │       ├── excel_service.py       # Excel 工作簿识别与可配置加载
│   │       ├── file_service.py        # 文件上传
│   │       ├── session_service.py     # 会话管理（多文件）
│   │       └── cache_service.py       # Schema 缓存
│   ├── tests/
│   ├── requirements.txt
│   └── Dockerfile
├── frontend/
│   ├── src/
│   │   ├── app/page.tsx               # 研究工作台主页面
│   │   ├── components/                # ResearchProgress / SessionFiles 等
│   │   └── lib/                       # 类型 + WebSocket
│   ├── package.json
│   └── Dockerfile
├── docker-compose.yml
└── README.md
```

## API 端点

| 方法 | 路径 | 说明 |
|------|------|------|
| POST | `/api/upload` | 上传数据文件，创建研究会话 |
| POST | `/api/sessions/{id}/files` | 向会话追加数据文件（跨文件分析） |
| PUT | `/api/sessions/{id}/excel-selection` | 选择 Excel 工作表与表头布局 |
| GET | `/api/sessions` | 列出所有会话 |
| GET | `/api/sessions/{id}` | 获取会话详情、文件列表和历史 |
| POST | `/api/analyze` | 同步研究（测试用） |
| WS | `/api/ws/analyze/{id}` | WebSocket 流式研究 |

## License

MIT
