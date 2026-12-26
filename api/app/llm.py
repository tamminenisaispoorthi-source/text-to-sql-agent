"""Chat model factory. LangChain gives one interface over Claude and GPT,
so switching providers (or benchmarking them against each other) is config only."""

from __future__ import annotations

from langchain_core.language_models import BaseChatModel

from app.config import Settings


def build_chat_model(settings: Settings, model: str | None = None, provider: str | None = None) -> BaseChatModel:
    provider = provider or settings.llm_provider
    model = model or settings.llm_model
    common = {
        "model": model,
        "max_tokens": settings.llm_max_tokens,
        "timeout": settings.llm_timeout_s,
        "max_retries": 2,  # transient 429/5xx from the provider
    }
    if settings.llm_temperature is not None:
        common["temperature"] = settings.llm_temperature

    if provider == "anthropic":
        from langchain_anthropic import ChatAnthropic

        return ChatAnthropic(**common)  # reads ANTHROPIC_API_KEY
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(**common)  # reads OPENAI_API_KEY
    raise ValueError(f"Unsupported LLM provider: {provider}")


def build_embeddings():
    """Embeddings for the optional FAISS retriever."""
    from langchain_openai import OpenAIEmbeddings

    return OpenAIEmbeddings(model="text-embedding-3-small")
