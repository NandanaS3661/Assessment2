"""All AI settings come from environment variables (.env). Nothing secret is hard-coded."""
from __future__ import annotations

import os
from dataclasses import asdict, dataclass, field


def _f(name: str, default: float) -> float:
    return float(os.getenv(name, default))


def _i(name: str, default: int) -> int:
    return int(os.getenv(name, default))


@dataclass
class Settings:
    # Azure OpenAI (the ONLY LLM / embedding provider)
    aoai_endpoint: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_ENDPOINT", ""))
    aoai_key: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_API_KEY", ""))
    aoai_api_version: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_API_VERSION", "2024-10-21"))
    chat_deployment: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_CHAT_DEPLOYMENT", "gpt-5.1"))
    embedding_deployment: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_EMBEDDING_DEPLOYMENT", "text-embedding-3-small"))
    # Reasoning models (gpt-5.x, o-series): "auto" detects from the deployment name; set true/false to override
    reasoning_model: str = field(default_factory=lambda: os.getenv("AZURE_OPENAI_REASONING_MODEL", "auto"))
    reasoning_effort: str = field(default_factory=lambda: os.getenv("REASONING_EFFORT", "none"))
    reasoning_token_budget: int = field(default_factory=lambda: _i("REASONING_TOKEN_BUDGET", 0))
    llm_timeout: float = field(default_factory=lambda: _f("LLM_TIMEOUT_SECONDS", 30))
    llm_max_retries: int = field(default_factory=lambda: _i("LLM_MAX_RETRIES", 4))

    # Azure Blob Storage (the ONLY document store)
    blob_conn: str = field(default_factory=lambda: os.getenv("AZURE_STORAGE_CONNECTION_STRING", ""))
    blob_container: str = field(default_factory=lambda: os.getenv("AZURE_STORAGE_CONTAINER", "bank-policies"))

    # Vector DB
    qdrant_url: str = field(default_factory=lambda: os.getenv("QDRANT_URL", "http://qdrant:6333"))
    collection: str = field(default_factory=lambda: os.getenv("QDRANT_COLLECTION", "bank_policies"))

    # RAG
    chunk_size: int = field(default_factory=lambda: _i("CHUNK_SIZE_TOKENS", 600))
    chunk_overlap: int = field(default_factory=lambda: _i("CHUNK_OVERLAP_TOKENS", 80))
    top_k: int = field(default_factory=lambda: _i("TOP_K", 4))
    similarity_threshold: float = field(default_factory=lambda: _f("SIMILARITY_THRESHOLD", 0.40))

    # Generation: policy Q&A (RAG) - low temperature for factual, repeatable answers
    temperature: float = field(default_factory=lambda: _f("TEMPERATURE", 0.1))
    top_p: float = field(default_factory=lambda: _f("TOP_P", 1.0))
    max_output_tokens: int = field(default_factory=lambda: _i("MAX_OUTPUT_TOKENS", 500))
    # Generation: transaction explanation - slightly warmer for natural phrasing
    txn_temperature: float = field(default_factory=lambda: _f("TXN_TEMPERATURE", 0.3))
    txn_top_p: float = field(default_factory=lambda: _f("TXN_TOP_P", 0.9))
    txn_max_output_tokens: int = field(default_factory=lambda: _i("TXN_MAX_OUTPUT_TOKENS", 600))

    # Input limits
    max_input_chars: int = field(default_factory=lambda: _i("MAX_INPUT_CHARS", 2000))
    max_input_tokens: int = field(default_factory=lambda: _i("MAX_INPUT_TOKENS", 400))

    # Prompts
    prompt_dir: str = field(default_factory=lambda: os.getenv("PROMPT_DIR", "/app/prompts"))
    rag_template: str = field(default_factory=lambda: os.getenv("RAG_PROMPT_TEMPLATE", "rag_answer.v2"))
    txn_template: str = field(default_factory=lambda: os.getenv("TXN_PROMPT_TEMPLATE", "transaction_explainer.v1"))

    # Governance
    rate_limit_per_minute: int = field(default_factory=lambda: _i("AI_RATE_LIMIT_PER_MINUTE", 10))
    low_confidence: float = field(default_factory=lambda: _f("LOW_CONFIDENCE_THRESHOLD", 0.5))
    audit_db: str = field(default_factory=lambda: os.getenv("AUDIT_DB_PATH", "/data/audit.db"))
    audit_jsonl: str = field(default_factory=lambda: os.getenv("AUDIT_JSONL_PATH", "/data/audit.jsonl"))

    # Pricing (USD per 1M tokens) for cost estimates - update to your deployment's current price
    price_input: float = field(default_factory=lambda: _f("PRICE_INPUT_PER_1M", 1.25))
    price_output: float = field(default_factory=lambda: _f("PRICE_OUTPUT_PER_1M", 10.00))
    price_embedding: float = field(default_factory=lambda: _f("PRICE_EMBEDDING_PER_1M", 0.02))
    usd_to_inr: float = field(default_factory=lambda: _f("USD_TO_INR", 84.0))

    # Other services
    account_url: str = field(default_factory=lambda: os.getenv("ACCOUNT_SERVICE_URL", "http://account-service:8000"))
    transaction_url: str = field(default_factory=lambda: os.getenv("TRANSACTION_SERVICE_URL", "http://transaction-service:8000"))

    # Evaluation / experiments
    eval_dir: str = field(default_factory=lambda: os.getenv("EVAL_DIR", "/app/eval"))

    @property
    def is_reasoning_model(self) -> bool:
        if self.reasoning_model.lower() in ("true", "1", "yes"):
            return True
        if self.reasoning_model.lower() in ("false", "0", "no"):
            return False
        name = self.chat_deployment.lower()
        return name.startswith(("gpt-5", "o1", "o3", "o4")) or "gpt-5" in name

    def public(self) -> dict:
        """Non-secret view for /ai/config and the audit log."""
        d = asdict(self)
        d["is_reasoning_model"] = self.is_reasoning_model
        for k in ("aoai_key", "blob_conn"):
            d[k] = "***set***" if d[k] and "<" not in d[k] else "NOT SET"
        return d


settings = Settings()