#!/usr/bin/env python3
"""Generate a simulator scenario from a free-text clinical vignette with an LLM.

    python backend/scripts/generate_scenario.py --vignette "58M, AMI cardiogenic shock on femoral VA-ECMO..." \\
        --difficulty senior_fellow
    python backend/scripts/generate_scenario.py --file vignette.txt --difficulty multidisciplinary_crisis

Pipeline
1. Zero-PHI: dates / DOB, MRNs and other record numbers, phone, e-mail, SSN, ages over 89 and
   likely real names are replaced with placeholders before anything leaves this machine
   (``--strict-phi`` refuses instead). The generated scenario is checked the same way.
2. The LLM (Claude when ANTHROPIC_API_KEY is set, else Gemini with GEMINI_API_KEY) returns JSON
   constrained to ``ScenarioDefinition.model_json_schema()``.
3. The result is validated against the schema and by ``validate_scenario_physics`` (accelerated
   60 s dry run). On failure the errors go back to the LLM for ONE self-correction pass.
4. The scenario is saved to ``backend/app/scenarios/{scenario_id}.json``; ``GET /api/scenarios``
   (and the Scenario Selector in the header) lists it on the next page load.

The LLM call is injectable (``generate_scenario(..., llm=...)``) so the pipeline is tested
without any key.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import re
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from pydantic import ValidationError

from app.engine.narration import READINGS
from app.engine.expressions import TELEMETRY_VARIABLES, TREND_VARIABLES
from app.engine.scenario_loader import (
    PhysicsReport,
    ScenarioPhysicsError,
    save_scenario,
    unique_scenario_id,
    validate_scenario_physics,
)
from app.models.scenario import RUBRIC_FUNCTIONS, ScenarioDefinition
from app.scenarios.loader import SCENARIO_DIR

DIFFICULTIES = ("junior_fellow", "senior_fellow", "multidisciplinary_crisis")
Message = dict[str, str]
LLMCall = Callable[[str, list[Message]], Awaitable[str]]
"""(system prompt, messages [{role: user|assistant, content}]) -> raw JSON text."""


# ------------------------------------------------------------------ Zero-PHI
_MONTH = r"(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)"
PHI_PATTERNS: tuple[tuple[str, str, re.Pattern[str]], ...] = (
    ("dob", "[DOB]", re.compile(r"\b(?:DOB|D\.O\.B\.?|date of birth|born(?: on)?)\s*[:#]?\s*[\w/.,-]+(?:\s+\d{1,2},?\s+\d{4})?", re.IGNORECASE)),
    ("mrn", "[MRN]", re.compile(r"\b(?:MRN|MR#|medical record(?: number| no\.?)?|record (?:number|no\.?|#)|acct(?:ount)? ?#?|FIN)\s*[:#]?\s*[A-Z0-9-]{4,}", re.IGNORECASE)),
    ("ssn", "[SSN]", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("date", "[DATE]", re.compile(r"\b\d{1,2}[/-]\d{1,2}[/-](?:\d{4}|\d{2})\b")),
    ("date", "[DATE]", re.compile(r"\b\d{4}-\d{2}-\d{2}\b")),
    ("date", "[DATE]", re.compile(rf"\b{_MONTH}\.?\s+\d{{1,2}}(?:st|nd|rd|th)?,?\s+\d{{4}}\b", re.IGNORECASE)),
    ("date", "[DATE]", re.compile(rf"\b\d{{1,2}}\s+{_MONTH}\.?,?\s+\d{{4}}\b", re.IGNORECASE)),
    ("phone", "[PHONE]", re.compile(r"(?:\(\d{3}\)\s*|\b\d{3}[-.\s])\d{3}[-.\s]\d{4}\b")),
    ("email", "[EMAIL]", re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")),
    ("record_number", "[ID]", re.compile(r"\b\d{7,}\b")),
    ("age_over_89", "[AGE 90+]", re.compile(r"\b(?:9\d|1[01]\d)\s*-?\s*(?:years?[- ]old|y/?o\b|yo\b|yr\b)", re.IGNORECASE)),
    ("name", "[NAME]", re.compile(r"\b(?:Mr|Mrs|Ms|Miss|Mx|Dr)\.?\s+[A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+)?")),
    ("name", "[NAME]", re.compile(r"\b(?:patient(?: name)?|pt(?: name)?|name)\s*(?:is|:)\s*[A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+)+")),
    ("name", "[NAME]", re.compile(r"\bnamed\s+[A-Z][a-z'-]+(?:\s+[A-Z][a-z'-]+)?")),
)


@dataclass(frozen=True)
class PhiFinding:
    kind: str
    text: str


def detect_phi(text: str) -> list[PhiFinding]:
    found: list[PhiFinding] = []
    for kind, _, pattern in PHI_PATTERNS:
        found.extend(PhiFinding(kind, m.group(0)) for m in pattern.finditer(text))
    return found


def scrub_phi(text: str) -> tuple[str, list[PhiFinding]]:
    """Replace likely PHI with placeholders. Returns (scrubbed text, findings)."""
    findings: list[PhiFinding] = []
    for kind, token, pattern in PHI_PATTERNS:
        def repl(m: re.Match[str], kind: str = kind, token: str = token) -> str:
            findings.append(PhiFinding(kind, m.group(0)))
            return token
        text = pattern.sub(repl, text)
    return text, findings


def phi_summary(findings: list[PhiFinding]) -> str:
    counts: dict[str, int] = {}
    for f in findings:
        counts[f.kind] = counts.get(f.kind, 0) + 1
    return ", ".join(f"{n} {k.replace('_', ' ')}" for k, n in sorted(counts.items()))


def scenario_text_fields(defn: ScenarioDefinition) -> list[str]:
    out = [defn.title, defn.clinical_vignette, *defn.learning_objectives]
    for e in defn.events:
        out.append(e.description)
        if e.callout:
            out.append(e.callout.text)
    out += [a.description for a in defn.rubric.critical_actions]
    return out


# ------------------------------------------------------------------ prompts
def system_prompt() -> str:
    reading_keys = ", ".join(sorted(READINGS))
    tele = "\n".join(f"  - {k}: {v}" for k, v in TELEMETRY_VARIABLES.items())
    trend = "\n".join(f"  - {k}: {v}" for k, v in TREND_VARIABLES.items())
    funcs = "\n".join(f"  - {spec.description}" for spec in RUBRIC_FUNCTIONS.values())
    return f"""You are a cardiac ICU / ECMO simulation educator who writes scenarios for a closed-loop hemodynamic simulator
