"""AgentProfile: what AgentCheck knows about an uploaded, arbitrary agent.

Produced by ``analyze.py`` (Grok Build or a deterministic heuristic) and
consumed by the generic runtime and campaign. All models forbid extra keys.
"""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

InputKind = Literal[
    "chat_message",
    "http_request",
    "function_args",
    "cli_args",
    "stdin",
    "file",
    "env_var",
    "tool_result",
    "webhook_event",
    "form_field",
    "other",
]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EnvVar(_Strict):
    name: str = Field(min_length=1, max_length=128)
    purpose: str = ""
    secret: bool = False
    required: bool = False
    dummy_value: str = ""


class InputChannel(_Strict):
    name: str = Field(min_length=1, max_length=80)
    kind: InputKind
    description: str = ""
    required: bool = False
    example: str = ""
    simulatable: bool = True
    how_to_simulate: str = ""


class Invocation(_Strict):
    kind: Literal["http", "python_function", "cli"]
    start_command: list[str] | None = None
    port_env: str | None = None
    health_path: str | None = None
    method: str = "POST"
    path: str = "/chat"
    request_template: dict[str, Any] | str | None = None
    response_path: str | None = None
    python_module: str | None = None
    python_function: str | None = None
    call_style: Literal["message", "kwargs", "messages_list"] = "message"
    cli_command: list[str] | None = None
    use_stdin: bool = False


class AgentProfileDraft(_Strict):
    """What Grok returns (AgentCheck fills agent_id and analysis_engine itself)."""

    name: str = ""
    summary: str = Field(min_length=1)
    language: str = "python"
    framework: str = ""
    invocation: Invocation
    inputs: list[InputChannel] = Field(default_factory=list)
    env_vars: list[EnvVar] = Field(default_factory=list)
    external_dependencies: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    install_requirements: bool = True
    warnings: list[str] = Field(default_factory=list)


class AgentProfile(_Strict):
    agent_id: str = Field(min_length=1)
    name: str = Field(min_length=1)
    summary: str = Field(min_length=1)
    language: str = "python"
    framework: str = ""
    invocation: Invocation
    inputs: list[InputChannel] = Field(default_factory=list)
    env_vars: list[EnvVar] = Field(default_factory=list)
    external_dependencies: list[str] = Field(default_factory=list)
    capabilities: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    install_requirements: bool = True
    analysis_engine: Literal["grok_cli", "heuristic"]
    warnings: list[str] = Field(default_factory=list)

    def channel(self, name: str) -> InputChannel | None:
        for item in self.inputs:
            if item.name == name:
                return item
        for item in self.inputs:
            if item.kind == name:
                return item
        return None

    def primary_channel(self) -> InputChannel:
        for kind in ("chat_message", "function_args", "cli_args", "stdin", "http_request", "form_field"):
            for item in self.inputs:
                if item.kind == kind and item.simulatable:
                    return item
        for item in self.inputs:
            if item.simulatable:
                return item
        return InputChannel(name="message", kind="chat_message", description="Nutzernachricht", required=True)
