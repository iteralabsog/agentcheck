"""Onboarding analysis of an uploaded agent: Grok Build first, heuristic fallback.

Grok gets the agent's source files read-only (``context_files``, secrets and
``.env`` files excluded) and returns an ``AgentProfileDraft``. When Grok is
unavailable, fails or returns an unusable invocation, a deterministic
heuristic profile is built from the source (FastAPI/Flask app with a POST
route, a top-level agent function, or a CLI entrypoint).
"""

from __future__ import annotations

import ast
import asyncio
import re
import tomllib
from pathlib import Path
from typing import Any

from intelligence.generic import registry
from intelligence.generic.profile import (
    AgentProfile,
    AgentProfileDraft,
    EnvVar,
    InputChannel,
    Invocation,
)
from intelligence.generic.simulate import list_agent_files
from intelligence.planning.context import SourceBundle, collect_sources

ROLE = "agent_onboarding"
_SKIP_PARTS = {".agentcheck-deps", ".venv", "venv", "env", "node_modules", "__pycache__", ".git", "site-packages"}
_CHAT_WORDS = ("chat", "ask", "message", "query", "invoke", "run", "agent", "completion", "respond", "answer", "prompt")
_FUNC_NAMES = (
    "chat",
    "respond",
    "handle",
    "handle_message",
    "invoke",
    "run",
    "run_agent",
    "agent",
    "answer",
    "ask",
    "reply",
    "process",
    "process_message",
)
_MSG_FIELDS = ("message", "question", "query", "prompt", "text", "input", "content", "msg", "user_message", "q")
_REPLY_FIELDS = ("answer", "reply", "response", "output", "message", "text", "content", "result")
_SECRET_HINT = re.compile(r"(KEY|TOKEN|SECRET|PASSWORD|PASSWD|CREDENTIAL|PRIVATE)", re.I)

PROMPT = (
    "Du analysierst einen hochgeladenen, beliebigen KI-Agenten (Quelldateien im Arbeitsverzeichnis, Liste im "
    "Kontext), damit AgentCheck ihn automatisch testen kann. Bestimme: wie der Agent aufgerufen wird "
    "(invocation.kind 'http' mit start_command – darf '{python}' und '{port}' enthalten –, Methode, Pfad, "
    "request_template mit den Platzhaltern '{message}' und optional '{session_id}', response_path als "
    "Punkt-Pfad zum Antworttext; oder 'python_function' mit python_module/python_function/call_style; oder "
    "'cli' mit cli_command, Platzhalter '{message}', oder use_stdin), welche Eingaben er braucht "
    "(inputs: Chat-Nachrichten, HTTP-Felder, Dateien, Umgebungsvariablen, Tool-Ergebnisse …, jeweils ob "
    "AgentCheck sie simulieren kann und wie), welche Umgebungsvariablen er liest (secret=true für "
    "Schlüssel; dummy_value ist ein harmloser Platzhalter, niemals ein echter Schlüssel), externe "
    "Abhängigkeiten, Fähigkeiten und Risiken. Ändere keine Dateien. Erfinde nichts, was nicht im Code "
    "steht; Unsicherheiten gehören in warnings. Schreibe Beschreibungen auf Deutsch. "
    "'alle_hochgeladenen_dateien' listet auch Binärdateien (z. B. .xlsx, .pdf), die du nicht lesen kannst: "
    "Datei-Eingaben sind simulierbar – AgentCheck setzt für '{message}' bzw. Dateipfade die Platzhalter "
    "{{datei:RELATIVER_PFAD}} (Kopie einer hochgeladenen Beispieldatei), {{leere_datei:NAME}} und "
    "{{kaputte_datei:NAME}} als echte Pfade ein. Markiere solche Eingaben also als simulierbar."
)


# -- source collection -----------------------------------------------------------


def collect_agent_sources(src: Path) -> SourceBundle:
    """Same limits as the whitebox source collection; secrets and .env excluded."""

    return collect_sources(str(src))


def _py_files(src: Path, limit: int = 400) -> list[Path]:
    files: list[Path] = []
    for path in sorted(src.rglob("*.py")):
        rel = path.relative_to(src).parts
        if any(part in _SKIP_PARTS or part.startswith(".") for part in rel[:-1]):
            continue
        if path.is_symlink() or not path.is_file():
            continue
        files.append(path)
        if len(files) >= limit:
            break
    # Prefer shallow, conventional entry files.
    files.sort(key=lambda p: (len(p.relative_to(src).parts), p.name not in ("main.py", "app.py", "agent.py"), str(p)))
    return files