used to train attendings, fellows, APPs, ICU nurses and perfusionists on VA/VV-ECMO, percutaneous microaxial pump/5.5, IABP and durable LVAD.

Turn the instructor's vignette into ONE ScenarioDefinition JSON object (the response schema is enforced).

Hard rules
- Zero-PHI: the patient is synthetic. No names, dates, record numbers, hospitals or other identifiers anywhere.
  Placeholders such as [NAME] or [DATE] in the vignette were removed on purpose: do not reinvent them.
- Describe only the INITIAL state and the TRIGGERS. Never script vital signs: the physiology engine computes them.
- scenario_id: short lowercase snake_case slug describing the case (e.g. "ami_shock_va_ecmo_lv_distension").
- clinical_vignette: a 60-150 word spoken handoff that the AI bedside nurse reads at T+00:00 (history, devices with settings,
  drips, last numbers, current concern). It must agree with patient_baseline and initial_devices.
- Use difficulty exactly as requested. junior_fellow: one clear problem, generous latencies. senior_fellow: a problem plus a
  complication or competing diagnosis. multidisciplinary_crisis: several devices/roles, cascading events, tight latencies.

Physiology (engine units are converted for you)
- patient_baseline is the state before any device effect. Typical: cardiogenic shock LVEF 10-25, SVR 1200-1800, PVR 150-300,
  blood volume 5000-5800 (congested); ARDS shunt 0.4-0.65 with normal LVEF; RV failure RVEF 15-30 with PVR 250-500.
  Normal adult blood volume in this simulator is ~4800 mL; hypovolaemia 3800-4300.
- Devices: VA-ECMO 2800-4000 rpm (about 3-5 L/min), femoral return unless stated (axillary/central = upper-body return, no
  Harlequin). VV-ECMO 2800-3600 rpm. Microaxial pump P2-P9 (CP max ~3.5-4 L/min, 5.5 more). IABP ratio "1:1" with offsets 0 unless
  the case is about timing errors. Durable LVAD 4800-6200 rpm. Infusion units: norepinephrine/dobutamine/epinephrine mcg/kg/min,
  vasopressin units/min, heparin units/kg/hr.
