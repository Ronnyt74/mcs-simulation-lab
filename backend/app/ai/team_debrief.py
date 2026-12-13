"""Debrief of human-to-human team communication (directed orders, callouts, chat, team voice).

Deterministic: computed from ``session["team"]`` (written by ``TeamComms.session_summary``).
The score feeds the Crisis Resource Management & Closed-Loop Communication domain.
"""

from __future__ import annotations

from statistics import median

from app.comms.team import ROLE_LABEL
from app.engine.event_logger import fmt_t
from app.models.debrief import TeamCommsReport, TeamParticipant
from app.models.team import ACK_TARGET_S

CALLOUT_TARGET_S = 10.0


def _median(xs: list[float]) -> float | None:
    return round(median(xs), 1) if xs else None


def _s(x: float | None) -> str:
    return "n/a" if x is None else f"{x:.0f} s"


def order_credit(ack_latency_s: float | None) -> float:
    """1 for an acknowledgement within the 15 s target, sliding to 0 for none."""
    if ack_latency_s is None:
        return 0.0
    return 1.0 if ack_latency_s <= ACK_TARGET_S else 0.7 if ack_latency_s <= 30 else 0.4


def callout_credit(response_s: float | None) -> float:
    if response_s is None:
        return 0.0
    return 1.0 if response_s <= CALLOUT_TARGET_S else 0.6 if response_s <= 30 else 0.3


def team_comms_report(session: dict) -> TeamCommsReport | None:
    team = session.get("team")
    if not team:
        return None
    orders, callouts = team.get("orders", []), team.get("callouts", [])
    chats, voice = team.get("chat_messages", 0), team.get("voice_lines", 0)
    humans = [m for m in team.get("members", [])]
    if not (orders or callouts or chats or voice) and len(humans) < 2:
        return None  # single player: nothing to debrief

    people: dict[tuple[str, str], TeamParticipant] = {}

    def person(actor: dict) -> TeamParticipant:
        key = (actor["name"], actor["role"])
        if key not in people:
            people[key] = TeamParticipant(name=actor["name"], role=ROLE_LABEL.get(actor["role"], actor["role"]))
        return people[key]

    for m in humans:
        person(m)
    ack_lat: dict[tuple[str, str], list[float]] = {}
    acks, dones = [], []
    unanswered, late = [], 0
    for o in orders:
        frm, to = person(o["from_actor"]), person(o["to_actor"])
        frm.orders_sent += 1
        to.orders_received += 1
        if o["acknowledged_s"] is not None:
            lat = o["acknowledged_s"] - o["sent_s"]
            acks.append(lat)
            ack_lat.setdefault((o["to_actor"]["name"], o["to_actor"]["role"]), []).append(lat)
            to.acknowledged += 1
            late += lat > ACK_TARGET_S
        else:
            unanswered.append(f"{fmt_t(o['sent_s'])} {o['from_actor']['name']} → {o['to_actor']['name']}: \"{o['text']}\" was never acknowledged")
        if o["done_s"] is not None:
            to.done += 1
            dones.append(o["done_s"] - o["sent_s"])
        if o["unable_s"] is not None:
            to.unable += 1
    for key, lats in ack_lat.items():
        people[key].median_ack_s = _median(lats)

    responses, unanswered_calls = [], []
    for c in callouts:
        person(c["from_actor"]).callouts_raised += 1
        if c["answered_s"] is not None and c.get("answered_by"):
            person(c["answered_by"]).callouts_answered += 1
            responses.append(c["answered_s"] - c["sent_s"])
        else:
            unanswered_calls.append(f"{fmt_t(c['sent_s'])} {c['from_actor']['name']}: \"{c['label']}\" had no \"On it\"")

    for c in session.get("communications", []):
        if c["channel"] == "team" and c["kind"] in ("chat", "speech") and c["actor"]["kind"] == "human":
            person(c["actor"]).messages += 1

    parts = []
    if orders:
        parts.append(sum(order_credit(None if o["acknowledged_s"] is None else o["acknowledged_s"] - o["sent_s"]) for o in orders) / len(orders))
    if callouts:
        parts.append(sum(callout_credit(None if c["answered_s"] is None else c["answered_s"] - c["sent_s"]) for c in callouts) / len(callouts))
    score = round(sum(parts) / len(parts), 3) if parts else None

    strengths, improvements = [], []
    med_ack = _median(acks)
    if orders:
        if len(acks) == len(orders) and late == 0:
            strengths.append(f"Every directed order ({len(orders)}) was acknowledged within {ACK_TARGET_S:.0f} s (median {_s(med_ack)}).")
        elif acks:
            strengths.append(f"{len(acks)}/{len(orders)} directed orders were acknowledged (median {_s(med_ack)}).")
        if unanswered:
            improvements.append(f"{len(unanswered)} directed order(s) were never acknowledged: close the loop out loud "
                                "(\"Acknowledged, increasing P-level to 6\") so the sender knows it is being done.")
        if late:
            improvements.append(f"{late} order(s) took longer than {ACK_TARGET_S:.0f} s to acknowledge.")
        unable = sum(1 for o in orders if o["unable_s"] is not None)
        if unable:
            strengths.append(f"{unable} order(s) were declined with \"Can't do\" instead of left hanging: speaking up is good CRM.")
    else:
        improvements.append("No directed orders between teammates: name the person for each task (\"Fellow, take the microaxial pump\").")
    if callouts:
        if responses:
            strengths.append(f"{len(responses)}/{len(callouts)} callouts got an \"On it\" (median {_s(_median(responses))}).")
        if unanswered_calls:
            improvements.append(f"{len(unanswered_calls)} callout(s) had no teammate answer: someone should claim every alarm callout.")
    if chats + voice:
        strengths.append(f"{chats} team chat message(s) and {voice} team voice line(s) shared between teammates.")

    return TeamCommsReport(
        participants=list(people.values()), orders_sent=len(orders), orders_acknowledged=len(acks),
        orders_done=len(dones), orders_unable=sum(1 for o in orders if o["unable_s"] is not None),
        median_ack_s=med_ack, median_done_s=_median(dones), late_acks=late, unanswered=unanswered,
        callouts=len(callouts), callouts_answered=len(responses), median_callout_response_s=_median(responses),
        unanswered_callouts=unanswered_calls, chat_messages=chats, voice_lines=voice, score=score,
        strengths=strengths[:4], improvements=improvements[:4],
    )
