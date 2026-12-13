"use client";

import { useState, type ReactNode } from "react";
import { BOARDS, BOARDS_NEED_DOB, BOARDS_NEED_ID, PROFESSIONS, type Learner, type LearnerIn, type Profession } from "@/lib/cme";

export function Card({ title, children, right }: { title?: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="rounded-2xl border border-white/10 bg-white/[0.03] p-5">
      {(title || right) && (
        <div className="mb-3 flex items-center justify-between gap-3">
          {title && <h2 className="text-lg font-semibold tracking-tight text-white">{title}</h2>}
          {right}
        </div>
      )}
      {children}
    </section>
  );
}

export function Label({ children }: { children: ReactNode }) {
  return <h3 className="mb-1 text-xs font-semibold uppercase tracking-wider text-sky-300/80">{children}</h3>;
}

export function Bullets({ items }: { items: string[] }) {
  return (
    <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed text-white/85">
      {items.map((x) => (
        <li key={x}>{x}</li>
      ))}
    </ul>
  );
}

export function Notice({ tone = "sky", children }: { tone?: "sky" | "amber" | "emerald" | "red"; children: ReactNode }) {
  const c = {
    sky: "border-sky-400/30 bg-sky-400/10 text-sky-50",
    amber: "border-amber-300/30 bg-amber-400/10 text-amber-50",
    emerald: "border-emerald-300/30 bg-emerald-400/10 text-emerald-50",
    red: "border-red-400/40 bg-red-500/10 text-red-100",
  }[tone];
  return <div className={`rounded-xl border p-4 text-sm leading-relaxed ${c}`}>{children}</div>;
}

export const btn =
  "rounded-lg bg-sky-500 px-4 py-2 text-sm font-semibold text-slate-950 hover:bg-sky-400 disabled:cursor-not-allowed disabled:opacity-40";
export const btnGhost = "rounded-lg border border-white/20 px-3 py-1.5 text-sm text-white/80 hover:bg-white/10 disabled:opacity-40";
export const input =
  "w-full rounded-lg border border-white/15 bg-black/30 px-3 py-2 text-sm text-white placeholder:text-white/30 focus:border-sky-400 focus:outline-none";

function Field({ label, children, hint }: { label: string; children: ReactNode; hint?: string }) {
  return (
    <label className="block text-sm">
      <span className="mb-1 block text-white/70">{label}</span>
      {children}
      {hint && <span className="mt-1 block text-xs text-white/40">{hint}</span>}
    </label>
  );
}

const EMPTY: LearnerIn = {
  first_name: "",
  last_name: "",
  email: "",
  profession: "physician",
  degree: "",
  specialty: "",
  npi: "",
  moc_boards: [],
  board_ids: {},
  dob_month_day: "",
  moc_consent: false,
};