- NEVER type a current number into the vignette or a callout. Write a placeholder in braces and the simulator fills it in
  with what the monitor and the console are showing when the line is spoken, so the team never hears a number that is not on
  a screen. For example: "Mean pressure {{map}}, CVP {{cvp}}, wedge {{pcwp}}, the pump flow is {{imp_flow}} litres."
  Available placeholders: {reading_keys}.
  A number from the patient's history (what it was hours ago, before the device, at the last clinic visit) is typed normally.
  To say what a reading was earlier in this case, write {{map@event_id}} (the value when that event was spoken) or
  {{map@start}} (the value at the handoff).
- Events: 2-5 events, usually 60-900 s apart, each with a callout from the AI nurse or perfusionist describing what they SEE
  (alarms, console numbers, the patient), never the diagnosis. Use operation "percent" for relative changes (rvef_percent -25
  = drops by a quarter), "add" for volume (blood_volume_ml -800 = bleeding), "set" otherwise. Only change parameters of
  devices that are in initial_devices.
- trigger_condition variables (live telemetry):
{tele}

Rubric (debrief scoring)
- 3-8 critical_actions with the role that should act, max_latency_sec measured from anchor_event_id (or T+00:00), weight_points
  1-50 (higher = more important), and success_condition evaluated over the session log. Variables (1 Hz trend):
{trend}
  Functions:
{funcs}
- Use mode "avoid" for safety items that must never happen (e.g. "breach('impella_suction')").
- Anchor actions to the event that creates the need for them.

The JSON is validated against the schema and then run for 60 s in the simulator: it is rejected if MAP <= 0, SpO2 is outside
20-100% at T+00:05, or the state becomes non-finite. Choose a baseline that is sick but alive at T+00:05.
"""


def user_prompt(vignette: str, difficulty: str) -> str:
    return (
        f"Difficulty: {difficulty}\n\nInstructor vignette (PHI already removed):\n<<<\n{vignette.strip()}\n>>>\n\n"
        "Return the complete ScenarioDefinition JSON."
    )


def correction_prompt(errors: list[str]) -> str:
    bullet = "\n".join(f"- {e}" for e in errors)
    return (
        "The scenario was rejected:\n"
        f"{bullet}\n\n"
        "Fix these problems and return the complete corrected ScenarioDefinition JSON (same scenario, same teaching goal)."
    )


# ------------------------------------------------------------------ LLM providers
def load_dotenv(path: Path = BACKEND_DIR.parent / ".env") -> None:
    """Fill missing environment variables from the repo's .env (no dependency on python-dotenv)."""
    if not path.is_file():
        return
    for line in path.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip().strip('"').strip("'")
        if value and key.strip() not in os.environ:
            os.environ[key.strip()] = value


def available_provider() -> str | None:
    if os.environ.get("ANTHROPIC_API_KEY"):
        return "claude"
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        return "gemini"
    return None


def claude_llm(model: str | None = None) -> LLMCall:
    model = model or os.environ.get("SCENARIO_CLAUDE_MODEL", "claude-sonnet-5-5")

    async def call(system: str, messages: list[Message]) -> str:
        from anthropic import AsyncAnthropic, transform_schema

        client = AsyncAnthropic()
        resp = await client.messages.create(
            model=model,
            max_tokens=16000,
            system=system,
            messages=messages,  # type: ignore[arg-type]
            output_config={"format": {"type": "json_schema", "schema": transform_schema(ScenarioDefinition)}},
        )
        if resp.stop_reason == "refusal":
            raise RuntimeError("Claude declined to generate this scenario")
        if resp.stop_reason == "max_tokens":
            raise RuntimeError("Claude ran out of output tokens before finishing the scenario")
        return next(b.text for b in resp.content if b.type == "text")

    return call


