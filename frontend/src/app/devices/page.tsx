import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import DeviceFigure from "@/components/devices/DeviceFigure";
import DeviceIllustration from "@/components/devices/DeviceIllustration";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";
import { DEVICES, GLANCE, REFERENCES, SNAPSHOTS, type Device, type Direction } from "@/lib/devicePhysiology";
import { DEVICE_ART } from "@/lib/deviceArt";
import { loadScenarios } from "@/lib/scenarios";

export const metadata: Metadata = { title: "Device physiology · MCS Simulation Lab" };
export const dynamic = "force-dynamic";

const ARROW: Record<Direction, { mark: string; word: string }> = {
  up: { mark: "↑", word: "rises" },
  down: { mark: "↓", word: "falls" },
  same: { mark: "↔", word: "little change" },
};

function Arrow({ dir }: { dir: Direction }) {
  return (
    <>
      <span aria-hidden className="text-base font-semibold text-sky-300">{ARROW[dir].mark}</span>
      <span className="sr-only">{ARROW[dir].word}</span>
    </>
  );
}

const IDEAS = [
  { title: "Preload: what fills the ventricle", text: "Every pump can only move the blood that reaches it. Low flow is a filling question before it is a speed question." },
  { title: "Afterload: what it pushes against", text: "Blood returned to the aorta raises the pressure the LV must beat. A strong LV copes. A weak one distends." },
  { title: "The other side", text: "The two ventricles work in series. Support one and you change the load on the other." },
];

function Heading({ children }: { children: ReactNode }) {
  return <h3 className="text-sm font-semibold text-white">{children}</h3>;
}

