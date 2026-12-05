import os
from functools import lru_cache
from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langchain_ollama import ChatOllama
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from agent.shift_scheduling_tools import shift_scheduling_tool_list

SUPPORTED_LLM_PROVIDERS = ("azure", "openai", "anthropic", "gemini", "ollama")
# 這些供應商的 API 沒有關閉平行工具呼叫的參數
PROVIDERS_WITHOUT_PARALLEL_SWITCH = ("gemini", "ollama")


@lru_cache(maxsize=16)
def get_model_with_shift_scheduling_tool(model_name: str):
    model = get_model(model_name)

    if get_llm_provider() in PROVIDERS_WITHOUT_PARALLEL_SWITCH:
        # Gemini 與 Ollama 的 API 沒有關閉平行工具呼叫的參數. 排班工具有先後順序,
        # 所以模型一次回多個工具呼叫時只保留第一個, 其餘留到下一輪.
        return model.bind_tools(shift_scheduling_tool_list) | _keep_first_tool_call

    model = model.bind_tools(shift_scheduling_tool_list, parallel_tool_calls=False)

    return model


def _keep_first_tool_call(message: AIMessage) -> AIMessage:
    if len(message.tool_calls) <= 1:
        return message

    return message.model_copy(update={"tool_calls": message.tool_calls[:1]})


def get_llm_provider() -> str:
    """LLM 供應商由環境變數 LLM_PROVIDER 決定: azure(預設), openai, anthropic, gemini, ollama."""

    provider = (os.getenv("LLM_PROVIDER") or "azure").strip().lower()
    if provider not in SUPPORTED_LLM_PROVIDERS:
        raise ValueError(
            f"環境變數 LLM_PROVIDER 的值 {provider!r} 不支援, "
            f"可用的值: {', '.join(SUPPORTED_LLM_PROVIDERS)}"
        )

    return provider


@lru_cache(maxsize=16)
def get_model(model_name: str):
    """Ref: https://python.langchain.com/docs/integrations/chat"""

    provider = get_llm_provider()

    if provider == "openai":
        # 使用 OPENAI_API_KEY; model_name 即 OpenAI 的模型名稱 (gpt-4.1, gpt-4o, ...)
        return ChatOpenAI(model=model_name)

    if provider == "anthropic":
        # 使用 ANTHROPIC_API_KEY; AgentConfig 的模型選項是 GPT 系列的名稱,
        # 所以 Claude 的模型改由環境變數 ANTHROPIC_MODEL 指定.
        anthropic_model = os.getenv("ANTHROPIC_MODEL")
        if not anthropic_model:
            raise ValueError(
                "LLM_PROVIDER=anthropic 時, 環境變數 ANTHROPIC_MODEL 未設定或為空值"
            )

        return ChatAnthropic(model=anthropic_model)

    if provider == "gemini":
        # 使用 GOOGLE_API_KEY (Gemini Developer API); 模型由環境變數 GEMINI_MODEL 指定,
        # 理由同 anthropic.
        gemini_model = os.getenv("GEMINI_MODEL")
        if not gemini_model:
            raise ValueError(
                "LLM_PROVIDER=gemini 時, 環境變數 GEMINI_MODEL 未設定或為空值"
            )

        return ChatGoogleGenerativeAI(model=gemini_model)

    if provider == "ollama":
        # 地端開源模型: 由本機的 Ollama 服務提供, 不需要 API key.
        # 模型必須支援 tool calling, 由環境變數 OLLAMA_MODEL 指定.
        ollama_model = os.getenv("OLLAMA_MODEL")
        if not ollama_model:
            raise ValueError(
                "LLM_PROVIDER=ollama 時, 環境變數 OLLAMA_MODEL 未設定或為空值"
            )

        return ChatOllama(
            model=ollama_model,
            base_url=os.getenv("OLLAMA_BASE_URL") or None,
            # Ollama 預設的 context 長度放不下系統提示, 10 個工具的定義和多輪工具結果
            num_ctx=int(os.getenv("OLLAMA_NUM_CTX") or 16384),
        )

    # azure: 實際使用的模型由 AZURE_DEPLOYMENT 指向的部署決定
    model = AzureChatOpenAI(
        model=model_name, azure_deployment=os.getenv("AZURE_DEPLOYMENT")
    )

    return model
