import os
from functools import lru_cache
from langchain_anthropic import ChatAnthropic
from langchain_openai import AzureChatOpenAI, ChatOpenAI
from agent.shift_scheduling_tools import shift_scheduling_tool_list

SUPPORTED_LLM_PROVIDERS = ("azure", "openai", "anthropic")


@lru_cache(maxsize=16)
def get_model_with_shift_scheduling_tool(model_name: str):
    model = get_model(model_name)

    model = model.bind_tools(shift_scheduling_tool_list, parallel_tool_calls=False)

    return model


def get_llm_provider() -> str:
    """LLM 供應商由環境變數 LLM_PROVIDER 決定: azure(預設), openai, anthropic."""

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

    # azure: 實際使用的模型由 AZURE_DEPLOYMENT 指向的部署決定
    model = AzureChatOpenAI(
        model=model_name, azure_deployment=os.getenv("AZURE_DEPLOYMENT")
    )

    return model