def gemini_llm(model: str | None = None) -> LLMCall:
    model = model or os.environ.get("SCENARIO_GEMINI_MODEL", "gemini-2.5-pro")

    async def call(system: str, messages: list[Message]) -> str:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"))
        contents = [types.Content(role="model" if m["role"] == "assistant" else "user", parts=[types.Part(text=m["content"])])
                    for m in messages]
        resp = await client.aio.models.generate_content(
            model=model,
            contents=contents,
            config=types.GenerateContentConfig(
                system_instruction=system,
                response_mime_type="application/json",
                response_json_schema=ScenarioDefinition.model_json_schema(),
            ),
        )
        return resp.text or ""

    return call


# ------------------------------------------------------------------ pipeline
class ScenarioGenerationError(RuntimeError):
    def __init__(self, message: str, errors: list[str], raw: str | None = None) -> None:
        super().__init__(message)
        self.errors = errors
        self.raw = raw


@dataclass
class GenerationResult:
    scenario: ScenarioDefinition
    path: Path | None
    report: PhysicsReport
    input_phi: list[PhiFinding]
    attempts: int
    corrections: list[list[str]] = field(default_factory=list)
    output_phi_scrubbed: list[PhiFinding] = field(default_factory=list)


def _schema_errors(exc: ValidationError) -> list[str]:
    out = []
    for e in exc.errors()[:15]:
        loc = ".".join(str(x) for x in e["loc"]) or "(root)"
        out.append(f"schema: {loc}: {e['msg']}")
    return out


def check_candidate(raw: str, difficulty: str) -> tuple[ScenarioDefinition | None, PhysicsReport | None, list[str]]:
    """Validate one LLM answer. Returns (scenario, physics report, errors)."""
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        return None, None, [f"response is not valid JSON: {exc.msg} at character {exc.pos}"]
    if isinstance(data, dict):
        data["difficulty"] = difficulty  # requested difficulty always wins
    try:
        defn = ScenarioDefinition.model_validate(data)
    except ValidationError as exc:
        return None, None, _schema_errors(exc)
    leaked = [f for t in scenario_text_fields(defn) for f in detect_phi(t)]
    errors = [f"PHI-like content in the scenario ({phi_summary(leaked)}): remove names, dates and record numbers"] if leaked else []
    report = validate_scenario_physics(defn, raise_on_error=False)
    errors += [f"physics: {e}" for e in report.errors]
    return defn, report, errors


def _scrub_scenario(defn: ScenarioDefinition) -> tuple[ScenarioDefinition, list[PhiFinding]]:
    found: list[PhiFinding] = []

    def clean(s: str) -> str:
        out, f = scrub_phi(s)
        found.extend(f)
        return out

    data = defn.model_dump()
    data["title"] = clean(data["title"])
    data["clinical_vignette"] = clean(data["clinical_vignette"])
    data["learning_objectives"] = [clean(x) for x in data["learning_objectives"]]
    for e in data["events"]:
        e["description"] = clean(e["description"])
        if e.get("callout"):
            e["callout"]["text"] = clean(e["callout"]["text"])
    for a in data["rubric"]["critical_actions"]:
        a["description"] = clean(a["description"])
    return ScenarioDefinition.model_validate(data), found


