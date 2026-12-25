"use client";

import { useEffect, useRef, useState } from "react";
import { ACK_TARGET_S, CALLOUTS, type CalloutCode, type TeamMember, type TeamOrder } from "@/lib/telemetry";
import { roleLabel, useSimStore } from "@/store/useSimStore";

/**
 * Person-to-person team communication in the cockpit (no AI in the loop):
 * - TeamRoster: who is in the room, their role, and who is talking (and to whom).
 * - CalloutMenu: one-tap alerts to the whole team ("MAP below 60", "Suction alarm", ...).
 * - TeamAlerts: floating cards for orders sent to me (Acknowledge / Done / Can't), callouts waiting
 *   for an "On it", and the orders I sent with their status (red when nobody acknowledged in 15 s).
 */

export const ROLE_COLOR: Record<string, string> = {
  attending: "#fbbf24",
  fellow: "#38bdf8",
  resident: "#2dd4bf",
  app: "#c084fc",
  perfusionist: "#22d3ee",
  nurse: "#f472b6",
  instructor: "#a1a1aa",
};

function initials(name: string): string {
  const parts = name.trim().split(/\s+/).filter(Boolean);
  return ((parts[0]?.[0] ?? "?") + (parts.length > 1 ? parts[parts.length - 1][0] : "")).toUpperCase();
}

function mmss(s: number): string {
  const t = Math.max(0, Math.floor(s));
  return `${String(Math.floor(t / 60)).padStart(2, "0")}:${String(t % 60).padStart(2, "0")}`;
}

export function memberLabel(m: TeamMember): string {
  return `${m.name} · ${roleLabel(m.role)}`;
}

/** Short two-tone chime for a new order or callout (silenced by the monitor's alarm mute). */
function chime(urgent: boolean): void {
  if (useSimStore.getState().muted || typeof window === "undefined") return;
  try {
    const ctx = new AudioContext();
    const notes = urgent ? [880, 660, 880] : [660, 880];
    notes.forEach((f, i) => {
      const o = ctx.createOscillator();
      const g = ctx.createGain();
      o.frequency.value = f;
      o.type = "sine";
      g.gain.setValueAtTime(0.0001, ctx.currentTime + i * 0.14);
      g.gain.exponentialRampToValueAtTime(0.15, ctx.currentTime + i * 0.14 + 0.02);
      g.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + i * 0.14 + 0.12);
      o.connect(g).connect(ctx.destination);
      o.start(ctx.currentTime + i * 0.14);
      o.stop(ctx.currentTime + i * 0.14 + 0.13);
    });
    setTimeout(() => void ctx.close(), 1000);
  } catch {}
}

// ------------------------------------------------------------------ roster
export function TeamRoster() {
  const members = useSimStore((s) => s.members);
  const myId = useSimStore((s) => s.myMemberId);
  const byId = Object.fromEntries(members.map((m) => [m.member_id, m]));
  return (
    <div className="flex min-w-0 flex-wrap items-center gap-1.5" role="list" aria-label="Team in this room">
      <span className="mr-1 text-[11px] uppercase tracking-wide text-white/45">Team {members.length}/8</span>
      {members.length === 0 && <span className="text-xs text-white/40">connecting…</span>}
      {members.map((m) => {
        const color = ROLE_COLOR[m.role] ?? "#a1a1aa";
        const target = m.talking ? (m.talk_target === "member" ? `→ ${byId[m.talk_to ?? ""]?.name ?? "?"}` : m.talk_target === "team" ? "→ team" : "→ all") : null;
        return (
          <div
            key={m.member_id}
            role="listitem"
            title={`${memberLabel(m)}${m.member_id === myId ? " (you)" : ""}`}
            className={`flex items-center gap-1.5 rounded-full border py-0.5 pl-0.5 pr-2 text-xs ${
              m.talking ? "border-emerald-400 bg-emerald-900/40" : "border-white/15 bg-white/5"
            }`}
          >
            <span
              className={`grid h-6 w-6 place-items-center rounded-full text-[10px] font-bold text-zinc-950 ${m.talking ? "animate-pulse ring-2 ring-emerald-400" : ""}`}
              style={{ background: color }}
              aria-hidden
            >
              {initials(m.name)}
            </span>
            <span className="max-w-[7rem] truncate font-semibold text-white">{m.name}</span>
            <span style={{ color }}>{roleLabel(m.role)}</span>
            {m.member_id === myId && <span className="text-white/40">(you)</span>}
            {target && <span className="font-semibold text-emerald-300">🎙 {target}</span>}
          </div>
        );
      })}
    </div>
  );
}

