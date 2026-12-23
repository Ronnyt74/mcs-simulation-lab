"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { castDisplayName, spokenText } from "@/lib/telemetry";
import type { AiRole, HumanRole, TimelineEntry } from "@/lib/telemetry";
import { ROLE_LABEL, restoreMe, useSimStore } from "@/store/useSimStore";
import { CalloutMenu, ROLE_COLOR, TeamAlerts, TeamRoster, memberLabel } from "./TeamComms";
import { useTeamAudio } from "./useTeamAudio";
import { useVoiceLink, type Levels } from "./useVoiceLink";

/**
 * Comms bar docked at the bottom of the cockpit: the team roster, push-to-talk (hold Space or the
 * button) to everyone / the human team only / one teammate, open-mic toggle, the three AI team members
 * with live speech visualisers, one-tap callouts, a typed box that sends to the AI team, to the team
 * chat or as a directed order to one teammate, and the scrolling closed-loop transcript (orders,
 * read-backs, executed actions, callouts, team messages) that feeds the debrief.
 */

const AI: { role: AiRole; label: string; short: string; color: string }[] = [
  { role: "ai_perfusionist", label: "AI Perfusionist", short: "Perfusion", color: "#38bdf8" },
  { role: "ai_nurse", label: "AI Bedside RN", short: "RN", color: "#a78bfa" },
  { role: "ai_rt", label: "AI Respiratory Therapist", short: "RT", color: "#34d399" },
];

const KIND_STYLE: Record<string, string> = {
  order: "text-white",
  readback: "text-emerald-300",
  action: "text-sky-300",
  clarify: "text-amber-300",
  callout: "text-red-300 font-semibold",
  result: "text-teal-200",
  speech: "text-white/80",
  scenario: "text-fuchsia-300/80 italic",
  system: "text-white/50",
  team_order: "text-amber-200 font-semibold",
  team_status: "text-emerald-200",
  team_callout: "text-red-300 font-bold",
  chat: "text-white/90",
};
const KIND_LABEL: Record<string, string> = {
  order: "ORDER",
  readback: "READ-BACK",
  action: "DONE",
  clarify: "CHECK",
  callout: "ESCALATION",
  result: "RESULT",
  speech: "SAID",
  scenario: "SCENARIO",
  system: "SYSTEM",
  team_order: "TEAM ORDER",
  team_status: "REPLY",
  team_callout: "CALLOUT",
  chat: "CHAT",
};

