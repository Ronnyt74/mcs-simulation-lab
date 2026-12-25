import Link from "next/link";
import type { ReactNode } from "react";
import ProductShowcase from "@/components/site/ProductShowcase";
import HeroMcs from "@/components/site/hero/HeroMcs";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";

const DEVICES = [
  { name: "VA & VV-ECMO", text: "Generic centrifugal console with RPM, sweep, FdO2 and circuit pressures. Covers LV distension, recirculation, oxygenator failure and the cannula map." },
  { name: "Microaxial pumps (percutaneous, surgical, right-sided)", text: "P-levels, placement signal, motor current, purge pressure and suction. Includes venting the LV on VA-ECMO and right-sided support." },
  { name: "Intra-aortic balloon pump", text: "Inflation and deflation timing against the arterial waveform, assist ratio and a helium leak." },
  { name: "Durable LVAD", text: "Speed, flow, PI and power. Covers low flow and suction, pump thrombosis, outflow graft twist and the echo-guided ramp study." },
  { name: "Temporary VADs", text: "Centrifugal RVAD and LVAD alone or as a BiVAD, inflow chatter, power failure with hand crank, and an oxygenator in the RVAD circuit. Includes a percutaneous left atrial-to-femoral artery VAD: transseptal cannula migration, LA suction, leg ischaemia and the pump infusate." },
];

const ROLES = [
  { role: "Attending / Fellow", owns: "Leads the case: diagnostics (TEE, labs, Swan), escalation decisions and orders to the team." },
  { role: "Resident", owns: "Works up the patient, reads the monitor and labs, presents to the attending and carries out orders." },
  { role: "APP", owns: "Runs the bedside: drips and fluids, microaxial pump purge, IABP timing and LVAD controller checks." },
  { role: "AI teammates", owns: "An AI perfusionist, bedside nurse and respiratory therapist run the ECMO and VAD consoles, the drips and the ventilator, and answer spoken orders." },
];

const STEPS = [
  { n: "1", title: "Pick a case", text: "Choose a level (Foundations to Masterclass), filter by device, and read the one-line summary." },
  { n: "2", title: "Brief the team", text: "Read the case briefing together. The patient's clock starts only when you press Begin case." },
  { n: "3", title: "Run the crisis", text: "Read the monitor, work the consoles, talk to the AI team. The physiology responds to every change." },
  { n: "4", title: "Debrief", text: "End the drill to get a timeline, a critical-action checklist and coaching tied to published guidance." },
];

function Section({ id, eyebrow, title, children }: { id?: string; eyebrow: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="mx-auto mt-24 max-w-6xl px-5">
      <p className="text-xs font-semibold uppercase tracking-[0.2em] text-sky-300/80">{eyebrow}</p>
      <h2 className="mt-2 max-w-2xl text-3xl font-semibold tracking-tight text-white">{title}</h2>
      <div className="mt-8">{children}</div>
    </section>
  );
}

