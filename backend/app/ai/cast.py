"""Who the AI teammates are in a case: name, gender and voice, fixed per scenario.

Every AI-voiced team member (the bedside RN, perfusionist and respiratory therapist, plus the
physicians who voice scenario handoffs) gets a first name, a gender and a matching text-to-speech
voice. The draw is seeded by the scenario id, so the same character keeps the same name and voice
every time a case is played, and different cases bring different mixes.

The female share per role follows the current US CICU workforce (approximate, rounded):

* ICU nurses: about 9 in 10 female (registered nursing remains ~88% female).
* Perfusionists: ~38% female overall but ~50% or more under 40 (ABCP 2021 workforce survey).
* Respiratory therapists: ~66% female (US Census ACS 2024 via Data USA).
* APPs (NPs and PAs): ~75% female.
* Physicians: residents ~45-50%, cardiology / critical care fellows ~25-35%, attendings ~30%
  (AMA fellowship data; cardiology lower, critical care higher).

So most cases have a female nurse, but not all; perfusion, RT and the physicians are mixed.
The cast only changes names and voices: role keys, actors, permissions and physics are untouched.
"""

from __future__ import annotations

import hashlib
import random
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Gender = Literal["female", "male"]
CastRole = Literal["ai_nurse", "ai_perfusionist", "ai_rt", "attending", "fellow", "resident", "app"]

# Probability that the character for a role is a woman.
FEMALE_SHARE: dict[str, float] = {
    "ai_nurse": 0.87,
    "ai_perfusionist": 0.45,
    "ai_rt": 0.66,
    "app": 0.75,
    "resident": 0.48,
    "fellow": 0.35,
    "attending": 0.30,
}

ROLE_TITLE: dict[str, str] = {
    "ai_nurse": "RN", "ai_perfusionist": "Perfusion", "ai_rt": "RT",
    "attending": "Attending", "fellow": "Fellow", "resident": "Resident", "app": "APP",
}
PHYSICIANS = ("attending", "fellow", "resident")

FIRST_NAMES: dict[Gender, tuple[str, ...]] = {
    "female": ("Maria", "Aisha", "Jenna", "Priya", "Grace", "Lauren", "Mei", "Fatima", "Rachel", "Keisha",
               "Sofia", "Hannah", "Nadia", "Erin", "Yasmin", "Claire", "Ana", "Tasha", "Leah", "Joanna"),
    "male": ("David", "Marcus", "Raj", "Tomás", "Kevin", "Andre", "Daniel", "Omar", "Ben", "Luis",
             "Chris", "Samuel", "Jamal", "Ethan", "Victor", "Hiro", "Nate", "Elijah", "Mateo", "Paul"),
}
SURNAMES = ("Okafor", "Patel", "Nguyen", "Morales", "Chen", "Kowalski", "Haddad", "Reyes", "Bennett", "Osei",
            "Kim", "Abrams", "Fischer", "Delgado", "Iyer", "Mensah", "Sullivan", "Tanaka", "Rossi", "Adeyemi")

# Realtime / TTS voices by gender. OpenAI: gpt-realtime voices; Gemini Live voices.
OPENAI_VOICES: dict[Gender, tuple[str, ...]] = {"female": ("marin", "coral", "shimmer", "sage"), "male": ("cedar", "ash", "verse", "ballad")}
GEMINI_VOICES: dict[Gender, tuple[str, ...]] = {"female": ("Kore", "Aoede", "Leda", "Zephyr"), "male": ("Puck", "Charon", "Orus", "Fenrir")}


