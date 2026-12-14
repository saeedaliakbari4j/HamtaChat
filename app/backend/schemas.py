from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class LoginRequest(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class RegisterRequest(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    email: str | None = None
    invite_code: str | None = None


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class PreferencesUpdate(BaseModel):
    preferred_language: str | None = Field(default=None, pattern="^(fa|en)$")
    theme: str | None = Field(default=None, pattern="^(dark|light)$")
    memory_enabled: bool | None = None


class ChatStreamRequest(BaseModel):
    conversation_id: int | None = None
    parent_message_id: int | None = None
    prompt: str = Field(min_length=1, max_length=50000)
    images: list[str] = Field(default_factory=list)
    model_override: str | None = None
    provider_override: str | None = None
    persona_id: int | None = None
    use_rag: bool = True
    rag_doc_ids: list[int] | None = None
    excluded_chunk_ids: list[int] = Field(default_factory=list)
    excluded_history_ids: list[int] = Field(default_factory=list)
    use_tools: bool = False
    router_enabled: bool = True
    json_schema: dict[str, Any] | None = None
    branch_name: str | None = None


class RegenerateTimelineRequest(BaseModel):
    conversation_id: int
    assistant_message_id: int
    excluded_chunk_ids: list[int] = Field(default_factory=list)
    model_override: str | None = None
    temperature_override: float | None = None


class ContextBudgetRequest(BaseModel):
    conversation_id: int | None = None
    prompt: str = ""
    use_rag: bool = True
    rag_doc_ids: list[int] | None = None
    excluded_chunk_ids: list[int] = Field(default_factory=list)
    excluded_history_ids: list[int] = Field(default_factory=list)


class SelfConsistencyRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=8000)
    model: str | None = None
    samples: int = Field(default=3, ge=2, le=5)


class ConversationCreate(BaseModel):
    title: str = Field(default="گفتگوی جدید", max_length=255)
    folder_id: int | None = None
    persona_id: int | None = None
    model_override: str | None = None
    router_enabled: bool = True


class ConversationUpdate(BaseModel):
    title: str | None = Field(default=None, max_length=255)
    folder_id: int | None = None
    is_pinned: bool | None = None
    persona_id: int | None = None
    model_override: str | None = None
    router_enabled: bool | None = None


class MessageEditRequest(BaseModel):
    content: str = Field(min_length=1, max_length=50000)


class ForkRequest(BaseModel):
    message_id: int
    branch_name: str = Field(min_length=1, max_length=64)


class SwitchBranchRequest(BaseModel):
    leaf_message_id: int


class MergeBranchRequest(BaseModel):
    source_leaf_id: int
    target_leaf_id: int
    summary_note: str | None = None


class ReplayRequest(BaseModel):
    leaf_message_id: int | None = None
    target_model: str
    target_provider: str | None = None
    temperature: float | None = None


class FolderCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    color: str = Field(default="#6366f1", max_length=32)


class RagSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=2000)
    top_k: int = Field(default=5, ge=1, le=20)
    doc_ids: list[int] | None = None


class PackExportRequest(BaseModel):
    pack_name: str = Field(min_length=1, max_length=120)
    document_ids: list[int] = Field(min_length=1)
    include_shared_prompts: bool = True


class ArenaRunRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=12000)
    targets: list[dict[str, str]] = Field(min_length=2, max_length=4)
    system_prompt: str = ""


class ArenaVoteRequest(BaseModel):
    match_id: int
    winner_model: str | None = None
    is_tie: bool = False


class QuotaEstimateRequest(BaseModel):
    prompt: str = ""
    context_tokens: int = 0
    has_images: bool = False
    use_tools: bool = False
    use_rag: bool = False
    model_name: str = ""


class PromptTemplateCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    category: str = Field(default="general", max_length=64)
    content: str = Field(min_length=1, max_length=20000)
    variables_json: list[str] = Field(default_factory=list)
    is_shared: bool = False


class MemoryCreate(BaseModel):
    content: str = Field(min_length=1, max_length=2000)
    category: str = Field(default="preference", max_length=64)


class MemoryUpdate(BaseModel):
    content: str | None = Field(default=None, max_length=2000)
    is_active: bool | None = None


class ToolTestRequest(BaseModel):
    name: str
    arguments: dict[str, Any] = Field(default_factory=dict)


class AdminUserCreate(BaseModel):
    username: str = Field(min_length=3, max_length=64)
    password: str = Field(min_length=8, max_length=256)
    email: str | None = None
    role_id: int
    custom_daily_message_limit: int | None = None
    custom_daily_credit_budget: int | None = None
    must_change_password: bool = False


class AdminUserUpdate(BaseModel):
    email: str | None = None
    role_id: int | None = None
    is_active: bool | None = None
    custom_daily_message_limit: int | None = None
    custom_daily_credit_budget: int | None = None
    clear_custom_limits: bool = False


class AdminResetPasswordRequest(BaseModel):
    new_password: str = Field(min_length=8, max_length=256)
    must_change_password: bool = True


class RoleCreateUpdate(BaseModel):
    name: str = Field(min_length=2, max_length=64)
    display_name: str = Field(min_length=2, max_length=128)
    daily_message_limit: int = 3
    daily_credit_budget: int = 30
    can_upload_rag: bool = False
    can_use_arena: bool = True
    can_use_tools: bool = True
    is_admin: bool = False
    allowed_models_json: list[str] = Field(default_factory=list)


class InviteCreateRequest(BaseModel):
    role_id: int
    max_uses: int = Field(default=1, ge=1, le=1000)
    expires_hours: int | None = Field(default=72, ge=1, le=8760)


class QuotaGrantRequest(BaseModel):
    user_id: int
    delta: int = Field(ge=-10000, le=100000)
    reason: str = Field(default="Admin bonus credit", max_length=255)


class ProviderCreateUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider_type: str = Field(pattern="^(ollama|vllm|mock)$")
    base_url: str = Field(min_length=4, max_length=512)
    api_key: str | None = None
    is_enabled: bool = True
    priority: int = 10
    is_default: bool = False
    default_model: str = ""
    extra_headers_json: dict[str, str] = Field(default_factory=dict)
    timeout_sec: int = Field(default=120, ge=5, le=600)


class LLMSettingsUpdate(BaseModel):
    config: dict[str, Any]
    summary: str = Field(default="Live update", max_length=255)


class PresetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    description: str = ""
    config_json: dict[str, Any]


class PersonaCreateUpdate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    slug: str = Field(min_length=2, max_length=120)
    description: str = ""
    system_prompt: str = Field(min_length=1)
    category: str = "general"
    default_params_json: dict[str, Any] = Field(default_factory=dict)
    icon: str = "Sparkles"


class MCPServerCreate(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    transport: str = Field(pattern="^(stdio|http)$")
    command_or_url: str = Field(min_length=1, max_length=512)
    args_json: list[str] = Field(default_factory=list)
    env_json: dict[str, str] | None = None
    is_enabled: bool = True


class SystemSettingsUpdate(BaseModel):
    timezone: str | None = None
    registration_mode: str | None = Field(default=None, pattern="^(open|invite_only|closed)$")
    quota_policy: str | None = Field(default=None, pattern="^(success_only|all_attempts)$")
    quota_mode: str | None = Field(default=None, pattern="^(messages|credits|both)$")
    enable_jalali_calendar: bool | None = None


class CopilotProposeRequest(BaseModel):
    instruction: str = Field(min_length=2, max_length=1000)


class CopilotExecuteRequest(BaseModel):
    proposal_id: str = Field(min_length=4, max_length=128)