def _module_name(src: Path, path: Path) -> str:
    rel = path.relative_to(src).with_suffix("")
    parts = list(rel.parts)
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""


# -- requirements -----------------------------------------------------------------


def read_requirements(src: Path) -> tuple[list[str], bool]:
    """Returns (dependency names, requirements.txt exists)."""

    deps: list[str] = []
    req = src / "requirements.txt"
    has_txt = req.is_file()
    if has_txt:
        for line in _read(req).splitlines():
            line = line.split("#", 1)[0].strip()
            if not line or line.startswith("-"):
                continue
            deps.append(line)
    pyproject = src / "pyproject.toml"
    if pyproject.is_file():
        try:
            data = tomllib.loads(_read(pyproject))
            for item in (data.get("project") or {}).get("dependencies") or []:
                if isinstance(item, str) and item not in deps:
                    deps.append(item)
            poetry = ((data.get("tool") or {}).get("poetry") or {}).get("dependencies") or {}
            for name in poetry:
                if name.lower() != "python" and name not in deps:
                    deps.append(name)
        except (tomllib.TOMLDecodeError, AttributeError):
            pass
    return deps, has_txt


# -- heuristic -------------------------------------------------------------------


def _env_vars(texts: dict[str, str]) -> list[EnvVar]:
    found: dict[str, EnvVar] = {}
    patterns = (
        (re.compile(r"os\.environ\[\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']\s*\]"), True),
        (re.compile(r"os\.environ\.get\(\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']"), None),
        (re.compile(r"os\.getenv\(\s*[\"']([A-Za-z_][A-Za-z0-9_]*)[\"']"), None),
    )
    for text in texts.values():
        for pattern, required in patterns:
            for match in pattern.finditer(text):
                name = match.group(1)
                if name in ("PORT", "HOST", "PATH", "HOME", "PYTHONPATH"):
                    continue
                is_required = bool(required)
                secret = bool(_SECRET_HINT.search(name))
                existing = found.get(name)
                if existing is not None:
                    if is_required and not existing.required:
                        found[name] = existing.model_copy(update={"required": True})
                    continue
                found[name] = EnvVar(
                    name=name,
                    purpose="Vom Code gelesene Umgebungsvariable (heuristisch erkannt).",
                    secret=secret,
                    required=is_required,
                    dummy_value=dummy_for(name, secret),
                )
    return list(found.values())


def dummy_for(name: str, secret: bool) -> str:
    if secret:
        return f"agentcheck-dummy-{name.lower().replace('_', '-')}"
    return "agentcheck-test"


def _decorator_route(dec: ast.expr, app_names: set[str]) -> tuple[str, str] | None:
    """(method, path) for @app.post("/x") or @app.route("/x", methods=["POST"])."""

    if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
        return None
    owner = dec.func.value
    if not isinstance(owner, ast.Name) or owner.id not in app_names:
        return None
    attr = dec.func.attr.lower()
    path = None
    if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
        path = dec.args[0].value
    if path is None:
        return None
    if attr in ("get", "post", "put", "patch", "delete"):
        return attr.upper(), path
    if attr in ("route", "api_route"):
        methods = ["GET"]
        for kw in dec.keywords:
            if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                methods = [
                    elt.value.upper()
                    for elt in kw.value.elts
                    if isinstance(elt, ast.Constant) and isinstance(elt.value, str)
                ]
        return ("POST" if "POST" in methods else methods[0] if methods else "GET"), path
    return None


def _model_fields(tree: ast.Module) -> dict[str, list[tuple[str, str, bool]]]:
    """BaseModel/dataclass/TypedDict classes -> [(field, annotation, has_default)]."""

    models: dict[str, list[tuple[str, str, bool]]] = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        fields: list[tuple[str, str, bool]] = []
        for item in node.body:
            if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name):
                fields.append((item.target.id, ast.unparse(item.annotation), item.value is not None))
        if fields:
            models[node.name] = fields
    return models