function DeviceSection({ d, cases }: { d: Device; cases: number }) {
  return (
    <section id={d.id} className="scroll-mt-24 border-t border-white/10 pt-10">
      <h2 className="text-2xl font-semibold tracking-tight text-white">{d.name}</h2>
      <p className="mt-2 max-w-3xl text-lg leading-relaxed text-white/75">{d.line}</p>
      <ol aria-label={d.id === "iabp" ? "How it works" : "Blood path"} className="mt-4 flex flex-wrap items-center gap-2 text-sm text-white/85">
        {d.path.map((p, i) => (
          <li key={p} className="flex items-center gap-2">
            {i > 0 && d.id !== "temporary-vad" && <span aria-hidden className="text-white/40">→</span>}
            <span className="rounded-lg border border-white/15 bg-white/5 px-2.5 py-1">{p}</span>
          </li>
        ))}
      </ol>

      <DeviceIllustration id={d.id} art={DEVICE_ART[d.id]} />

      <div className="mt-6"><DeviceFigure name={d.name} comparisons={d.comparisons} numbers={d.numbers} /></div>

      <div className="mt-6 grid gap-x-10 gap-y-6 md:grid-cols-2">
        <div>
          <Heading>What it does to the patient</Heading>
          <ul className="mt-2 space-y-2 text-sm leading-relaxed">
            {d.effects.map((e) => (
              <li key={e.what} className="flex gap-3">
                <span className="w-4 shrink-0 text-center"><Arrow dir={e.dir} /></span>
                <span className="text-white/65"><strong className="font-medium text-white">{e.what}.</strong> {e.why}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <Heading>If you see this, think of this</Heading>
          <dl className="mt-2 space-y-2.5 text-sm leading-relaxed">
            {d.watch.map((w) => (
              <div key={w.see}>
                <dt className="font-medium text-white">{w.see}</dt>
                <dd className="text-white/65">{w.think}</dd>
              </div>
            ))}
          </dl>
        </div>
      </div>

      <dl className="mt-6 grid gap-x-10 gap-y-4 text-sm leading-relaxed text-white/65 md:grid-cols-3">
        <div><dt className="font-semibold text-white">Depends on</dt><dd className="mt-1">{d.dependsOn}</dd></div>
        <div><dt className="font-semibold text-white">On the console</dt><dd className="mt-1">{d.console}</dd></div>
        <div><dt className="font-semibold text-white">Be careful with</dt><dd className="mt-1">{d.caution}</dd></div>
      </dl>

      <div className="mt-6 flex flex-col gap-4 sm:flex-row sm:items-start sm:justify-between">
        <details className="flex-1 rounded-xl border border-white/10 bg-white/[0.03] px-4 py-3 text-sm">
          <summary className="cursor-pointer font-medium text-white">Check yourself: {d.check.q}</summary>
          <p className="mt-2 leading-relaxed text-white/75">{d.check.a}</p>
        </details>
        <div className="shrink-0 space-y-2 sm:max-w-[260px]">
        <Link href={`/cases?device=${encodeURIComponent(d.family)}${d.caseSearch ? `&q=${encodeURIComponent(d.caseSearch)}` : ""}`} className="inline-block rounded-xl border border-sky-400/40 px-4 py-3 text-sm font-semibold text-sky-200 hover:bg-sky-400/10">
          {cases ? `Practice: ${cases} ${cases === 1 ? "case" : "cases"}` : "Practice cases"} →
        </Link>
        {d.tryIt && <p className="text-xs leading-relaxed text-white/60">{d.tryIt}</p>}
        </div>
      </div>
    </section>
  );
}

/** Short reference for trainees: what each support device does to the circulation, with before / after data from the engine. */
export default async function DevicesPage() {
  const scenarios = await loadScenarios();
  // Same text match as the search box in the case library, so the number equals what the link shows.
  const words = (d: Device) => (d.caseSearch ?? "").toLowerCase().split(/\s+/).filter(Boolean);
  const count = (d: Device) =>
    scenarios.filter((s) => {
      const hay = [s.title, s.case_summary?.one_liner, ...(s.devices ?? []), ...(s.topics ?? [])].join(" ").toLowerCase();
      return s.device_families?.includes(d.family) && words(d).every((w) => hay.includes(w));
    }).length;
  const base = SNAPSHOTS.shock;
  return (
    <>
      <SiteNav current="devices" />
      <main className="mx-auto max-w-6xl px-5">
        <header className="pt-14">
          <h1 className="max-w-3xl text-4xl font-semibold tracking-tight text-white">Device physiology</h1>
          <p className="mt-4 max-w-3xl text-lg text-white/70">
            Where each support device sits, what it does to the heart and lungs, and what to look for at the bedside. Read the one you will meet today, then practice it in a case.
          </p>
        </header>

        <nav aria-label="Devices" className="mt-6 flex flex-wrap gap-2 xl:hidden">
          {DEVICES.map((d) => (
            <a key={d.id} href={`#${d.id}`} className="rounded-lg border border-white/15 px-3 py-1.5 text-sm text-white/80 hover:bg-white/5">{d.short}</a>
          ))}
        </nav>

        <div className="mt-10 grid gap-12 xl:grid-cols-[170px_minmax(0,1fr)]">
          <nav aria-label="On this page" className="hidden xl:block">
            <ul className="sticky top-24 space-y-1.5 border-l border-white/10 text-sm">
              {[["basics", "Three ideas"], ["compare", "Compare"], ...DEVICES.map((d) => [d.id, d.short])].map(([id, label]) => (
                <li key={id}>
                  <a href={`#${id}`} className="-ml-px block border-l border-transparent pl-4 text-white/55 hover:border-sky-400 hover:text-white">{label}</a>
                </li>
              ))}
            </ul>
          </nav>

          <article className="min-w-0 space-y-12">
            <section id="basics" className="scroll-mt-24">
              <h2 className="text-2xl font-semibold tracking-tight text-white">Three ideas that explain every device</h2>
              <dl className="mt-4 grid gap-6 md:grid-cols-3">
                {IDEAS.map((i) => (
                  <div key={i.title}>
                    <dt className="font-semibold text-white">{i.title}</dt>
                    <dd className="mt-1 text-sm leading-relaxed text-white/70">{i.text}</dd>
                  </div>
                ))}
              </dl>
              <p className="mt-6 max-w-3xl text-sm leading-relaxed text-white/70">
                <strong className="text-white">Reading the loops below.</strong> One loop is one heartbeat of the left ventricle. Its width is the volume leaving the LV each beat. Shifted right means fuller. Taller means more pressure. The area inside is work. Unloading moves the loop left; added afterload makes it taller and narrower.
              </p>
            </section>

            <section id="compare" className="scroll-mt-24 border-t border-white/10 pt-10">
              <h2 className="text-2xl font-semibold tracking-tight text-white">Compare the devices</h2>
              <p className="mt-2 max-w-3xl text-sm leading-relaxed text-white/70">
                The last three columns put each temporary left-sided or full-support device into the same virtual patient in cardiogenic shock, who starts with MAP {base.map}, wedge {base.pcwp} and flow {base.total_flow} L/min.
              </p>
              <p className="mt-3 text-xs text-white/60 min-[900px]:hidden">Swipe or scroll the table sideways to see MAP, wedge and total flow →</p>
              <div className="relative mt-4 overflow-x-auto rounded-xl border border-white/10" tabIndex={0} role="region" aria-label="Device comparison table">
                <table className="w-full min-w-[860px] text-sm">
                  <thead className="bg-white/5 text-left text-xs text-white/60">
                    <tr>
                      {["Device", "Blood path", "Flow (L/min)", "LV filling pressure", "LV afterload", "Supports RV", "Oxygenates", "MAP", "Wedge", "Total flow"].map((h) => (
                        <th key={h} className="px-3 py-2 align-bottom font-medium">{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody className="text-white/70">
                    {GLANCE.map((g) => {
                      const s = g.snapshot ? SNAPSHOTS[g.snapshot] : null;
                      return (
                        <tr key={g.name} className="border-t border-white/10">
                          <th scope="row" className="px-3 py-2 text-left font-medium"><a href={`#${g.id}`} className="text-white hover:text-sky-300">{g.name}</a></th>
                          <td className="px-3 py-2">{g.from}</td>
                          <td className="px-3 py-2">{g.flow}</td>
                          <td className="px-3 py-2"><Arrow dir={g.lvFilling} /></td>
                          <td className="px-3 py-2"><Arrow dir={g.afterload} /></td>
                          <td className="px-3 py-2">{g.rv}</td>
                          <td className="px-3 py-2">{g.gas}</td>
                          {[s?.map, s?.pcwp, s?.total_flow.toFixed(1)].map((v, i) => (
                            <td key={i} className="px-3 py-2 tabular-nums text-white">{v ?? <span className="text-white/35">n/a</span>}</td>
                          ))}
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
              <p className="mt-2 text-xs text-white/50">↑ rises, ↓ falls, ↔ little change. Flow ranges are typical clinical values. n/a: the device is meant for a different kind of patient, shown in its own section.</p>
            </section>

            {DEVICES.map((d) => <DeviceSection key={d.id} d={d} cases={count(d)} />)}

            <section className="border-t border-white/10 pt-8 text-xs leading-relaxed text-white/50">
              <h2 className="text-sm font-semibold text-white/80">Sources and limits</h2>
              <p className="mt-2 max-w-3xl">
                Loops, traces and before / after numbers come from this lab&apos;s physiology model, not from patients. Real responses vary. Illustrations are 3D renders of simplified devices placed in the heart and vessels of the <a className="underline underline-offset-2" href="https://humanatlas.io/3d-reference-library" target="_blank" rel="noreferrer">HuBMAP Human Reference Atlas</a> (Visible Human male, <a className="underline underline-offset-2" href="https://creativecommons.org/licenses/by/4.0/" target="_blank" rel="noreferrer">CC BY 4.0</a>), cut open and recolored. The neck, arm and leg access vessels were added by hand, and devices are drawn close to real size but not to manufacturer specifications. For education only, not for clinical decisions.
              </p>
              <ul className="mt-2 max-w-3xl list-disc space-y-1 pl-5">{REFERENCES.map((r) => <li key={r}>{r}</li>)}</ul>
            </section>
          </article>
        </div>
      </main>
      <SiteFooter />
    </>
  );
}