// ------------------------------------------------------------------ callouts
/** `compact`: icon only, for the slim rail; the menu then opens beside it instead of above. */
export function CalloutMenu({ compact = false }: { compact?: boolean }) {
  const [open, setOpen] = useState(false);
  const send = useSimStore((s) => s.sendTeam);
  const connected = useSimStore((s) => s.status === "open" && s.myMemberId !== null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (!open) return;
    const close = (e: PointerEvent) => !box.current?.contains(e.target as Node) && setOpen(false);
    window.addEventListener("pointerdown", close);
    return () => window.removeEventListener("pointerdown", close);
  }, [open]);
  return (
    <div ref={box} className="relative">
      <button
        onClick={() => setOpen((o) => !o)}
        disabled={!connected}
        aria-expanded={open}
        aria-label="Callout"
        className={`rounded-full border border-red-400/70 bg-red-950/60 font-bold text-red-100 hover:bg-red-900/70 disabled:opacity-40 ${compact ? "grid h-11 w-11 place-items-center text-lg" : "px-3 py-2 text-sm"}`}
        title="Send a one-tap alert to everyone in the room"
      >
        📣{compact ? "" : " Callout"}
      </button>
      {open && (
        <div className={`absolute z-50 grid w-72 ${compact ? "bottom-0 right-full mr-3 lg:bottom-auto lg:top-0" : "bottom-full right-0 mb-2"} grid-cols-2 gap-1.5 rounded-lg border border-white/20 bg-zinc-900 p-2 shadow-xl`}>
          {(Object.entries(CALLOUTS) as [CalloutCode, string][]).map(([code, label]) => (
            <button
              key={code}
              onClick={() => {
                send({ type: "callout", code });
                setOpen(false);
              }}
              className={`rounded-md px-2 py-2 text-left text-xs font-semibold ${
                code === "cpr" || code === "need_help" ? "bg-red-700 text-white hover:bg-red-600" : "bg-zinc-800 text-white hover:bg-zinc-700"
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

// ------------------------------------------------------------------ floating cards
function IncomingOrder({ o, now }: { o: TeamOrder; now: number }) {
  const send = useSimStore((s) => s.sendTeam);
  const [why, setWhy] = useState<string | null>(null);
  const overdue = o.status === "sent" && now - o.sent_s > ACK_TARGET_S;
  const color = ROLE_COLOR[o.from_actor.role] ?? "#fff";
  const answer = (status: "acknowledged" | "done" | "unable", note?: string) =>
    send({ type: "order_status", order_id: o.order_id, status, note: note ?? null });
  return (
    <div
      role="alert"
      className={`rounded-lg border-2 bg-zinc-900/95 p-3 shadow-xl ${overdue ? "animate-pulse border-red-500" : o.status === "acknowledged" ? "border-sky-500/70" : "border-amber-400"}`}
    >
      <div className="flex items-center justify-between text-[11px] uppercase tracking-wide">
        <span className="font-bold text-amber-300">Order for you</span>
        <span className={overdue ? "font-bold text-red-400" : "text-white/50"}>
          {o.status === "acknowledged" ? "acknowledged · in progress" : `${Math.max(0, Math.round(now - o.sent_s))} s`}
        </span>
      </div>
      <div className="mt-1 text-sm text-white/70">
        <span className="font-semibold" style={{ color }}>
          {o.from_actor.name}
        </span>{" "}
        ({roleLabel(o.from_actor.role)}) · T+{mmss(o.sent_s)}
      </div>
      <div className="mt-1 text-lg font-semibold leading-snug text-white">“{o.text}”</div>
      {why === null ? (
        <div className="mt-2 flex gap-2">
          {o.status === "sent" && (
            <button onClick={() => answer("acknowledged")} className="flex-1 rounded bg-sky-600 px-2 py-1.5 text-sm font-bold text-white hover:bg-sky-500">
              Acknowledge
            </button>
          )}
          <button onClick={() => answer("done")} className="flex-1 rounded bg-emerald-600 px-2 py-1.5 text-sm font-bold text-white hover:bg-emerald-500">
            Done
          </button>
          <button onClick={() => setWhy("")} className="rounded bg-zinc-700 px-2 py-1.5 text-sm font-semibold text-white hover:bg-zinc-600">
            Can&apos;t
          </button>
        </div>
      ) : (
        <form
          className="mt-2 flex gap-2"
          onSubmit={(e) => {
            e.preventDefault();
            answer("unable", why);
          }}
        >
          <input
            autoFocus
            value={why}
            onChange={(e) => setWhy(e.target.value)}
            placeholder="Why? (optional)"
            className="min-w-0 flex-1 rounded bg-zinc-800 px-2 py-1 text-sm text-white"
            aria-label="Reason you can't do this order"
          />
          <button className="rounded bg-red-700 px-2 py-1 text-sm font-semibold text-white">Send</button>
          <button type="button" onClick={() => setWhy(null)} className="text-sm text-white/60">
            ✕
          </button>
        </form>
      )}
    </div>
  );
}

const STATUS_CHIP: Record<TeamOrder["status"], string> = {
  sent: "bg-amber-700 text-amber-50",
  acknowledged: "bg-sky-700 text-sky-50",
  done: "bg-emerald-700 text-emerald-50",
  unable: "bg-zinc-600 text-white",
};
const STATUS_TEXT: Record<TeamOrder["status"], string> = { sent: "waiting", acknowledged: "acknowledged", done: "done", unable: "can't do" };

function SentOrder({ o, now }: { o: TeamOrder; now: number }) {
  const overdue = o.status === "sent" && now - o.sent_s > ACK_TARGET_S;
  return (
    <div className={`flex items-center gap-2 rounded-md border px-2 py-1 text-xs ${overdue ? "border-red-500 bg-red-950/70" : "border-white/15 bg-zinc-900/90"}`}>
      <span className={`rounded px-1.5 py-0.5 font-bold ${overdue ? "bg-red-600 text-white" : STATUS_CHIP[o.status]}`}>
        {overdue ? `no ack ${Math.round(now - o.sent_s)} s` : STATUS_TEXT[o.status]}
      </span>
      <span className="text-white/60">→ {o.to_actor.name}</span>
      <span className="min-w-0 flex-1 truncate text-white" title={o.text + (o.note ? ` (${o.note})` : "")}>
        {o.text}
        {o.note ? <span className="text-white/50"> · {o.note}</span> : null}
      </span>
    </div>
  );
}

export function TeamAlerts() {
  const orders = useSimStore((s) => s.teamOrders);
  const callouts = useSimStore((s) => s.teamCallouts);
  const myId = useSimStore((s) => s.myMemberId);
  const now = useSimStore((s) => s.caseTimeS);
  const send = useSimStore((s) => s.sendTeam);
  const seen = useRef<Set<string> | null>(null);

  // chime for anything new addressed to me (orders) or to everyone (callouts from others)
  useEffect(() => {
    const ids = [
      ...orders.filter((o) => o.to_member === myId).map((o) => o.order_id),
      ...callouts.filter((c) => c.from_member !== myId).map((c) => c.callout_id),
    ];
    if (seen.current === null) {
      seen.current = new Set(ids);
      return;
    }
    const fresh = ids.filter((id) => !seen.current!.has(id));
    fresh.forEach((id) => seen.current!.add(id));
    if (fresh.length) chime(fresh.some((id) => id.startsWith("c")));
  }, [orders, callouts, myId]);

  const mine = orders.filter((o) => o.to_member === myId && (o.status === "sent" || o.status === "acknowledged"));
  const sent = orders.filter((o) => o.from_member === myId && (o.status === "sent" || o.status === "acknowledged" || (o.done_s ?? o.unable_s ?? 0) > now - 20));
  const openCalls = callouts.filter((c) => c.answered_s === null || c.answered_s > now - 8);
  if (!mine.length && !sent.length && !openCalls.length) return null;
  return (
    <div className="fixed right-[calc(var(--comms-w)+1rem)] top-36 z-40 flex w-[22rem] max-w-[calc(100vw-2rem)] flex-col gap-2" aria-label="Team orders and callouts">
      {openCalls.map((c) => {
        const own = c.from_member === myId;
        return (
          <div
            key={c.callout_id}
            role="alert"
            className={`rounded-lg border-2 p-2.5 shadow-xl ${c.answered_s === null ? "border-red-500 bg-red-950/95" : "border-emerald-500/60 bg-emerald-950/90"}`}
          >
            <div className="flex items-center justify-between gap-2">
              <div className="min-w-0">
                <div className="text-[11px] uppercase tracking-wide text-red-200/80">
                  📣 {own ? "Your callout" : `${c.from_actor.name} · ${roleLabel(c.from_actor.role)}`} · T+{mmss(c.sent_s)}
                </div>
                <div className="text-base font-bold text-white">{c.label}</div>
              </div>
              {c.answered_s === null ? (
                own ? (
                  <span className="shrink-0 text-xs text-red-200">waiting {Math.round(now - c.sent_s)} s</span>
                ) : (
                  <button
                    onClick={() => send({ type: "callout_ack", callout_id: c.callout_id })}
                    className="shrink-0 rounded bg-white px-3 py-1.5 text-sm font-bold text-red-800 hover:bg-red-100"
                  >
                    On it
                  </button>
                )
              ) : (
                <span className="shrink-0 text-xs font-semibold text-emerald-200">✓ {c.answered_by?.name} is on it</span>
              )}
            </div>
          </div>
        );
      })}
      {mine.map((o) => (
        <IncomingOrder key={o.order_id} o={o} now={now} />
      ))}
      {sent.length > 0 && (
        <div className="space-y-1 rounded-lg border border-white/10 bg-black/60 p-1.5">
          <div className="px-1 text-[10px] uppercase tracking-wide text-white/45">Orders you sent</div>
          {sent.map((o) => (
            <SentOrder key={o.order_id} o={o} now={now} />
          ))}
        </div>
      )}
    </div>
  );
}