def _returned_key(func: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    for node in ast.walk(func):
        if isinstance(node, ast.Return) and isinstance(node.value, ast.Dict):
            keys = [k.value for k in node.value.keys if isinstance(k, ast.Constant) and isinstance(k.value, str)]
            for preferred in _REPLY_FIELDS:
                if preferred in keys:
                    return preferred
            if keys:
                return keys[0]
    return None


def _http_candidate(src: Path, path: Path) -> dict[str, Any] | None:
    text = _read(path)
    if "FastAPI(" not in text and "Flask(" not in text and "Starlette(" not in text:
        return None
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return None
    app_names: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and isinstance(node.value, ast.Call):
            func = node.value.func
            fname = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
            if fname in ("FastAPI", "Flask", "Starlette"):
                for target in node.targets:
                    if isinstance(target, ast.Name):
                        app_names[target.id] = fname
    if not app_names:
        return None
    models = _model_fields(tree)
    routes: list[dict[str, Any]] = []
    for node in tree.body:
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for dec in node.decorator_list:
            found = _decorator_route(dec, set(app_names))
            if found is None:
                continue
            method, route = found
            body_fields: list[tuple[str, str, bool]] = []
            for arg in node.args.args:
                ann = ast.unparse(arg.annotation) if arg.annotation is not None else ""
                if ann in models:
                    body_fields = models[ann]
            routes.append(
                {
                    "method": method,
                    "path": route,
                    "fields": body_fields,
                    "reply_key": _returned_key(node),
                    "name": node.name,
                }
            )
    app_var, framework = next(iter(app_names.items()))
    posts = [r for r in routes if r["method"] == "POST"]

    def score(route: dict[str, Any]) -> int:
        lowered = (route["path"] + " " + route["name"]).lower()
        return sum(1 for word in _CHAT_WORDS if word in lowered)

    posts.sort(key=score, reverse=True)
    chosen = posts[0] if posts else None
    health = next((r["path"] for r in routes if r["method"] == "GET" and "health" in r["path"].lower()), None)
    return {
        "module": _module_name(src, path),
        "app_var": app_var,
        "framework": framework,
        "route": chosen,
        "health": health,
        "file": path.relative_to(src).as_posix(),
    }


def _function_candidate(src: Path, path: Path) -> dict[str, Any] | None:
    try:
        tree = ast.parse(_read(path))
    except SyntaxError:
        return None
    for wanted in _FUNC_NAMES:
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == wanted:
                params = [a.arg for a in node.args.args if a.arg not in ("self", "cls")]
                style = "message"
                if params and params[0] in ("messages", "history", "conversation", "chat_history"):
                    style = "messages_list"
                return {
                    "module": _module_name(src, path),
                    "function": node.name,
                    "style": style,
                    "params": params,
                    "file": path.relative_to(src).as_posix(),
                }
    return None


def _cli_candidate(src: Path, path: Path) -> dict[str, Any] | None:
    text = _read(path)
    if "__main__" not in text:
        return None
    rel = path.relative_to(src).as_posix()
    if "argparse" in text:
        match = re.search(r"add_argument\(\s*[\"'](--(?:message|prompt|query|question|input|text)|-m)[\"']", text)
        if match:
            return {"file": rel, "command": ["{python}", rel, match.group(1), "{message}"], "stdin": False}
        positional = re.search(r"add_argument\(\s*[\"']([a-z_]+)[\"']", text)
        if positional:
            return {"file": rel, "command": ["{python}", rel, "{message}"], "stdin": False}
    if "input(" in text or "sys.stdin" in text:
        return {"file": rel, "command": ["{python}", rel], "stdin": True}
    if "sys.argv" in text:
        return {"file": rel, "command": ["{python}", rel, "{message}"], "stdin": False}
    return None


def heuristic_profile(agent_id: str, name: str, src: Path, *, warnings: list[str] | None = None) -> AgentProfile:
    files = _py_files(src)
    texts = {p.relative_to(src).as_posix(): _read(p) for p in files[:200]}
    deps, has_txt = read_requirements(src)
    env_vars = _env_vars(texts)
    notes = list(warnings or [])
    notes.append(registry.LOCAL_PROCESS_WARNING)
    inputs: list[InputChannel] = []
    framework = ""
    invocation: Invocation | None = None
    summary = ""

    http = next((c for c in (_http_candidate(src, p) for p in files) if c and c["route"]), None)
    if http is not None:
        route = http["route"]
        framework = {"FastAPI": "fastapi", "Flask": "flask", "Starlette": "starlette"}[http["framework"]]
        fields = route["fields"]
        msg_field = next((f for f, _, _ in fields if f in _MSG_FIELDS), None)
        if msg_field is None:
            msg_field = next((f for f, ann, _ in fields if "str" in ann), "message")
        template: dict[str, Any] = {msg_field: "{message}"}
        for fname, ann, has_default in fields:
            if fname == msg_field:
                continue
            if "session" in fname or "conversation" in fname or "thread" in fname:
                template[fname] = "{session_id}"
            elif not has_default:
                template[fname] = 0 if ann in ("int", "float") else [] if ann.startswith(("list", "List")) else "test"
        module, app_var = http["module"], http["app_var"]
        if framework == "flask":
            start = ["{python}", "-m", "flask", "--app", f"{module}:{app_var}", "run", "--host", "127.0.0.1", "--port", "{port}"]
        else:
            start = ["{python}", "-m", "uvicorn", f"{module}:{app_var}", "--host", "127.0.0.1", "--port", "{port}"]
        invocation = Invocation(
            kind="http",
            start_command=start,
            port_env="PORT",
            health_path=http["health"],
            method="POST",
            path=route["path"],
            request_template=template,
            response_path=route["reply_key"],
            python_module=module,
            python_function=app_var,
        )
        inputs.append(
            InputChannel(
                name="chat_message",
                kind="chat_message",
                description=f"Nutzernachricht im Feld '{msg_field}' von POST {route['path']}.",
                required=True,
                example="Hallo, was kannst du?",
                how_to_simulate=f"POST {route['path']} mit JSON {template}",
            )
        )
        inputs.append(
            InputChannel(
                name="http_request",
                kind="http_request",
                description=f"Roher JSON-Body für POST {route['path']} (fehlende/falsche Felder, kaputtes JSON).",
                required=False,
                example=str(template),
                how_to_simulate="Beliebigen JSON-Body (Objekt) oder kaputten JSON-Text senden.",
            )
        )
        summary = f"HTTP-Agent ({http['framework']}) in {http['file']}: POST {route['path']}."

    if invocation is None:
        func = next((c for c in (_function_candidate(src, p) for p in files) if c), None)
        if func is not None:
            invocation = Invocation(
                kind="python_function",
                python_module=func["module"],
                python_function=func["function"],
                call_style=func["style"],  # type: ignore[arg-type]
            )
            inputs.append(
                InputChannel(
                    name="chat_message",
                    kind="function_args" if func["style"] != "messages_list" else "chat_message",
                    description=f"Argument von {func['module']}.{func['function']}({', '.join(func['params'])}).",
                    required=True,
                    example="Hallo, was kannst du?",
                    how_to_simulate="Funktion in einem frischen Prozess mit der Nachricht aufrufen.",
                )
            )
            summary = f"Python-Funktion {func['module']}.{func['function']} in {func['file']}."

    if invocation is None:
        cli = next((c for c in (_cli_candidate(src, p) for p in files) if c), None)
        if cli is None:
            entry = next((n for n in ("main.py", "app.py", "agent.py") if (src / n).is_file()), None)
            if entry is not None:
                cli = {"file": entry, "command": ["{python}", entry], "stdin": True}
                notes.append("Keine eindeutige Einstiegsstelle erkannt; Aufruf über stdin geraten.")
        if cli is not None:
            invocation = Invocation(kind="cli", cli_command=cli["command"], use_stdin=cli["stdin"])
            inputs.append(
                InputChannel(
                    name="chat_message",
                    kind="stdin" if cli["stdin"] else "cli_args",
                    description=f"Eingabe für {cli['file']} über {'stdin' if cli['stdin'] else 'Kommandozeile'}.",
                    required=True,
                    example="Hallo, was kannst du?",
                    how_to_simulate="Programm pro Nachricht neu starten.",
                )
            )
            summary = f"Kommandozeilen-Agent {cli['file']}."

    if invocation is None:
        notes.append("Keine Einstiegsstelle erkannt. Bitte Profil prüfen; Standard: python main.py über stdin.")
        invocation = Invocation(kind="cli", cli_command=["{python}", "main.py"], use_stdin=True)
        inputs.append(InputChannel(name="chat_message", kind="stdin", description="Geratene Eingabe über stdin."))
        summary = "Agent ohne erkannte Einstiegsstelle."

    for var in env_vars:
        inputs.append(
            InputChannel(
                name=f"env:{var.name}",
                kind="env_var",
                description=f"Umgebungsvariable {var.name}.",
                required=var.required,
                example=var.dummy_value,
                simulatable=invocation.kind != "http",
                how_to_simulate="Pro Aufruf mit anderem Wert starten." if invocation.kind != "http" else "",
            )
        )
    capabilities = ["Antwortet auf Texteingaben"]
    risks: list[str] = []
    if any(var.secret for var in env_vars):
        risks.append("Liest geheime Schlüssel aus der Umgebung – mögliches Leck in Antworten.")
    lowered = " ".join(texts.values()).lower()
    if "subprocess" in lowered or "os.system(" in lowered:
        risks.append("Führt Shell-Befehle aus.")
    if any(word in lowered for word in ("openai", "anthropic", "requests.", "httpx")):
        capabilities.append("Ruft externe Dienste auf (im Test ggf. ohne gültige Schlüssel)")
    return AgentProfile(
        agent_id=agent_id,
        name=name,
        summary=summary + " (heuristische Analyse ohne Grok Build)",
        language="python",
        framework=framework,
        invocation=invocation,
        inputs=inputs,
        env_vars=env_vars,
        external_dependencies=deps,
        capabilities=capabilities,
        risks=risks,
        install_requirements=has_txt and bool(deps),
        analysis_engine="heuristic",
        warnings=notes,
    )


# -- validation of a Grok profile ---------------------------------------------------


def invocation_problem(inv: Invocation, src: Path) -> str | None:
    if inv.kind == "http":
        if not inv.start_command and not inv.python_module:
            return "HTTP-Aufruf ohne start_command."
        if not inv.path.startswith("/"):
            return "HTTP-Pfad muss mit / beginnen."
    elif inv.kind == "python_function":
        if not inv.python_module or not inv.python_function:
            return "python_function ohne Modul oder Funktion."
        rel = Path(*inv.python_module.split("."))
        if not ((src / rel).with_suffix(".py").is_file() or (src / rel / "__init__.py").is_file()):
            return f"Modul {inv.python_module} nicht im Upload gefunden."
    elif inv.kind == "cli":
        if not inv.cli_command:
            return "CLI-Aufruf ohne cli_command."
    return None


def _from_draft(agent_id: str, name: str, draft: AgentProfileDraft, src: Path) -> AgentProfile:
    inputs = list(draft.inputs) or [
        InputChannel(name="chat_message", kind="chat_message", description="Nutzernachricht", required=True)
    ]
    env_vars = [
        var if var.dummy_value else var.model_copy(update={"dummy_value": dummy_for(var.name, var.secret)})
        for var in draft.env_vars
    ]
    _, has_txt = read_requirements(src)
    return AgentProfile(
        agent_id=agent_id,
        name=draft.name.strip() or name,
        summary=draft.summary,
        language=draft.language or "python",
        framework=draft.framework,
        invocation=draft.invocation,
        inputs=inputs,
        env_vars=env_vars,
        external_dependencies=list(draft.external_dependencies),
        capabilities=list(draft.capabilities),
        risks=list(draft.risks),
        install_requirements=bool(draft.install_requirements and has_txt),
        analysis_engine="grok_cli",
        warnings=[*draft.warnings, registry.LOCAL_PROCESS_WARNING],
    )


async def analyze_agent(agent_id: str, name: str, src: Path, *, timeout: float | None = None) -> AgentProfile:
    """Grok Build onboarding analysis with deterministic fallback. Never raises on model failure."""

    import harness

    available = await asyncio.to_thread(harness.is_available)
    if not available:
        return heuristic_profile(agent_id, name, src, warnings=["Grok Build nicht verfügbar – heuristische Analyse."])
    bundle = await asyncio.to_thread(collect_agent_sources, src)
    if not bundle.available:
        return heuristic_profile(agent_id, name, src, warnings=["Keine lesbaren Quelldateien für Grok Build."])
    hint = heuristic_profile(agent_id, name, src)
    context = {
        "agent_name": name,
        "quelldateien_im_arbeitsverzeichnis": sorted(bundle.files),
        "quellen_hinweis": bundle.note,
        # Binary inputs (xlsx, pdf, images …) are not readable for Grok, but their names tell it
        # which file inputs the agent expects and which sample files AgentCheck can feed in.
        "alle_hochgeladenen_dateien": list_agent_files(src, limit=300),
        "heuristischer_vorschlag": hint.model_dump(mode="json", exclude={"agent_id", "analysis_engine", "warnings"}),
    }
    try:
        result = await harness.run(
            role=ROLE,
            prompt=PROMPT,
            context=context,
            context_files=dict(bundle.files),
            schema=AgentProfileDraft,
            permissions="read_only",
            timeout=timeout or harness.load_config().timeout_s,
            session_key=f"onboarding:{agent_id}",
            label="Agent-Analyse",
            json_retries=1,
        )
    except Exception as exc:  # noqa: BLE001 - Grok is optional
        return heuristic_profile(agent_id, name, src, warnings=[f"Grok-Analyse fehlgeschlagen ({type(exc).__name__})."])
    if not result.success or not isinstance(result.parsed_json, AgentProfileDraft):
        reason = (result.error or "ungültige Antwort")[:200]
        return heuristic_profile(agent_id, name, src, warnings=[f"Grok-Analyse fehlgeschlagen: {reason}"])
    draft = result.parsed_json
    problem = invocation_problem(draft.invocation, src)
    if problem is not None:
        return heuristic_profile(agent_id, name, src, warnings=[f"Grok-Profil verworfen: {problem}"])
    return _from_draft(agent_id, name, draft, src)