/** Learner profile: name as it should appear on certificates, profession (decides credit types), MOC details. */
export function LearnerForm({
  initial,
  mocBoards,
  onSave,
  onCancel,
}: {
  initial?: Learner | null;
  mocBoards: string[];
  onSave: (b: LearnerIn) => Promise<void>;
  onCancel?: () => void;
}) {
  const [f, setF] = useState<LearnerIn>(() => {
    if (!initial) return EMPTY;
    const { learner_id: _id, created_at: _c, ...rest } = initial;
    return rest;
  });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const set = <K extends keyof LearnerIn>(k: K, v: LearnerIn[K]) => setF((x) => ({ ...x, [k]: v }));
  const boards = mocBoards.length ? mocBoards : [...BOARDS];
  const physician = f.profession === "physician" || f.profession === "resident_fellow";
  const needDob = f.moc_boards.some((b) => BOARDS_NEED_DOB.has(b));

  const submit = async () => {
    setBusy(true);
    setErr(null);
    try {
      await onSave(physician ? f : { ...f, moc_boards: [], board_ids: {}, moc_consent: false });
    } catch (e) {
      setErr((e as Error).message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="First name (as on your certificate)">
          <input className={input} value={f.first_name} onChange={(e) => set("first_name", e.target.value)} />
        </Field>
        <Field label="Last name">
          <input className={input} value={f.last_name} onChange={(e) => set("last_name", e.target.value)} />
        </Field>
        <Field label="Email">
          <input className={input} type="email" value={f.email} onChange={(e) => set("email", e.target.value)} />
        </Field>
        <Field label="Profession" hint="Decides which credit types you can claim.">
          <select className={input} value={f.profession} onChange={(e) => set("profession", e.target.value as Profession)}>
            {PROFESSIONS.map((p) => (
              <option key={p.value} value={p.value}>
                {p.label}
              </option>
            ))}
          </select>
        </Field>
        <Field label="Degree / credentials" hint="MD, DO, PA-C, APRN, RN, CCP, RRT…">
          <input className={input} value={f.degree} onChange={(e) => set("degree", e.target.value)} />
        </Field>
        <Field label="Specialty (optional)">
          <input className={input} value={f.specialty} onChange={(e) => set("specialty", e.target.value)} />
        </Field>
        <Field label="NPI (optional)">
          <input className={input} inputMode="numeric" maxLength={10} value={f.npi} onChange={(e) => set("npi", e.target.value.replace(/\D/g, ""))} />
        </Field>
      </div>

      {physician && (
        <div className="rounded-xl border border-white/10 p-4">
          <Label>Maintenance of Certification (optional)</Label>
          <p className="mb-3 text-sm text-white/60">
            Pick the boards you want completions reported to. MOC is offered only once the accredited provider has registered the activity.
          </p>
          <div className="flex flex-wrap gap-2">
            {boards.map((b) => {
              const on = f.moc_boards.includes(b);
              return (
                <button
                  key={b}
                  type="button"
                  aria-pressed={on}
                  onClick={() => set("moc_boards", on ? f.moc_boards.filter((x) => x !== b) : [...f.moc_boards, b])}
                  className={`rounded-full border px-3 py-1 text-xs ${on ? "border-sky-300 bg-sky-400/20 text-sky-100" : "border-white/15 text-white/70 hover:border-white/35"}`}
                >
                  {b}
                </button>
              );
            })}
          </div>
          {f.moc_boards.length > 0 && (
            <div className="mt-3 grid gap-3 sm:grid-cols-2">
              {f.moc_boards
                .filter((b) => BOARDS_NEED_ID.has(b))
                .map((b) => (
                  <Field key={b} label={`${b} ID`}>
                    <input className={input} value={f.board_ids[b] ?? ""} onChange={(e) => set("board_ids", { ...f.board_ids, [b]: e.target.value })} />
                  </Field>
                ))}
              {needDob && (
                <Field label="Birth month and day (MM-DD, no year)" hint="Needed by ABIM, ABPMR, ABS and ABTS to match your record.">
                  <input className={input} placeholder="04-21" value={f.dob_month_day} onChange={(e) => set("dob_month_day", e.target.value)} />
                </Field>
              )}
              <label className="flex items-start gap-2 text-sm text-white/80 sm:col-span-2">
                <input type="checkbox" className="mt-1" checked={f.moc_consent} onChange={(e) => set("moc_consent", e.target.checked)} />
                I consent to my completion data being shared with ACCME and the boards I selected for MOC credit.
              </label>
            </div>
          )}
        </div>
      )}

      {err && <p className="text-sm text-red-300">{err}</p>}
      <div className="flex gap-2">
        <button className={btn} disabled={busy || !f.first_name || !f.last_name || !f.email} onClick={submit}>
          {busy ? "Saving…" : initial ? "Save profile" : "Create learner profile"}
        </button>
        {onCancel && (
          <button className={btnGhost} onClick={onCancel}>
            Cancel
          </button>
        )}
      </div>
    </div>
  );
}