/** Public landing page: what the lab is, what it trains, who it is for, and how a session runs. */
export default function Landing({ scenarioCount }: { scenarioCount: number }) {
  return (
    <div className="relative overflow-hidden">
      {/* Background glow and grid */}
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[720px] bg-[radial-gradient(60%_60%_at_70%_10%,rgba(56,189,248,0.18),transparent_70%),radial-gradient(40%_40%_at_10%_30%,rgba(16,185,129,0.12),transparent_70%)]" />
      <div aria-hidden className="pointer-events-none absolute inset-x-0 top-0 -z-10 h-[720px] bg-[linear-gradient(rgba(255,255,255,0.035)_1px,transparent_1px),linear-gradient(90deg,rgba(255,255,255,0.035)_1px,transparent_1px)] bg-[size:48px_48px] [mask-image:linear-gradient(to_bottom,black,transparent)]" />
      <SiteNav current="home" />

      <HeroMcs scenarioCount={scenarioCount} />

      <Section eyebrow="How a session runs" title="From case briefing to debrief in four steps">
        <ol className="grid gap-4 md:grid-cols-4">
          {STEPS.map((s) => (
            <li key={s.n} className="relative rounded-2xl border border-white/10 bg-white/[0.03] p-5">
              <span className="flex h-8 w-8 items-center justify-center rounded-full bg-sky-400/15 font-mono text-sm font-semibold text-sky-200 ring-1 ring-sky-400/40">{s.n}</span>
              <h3 className="mt-4 font-semibold text-white">{s.title}</h3>
              <p className="mt-1.5 text-sm leading-relaxed text-white/65">{s.text}</p>
            </li>
          ))}
        </ol>
        <p className="mt-5 text-sm text-white/55">
          First time here? Read the <Link href="/guide" className="text-sky-300 underline-offset-4 hover:underline">How to use guide</Link>. It takes five minutes.
        </p>
      </Section>

      <Section eyebrow="Inside the lab" title="The real screens your team will work on">
        <div className="mx-auto max-w-4xl">
          <ProductShowcase />
        </div>
        <dl className="mx-auto mt-10 grid max-w-lg grid-cols-3 gap-4 border-t border-white/10 pt-6 text-center">
          <Stat k={scenarioCount ? String(scenarioCount) : "40+"} v="cases in four levels" />
          <Stat k="8" v="people per room" />
          <Stat k="30 Hz" v="live telemetry" />
        </dl>
      </Section>

      <Section eyebrow="What you can train" title="The devices your unit runs, wired into one patient">
        <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
          {DEVICES.map((d) => (
            <div key={d.name} className="group rounded-2xl border border-white/10 bg-gradient-to-b from-white/[0.05] to-transparent p-5 transition-colors hover:border-sky-400/40">
              <h3 className="font-semibold text-white">{d.name}</h3>
              <p className="mt-2 text-sm leading-relaxed text-white/65">{d.text}</p>
            </div>
          ))}
        </div>
        <p className="mt-5 text-sm text-white/55">
          New to a device? <Link href="/devices" className="text-sky-300 underline-offset-4 hover:underline">Device physiology</Link> covers what each one does to the heart and lungs, on one page.
        </p>
      </Section>

      <Section eyebrow="Built for the whole team" title="Everyone at the bedside has a job, and so does the AI">
        <div className="grid gap-4 md:grid-cols-2">
          {ROLES.map((r) => (
            <div key={r.role} className="flex gap-4 rounded-2xl border border-white/10 bg-white/[0.03] p-5">
              <span className="mt-1 h-2.5 w-2.5 shrink-0 rounded-full bg-emerald-400 shadow-[0_0_12px] shadow-emerald-400" />
              <div>
                <h3 className="font-semibold text-white">{r.role}</h3>
                <p className="mt-1 text-sm leading-relaxed text-white/65">{r.owns}</p>
              </div>
            </div>
          ))}
        </div>
      </Section>

      <section className="mx-auto mt-24 max-w-6xl px-5">
        <div className="relative overflow-hidden rounded-3xl border border-sky-400/25 bg-gradient-to-br from-sky-500/15 via-transparent to-emerald-500/10 p-10 text-center">
          <h2 className="text-3xl font-semibold tracking-tight text-white">Ready when your team is.</h2>
          <p className="mx-auto mt-3 max-w-xl text-white/70">Open a case, share the room link with up to seven colleagues, and start talking to the patient&apos;s devices.</p>
          <div className="mt-7 flex justify-center gap-3">
            <Link href="/cases" className="rounded-xl bg-sky-500 px-5 py-3 font-semibold text-slate-950 hover:bg-sky-400">Start a case</Link>
            <Link href="/guide" className="rounded-xl border border-white/20 bg-white/5 px-5 py-3 font-semibold text-white hover:bg-white/10">Read the guide</Link>
          </div>
          <p className="mt-6 text-xs text-white/45">Virtual patients only (Zero-PHI). For education and team training, not for clinical decisions.</p>
        </div>
      </section>
      <SiteFooter />
    </div>
  );
}

function Stat({ k, v }: { k: string; v: string }) {
  return (
    <div>
      <dt className="font-mono text-2xl font-semibold text-white">{k}</dt>
      <dd className="mt-0.5 text-xs text-white/55">{v}</dd>
    </div>
  );
}
