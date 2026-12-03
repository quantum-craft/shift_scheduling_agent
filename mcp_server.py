"""把排班的 10 個工具包成 MCP server.

和 LangGraph agent 共用同一組工具與同一個 SolverManager, 差別只在由誰決定呼叫順序:
agent 版由 LangGraph 裡的 LLM 決定, MCP 版由連上來的 MCP client (例如 Claude Code,
Claude Desktop) 決定.

執行 (stdio):
    uv run mcp_server.py
"""

import contextlib
import io
import threading
from datetime import date

from mcp.server.mcpserver import MCPServer

from agent import shift_scheduling_tools as tools

INSTRUCTIONS = """
排班最佳化工具 (OR-Tools CP-SAT). 工具有固定的呼叫順序, 每一步成功後才進行下一步:
1. setup_date_interval_for_shift_scheduling(start_date, end_date): 設定班表起訖日期.
   需要今天的日期時先呼叫 get_current_date().
2. setup_workers_for_shift_scheduling(): 載入可排班的員工.
3. setup_shifts_for_shift_scheduling(): 載入可用班次.
4. setup_staff_requirement_for_shift_scheduling(): 載入各群組各時段的最低人力需求.
5. initialize_ortools(): 為每個工作群組建立 CP-SAT 模型.
6. add_general_constraints(): 加入硬性約束 (一天一班, 全職/兼職班別, 最低人力, 勞基法四週變形工時).
7. add_min_work_days_optimization(): 加入最小化工作天數的目標.
8. add_worker_day_off_requests_optimization(): 加入盡量滿足員工預排休的目標.
9. execute_ortools_scheduling_group_solvers(): 求解, 回傳各群組的求解狀態與班表.
任何一步回傳失敗訊息時, 停止並把錯誤回報給使用者.
"""

mcp = MCPServer(name="shift-scheduling", instructions=INSTRUCTIONS)

# SolverManager 是行程內的單一實例, 工具一次只執行一個.
_lock = threading.Lock()


def _run(tool, args: dict | None = None, include_printed: bool = False) -> str:
    """執行既有的 LangChain 工具.

    stdio 模式下 stdout 是 MCP 的通訊管道, 所以工具執行期間的 print 一律攔下來;
    求解工具印出的班表改為隨結果一起回傳.
    """

    printed = io.StringIO()
    with _lock, contextlib.redirect_stdout(printed):
        result = tool.invoke(args or {})

    text = result.isoformat() if hasattr(result, "isoformat") else str(result)
    if include_printed and printed.getvalue().strip():
        text = f"{text}\n\n{printed.getvalue().strip()}"

    return text


def _register(tool, include_printed: bool = False) -> None:
    def call() -> str:
        return _run(tool, include_printed=include_printed)

    call.__name__ = tool.name
    mcp.tool(name=tool.name, description=tool.description)(call)


@mcp.tool(
    name=tools.setup_date_interval_for_shift_scheduling.name,
    description=tools.setup_date_interval_for_shift_scheduling.description,
)
def setup_date_interval_for_shift_scheduling(start_date: date, end_date: date) -> str:
    return _run(
        tools.setup_date_interval_for_shift_scheduling,
        {"start_date": start_date, "end_date": end_date},
    )


for _tool in tools.shift_scheduling_tool_list:
    if _tool.name == tools.setup_date_interval_for_shift_scheduling.name:
        continue

    _register(
        _tool,
        include_printed=_tool.name == tools.execute_ortools_scheduling_group_solvers.name,
    )


if __name__ == "__main__":
    mcp.run()
