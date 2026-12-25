"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import { CaseBriefingModal } from "@/components/CaseBriefing";
import type { ScenarioSummary } from "@/components/ScenarioPicker";
import { CASE_LEVELS, DEVICE_FAMILIES, caseKind, levelInfo, splitDrillTitle, type CaseKind, type CaseLevel } from "@/lib/caseKinds";

/** A new room per launch: rooms keep the scenario they were created with. */
function startHref(id: string): string {
  const room = `${id.replace(/_/g, "-")}-${Math.random().toString(36).slice(2, 6)}`;
  return `/?room=${room}&scenario=${id}`;
}

function StartLink({ id }: { id: string }) {
  return (
    <a
      href={`/?room=${id.replace(/_/g, "-")}&scenario=${id}`}
      onClick={(e) => {
        // Room id generated on click (not during render), so server and client markup match.
        e.preventDefault();
        window.location.href = startHref(id);
      }}
      className="rounded-lg border border-sky-400/60 bg-sky-950/60 px-4 py-1.5 text-sm font-semibold text-sky-100 hover:bg-sky-900/70"
    >
      Start
    </a>
  );
}

type View = "level" | "device";
type Filters = { level: CaseLevel | "all"; device: string; topic: string; format: CaseKind | "all"; q: string };
const NO_FILTERS: Filters = { level: "all", device: "", topic: "", format: "all", q: "" };

/** Plain-language heading for each device family in the "By device" view. */
const DEVICE_BLURB: Record<string, string> = {
  "VA-ECMO": "Peripheral and central VA-ECMO: LV distension and venting, Harlequin, weaning, post-cardiotomy.",
  "VV-ECMO": "Oxygenation and CO2 limits, recirculation, drainage, oxygenator failure and the oxygen math.",
  "Microaxial pump": "Percutaneous, surgical and right-sided microaxial pumps: suction, purge, LV unloading on VA-ECMO and right-sided support.",
  IABP: "Balloon timing, helium leak and when a balloon helps or harms.",
  "Durable LVAD": "Durable LVAD: low flow, suction, pump thrombosis and RV failure.",
  "Temporary VAD / BiVAD": "Temporary centrifugal RVAD, LVAD and BiVAD, including oxy-RVAD strategies.",
  "LA-FA VAD": "Percutaneous left atrial-to-femoral artery pump.",
};
const TIERS = CASE_LEVELS.filter((l) => l.level !== "start");

const lvl = (s: ScenarioSummary): CaseLevel => s.level ?? (caseKind(s.id) === "sandbox" ? "start" : "advanced");
const fmt = (s: ScenarioSummary): CaseKind => s.case_format ?? caseKind(s.id);

/** Drills first (by drill number), then numbered masterclass cases, then other evolving scenarios by title. */
function order(a: ScenarioSummary, b: ScenarioSummary): number {
  const ta = splitDrillTitle(a.title);
  const tb = splitDrillTitle(b.title);
  const rank = (s: ScenarioSummary, t: ReturnType<typeof splitDrillTitle>) => (fmt(s) === "drill" ? 0 : t.series === "Masterclass" ? 1 : 2);
  return rank(a, ta) - rank(b, tb) || (ta.number ?? 0) - (tb.number ?? 0) || ta.title.localeCompare(tb.title);
}

function matches(s: ScenarioSummary, f: Filters, skip?: keyof Filters): boolean {
  if (skip !== "level" && f.level !== "all" && lvl(s) !== f.level) return false;
  if (skip !== "device" && f.device && !(s.device_families ?? []).includes(f.device)) return false;
  if (skip !== "topic" && f.topic && !(s.topics ?? []).includes(f.topic)) return false;
  if (skip !== "format" && f.format !== "all" && fmt(s) !== f.format) return false;
  if (f.q) {
    const hay = [s.title, s.case_summary?.one_liner, ...(s.devices ?? []), ...(s.topics ?? [])].join(" ").toLowerCase();
    if (!f.q.toLowerCase().split(/\s+/).filter(Boolean).every((w) => hay.includes(w))) return false;
  }
  return true;
}

function Chip({ on, onClick, children, count }: { on: boolean; onClick: () => void; children: React.ReactNode; count?: number }) {
  return (
    <button
      onClick={onClick}
      aria-pressed={on}
      disabled={count === 0 && !on}
      className={`rounded-full border px-3 py-1 text-xs transition-colors disabled:cursor-not-allowed disabled:opacity-35 ${
        on ? "border-sky-300 bg-sky-400/20 text-sky-100" : "border-white/15 text-white/70 hover:border-white/35 hover:text-white"
      }`}
    >
      {children}
      {count !== undefined && <span className="ml-1.5 text-white/45">{count}</span>}
    </button>
  );
}

