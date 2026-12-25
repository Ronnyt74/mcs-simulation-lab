"use client";

import { useEffect, useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { castDisplayName, spokenText } from "@/lib/telemetry";
import type { AiRole, HumanRole, TimelineEntry } from "@/lib/telemetry";
import { ROLE_LABEL, restoreMe, useSimStore } from "@/store/useSimStore";
import { CalloutMenu, ROLE_COLOR, TeamAlerts, TeamRoster, memberLabel } from "./TeamComms";
import { useTeamAudio } from "./useTeamAudio";
import { useVoiceLink, type Levels } from "./useVoiceLink";

/**
 * Team panel docked on the right side of the cockpit, full height: who I am, the team roster, the
 * three AI team members with live speech visualisers, the scrolling closed-loop transcript (orders,
 * read-backs, executed actions, callouts, team messages) that feeds the debrief, push-to-talk (hold
 * Space or the button) and a typed box for the AI team, the team chat or one teammate.
 *
 * It hides to a slim rail (talk, callout, unread count) so the monitor and consoles get the full
 * width. The page reserves the panel's width through --comms-w (globals.css), so it never covers the
 * cockpit; below 1024 px it slides over the page instead and the rail becomes floating buttons.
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
    const W = 72;
    const H = 18;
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
  return <canvas ref={ref} style={{ width: 72, height: 18 }} aria-hidden />;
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
      className="min-h-0 flex-1 space-y-1.5 overflow-y-auto px-3 py-2 text-[13px] leading-snug"
      role="log"
      aria-label="Closed-loop order and event transcript"
    >
      {rows.length === 0 && <p className="text-white/40">No orders yet. Hold Space to talk, or type an order below.</p>}
      {rows.map((e) => (
        <div key={e.seq} className={e.kind === "callout" ? "-mx-1 rounded bg-red-900/40 px-1 py-0.5" : ""}>
          <div className="flex items-baseline gap-2 text-[11px]">
            <span className="min-w-0 truncate font-semibold" style={{ color: actorColor(e) }} title={e.actor.name}>
              {castDisplayName(e.actor, cast)}
            </span>
            <span className="shrink-0 text-[10px] tracking-wide text-white/45">
              {e.kind === "speech" && e.channel === "team" ? "TEAM VOICE" : KIND_LABEL[e.kind]}
              {e.channel === "voice" && e.kind === "order" ? " 🎙" : ""}
            </span>
            <span className="ml-auto shrink-0 font-mono text-white/40">{mmss(e.sim_time_s)}</span>
          </div>
          <div className={`break-words ${KIND_STYLE[e.kind]}`}>
            {e.to ? <span className="mr-1 font-normal text-white/50">→ {e.to.name}:</span> : null}
            {spokenText(e)}
          </div>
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
      className="min-w-0 flex-1 rounded bg-zinc-800 px-2 py-1 text-xs"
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

const OPEN_KEY = "mcs.teamPanelOpen";
/** Below this width the panel slides over the page instead of reserving space beside it. */
const DOCK_MIN_PX = 1024;
/** Kinds worth an unread count and a preview while the panel is hidden. */
const NOTIFY_KINDS = new Set(["readback", "clarify", "callout", "result", "speech", "team_order", "team_status", "team_callout", "chat"]);

/** Panel shown or hidden (remembered per browser), and the page space reserved for it. */
function usePanelOpen() {
  const [open, setOpen] = useState(true);
  useLayoutEffect(() => {
    let saved: string | null = null;
    try {
      saved = localStorage.getItem(OPEN_KEY);
    } catch {}
    setOpen(window.innerWidth >= DOCK_MIN_PX && saved !== "0");
  }, []);
  useLayoutEffect(() => {
    document.documentElement.dataset.comms = open ? "open" : "rail";
    return () => {
      delete document.documentElement.dataset.comms;
    };
  }, [open]);
  const change = (next: boolean) => {
    setOpen(next);
    try {
      if (window.innerWidth >= DOCK_MIN_PX) localStorage.setItem(OPEN_KEY, next ? "1" : "0");
    } catch {}
  };
  return [open, change] as const;
}

/** While the panel is hidden: how many lines came in, and the newest one for a few seconds. */
function useUnread(open: boolean) {
  const timeline = useSimStore((s) => s.timeline);
  const myId = useSimStore((s) => s.myMemberId);
  const me = useSimStore((s) => s.members.find((m) => m.member_id === myId)?.name);
  const lastSeq = timeline.length ? timeline[timeline.length - 1].seq : 0;
  const [readTo, setReadTo] = useState(0);
  useEffect(() => {
    // reading it now, or the case restarted and the sequence starts over
    if (open || lastSeq < readTo) setReadTo(open ? lastSeq : 0);
  }, [open, lastSeq, readTo]);
  const fresh = open ? [] : timeline.filter((e) => e.seq > readTo && NOTIFY_KINDS.has(e.kind) && !(e.actor.kind === "human" && e.actor.name === me));
  const newest = fresh.length ? fresh[fresh.length - 1] : null;
  const newestSeq = newest?.seq ?? null;
  const [hiddenSeq, setHiddenSeq] = useState<number | null>(null);
  useEffect(() => {
    if (newestSeq === null) return;
    const t = setTimeout(() => setHiddenSeq(newestSeq), 9000);
    return () => clearTimeout(t);
  }, [newestSeq]);
  return { count: fresh.length, preview: newest && newest.seq !== hiddenSeq ? newest : null };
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
  const { roles, toggle } = useAiRoles(roomId);
  const cast = useSimStore((s) => s.cast);
  const [open, setOpen] = usePanelOpen();
  const { count: unread, preview } = useUnread(open);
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

  const talkButton = (compact: boolean) => (
    <button
      onPointerDown={(e) => {
        e.currentTarget.setPointerCapture(e.pointerId);
        link.pttDown();
      }}
      onPointerUp={link.pttUp}
      onPointerCancel={link.pttUp}
      disabled={!connected}
      className={`touch-none select-none font-bold transition ${compact ? "grid h-11 w-11 place-items-center rounded-full text-lg" : "flex-1 rounded-full px-3 py-2 text-sm"} ${
        link.transmitting ? "bg-red-600 text-white ring-4 ring-red-500/40" : "bg-zinc-700 text-white/90 hover:bg-zinc-600"
      } disabled:opacity-40`}
      aria-pressed={link.transmitting}
      aria-label={compact ? "Hold to talk" : undefined}
      title="Hold to talk (or hold the Space bar)"
    >
      {compact ? "🎙" : link.transmitting ? "● Transmitting" : "Hold SPACE to talk"}
    </button>
  );

  const status = (
    <>
      {link.interim && <p className="text-white/60">🎙 {link.interim}</p>}
      {err && <p className="text-red-400">Order not delivered: {err}</p>}
    </>
  );

  if (!open) {
    return (
      <>
        <TeamAlerts />
        <aside
          aria-label="Team panel (hidden)"
          className="fixed bottom-4 right-3 z-40 flex flex-col-reverse items-center gap-3 rounded-full border border-white/20 bg-zinc-950 p-2 text-white shadow-2xl lg:inset-y-0 lg:right-0 lg:w-[var(--comms-w)] lg:flex-col lg:rounded-none lg:border-y-0 lg:border-r-0 lg:px-0 lg:py-3 lg:shadow-none"
        >
          <button
            onClick={() => setOpen(true)}
            aria-expanded={false}
            aria-label={`Show team panel${unread ? `, ${unread} new` : ""}`}
            title="Show the team chat and transcript"
            className="relative grid h-11 w-11 place-items-center rounded-full bg-sky-700 text-lg hover:bg-sky-600"
          >
            💬
            {unread > 0 && (
              <span className="absolute -right-1 -top-1 min-w-5 rounded-full bg-red-600 px-1 text-center text-[11px] font-bold leading-5">{unread > 99 ? "99+" : unread}</span>
            )}
          </button>
          {talkButton(true)}
          <CalloutMenu compact />
          <div className="hidden flex-col items-center gap-2 pt-1 lg:flex" aria-label="AI team">
            {AI.map((a) => (
              <span
                key={a.role}
                title={`${cast?.members[a.role]?.name ?? a.label}: ${roles[a.role] ? "AI covering" : "staffed by a person"}`}
                className={`rounded px-1 text-[11px] font-semibold ${link.speaking[a.role] ? "animate-pulse bg-white/20" : ""} ${roles[a.role] ? "" : "opacity-40"}`}
                style={{ color: a.color }}
              >
                {a.short === "Perfusion" ? "Perf" : a.short}
              </span>
            ))}
          </div>
        </aside>
        {(preview || link.interim || err) && (
          <div
            role="status"
            className="fixed bottom-4 right-20 z-40 max-w-[min(24rem,calc(100vw-6rem))] rounded-lg border border-white/20 bg-zinc-900 px-3 py-2 text-sm text-white shadow-xl"
          >
            {status}
            {preview && (
              <button onClick={() => setOpen(true)} className="block w-full text-left" title="Open the team panel">
                <span className="font-semibold" style={{ color: actorColor(preview) }}>
                  {castDisplayName(preview.actor, cast)}:
                </span>{" "}
                <span className={KIND_STYLE[preview.kind]}>{spokenText(preview)}</span>
              </button>
            )}
          </div>
        )}
      </>
    );
  }

  return (
    <>
      <TeamAlerts />
      <aside
        aria-label="Team panel"
        className="fixed inset-y-0 right-0 z-40 flex w-full max-w-[400px] flex-col border-l border-white/20 bg-zinc-950 text-white shadow-2xl lg:w-[var(--comms-w)] lg:max-w-none lg:shadow-none"
      >
        <header className="flex items-center gap-1.5 border-b border-white/10 px-3 py-2">
          <h2 className="text-sm font-semibold">Team</h2>
          <span
            className={`ml-auto rounded px-1.5 py-1 text-[11px] font-semibold ${link.mode === "livekit" ? "bg-emerald-700" : "bg-zinc-800"}`}
            title={link.note ?? ""}
          >
            {link.mode === "livekit" ? "LiveKit voice" : link.mode === "offline" ? "Offline voice" : "Voice…"}
          </span>
          {link.mode === "offline" && (
            <button onClick={() => link.setTtsOn(!link.ttsOn)} className="rounded bg-zinc-800 px-1.5 py-1 text-[11px] hover:bg-zinc-700" aria-pressed={link.ttsOn}>
              AI speech {link.ttsOn ? "on" : "off"}
            </button>
          )}
          <button
            onClick={() => setOpen(false)}
            aria-expanded
            aria-label="Hide team panel"
            title="Hide the panel to give the monitor and consoles the full width"
            className="rounded bg-zinc-800 px-2 py-1 text-[11px] font-semibold hover:bg-zinc-700"
          >
            Hide ▸
          </button>
        </header>

        <div className="space-y-1.5 border-b border-white/10 px-3 py-2">
          <div className="flex items-center gap-1.5">
            <select
              value={me.role}
              onChange={(e) => setMe(me.name === ROLE_LABEL[me.role as keyof typeof ROLE_LABEL] ? "" : me.name, e.target.value as Exclude<HumanRole, "instructor">)}
              className="min-w-0 flex-1 rounded bg-zinc-800 px-2 py-1 text-xs"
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
              className="min-w-0 flex-1 rounded bg-zinc-800 px-2 py-1 text-xs"
              aria-label="My name"
              placeholder="Name"
            />
          </div>
          <div className="max-h-20 overflow-y-auto">
            <TeamRoster />
          </div>
          {link.mode === "offline" && teammates.length > 0 && (
            <p className="text-[11px] text-white/45" title="Browser-to-browser team voice">
              Team voice: {teamAudio.connected}/{teammates.length} linked{teamAudio.micError ? ` · ${teamAudio.micError}` : ""}
            </p>
          )}
          <ul className="space-y-0.5" aria-label="AI team">
            {AI.map((a) => (
              <li
                key={a.role}
                className={`flex items-center gap-2 rounded px-1 py-0.5 ${link.speaking[a.role] ? "bg-white/10" : ""} ${roles[a.role] ? "" : "opacity-50"}`}
              >
                <span className="min-w-0 flex-1 truncate text-xs font-semibold" style={{ color: a.color }} title={a.label}>
                  {cast?.members[a.role] ? `${cast.members[a.role].name} · ${a.short} (AI)` : a.label}
                </span>
                <SpeechVisualizer role={a.role} color={a.color} levels={link.levels} />
                <button
                  onClick={() => toggle(a.role)}
                  className="shrink-0 text-[11px] text-white/50 hover:text-white"
                  title={roles[a.role] ? "AI is covering. Switch off when a person staffs this role" : "Staffed by a person. Switch the AI back on"}
                >
                  {roles[a.role] ? "covering ✓" : "off (person)"}
                </button>
              </li>
            ))}
          </ul>
        </div>

        <div className="flex items-center justify-between px-3 pt-1.5 text-[11px] text-white/50" title="Sim time · logged for the debrief">
          <span>Closed-loop transcript</span>
          <label className="flex items-center gap-1">
            <input type="checkbox" checked={showScenario} onChange={(e) => setShowScenario(e.target.checked)} />
            instructor events
          </label>
        </div>
        <Transcript showScenario={showScenario} />

        <div className="space-y-2 border-t border-white/10 px-3 py-2">
          {(link.interim || err) && <div className="text-sm">{status}</div>}
          <form onSubmit={submit} className="space-y-1.5 rounded-md border border-sky-500/40 bg-sky-950/30 p-1.5">
            <div className="flex items-center gap-1.5">
              <select value={sendTo} onChange={(e) => setSendTo(e.target.value)} className="min-w-0 flex-1 rounded bg-zinc-800 px-2 py-1 text-xs" aria-label="Send to">
                <option value="ai">To: AI team</option>
                <option value="chat">To: team chat (everyone)</option>
                {teammates.map((m) => (
                  <option key={m.member_id} value={m.member_id}>
                    To: {memberLabel(m)}
                  </option>
                ))}
              </select>
              {toMember && (
                <div className="flex shrink-0 overflow-hidden rounded border border-white/20 text-xs" role="group" aria-label="Order or message">
                  <button type="button" onClick={() => setAsOrder(true)} aria-pressed={asOrder} className={`px-2 py-1 ${asOrder ? "bg-amber-600 font-bold" : "bg-zinc-800"}`}>
                    Order
                  </button>
                  <button type="button" onClick={() => setAsOrder(false)} aria-pressed={!asOrder} className={`px-2 py-1 ${!asOrder ? "bg-sky-700 font-bold" : "bg-zinc-800"}`}>
                    Message
                  </button>
                </div>
              )}
            </div>
            <div className="flex items-end gap-1.5">
              <textarea
                value={draft}
                onChange={(e) => setDraft(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key !== "Enter" || e.shiftKey || e.nativeEvent.isComposing) return;
                  e.preventDefault();
                  if (!sending) e.currentTarget.form?.requestSubmit();
                }}
                rows={2}
                placeholder={
                  sendTo === "chat"
                    ? "Message the whole team"
                    : toMember
                      ? asOrder
                        ? `Order for ${toMember.name}, e.g. "microaxial pump to P6"`
                        : `Message ${toMember.name}`
                      : `Type here, e.g. "norepi to 0.1" or "${cast?.members.ai_perfusionist?.first_name ?? "perfusion"}, how's the circuit?"`
                }
                className="min-w-0 flex-1 resize-none rounded bg-zinc-800 px-2 py-1.5 text-sm placeholder:text-white/40 focus:outline focus:outline-2 focus:outline-sky-400"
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
            </div>
          </form>
          <div className="flex items-center gap-2">
            {talkButton(false)}
            <CalloutMenu />
          </div>
          <div className="flex items-center gap-2">
            <VoiceTargetSelect />
            <label className="flex shrink-0 items-center gap-1.5 text-xs">
              <input type="checkbox" checked={link.openMic} onChange={(e) => link.setOpenMic(e.target.checked)} disabled={!connected} />
              Open mic
            </label>
          </div>
        </div>
      </aside>
    </>
  );
}
