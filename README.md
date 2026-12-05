# Shift Scheduling Agent

用自然語言排班的 AI agent：LLM 負責理解需求和安排步驟，Google OR-Tools 的 CP-SAT 求解器負責算出合法且最佳的班表。

使用者說「幫我排 2025 年 7 月的班」，agent 會依序設定日期、員工、班次和人力需求，加上勞基法等約束條件與最佳化目標，最後呼叫求解器產出每個工作群組的班表。

## 為什麼是 LLM 加求解器

排班是 NP-hard 的組合最佳化問題。直接讓 LLM 產生班表，它會排出違反勞基法、人力不足或同一人一天兩班的結果，而且無法保證最佳。

這個專案把兩件事分開：

| 角色 | 負責 | 不負責 |
| --- | --- | --- |
| LLM（預設 Azure OpenAI GPT-4.1 系列；可切換 OpenAI、Anthropic Claude，或經 Ollama 使用地端開源模型） | 理解使用者的話、決定下一步呼叫哪個工具、回報結果與錯誤 | 任何排班計算 |
| CP-SAT 求解器（OR-Tools） | 在所有硬性約束下找出最佳班表 | 理解自然語言 |

LLM 只透過工具操作求解器，班表的正確性由求解器保證，不靠模型的推理能力。

## 架構

LangGraph 的雙節點迴圈：agent 節點決定要不要呼叫工具，tools 節點執行後把結果交回 agent，直到 agent 不再呼叫工具為止。

```mermaid
flowchart LR
    U[使用者] --> A[shift_scheduling_agent<br/>LLM + 系統提示]
    A -- tool call --> T[shift_scheduling_tools<br/>10 個工具]
    T -- 執行結果 --> A
    A -- 完成 --> R[回覆各群組的求解狀態]
    T --> S[SolverManager<br/>每個工作群組一個 CP-SAT 模型]
```

### 工具的呼叫順序

系統提示規定了固定流程，每一步都要確認上一步成功才往下走：

1. `get_current_date`、`setup_date_interval_for_shift_scheduling`：從使用者的話推出起訖日期。
2. `setup_workers_for_shift_scheduling`：載入員工（姓名、雇用類型、工作群組）。
3. `setup_shifts_for_shift_scheduling`：載入可用班次。
4. `setup_staff_requirement_for_shift_scheduling`：載入各時段的最低人力需求。
5. `initialize_ortools`：為每個工作群組建立 CP-SAT 模型與布林決策變數。
6. `add_general_constraints`：加入硬性約束。
7. `add_min_work_days_optimization`、`add_worker_day_off_requests_optimization`：加入最佳化目標。
8. `execute_ortools_scheduling_group_solvers`：求解，回傳每個群組的狀態（OPTIMAL、FEASIBLE、INFEASIBLE），並把班表以表格印在服務的終端機輸出。

模型綁定工具時關閉了平行呼叫（`parallel_tool_calls=False`），確保步驟照順序執行；Gemini 與 Ollama 的 API 沒有這個參數，改成模型一次回多個工具呼叫時只執行第一個，其餘留到下一輪。任何一步失敗，agent 會把錯誤回報給使用者，不會繼續硬算。

### 求解器模型

決策變數是 `shift[w, d, s]`：員工 `w` 在第 `d` 天是否上班次 `s`。每個工作群組各有一個獨立的模型，可以分開求解。

硬性約束（`agent/cp_sat_model/constraints.py`）：

- 每人每天最多一個班次。
- 全職人員只能排全職班次，兼職人員只能排兼職班次。
- 每個時段的在場人數不得低於該群組的最低需求。
- 勞基法四週變形工時：以滑動視窗檢查，每 14 天至少 2 天例假，每 28 天例假加休息日至少 8 天。各群組的天數設定在 `labor_law_days_off_constraint` 裡。範例資料中「主管」和「出餐」兩個群組的人數不足以在滿足最低人力的同時排休（套用同樣規則會無解），所以這兩組設為 0，班表裡不會有休假。

最佳化目標（`agent/cp_sat_model/optimizations.py`）：

- 總工作天數最少（作為人力成本的近似）。
- 盡量滿足員工的預排休申請。

## 專案結構

```
agent/
  implementation.py        LangGraph 節點與條件邊
  spec.yml, stub.py        以 langgraph-gen 從圖規格產生的骨架
  config.py                每次執行可調的設定：模型、系統提示
  prompts.py               系統提示（排班流程）
  utils.py                 依 LLM_PROVIDER 建立模型並綁定工具
  shift_scheduling_tools.py  10 個工具
  cp_sat_model/            SolverManager、約束條件、最佳化目標
mcp_server.py              把 10 個工具包成 MCP server
models/                    Worker、Shift、GroupRequirementInfo 資料模型
hrm/                       HRM 系統的 API client
security/auth.py           LangGraph 平台的自訂驗證（以使用者 token 驗身分）
webapi/webapp.py           FastAPI 健康檢查端點
local_data/                本機開發用的範例資料（姓名與員工 ID 皆為虛構）
```

## 執行

