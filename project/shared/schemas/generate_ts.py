"""Derive TypeScript types from the Pydantic models.

Run from project/: python -m shared.schemas.generate_ts
"""

from __future__ import annotations

import json
import types
from datetime import datetime
from enum import Enum
from pathlib import Path
from typing import Annotated, Literal, Union, get_args, get_origin

from pydantic import BaseModel

from shared.schemas.examples import FIXTURES
from shared.schemas.models import (
    CampaignEvent,
    CampaignResult,
    CapabilityProfile,
    Comparison,
    EventType,
    Evidence,
    Finding,
    RepairResult,
    RepairTask,
    TargetConfig,
    TestResult,
    TestScenario,
    VerificationResult,
)

ROOT = Path(__file__).resolve().parents[2]
TS_PATH = ROOT / "frontend" / "src" / "types" / "contracts.ts"
FIXTURE_DIR = ROOT / "shared" / "fixtures"

MODELS: tuple[type[BaseModel], ...] = (
    TargetConfig,
    CapabilityProfile,
    Evidence,
    TestScenario,
    TestResult,
    CampaignEvent,
    Finding,
    CampaignResult,
    RepairTask,
    RepairResult,
    Comparison,
    VerificationResult,
)


def _to_ts(annotation: object) -> str:
    if annotation is str or annotation is datetime:
        return "string"
    if annotation is int:
        return "number"
    if annotation is bool:
        return "boolean"
    if annotation is type(None):
        return "null"
    origin = get_origin(annotation)
    if origin is Annotated:
        return _to_ts(get_args(annotation)[0])
    if origin in (list,):
        return f"{_to_ts(get_args(annotation)[0])}[]"
    if origin is dict:
        return "Record<string, unknown>"
    if origin in (Union, types.UnionType):
        args = get_args(annotation)
        nullable = any(arg is type(None) for arg in args)
        parts = [_to_ts(arg) for arg in args if arg is not type(None)]
        joined = parts[0] if len(parts) == 1 else " | ".join(parts)
        return f"{joined} | null" if nullable else joined
    if origin is Literal:
        return " | ".join(json.dumps(arg) for arg in get_args(annotation))
    if isinstance(annotation, type) and issubclass(annotation, Enum):
        return annotation.__name__
    if isinstance(annotation, type) and issubclass(annotation, BaseModel):
        return annotation.__name__
    raise TypeError(f"Kein TypeScript-Typ für {annotation!r}")


def _enum_block(enum_cls: type[Enum]) -> str:
    values = "\n".join(f"  | {json.dumps(item.value)}" for item in enum_cls)
    names = ", ".join(json.dumps(item.value) for item in enum_cls)
    return (
        f"export type {enum_cls.__name__} =\n{values};\n\n"
        f"export const EVENT_TYPES: {enum_cls.__name__}[] = [{names}];\n"
    )


def _model_block(model: type[BaseModel]) -> str:
    doc = (model.__doc__ or model.__name__).strip().splitlines()[0]
    lines = [f"/** {doc} */", f"export interface {model.__name__} {{"]
    for name, field in model.model_fields.items():
        optional = "" if field.is_required() else "?"
        lines.append(f"  {name}{optional}: {_to_ts(field.annotation)};")
    lines.append("}")
    return "\n".join(lines)


def render_typescript() -> str:
    parts = [
        "// Generated from shared/schemas/models.py. Do not edit by hand.",
        "// Regenerate: python -m shared.schemas.generate_ts",
        "",
        _enum_block(EventType),
        *(_model_block(model) for model in MODELS),
        "",
    ]
    return "\n".join(parts)


def render_fixture(name: str) -> str:
    model = FIXTURES[name]
    return json.dumps(model.model_dump(mode="json"), indent=2, ensure_ascii=False) + "\n"  # type: ignore[attr-defined]


def write_outputs() -> None:
    TS_PATH.parent.mkdir(parents=True, exist_ok=True)
    TS_PATH.write_text(render_typescript(), encoding="utf-8")
    FIXTURE_DIR.mkdir(parents=True, exist_ok=True)
    for name in FIXTURES:
        (FIXTURE_DIR / name).write_text(render_fixture(name), encoding="utf-8")


def main() -> None:
    write_outputs()
    print(f"wrote {TS_PATH}")
    print(f"wrote {len(FIXTURES)} fixtures in {FIXTURE_DIR}")


if __name__ == "__main__":
    main()
