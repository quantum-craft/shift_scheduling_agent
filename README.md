# Shift Scheduling Agent

用自然語言排班的 AI agent：LLM 負責理解需求和安排步驟，Google OR-Tools 的 CP-SAT 求解器負責算出合法且最佳的班表。

使用者說「幫我排五月的班」，agent 會依序設定日期、員工、班次和人力需求，加上勞基法等約束條件與最佳化目標，最後呼叫求解器產出每個工作群組的班表。

## 為什麼是 LLM 加求解器

排班是 NP-hard 的組合最佳化問題。直接讓 LLM 產生班表，它會排出違反勞基法、人力不足或同一人一天兩班的結果，而且無法保證最佳。

這個專案把兩件事分開：

| 角色 | 負責 | 不負責 |
| --- | --- | --- |
| LLM（Azure OpenAI GPT-4.1 系列） | 理解使用者的話、決定下一步呼叫哪個工具、回報結果與錯誤 | 任何排班計算 |
| CP-SAT 求解器（OR-Tools） | 在所有硬性約束下找出最佳班表 | 理解自然語言 |

LLM 只透過工具操作求解器，班表的正確性由求解器保證，不靠模型的推理能力。

## 架構

LangGraph 的雙節點迴圈：agent 節點決定要不要呼叫工具，tools 節點執行後把結果交回 agent，直到 agent 不再呼叫工具為止。

```mermaid
flowchart LR
    U[使用者] --> A[shift_scheduling_agent<br/>LLM + 系統提示]
    A -- tool call --> T[shift_scheduling_tools<br/>10 個工具]
    T -- 執行結果 --> A
    A -- 完成 --> R[回覆與班表]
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
8. `execute_ortools_scheduling_group_solvers`：求解，回傳每個群組的狀態（OPTIMAL、FEASIBLE、INFEASIBLE）。

模型綁定工具時關閉了平行呼叫（`parallel_tool_calls=False`），確保步驟照順序執行。任何一步失敗，agent 會把錯誤回報給使用者，不會繼續硬算。

### 求解器模型

決策變數是 `shift[w, d, s]`：員工 `w` 在第 `d` 天是否上班次 `s`。每個工作群組各有一個獨立的模型，可以分開求解。

硬性約束（`agent/cp_sat_model/constraints.py`）：

- 每人每天最多一個班次。
- 全職人員只能排全職班次，兼職人員只能排兼職班次。
- 每個時段的在場人數不得低於該群組的最低需求。
- 勞基法四週變形工時：以滑動視窗檢查，每 14 天至少 2 天例假，每 28 天例假加休息日至少 8 天。

最佳化目標（`agent/cp_sat_model/optimizations.py`）：

- 總工作天數最少（人力成本最低）。
- 盡量滿足員工的預排休申請。

## 專案結構

```
agent/
  implementation.py        LangGraph 節點與條件邊
  spec.yml, stub.py        以 langgraph-gen 從圖規格產生的骨架
  config.py                每次執行可調的設定：模型、系統提示
  prompts.py               系統提示（排班流程）
  shift_scheduling_tools.py  10 個工具
  cp_sat_model/            SolverManager、約束條件、最佳化目標
models/                    Worker、Shift、GroupRequirementInfo 資料模型
hrm/                       HRM 系統的 API client
security/auth.py           LangGraph 平台的自訂驗證（以使用者 token 驗身分）
webapi/webapp.py           FastAPI 健康檢查端點
local_data/                本機開發用的範例資料（姓名與員工 ID 皆為虛構）
```

## 執行

需要 Python 3.11 與 [uv](https://docs.astral.sh/uv/)。

1. 複製 `.env.example` 為 `.env`，填入 Azure OpenAI 與 LangSmith 的設定。LangSmith 的參數是必填。
2. 本機開發模式：

   ```bash
   uv run langgraph dev
   ```

3. 以容器執行（含 Postgres 與 Redis）：

   ```bash
   uv run langgraph build -t shift_scheduling_agent
   docker compose up
   ```

   API 文件在 `localhost:8246/docs`。

模型可以在每次執行時透過 `configurable` 切換（`gpt-4o`、`gpt-4.1`、`gpt-4.1-mini`、`gpt-4.1-nano`），方便在品質和成本之間取捨。

## 目前的範圍與限制

- 員工、班次和人力需求目前從 `local_data/` 的 JSON 讀取。HRM API client 和使用者 token 驗證已經就緒，改成即時從 HRM 取資料是下一步。
- 各群組的休假天數設定寫在約束條件的程式裡，尚未改成由資料驅動。
- 求解器沒有設定時間上限，規模變大時需要加上。
- 正式上線需要的外部資源：Postgres、Redis、LangSmith。