需要 [uv](https://docs.astral.sh/uv/)；Python 3.11 與依賴由 uv 依 `.python-version` 和 `uv.lock` 安裝。

1. 複製 `.env.example` 為 `.env`，用 `LLM_PROVIDER` 選擇模型供應商，並填入該供應商的設定：

   | `LLM_PROVIDER` | 需要填的變數 |
   | --- | --- |
   | `azure`（預設） | `AZURE_OPENAI_ENDPOINT`、`AZURE_OPENAI_API_KEY`，`AZURE_DEPLOYMENT` 改成你自己的部署名稱 |
   | `openai` | `OPENAI_API_KEY` |
   | `anthropic` | `ANTHROPIC_API_KEY`、`ANTHROPIC_MODEL` |
   | `gemini` | `GOOGLE_API_KEY`、`GEMINI_MODEL` |
   | `ollama`（地端開源模型） | `OLLAMA_MODEL`（預設 `glm-4.7-flash`）；先安裝 [Ollama](https://ollama.com) 並執行 `ollama pull glm-4.7-flash`，不需要 API key |

   沒有 LangSmith 帳號時，把 `LANGSMITH_TRACING` 設為 `false`。
2. 啟動本機開發模式：

   ```bash
   uv run langgraph dev
   ```

   服務預設在 `http://127.0.0.1:2024`，並會開啟 LangGraph Studio。API 文件在 `/docs`。

3. 送出排班請求。可以在 Studio 裡對話，或直接呼叫 API：

   ```bash
   curl -s -X POST http://127.0.0.1:2024/runs/wait \
     -H 'content-type: application/json' \
     -d '{"assistant_id":"shift_scheduling_agent","input":{"messages":[{"role":"user","content":"幫我排 2025 年 7 月 1 日到 7 月 28 日的班"}]}}'
   ```

   回覆裡有每個工具的執行結果和各群組的求解狀態；班表表格印在執行 `langgraph dev` 的終端機。範例資料的預排休申請落在 2025 年 7 月，用這個月份可以看到預排休目標的效果。

以容器執行（含 Postgres 與 Redis），此模式需要在 `.env` 設定 `LANGSMITH_API_KEY`：

```bash
uv run langgraph build -t shift_scheduling_agent
docker compose up
```

API 文件在 `localhost:8246/docs`。

`configurable` 可以指定模型名稱（`gpt-4o`、`gpt-4.1`、`gpt-4.1-mini`、`gpt-4.1-nano`）與系統提示。模型名稱在 `openai` 下直接生效；在 `azure` 下實際使用的模型由 `AZURE_DEPLOYMENT` 指向的部署決定；在 `anthropic` 下由 `ANTHROPIC_MODEL` 決定；在 `gemini` 下由 `GEMINI_MODEL` 決定；在 `ollama` 下由 `OLLAMA_MODEL` 決定，模型必須支援 tool calling。

使用 Ollama 時的兩個設定：`OLLAMA_NUM_CTX`（預設 16384）是 context 長度，Ollama 的預設值放不下系統提示、10 個工具的定義和多輪工具結果；以容器執行時，`OLLAMA_BASE_URL` 要改成 `http://host.docker.internal:11434` 才連得到主機上的 Ollama。

`ollama` 路徑已用 `glm-4.7-flash` 在 Apple Silicon Mac 上實跑驗證：給明確日期的請求，以及「幫我排下個月的班」這類要先查今天日期的請求，都依序完成工具呼叫並排出班表，整趟約一分鐘。

## 以 MCP server 使用

同一組 10 個工具也包成了 MCP server（`mcp_server.py`，使用官方 MCP Python SDK）。差別只在由誰決定呼叫順序：agent 版由 LangGraph 裡的 LLM 決定，MCP 版由連上來的 MCP client（例如 Claude Code、Claude Desktop）決定。呼叫順序寫在 server 的 instructions 裡。這個模式不需要設定任何 LLM 金鑰。

```bash
uv run mcp_server.py
```

MCP client 的設定範例（stdio）：

```json
{
  "mcpServers": {
    "shift-scheduling": {
      "command": "uv",
      "args": ["--directory", "/path/to/shift_scheduling_agent", "run", "mcp_server.py"]
    }
  }
}
```

求解工具會把各群組的求解狀態和班表表格一起回傳給 client。

## 目前的範圍與限制

- 這個公開版本是示範用：員工、班次和人力需求從 `local_data/` 的 JSON 讀取（虛構資料）。實際上線的版本部署在 LangGraph 的雲端方案，資料來自公司的資料庫，那一部分不在這個 repo 裡。
- 使用者 token 驗證的程式在 `security/auth.py`，目前沒有在 `langgraph.json` 啟用。
- 各群組的休假天數設定寫在約束條件的程式裡，尚未改成由資料驅動。
- 每個群組的求解上限是 30 秒，逾時會回傳當下找到的最佳可行解（狀態為 FEASIBLE）。
- agent 模式下班表只印在服務端輸出；MCP 模式會把班表表格回傳給 client。兩者都還不是結構化資料。
- `SolverManager` 是行程內的單一實例，一次只處理一個排班請求。
- 正式上線需要的外部資源：Postgres、Redis、LangSmith。