function mmss(s: number): string {
  const t = Math.max(0, Math.floor(s));
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

function actorColor(e: TimelineEntry): string {
  if (e.actor.role === "ai_perfusionist") return AI[0].color;
  if (e.actor.role === "ai_nurse") return AI[1].color;
  if (e.actor.role === "ai_rt") return AI[2].color;
  if (e.actor.kind === "system") return "#a1a1aa";
  return ROLE_COLOR[e.actor.role] ?? "#fbbf24";
}

/** Scrolling level trace for one AI voice (canvas + requestAnimationFrame). */
function SpeechVisualizer({ role, color, levels }: { role: AiRole; color: string; levels: React.RefObject<Levels> }) {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    const dpr = window.devicePixelRatio || 1;
    const W = 96;
    const H = 26;
    canvas.width = W * dpr;
    canvas.height = H * dpr;
    ctx.scale(dpr, dpr);
    const hist = new Array<number>(32).fill(0);
    let raf = 0;
    const draw = () => {
      const lvl = levels.current?.[role] ?? 0;
      hist.push(lvl);
      hist.shift();
      ctx.clearRect(0, 0, W, H);
      const bw = W / hist.length;
      for (let i = 0; i < hist.length; i++) {
        const h = Math.max(1.5, hist[i] * (H - 2));
        ctx.fillStyle = hist[i] > 0.02 ? color : "rgba(255,255,255,0.18)";
        ctx.fillRect(i * bw + 0.5, (H - h) / 2, bw - 1, h);
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [role, color, levels]);
  return <canvas ref={ref} style={{ width: 96, height: 26 }} aria-hidden />;
}

function useAiRoles(roomId: string) {
  const [roles, setRoles] = useState<Record<AiRole, boolean>>({ ai_perfusionist: true, ai_nurse: true, ai_rt: true });
  const connected = useSimStore((s) => s.status === "open");
  useEffect(() => {
    if (!connected) return;
    fetch(`/api/rooms/${encodeURIComponent(roomId)}/ai-roles`)
      .then((r) => (r.ok ? r.json() : null))
      .then((r) => r && setRoles({ ai_perfusionist: true, ai_nurse: true, ai_rt: true, ...r }))
      .catch(() => {});
  }, [roomId, connected]);
  const toggle = (role: AiRole) => {
    const next = { ...roles, [role]: !roles[role] };
    setRoles(next);
    fetch(`/api/rooms/${encodeURIComponent(roomId)}/ai-roles`, {
      method: "PUT",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(next),
    }).catch(() => {});
  };
  return { roles, toggle };
}

function Transcript({ showScenario }: { showScenario: boolean }) {
  const timeline = useSimStore((s) => s.timeline);
  const cast = useSimStore((s) => s.cast);
  const box = useRef<HTMLDivElement>(null);
  const stick = useRef(true);
  // An AI read-back is followed by the executed action saying the same thing: show it once (the action stays in the debrief log).
  const rows = (showScenario ? timeline : timeline.filter((e) => e.kind !== "scenario")).filter(
    (e, i, all) => !(e.kind === "action" && e.actor.kind === "ai" && i > 0 && all[i - 1].kind === "readback" && all[i - 1].actor.role === e.actor.role),
  );
  useEffect(() => {
    const el = box.current;
    if (el && stick.current) el.scrollTop = el.scrollHeight;
  }, [rows.length]);
  return (
    <div
      ref={box}
      onScroll={(e) => {
        const el = e.currentTarget;
        stick.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24;
      }}
      className="h-44 overflow-y-auto px-4 py-2 font-mono text-[13px] leading-6"
      role="log"
      aria-label="Closed-loop order and event transcript"
    >
      {rows.length === 0 && <p className="text-white/40">No orders yet. Hold Space to talk, or type an order below.</p>}
      {rows.map((e) => (
        <div
          key={e.seq}
          className={`grid grid-cols-[3.2rem_9.5rem_6.5rem_minmax(0,1fr)] gap-2 ${e.kind === "callout" ? "rounded bg-red-900/40" : ""}`}
        >
          <span className="text-white/40">{mmss(e.sim_time_s)}</span>
          <span className="truncate" style={{ color: actorColor(e) }} title={e.actor.name}>
            {castDisplayName(e.actor, cast)}
          </span>
          <span className="text-[11px] tracking-wide text-white/45">
            {e.kind === "speech" && e.channel === "team" ? "TEAM VOICE" : KIND_LABEL[e.kind]}
            {e.channel === "voice" && e.kind === "order" ? " 🎙" : ""}
          </span>
          <span className={KIND_STYLE[e.kind]}>
            {e.to ? <span className="mr-1 font-normal text-white/50">→ {e.to.name}:</span> : null}
            {spokenText(e)}
          </span>
        </div>
      ))}
    </div>
  );
}

/** Push-to-talk target: everyone (incl. the AI team), the human team only, or one teammate. */
function VoiceTargetSelect() {
  const members = useSimStore((s) => s.members);
  const myId = useSimStore((s) => s.myMemberId);
  const target = useSimStore((s) => s.voiceTarget);
  const to = useSimStore((s) => s.voiceTo);
  const setTarget = useSimStore((s) => s.setVoiceTarget);
  const value = target === "member" ? `m:${to}` : target;
  return (
    <select
      value={value}
      onChange={(e) => {
        const v = e.target.value;
        if (v.startsWith("m:")) setTarget("member", v.slice(2));
        else setTarget(v as "everyone" | "team");
      }}
      className="rounded bg-zinc-800 px-2 py-1.5 text-sm"
      aria-label="Who hears push-to-talk"
      title="Who hears you when you hold Space"
    >
      <option value="everyone">Talk to: everyone + AI</option>
      <option value="team">Talk to: team only (no AI)</option>
      {members
        .filter((m) => m.member_id !== myId)
        .map((m) => (
          <option key={m.member_id} value={`m:${m.member_id}`}>
            Talk to: {memberLabel(m)}
          </option>
        ))}
    </select>
  );
}

export default function VoiceCommsBar({ roomId }: { roomId: string }) {
  const link = useVoiceLink(roomId);
  const teamAudio = useTeamAudio(link.mode === "offline", link.transmitting);
  const members = useSimStore((s) => s.members);
  const myId = useSimStore((s) => s.myMemberId);
  const sendTeam = useSimStore((s) => s.sendTeam);
  const teammates = members.filter((m) => m.member_id !== myId);
  /** "ai" = order to the AI team, "chat" = team chat to everyone, otherwise a teammate's member id. */
  const [sendTo, setSendTo] = useState<string>("ai");
  const [asOrder, setAsOrder] = useState(true);
  const toMember = sendTo !== "ai" && sendTo !== "chat" ? teammates.find((m) => m.member_id === sendTo) : undefined;
  useEffect(() => {
    if (sendTo !== "ai" && sendTo !== "chat" && !members.some((m) => m.member_id === sendTo)) setSendTo("ai");
  }, [members, sendTo]);
  const me = useSimStore((s) => s.me);
  const setMe = useSimStore((s) => s.setMe);
  const connected = useSimStore((s) => s.status === "open");
  const lastAi = useSimStore((s) => {
    for (let i = s.timeline.length - 1; i >= 0; i--) if (s.timeline[i].actor.kind === "ai") return s.timeline[i];
    return null;
  });
  const { roles, toggle } = useAiRoles(roomId);
  const cast = useSimStore((s) => s.cast);
  const [open, setOpen] = useState(true);
  const [showScenario, setShowScenario] = useState(false);
  const [draft, setDraft] = useState("");
  const [sending, setSending] = useState(false);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => restoreMe(), []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const text = draft.trim();
    if (!text) return;
    setSending(true);
    setErr(null);
    try {
      if (sendTo === "chat") {
        if (!sendTeam({ type: "chat", text })) throw new Error("not connected");
      } else if (toMember) {
        const sent = asOrder
          ? sendTeam({ type: "order", to_member: toMember.member_id, text })
          : sendTeam({ type: "chat", text, to_member: toMember.member_id });
        if (!sent) throw new Error("not connected");
      } else {
        await link.sendTyped(text);
      }
      setDraft("");
    } catch (x) {
      setErr((x as Error).message);
    } finally {
      setSending(false);
    }
  };

  return (
    <>
    {/* outside the blurred bar: backdrop-filter would make it the containing block of the fixed cards */}
    <TeamAlerts />
    <div className="fixed inset-x-0 bottom-0 z-40 border-t border-white/20 bg-zinc-950/95 text-white shadow-[0_-8px_24px_rgba(0,0,0,0.5)] backdrop-blur">
      {open && (
        <div className="border-b border-white/10">
          <div className="flex items-center justify-between px-4 pt-2 text-xs text-white/50">
            <span>Closed-loop transcript · sim time · logged for debrief</span>
            <label className="flex items-center gap-1">
              <input type="checkbox" checked={showScenario} onChange={(e) => setShowScenario(e.target.checked)} />
              instructor events
            </label>
          </div>
          <Transcript showScenario={showScenario} />
        </div>
      )}
      <div className="mx-auto flex max-w-[1920px] flex-wrap items-center gap-3 border-b border-white/10 px-4 py-1.5">
        <TeamRoster />
        {link.mode === "offline" && teammates.length > 0 && (
          <span className="ml-auto text-[11px] text-white/45" title="Browser-to-browser team voice">
            Team voice: {teamAudio.connected}/{teammates.length} linked{teamAudio.micError ? ` · ${teamAudio.micError}` : ""}
          </span>
        )}
      </div>
      <div className="mx-auto flex max-w-[1920px] flex-wrap items-center gap-3 px-4 py-2">
        <div className="flex items-center gap-2">
          <select
            value={me.role}
            onChange={(e) => setMe(me.name === ROLE_LABEL[me.role as keyof typeof ROLE_LABEL] ? "" : me.name, e.target.value as Exclude<HumanRole, "instructor">)}
            className="rounded bg-zinc-800 px-2 py-1.5 text-sm"
            aria-label="My role"
          >
            {Object.entries(ROLE_LABEL).map(([r, l]) => (
              <option key={r} value={r}>
                {l}
              </option>
            ))}
          </select>
          <input
            value={me.name}
            onChange={(e) => setMe(e.target.value, me.role as Exclude<HumanRole, "instructor">)}
            className="w-28 rounded bg-zinc-800 px-2 py-1.5 text-sm"
            aria-label="My name"
            placeholder="Name"
          />
        </div>

        <button
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            link.pttDown();
          }}
          onPointerUp={link.pttUp}
          onPointerCancel={link.pttUp}
          disabled={!connected}
          className={`select-none rounded-full px-4 py-2 text-sm font-bold transition ${
            link.transmitting ? "bg-red-600 text-white ring-4 ring-red-500/40" : "bg-zinc-700 text-white/90 hover:bg-zinc-600"
          } disabled:opacity-40`}
          aria-pressed={link.transmitting}
          title="Hold to talk (or hold the Space bar)"
        >
          {link.transmitting ? "● Transmitting" : "Hold SPACE to talk"}
        </button>
        <VoiceTargetSelect />
        <label className="flex items-center gap-1.5 text-sm">
          <input type="checkbox" checked={link.openMic} onChange={(e) => link.setOpenMic(e.target.checked)} disabled={!connected} />
          Open mic
        </label>

        <div className="flex items-center gap-2">
          {AI.map((a) => (
            <div
              key={a.role}
              className={`flex items-center gap-2 rounded-md border px-2 py-1 ${
                link.speaking[a.role] ? "border-white/60 bg-white/10" : "border-white/15"
              } ${roles[a.role] ? "" : "opacity-50"}`}
            >
              <div className="leading-tight">
                <div className="text-xs font-semibold" style={{ color: a.color }} title={a.label}>
                  {cast?.members[a.role] ? `${cast.members[a.role].name} · ${a.short} (AI)` : a.label}
                </div>
                <button onClick={() => toggle(a.role)} className="text-[11px] text-white/50 hover:text-white" title="Switch off when a person staffs this role">
                  {roles[a.role] ? "AI covering ✓" : "staffed by a person"}
                </button>
              </div>
              <SpeechVisualizer role={a.role} color={a.color} levels={link.levels} />
            </div>
          ))}
        </div>

        <CalloutMenu />

        {/* Typed chat gets its own full-width line so it is always visible (noisy rooms, accents, no mic). */}
        <form onSubmit={submit} className="order-last flex w-full basis-full items-center gap-2 rounded-md border border-sky-500/40 bg-sky-950/30 px-2 py-1.5">
          <span className="shrink-0 text-sm font-semibold text-sky-200" aria-hidden>💬 Type</span>
          <select
            value={sendTo}
            onChange={(e) => setSendTo(e.target.value)}
            className="max-w-[15rem] rounded bg-zinc-800 px-2 py-1.5 text-sm"
            aria-label="Send to"
          >
            <option value="ai">To: AI team</option>
            <option value="chat">To: team chat (everyone)</option>
            {teammates.map((m) => (
              <option key={m.member_id} value={m.member_id}>
                To: {memberLabel(m)}
              </option>
            ))}
          </select>
          {toMember && (
            <div className="flex overflow-hidden rounded border border-white/20 text-xs" role="group" aria-label="Order or message">
              <button type="button" onClick={() => setAsOrder(true)} aria-pressed={asOrder} className={`px-2 py-1.5 ${asOrder ? "bg-amber-600 font-bold" : "bg-zinc-800"}`}>
                Order
              </button>
              <button type="button" onClick={() => setAsOrder(false)} aria-pressed={!asOrder} className={`px-2 py-1.5 ${!asOrder ? "bg-sky-700 font-bold" : "bg-zinc-800"}`}>
                Message
              </button>
            </div>
          )}
          <input
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
            placeholder={
              sendTo === "chat"
                ? "Message the whole team"
                : toMember
                  ? asOrder
                    ? `Order for ${toMember.name}, e.g. "increase microaxial pump to P6"`
                    : `Message ${toMember.name}`
                  : `Type to the AI team instead of talking, e.g. "how's she doing?", "norepi to 0.1", "${cast?.members.ai_perfusionist?.first_name ?? "perfusion"}, how's the circuit?" (Enter to send)`
            }
            className="min-w-0 flex-1 rounded bg-zinc-800 px-3 py-2 text-base placeholder:text-white/40 focus:outline focus:outline-2 focus:outline-sky-400"
            aria-label={sendTo === "ai" ? "Order to the AI team" : "Message to the team"}
            disabled={!connected}
          />
          <button
            type="submit"
            disabled={!connected || sending || !draft.trim()}
            className="rounded bg-sky-600 px-3 py-1.5 text-sm font-semibold enabled:hover:bg-sky-500 disabled:opacity-40"
          >
            Send
          </button>
        </form>

        <div className="flex items-center gap-2 text-xs">
          <span
            className={`rounded px-2 py-1 font-semibold ${link.mode === "livekit" ? "bg-emerald-700" : link.mode === "offline" ? "bg-zinc-700" : "bg-zinc-800"}`}
            title={link.note ?? ""}
          >
            {link.mode === "livekit" ? "LiveKit voice" : link.mode === "offline" ? "Offline voice" : "Voice…"}
          </span>
          {link.mode === "offline" && (
            <button onClick={() => link.setTtsOn(!link.ttsOn)} className="rounded bg-zinc-800 px-2 py-1 hover:bg-zinc-700" aria-pressed={link.ttsOn}>
              AI speech {link.ttsOn ? "on" : "off"}
            </button>
          )}
          <button onClick={() => setOpen((o) => !o)} className="rounded bg-zinc-800 px-2 py-1 hover:bg-zinc-700" aria-expanded={open}>
            Transcript {open ? "▾" : "▴"}
          </button>
        </div>
      </div>
      {(link.interim || err || (!open && lastAi)) && (
        <div className="mx-auto max-w-[1920px] px-4 pb-2 text-sm">
          {link.interim && <span className="text-white/60">🎙 {link.interim}</span>}
          {err && <span className="text-red-400">Order not delivered: {err}</span>}
          {!open && lastAi && !link.interim && (
            <span>
              <span style={{ color: actorColor(lastAi) }}>{castDisplayName(lastAi.actor, cast)}:</span> <span className={KIND_STYLE[lastAi.kind]}>{spokenText(lastAi)}</span>
            </span>
          )}
        </div>
      )}
    </div>
    </>
  );
}