class CastMember(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: CastRole
    name: str = Field(description="What the team calls them: a first name, or 'Dr Surname' for physicians.")
    first_name: str
    gender: Gender
    title: str = Field(description="Short role label, e.g. RN, Perfusion, RT, Fellow.")
    openai_voice: str
    gemini_voice: str
    browser_voice_index: int = Field(description="Which of the browser's voices of this gender to use (wraps around).")
    pitch: float = Field(description="Browser speechSynthesis pitch, small per-character variation.")
    rate: float = Field(description="Browser speechSynthesis rate.")


class CareTeamCast(BaseModel):
    model_config = ConfigDict(frozen=True)

    scenario_id: str
    members: dict[str, CastMember]

    def get(self, role: str) -> CastMember | None:
        return self.members.get(role)


def _rng(scenario_id: str, salt: str) -> random.Random:
    digest = hashlib.sha256(f"{scenario_id}|{salt}".encode()).digest()
    return random.Random(int.from_bytes(digest[:8], "big"))


def build_cast(scenario_id: str) -> CareTeamCast:
    """Deterministic cast for a scenario: same case, same people and voices."""
    members: dict[str, CastMember] = {}
    used_first: set[str] = set()
    used_last: set[str] = set()
    voice_count: dict[Gender, int] = {"female": 0, "male": 0}
    used_voice: dict[Gender, set[int]] = {"female": set(), "male": set()}
    # Order matters only for de-duplication: the AI teammates first, so their names are stable.
    for role in ("ai_nurse", "ai_perfusionist", "ai_rt", "attending", "fellow", "resident", "app"):
        r = _rng(scenario_id, role)
        gender: Gender = "female" if r.random() < FEMALE_SHARE[role] else "male"
        first = r.choice([n for n in FIRST_NAMES[gender] if n not in used_first])
        used_first.add(first)
        if role in PHYSICIANS:
            last = r.choice([n for n in SURNAMES if n not in used_last])
            used_last.add(last)
            name = f"Dr {last}"
        else:
            name = first
        # Different characters of the same gender get different voices (in cast order, wrapping after 4).
        k = voice_count[gender]
        voice_count[gender] += 1
        free = [i for i in range(4) if i not in used_voice[gender]] or list(range(4))
        vi = r.choice(free)
        used_voice[gender].add(vi)
        members[role] = CastMember(
            role=role,  # type: ignore[arg-type]
            name=name,
            first_name=first,
            gender=gender,
            title=ROLE_TITLE[role],
            openai_voice=OPENAI_VOICES[gender][vi],
            gemini_voice=GEMINI_VOICES[gender][vi],
            browser_voice_index=k,
            pitch=round(r.uniform(0.92, 1.08), 2),
            rate=round(r.uniform(0.98, 1.08), 2),
        )
    return CareTeamCast(scenario_id=scenario_id, members=members)


def cast_role_for(actor_role: str, actor_name: str) -> str | None:
    """Cast key for a timeline actor: AI roles directly, AI-voiced physician handoffs by name."""
    if actor_role in ("ai_nurse", "ai_perfusionist", "ai_rt"):
        return actor_role
    low = actor_name.lower()
    for role in ("attending", "fellow", "resident", "app"):
        if low.startswith(f"ai {role}"):
            return role
    return None


SPOKEN_TITLE: dict[str, str] = {
    "ai_nurse": "RN", "ai_perfusionist": "perfusionist", "ai_rt": "RT",
    "attending": "the attending", "fellow": "the fellow", "resident": "the resident", "app": "the APP",
}


def introduction(member: CastMember) -> str:
    """'This is Joanna, RN.' / 'This is Dr Patel, the fellow.'"""
    return f"This is {member.name}, {SPOKEN_TITLE[member.role]}."


def prompt_roster(cast: CareTeamCast) -> str:
    """Line for the realtime model's instructions: who is who, so it uses the right names."""
    def who(role: str) -> str:
        m = cast.members[role]
        pron = "she" if m.gender == "female" else "he"
        return f"{ROLE_TITLE[role]} is {m.name} ({pron})"
    return ("TODAY'S TEAM: " + "; ".join(who(r) for r in ("ai_perfusionist", "ai_nurse", "ai_rt"))
            + ". Physicians voicing handoffs: " + "; ".join(who(r) for r in ("attending", "fellow", "resident", "app")) + ".")


_PREFIXES: tuple[tuple[str, str], ...] = (
    ("perfusion:", "ai_perfusionist"), ("perfusionist:", "ai_perfusionist"),
    ("rn:", "ai_nurse"), ("nurse:", "ai_nurse"),
    ("rt:", "ai_rt"), ("respiratory therapist:", "ai_rt"), ("respiratory:", "ai_rt"),
)


def split_speaker(text: str) -> tuple[str | None, str]:
    """'RN: Norepinephrine to 0.15.' -> ('ai_nurse', 'Norepinephrine to 0.15.').

    The realtime model starts a reply with a role tag when the speaker changes; the tag picks the
    voice and is not read aloud. Text without a tag returns (None, text)."""
    stripped = text.lstrip()
    low = stripped.lower()
    for tag, role in _PREFIXES:
        if low.startswith(tag):
            return role, stripped[len(tag):].lstrip()
    return None, text