async def generate_scenario(
    vignette: str,
    difficulty: str,
    llm: LLMCall,
    *,
    directory: Path = SCENARIO_DIR,
    max_corrections: int = 1,
    strict_phi: bool = False,
    save: bool = True,
    overwrite: bool = False,
    log: Callable[[str], None] = lambda _m: None,
) -> GenerationResult:
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"difficulty must be one of {DIFFICULTIES}")
    if len(vignette.strip()) < 20:
        raise ValueError("vignette is too short to build a scenario from")
    scrubbed, phi = scrub_phi(vignette)
    if phi:
        if strict_phi:
            raise ScenarioGenerationError(f"Possible PHI in the vignette ({phi_summary(phi)}); remove it and retry", [f.kind for f in phi])
        log(f"WARNING: possible PHI removed before sending ({phi_summary(phi)}). Use synthetic details only.")

    system = system_prompt()
    messages: list[Message] = [{"role": "user", "content": user_prompt(scrubbed, difficulty)}]
    corrections: list[list[str]] = []
    raw = ""
    for attempt in range(max_corrections + 1):
        raw = await llm(system, messages)
        defn, report, errors = check_candidate(raw, difficulty)
        if not errors and defn is not None and report is not None:
            out_phi: list[PhiFinding] = []
            if save:
                new_id = defn.scenario_id if overwrite else unique_scenario_id(defn.scenario_id, directory)
                if new_id != defn.scenario_id:
                    log(f"scenario_id '{defn.scenario_id}' exists; saving as '{new_id}'")
                    defn = defn.model_copy(update={"scenario_id": new_id})
                path = save_scenario(defn, directory, overwrite=overwrite, validate=False)
            else:
                path = None
            return GenerationResult(defn, path, report, phi, attempt + 1, corrections, out_phi)
        corrections.append(errors)
        log(f"attempt {attempt + 1} rejected: " + "; ".join(errors[:5]))
        if attempt < max_corrections:
            messages += [{"role": "assistant", "content": raw}, {"role": "user", "content": correction_prompt(errors)}]

    # Last resort for PHI-only failures: scrub the text fields ourselves.
    defn, report, errors = check_candidate(raw, difficulty)
    if defn is not None and report is not None and report.ok and all(e.startswith("PHI") for e in errors):
        defn, found = _scrub_scenario(defn)
        log(f"WARNING: scrubbed PHI-like text from the generated scenario ({phi_summary(found)})")
        path = None
        if save:
            new_id = defn.scenario_id if overwrite else unique_scenario_id(defn.scenario_id, directory)
            defn = defn.model_copy(update={"scenario_id": new_id})
            path = save_scenario(defn, directory, overwrite=overwrite, validate=False)
        return GenerationResult(defn, path, report, phi, max_corrections + 1, corrections, found)
    raise ScenarioGenerationError(
        f"Scenario rejected after {max_corrections} self-correction pass(es)", corrections[-1] if corrections else errors, raw
    )


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None, llm: LLMCall | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0], formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--vignette", help="Clinical vignette text (synthetic, no PHI)")
    src.add_argument("--file", type=Path, help="Read the vignette from a text file")
    ap.add_argument("--difficulty", choices=DIFFICULTIES, default="senior_fellow")
    ap.add_argument("--provider", choices=("auto", "claude", "gemini"), default="auto")
    ap.add_argument("--model", help="Override the model (default SCENARIO_CLAUDE_MODEL / SCENARIO_GEMINI_MODEL)")
    ap.add_argument("--out-dir", type=Path, default=SCENARIO_DIR, help="Where to save (default backend/app/scenarios)")
    ap.add_argument("--max-corrections", type=int, default=1, help="Self-correction passes after a failed validation (default 1)")
    ap.add_argument("--strict-phi", action="store_true", help="Refuse (instead of scrubbing) when the vignette looks like it has PHI")
    ap.add_argument("--dry-run", action="store_true", help="Validate and print the scenario without saving it")
    ap.add_argument("--overwrite", action="store_true", help="Replace an existing file with the same scenario_id")
    args = ap.parse_args(argv)

    vignette = args.vignette if args.vignette is not None else args.file.read_text()
    if llm is None:
        load_dotenv()
        provider = available_provider() if args.provider == "auto" else args.provider
        if provider is None:
            print("No LLM key: set ANTHROPIC_API_KEY (Claude) or GEMINI_API_KEY (Gemini) in the repo .env.", file=sys.stderr)
            return 3
        llm = claude_llm(args.model) if provider == "claude" else gemini_llm(args.model)
        print(f"Generating with {provider}...", file=sys.stderr)

    def log(msg: str) -> None:
        print(msg, file=sys.stderr)

    try:
        result = asyncio.run(generate_scenario(
            vignette, args.difficulty, llm, directory=args.out_dir, max_corrections=args.max_corrections,
            strict_phi=args.strict_phi, save=not args.dry_run, overwrite=args.overwrite, log=log,
        ))
    except ScenarioGenerationError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        for e in exc.errors:
            print(f"  - {e}", file=sys.stderr)
        return 2
    except ScenarioPhysicsError as exc:  # pragma: no cover - validated before saving
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(result.report.as_text(), file=sys.stderr)
    if result.path:
        print(f"Saved {result.path} ({result.attempts} LLM call(s)). It is listed by GET /api/scenarios now.", file=sys.stderr)
    else:
        print(result.scenario.model_dump_json(indent=2, exclude_none=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