function CaseCard({ s, onSummary, showLevel }: { s: ScenarioSummary; onSummary: () => void; showLevel: boolean }) {
  const t = splitDrillTitle(s.title);
  const info = levelInfo(lvl(s));
  const kind = fmt(s);
  const tag = t.series ? `${t.series} ${t.number}` : kind === "drill" ? "Quick drill" : kind === "sandbox" ? "Sandbox" : "Evolving scenario";
  const meta = [kind === "drill" && t.series ? "Quick drill" : null, s.estimated_duration_min ? `${s.estimated_duration_min} min` : null, s.devices?.length ? s.devices.join(", ") : null]
    .filter(Boolean)
    .join(" · ");
  return (
    <li className="flex flex-col rounded-xl border border-white/15 bg-zinc-900/80 p-4">
      <div className="mb-1.5 flex flex-wrap items-center gap-1.5">
        {showLevel && <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${info.pill}`}>{info.label}</span>}
        <span className="text-[11px] font-semibold uppercase tracking-wider text-amber-200/80">{tag}</span>
      </div>
      <span className="font-semibold">{t.title}</span>
      {meta && <span className="mt-1 text-xs text-white/55">{meta}</span>}
      {s.case_summary && <p className="mt-2 flex-1 text-sm text-white/80">{s.case_summary.one_liner}</p>}
      {!!s.topics?.length && (
        <div className="mt-2 flex flex-wrap gap-1">
          {s.topics.map((tp) => (
            <span key={tp} className="rounded border border-white/10 bg-white/[0.04] px-1.5 py-0.5 text-[11px] text-white/55">
              {tp}
            </span>
          ))}
        </div>
      )}
      <div className="mt-3 flex items-center gap-2">
        <StartLink id={s.id} />
        {s.case_summary && (
          <button onClick={onSummary} className="whitespace-nowrap rounded-lg border border-white/25 px-3 py-1.5 text-sm text-white/85 hover:bg-white/10">
            Case summary
          </button>
        )}
        {kind !== "sandbox" && (
          <a
            href={`/cme/MCS-${s.id}`}
            title="CME activity: disclosures, pre-test, this case, post-test, evaluation and certificate"
            className="ml-auto whitespace-nowrap rounded-lg border border-emerald-400/40 px-3 py-1.5 text-sm text-emerald-200 hover:bg-emerald-950/50"
          >
            Pre/post-test
          </a>
        )}
      </div>
    </li>
  );
}

/**
 * The case library: grouped by training level (who the case is for), filtered by device, topic,
 * format and free text. Filters live in the URL so a faculty member can share a filtered list.
 */
export default function MainMenu({ scenarios }: { scenarios: ScenarioSummary[] }) {
  const items = scenarios.length ? scenarios : [{ id: "ecpella_shock", title: "VA-ECMO + microaxial pump cardiogenic shock" } as ScenarioSummary];
  const [open, setOpen] = useState<ScenarioSummary | null>(null);
  const [f, setF] = useState<Filters>(NO_FILTERS);
  const [view, setView] = useState<View>("level");

  // Read filters from the URL after mount (keeps server and client markup identical), write them back on change.
  const loaded = useRef(false);
  useEffect(() => {
    if (loaded.current) return; // dev strict mode runs effects twice; read the URL only once
    loaded.current = true;
    const p = new URLSearchParams(window.location.search);
    const level = p.get("level") as Filters["level"] | null;
    const format = p.get("format") as Filters["format"] | null;
    setF({
      level: level && CASE_LEVELS.some((l) => l.level === level) ? level : "all",
      device: p.get("device") ?? "",
      topic: p.get("topic") ?? "",
      format: format === "drill" || format === "scenario" ? format : "all",
      q: p.get("q") ?? "",
    });
    if (p.get("view") === "device") setView("device");
  }, []);
  useEffect(() => {
    const p = new URLSearchParams();
    if (view === "device") p.set("view", "device");
    if (f.level !== "all") p.set("level", f.level);
    if (f.device) p.set("device", f.device);
    if (f.topic) p.set("topic", f.topic);
    if (f.format !== "all") p.set("format", f.format);
    if (f.q) p.set("q", f.q);
    const qs = p.toString();
    window.history.replaceState(null, "", qs ? `?${qs}` : window.location.pathname);
  }, [f, view]);

  const set = (patch: Partial<Filters>) => setF((cur) => ({ ...cur, ...patch }));
  const filtered = items.filter((s) => matches(s, f)).sort(order);
  const sandbox = items.filter((s) => lvl(s) === "start");
  const topics = useMemo(() => Array.from(new Set(items.flatMap((s) => s.topics ?? []))).filter((t) => t !== "Orientation").sort(), [items]);
  /** Cases that would show if this one filter value were picked (other filters kept). */
  const count = (patch: Partial<Filters>) => items.filter((s) => lvl(s) !== "start" && matches(s, { ...f, ...patch })).length;
  const anyFilter = f.device || f.topic || f.format !== "all" || f.q || f.level !== "all";
  const tierCount = items.filter((s) => lvl(s) !== "start").length;

  return (
    <div className="mx-auto mt-10 max-w-6xl">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-sky-300/80">Main menu</p>
      <h1 className="mt-2 text-3xl font-semibold tracking-tight">Case library</h1>
      <p className="mt-2 max-w-3xl text-sm text-white/60">
        {tierCount} cases in four levels plus a sandbox, from a first look at a console to attending-level device strategy. Pick the level that fits your learners,
        then narrow by device or topic. Starting a case opens a new room; share its link so up to eight people can join. See{" "}
        <a href="/guide#kinds" className="text-sky-300 hover:underline">How to use</a> for how levels and formats work, or <a href="/devices" className="text-sky-300 hover:underline">Device physiology</a> to review a device first. Virtual patients only.
      </p>

      {sandbox.length > 0 && (
        <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-xl border border-white/15 bg-white/[0.03] px-4 py-3">
          <span className="rounded-full border border-white/25 bg-white/10 px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-white/80">Start here</span>
          <p className="min-w-[16rem] flex-1 text-sm text-white/70">
            New to the lab? Open the <strong className="text-white">sandbox</strong>: {levelInfo("start").blurb.charAt(0).toLowerCase() + levelInfo("start").blurb.slice(1)}
          </p>
          <StartLink id={sandbox[0].id} />
        </div>
      )}

      {/* Level tiles: the main way in. */}
      <div className="mt-6 grid gap-3 sm:grid-cols-2 lg:grid-cols-4" role="group" aria-label="Training level">
        {TIERS.map((t) => {
          const on = f.level === t.level;
          const n = items.filter((s) => lvl(s) === t.level && matches(s, f, "level")).length;
          return (
            <button
              key={t.level}
              onClick={() => set({ level: on ? "all" : t.level })}
              aria-pressed={on}
              className={`flex flex-col rounded-xl border p-4 text-left transition-colors ${on ? `${t.accent} bg-white/[0.07] ring-1 ring-white/20` : "border-white/10 bg-zinc-900/60 hover:border-white/30"}`}
            >
              <span className="flex items-center justify-between gap-2">
                <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${t.pill}`}>{t.label}</span>
                <span className="text-sm font-semibold text-white/70">{n}</span>
              </span>
              <span className="mt-2 text-sm font-semibold text-white">{t.audience}</span>
              <span className="mt-1 text-xs leading-relaxed text-white/55">{t.blurb}</span>
            </button>
          );
        })}
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-3">
        <span className="text-[11px] font-semibold uppercase tracking-wider text-white/45">Browse</span>
        <div role="tablist" aria-label="Browse cases" className="inline-flex rounded-lg border border-white/15 p-0.5">
          {(["level", "device"] as View[]).map((v) => (
            <button
              key={v}
              role="tab"
              aria-selected={view === v}
              onClick={() => setView(v)}
              className={`rounded-md px-3 py-1 text-sm ${view === v ? "bg-sky-400/20 font-semibold text-sky-100" : "text-white/65 hover:text-white"}`}
            >
              {v === "level" ? "By level" : "By device"}
            </button>
          ))}
        </div>
        <span className="text-xs text-white/45">
          {view === "level" ? "Cases grouped by who they are written for." : "Cases grouped by device. A case with two devices appears under both."}
        </span>
      </div>

      {/* Secondary filters. */}
      <div className="sticky top-0 z-10 -mx-2 mt-5 space-y-3 rounded-xl border border-white/10 bg-zinc-950/90 px-3 py-3 backdrop-blur">
        <div className="flex flex-wrap items-center gap-2">
          <span className="w-16 text-[11px] font-semibold uppercase tracking-wider text-white/45">Device</span>
          <Chip on={!f.device} onClick={() => set({ device: "" })}>All</Chip>
          {DEVICE_FAMILIES.map((d) => (
            <Chip key={d} on={f.device === d} onClick={() => set({ device: f.device === d ? "" : d })} count={count({ device: d })}>
              {d}
            </Chip>
          ))}
        </div>
        <div className="flex flex-wrap items-center gap-2">
          <span className="w-16 text-[11px] font-semibold uppercase tracking-wider text-white/45">Format</span>
          <Chip on={f.format === "all"} onClick={() => set({ format: "all" })}>All</Chip>
          <Chip on={f.format === "drill"} onClick={() => set({ format: f.format === "drill" ? "all" : "drill" })} count={count({ format: "drill" })}>
            Quick drills (start mid-crisis)
          </Chip>
          <Chip on={f.format === "scenario"} onClick={() => set({ format: f.format === "scenario" ? "all" : "scenario" })} count={count({ format: "scenario" })}>
            Evolving scenarios
          </Chip>
          <span className="ml-auto flex flex-wrap items-center gap-2">
            <select
              value={f.topic}
              onChange={(e) => set({ topic: e.target.value })}
              aria-label="Topic"
              className="rounded-lg border border-white/15 bg-zinc-900 px-2 py-1 text-xs text-white/85"
            >
              <option value="">All topics</option>
              {topics.map((t) => (
                <option key={t} value={t} disabled={count({ topic: t }) === 0}>
                  {t} ({count({ topic: t })})
                </option>
              ))}
            </select>
            <input
              type="search"
              value={f.q}
              onChange={(e) => set({ q: e.target.value })}
              placeholder="Search cases"
              aria-label="Search cases"
              className="w-44 rounded-lg border border-white/15 bg-zinc-900 px-2.5 py-1 text-xs text-white placeholder:text-white/35"
            />
            {anyFilter && (
              <button onClick={() => setF(NO_FILTERS)} className="text-xs text-sky-300 hover:underline">
                Clear filters
              </button>
            )}
          </span>
        </div>
      </div>

      {view === "level" &&
        TIERS.filter((t) => f.level === "all" || f.level === t.level).map((t) => {
          const group = filtered.filter((s) => lvl(s) === t.level);
          if (!group.length) return null;
          return (
            <section key={t.level} aria-labelledby={`level-${t.level}`} className="mt-9">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h2 id={`level-${t.level}`} className="text-xl font-semibold tracking-tight">
                  {t.label}
                </h2>
                <span className={`rounded-full border px-2.5 py-0.5 text-xs ${t.pill}`}>{t.audience}</span>
                <span className="text-xs text-white/45">
                  {group.length} case{group.length === 1 ? "" : "s"}
                </span>
              </div>
              <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {group.map((s) => (
                  <CaseCard key={s.id} s={s} onSummary={() => setOpen(s)} showLevel={false} />
                ))}
              </ul>
            </section>
          );
        })}
      {view === "device" &&
        DEVICE_FAMILIES.filter((d) => !f.device || f.device === d).map((d) => {
          const group = filtered
            .filter((s) => (s.device_families ?? []).includes(d))
            .sort((a, b) => CASE_LEVELS.findIndex((l) => l.level === lvl(a)) - CASE_LEVELS.findIndex((l) => l.level === lvl(b)) || order(a, b));
          if (!group.length) return null;
          return (
            <section key={d} aria-labelledby={`device-${d}`} className="mt-9">
              <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
                <h2 id={`device-${d}`} className="text-xl font-semibold tracking-tight">
                  {d}
                </h2>
                <span className="text-xs text-white/45">
                  {group.length} case{group.length === 1 ? "" : "s"}
                </span>
              </div>
              <p className="mt-1 max-w-3xl text-sm text-white/55">{DEVICE_BLURB[d]}</p>
              <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
                {group.map((s) => (
                  <CaseCard key={s.id} s={s} onSummary={() => setOpen(s)} showLevel />
                ))}
              </ul>
            </section>
          );
        })}
      {view === "device" && !f.device && filtered.some((s) => lvl(s) !== "start" && !(s.device_families ?? []).length) && (
        <section className="mt-9">
          <h2 className="text-xl font-semibold tracking-tight">Supporting skills</h2>
          <p className="mt-1 max-w-3xl text-sm text-white/55">Cases built around a supporting tool rather than an MCS device.</p>
          <ul className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {filtered
              .filter((s) => lvl(s) !== "start" && !(s.device_families ?? []).length)
              .map((s) => (
                <CaseCard key={s.id} s={s} onSummary={() => setOpen(s)} showLevel />
              ))}
          </ul>
        </section>
      )}
      {filtered.filter((s) => lvl(s) !== "start").length === 0 && (
        <div className="mt-10 rounded-xl border border-white/10 p-8 text-center text-sm text-white/60">
          No cases match these filters.{" "}
          <button onClick={() => setF(NO_FILTERS)} className="text-sky-300 hover:underline">
            Clear filters
          </button>
        </div>
      )}
      {open?.case_summary && (
        <CaseBriefingModal scenario={open} summary={open.case_summary} onClose={() => setOpen(null)} actions={<StartLink id={open.id} />} />
      )}
    </div>
  );
}
