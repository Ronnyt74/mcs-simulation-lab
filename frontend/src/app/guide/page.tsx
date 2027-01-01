import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import SiteFooter from "@/components/site/SiteFooter";
import SiteNav from "@/components/site/SiteNav";
import { CASE_KINDS, CASE_LEVELS } from "@/lib/caseKinds";

export const metadata: Metadata = { title: "How to use · MCS Simulation Lab" };

const TOC = [
  ["before", "Before you start"],
  ["case", "1. Pick a case"],
  ["briefing", "2. Brief the team"],
  ["role", "3. Take your role"],
  ["bedside", "4. Read the bedside"],
  ["consoles", "5. Work the devices"],
  ["voice", "6. Talk to the AI team"],
  ["diagnostics", "7. Labs, echo and the case summary"],
  ["ending", "8. Pause, restart, stop or end"],
  ["debrief", "9. Debrief"],
  ["cme", "10. Continuing education"],
  ["facilitators", "Tips for facilitators"],
] as const;

function Step({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section id={id} className="scroll-mt-24 border-t border-white/10 pt-8">
      <h2 className="text-2xl font-semibold tracking-tight text-white">{title}</h2>
      <div className="mt-3 space-y-3 text-[15px] leading-relaxed text-white/75">{children}</div>
    </section>
  );
}

function Tip({ children, tone = "sky" }: { children: ReactNode; tone?: "sky" | "amber" }) {
  const c = tone === "amber" ? "border-amber-300/30 bg-amber-400/10 text-amber-50" : "border-sky-400/30 bg-sky-400/10 text-sky-50";
  return <div className={`rounded-xl border p-4 text-sm ${c}`}>{children}</div>;
}

function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="rounded border border-white/25 bg-white/10 px-1.5 py-0.5 font-mono text-xs text-white">{children}</kbd>;
}

function Ui({ children }: { children: ReactNode }) {
  return <span className="rounded bg-white/10 px-1.5 py-0.5 text-sm font-medium text-white">{children}</span>;
}

const ORDERS = [
  ["“Perfusion, RPM to 3,800”", "AI perfusionist changes the ECMO speed and reads it back"],
  ["“Sweep to 5” / “FdO2 80%”", "ECMO or oxy-RVAD gas settings"],
  ["“Microaxial pump to P6”", "Microaxial pump P-level (the RP when that is the pump in place)"],
  ["“Readvance the transseptal cannula” / “Clear the infusate line”", "AI perfusionist works the percutaneous LA→FA VAD (also “distal perfusion catheter”, “new infusate bag”, “tandem to 5,500”)"],
  ["“Norepi to 0.1” / “Give 250 of albumin”", "AI bedside RN titrates a drip or gives a bolus"],
  ["“Balloon to 1:2”", "IABP assist ratio"],
  ["“RT, PEEP 12” / “Tidal volume 400” / “Vent check”", "AI respiratory therapist changes the ventilator, reads it back, and reports the new peak, plateau, driving pressure and minute ventilation once the change is in"],
  ["“Suction the tube” / “Give albuterol” / “Reconnect the vent”", "AI respiratory therapist airway procedures (inline suction, inline bronchodilator, circuit reconnect)"],
  ["“Send a blood gas” / “Get me a TEE”", "Labs and on-demand echo; the RT reads gases out with the vent settings they were drawn on"],
  ["“What's the urine output?” / “Lasix 80”", "AI bedside RN reports urine output and fluid balance, or gives a loop diuretic"],
  ["“Start CRRT through the ECMO circuit, net UF 150”", "AI bedside RN primes and starts CRRT (CVVHDF by default); “CRRT blood flow 200”, “change the filter” and “stop CRRT” work too"],
  ["“Pacer to DDD rate 80” / “Ventricular output 20 mA”", "AI bedside RN programs the temporary pacemaker; “check the ventricular threshold”, “V sensitivity 5”, “pace asynchronously” and “emergency pacing” work too"],
  ["“Get a chest X-ray”", "AI bedside RN orders a portable film; it is on screen about a minute later with a preliminary read"],
  ["“Circuit check”", "Spoken readout of the device numbers"],
];

/** End-user guide: how to get the most out of a session, in the order a session runs. */
export default function GuidePage() {
  return (
    <>
      <SiteNav current="guide" />
      <main className="mx-auto max-w-6xl px-5">
        <header className="pt-14">
          <p className="text-xs font-semibold uppercase tracking-[0.2em] text-sky-300/80">How to use</p>
          <h1 className="mt-2 max-w-3xl text-4xl font-semibold tracking-tight text-white">Getting the most out of a simulation session</h1>
          <p className="mt-4 max-w-3xl text-lg text-white/70">
            A five-minute guide for attendings, fellows, APPs, ICU nurses and perfusionists. It follows a session from start to finish: pick a case, brief the team, run the crisis, debrief.
          </p>
        </header>

        <div className="mt-12 grid gap-12 lg:grid-cols-[220px_1fr]">
          <nav aria-label="On this page" className="hidden lg:block">
            <ul className="sticky top-24 space-y-1.5 border-l border-white/10 text-sm">
              {TOC.map(([id, label]) => (
                <li key={id}>
                  <a href={`#${id}`} className="-ml-px block border-l border-transparent pl-4 text-white/55 hover:border-sky-400 hover:text-white">
                    {label}
                  </a>
                </li>
              ))}
            </ul>
          </nav>

          <article className="max-w-3xl space-y-10 pb-8">
            <Step id="before" title="Before you start">
              <ul className="list-disc space-y-1.5 pl-5">
                <li>Use a laptop or desktop with a current Chrome, Edge or Safari. A large screen helps: the monitor and the device consoles sit side by side.</li>
                <li>A headset with a microphone makes voice orders clearer. If you have none, you can type every order instead.</li>
                <li>New to a device? Read its section in <Link href="/devices" className="text-sky-300 hover:underline">Device physiology</Link> first: what it does to the heart and lungs, what the console tells you and what can go wrong.</li>
                <li>Every patient is virtual. Do not enter real patient information anywhere in the lab.</li>
              </ul>
            </Step>

            <Step id="case" title="1. Pick a case">
              <p>
                Open <Link href="/cases" className="text-sky-300 hover:underline">Cases</Link>. Cases are grouped by <strong className="text-white">level</strong>, from Foundations to Masterclass (see below). Click a level to show only its cases, then narrow the list by device (VA-ECMO, VV-ECMO, microaxial pump, IABP, durable LVAD, temporary VAD or BiVAD, LA-FA VAD), by topic, by format or with the search box. The filters stay in the page address, so you can send a colleague a filtered list. Each card shows the devices involved, a one-line summary and its topics. Press <Ui>Case summary</Ui> to read the full briefing, then <Ui>Start</Ui>.
              </p>
              <p>
                Starting a case opens a new <strong className="text-white">room</strong> with its own address. To run as a team, copy the address from your browser and share it: everyone who opens it joins the same patient, up to eight people.
              </p>
              <h3 id="kinds" className="scroll-mt-24 pt-2 text-lg font-semibold text-white">Four levels</h3>
              <p>The level says who the case is written for. Every level uses the same live physiology, and every case except the sandbox is scored in the debrief.</p>
              <div className="grid gap-3 sm:grid-cols-2">
                {CASE_LEVELS.filter((l) => l.level !== "start").map((l) => (
                  <div key={l.level} className={`rounded-xl border bg-white/[0.03] p-4 ${l.accent}`}>
                    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${l.pill}`}>{l.label}</span>
                      <span className="text-xs text-white/60">{l.audience}</span>
                    </div>
                    <p className="mt-1.5 text-sm">{l.blurb}</p>
                  </div>
                ))}
              </div>
              <h3 id="formats" className="scroll-mt-24 pt-2 text-lg font-semibold text-white">Two formats</h3>
              <p>Within each level, a case either starts mid-crisis or starts calm and evolves. Use the Format filter to pick one.</p>
              <div className="grid gap-3">
                {CASE_KINDS.filter((k) => k.kind !== "sandbox").map((k) => (
                  <div key={k.kind} className="rounded-xl border border-white/10 bg-white/[0.03] p-4">
                    <div className="flex flex-wrap items-baseline gap-x-3">
                      <span className="font-semibold text-white">{k.label}</span>
                      <span className="text-xs text-white/50">{k.short}</span>
                    </div>
                    <p className="mt-1.5 text-sm">{k.blurb}</p>
                    <p className="mt-1 text-sm text-white/55">Best for: {k.bestFor}</p>
                  </div>
                ))}
              </div>
              <p>
                A good session often pairs a level with the next one up: run a Foundations drill on the device you will see, then the Team crisis or Masterclass case on the same device as the test. Pick the device in the filter to see both side by side.
              </p>
              <Tip>New to the lab? Start with the <em>sandbox</em> at the top of the library (a healthy adult with no devices) to learn the screen with a stable patient before you try a crisis.</Tip>
            </Step>

            <Step id="briefing" title="2. Brief the team">
              <p>
                The room opens on the <strong className="text-white">case briefing</strong>: who the patient is, how they got here, the support in place, what is happening right now, and a few questions to think about. Nothing in it gives away what will happen.
              </p>
              <p>
                The patient&apos;s clock does not start until you press <Ui>Begin case ▸</Ui>, so take a minute to read it aloud, agree who leads and assign roles. You can reopen it at any time with the <Ui>Case summary</Ui> button in the room.
              </p>
            </Step>

            <Step id="role" title="3. Take your role">
              <p>
                At the top of the team panel on the right side of the room, set <strong className="text-white">My role</strong> (attending, fellow, resident, APP, perfusionist or nurse) and your name. Your orders and actions are logged under that name for the debrief.
              </p>
              <ul className="list-disc space-y-1.5 pl-5">
                <li><strong className="text-white">Attending / fellow / resident:</strong> lead, request diagnostics, decide on escalation and give orders.</li>
                <li><strong className="text-white">Perfusionist:</strong> ECMO and temporary VAD consoles.</li>
                <li><strong className="text-white">Nurse / APP:</strong> drips and fluids, microaxial pump purge, IABP timing, LVAD controller, temporary pacemaker.</li>
              </ul>
              <p>
                Any role nobody has taken is covered by an <strong className="text-white">AI perfusionist</strong>, <strong className="text-white">AI bedside RN</strong> or <strong className="text-white">AI respiratory therapist</strong> (ventilator, airway and blood gases; it calls out a vent disconnect or high airway pressure with the numbers and asks what you want). When a person staffs that role, switch its AI off in the team panel.
              </p>
            </Step>

            <Step id="bedside" title="4. Read the bedside">
              <p>
                The left side is the bedside: the monitor (ECG, arterial, PA and CVP traces with SpO2 and SvO2), bedside infusions and fluids, the airway or ventilator, and <strong className="text-white">Kidneys &amp; CRRT</strong> (hourly urine output from the Foley, net fluid balance since the case started, and loop diuretics). Urine output follows renal perfusion pressure (MAP minus CVP), cardiac output and venous congestion, and falls further when the kidneys are injured. <strong className="text-white">Bedside infusions</strong> cover norepinephrine, epinephrine, vasopressin, dopamine, dobutamine, milrinone, esmolol, nicardipine (an arterial vasodilator in mg/hr: it lowers afterload without dropping preload or contractility), inhaled nitric oxide, heparin or bivalirudin, a furosemide drip in mg/hr and a methylene blue drip; dopamine behaves by dose (renal and splanchnic vasodilation low down, beta-1 inotropy and a brisk heart rate in the middle, alpha vasoconstriction above about 8 mcg/kg/min). Under the drips, <Ui>Give as a dose</Ui> runs methylene blue (1.5 mg/kg over about 30 minutes) or hydroxocobalamin (5 g over about 15 minutes) in as a dose. Both act on the nitric oxide pathway, so they lift the pressure most when the vessels are vasoplegic and do little when tone is already normal, and both colour the patient: methylene blue reads the pulse oximeter low while the blood gas is unchanged, and hydroxocobalamin turns the urine dark red and can set the CRRT blood-leak detector off. Red alarms are high priority and yellow ones are advisory. <Ui>🔊 Mute all alarms</Ui> silences the sound for everyone at your screen without hiding the alarm.
              </p>
              <p>
                Vitals are not frozen: heart rate and blood pressure drift slowly, swing with each breath (spontaneous or on the ventilator) and vary a little beat to beat, as at a real bedside. Paced rhythms are regular. The arterial line shows a dicrotic notch when the aortic valve closes after a brisk ejection; it fades as pulsatility falls on full VA-ECMO or an LVAD, and an IABP inflating at the notch replaces it with diastolic augmentation.
              </p>
              <p>
                Every number comes from a live model of the heart, lungs and devices. If you change something, the patient answers, sometimes in ways you did not intend. Watch the trend, not just one value.
              </p>
            </Step>

            <Step id="consoles" title="5. Work the devices">
              <p>
                The column beside the bedside shows a console for each device in place, plus escalation options (for example a microaxial pump can be inserted on an ECMO patient). Console changes are <strong className="text-white">staged</strong>: step the value, check it, then press <Ui>Confirm</Ui>. This mirrors closed-loop practice and avoids accidental changes.
              </p>
              <p>
                <strong className="text-white">CRRT</strong> starts from <Ui>Start CRRT…</Ui> in the Kidneys panel. Choose the access (a dialysis catheter, or in line with the ECMO circuit: access after the oxygenator and return before it, so access pressure reads positive, and the ECMO circuit map draws the CRRT loop), the modality (CVVHDF, CVVHD, CVVH or SCUF), blood flow, dialysate, replacement and its site, net ultrafiltration and anticoagulation. The console shows access, return, pre-filter and effluent pressures, TMP, filtration fraction, delivered dose and fluid removed. Watch TMP and the filter pressure drop: a clotting filter can be saved by returning the blood and changing the set before it clots.
              </p>
              <p>
                The <strong className="text-white">temporary pacemaker</strong> sits under the infusions. With no box connected you can connect it to the epicardial wires left at surgery or float a transvenous wire (about 90 seconds before it captures; ventricular modes only). The box shows the mode (AAI, VVI, DDD, or AOO, VOO, DOO without sensing), rate, atrial and ventricular output in mA, sensitivity in mV (a lower number is more sensitive), AV delay and pace / sense lights. It cannot tell whether a pulse captured: read that on the monitor, where every pulse draws a spike and a captured ventricular beat is wide. Spikes with no QRS mean loss of capture (raise the output, run a threshold test, keep 2 to 3 times the threshold). Spikes landing on native beats mean undersensing. Pauses with no spikes mean oversensing (raise the mV number or pace asynchronously). AAI only works if the AV node conducts; DDD keeps the atrial kick that VVI loses.
              </p>
              <p>
                The <strong className="text-white">percutaneous LA→FA VAD</strong> (a transseptal left atrial-to-femoral artery pump, LA-FA) has its own console: speed 3,000 to 7,500 RPM, flow, the pump infusate (rate, pressure, bag), the cannulated-leg NIRS and the colour of the blood in the inflow line. Its patient and circuit map zooms into the atria to show where the transseptal tip sits. Dark inflow blood with a falling SpO₂ and a rising wedge means the cannula has slipped back into the right atrium: turn the pump down, then <Ui>Reposition transseptal cannula</Ui> (about 90 seconds under TEE and fluoroscopy). The pump only moves what the right heart delivers, so low flow with chatter is a filling or RV problem, not a reason to add speed.
              </p>
              <p>Procedures such as an oxygenator exchange or re-exploration ask for a confirmation first and take time to happen, as they would in real life.</p>
              <p>
                <strong className="text-white">Changing an oxygenator:</strong> on the ECMO console press <Ui>Change oxygenator…</Ui>. It shows the membrane&apos;s delta-P, resistance (delta-P per L/min of flow) and post-oxygenator saturation, then a short team checklist (primed oxygenator, ventilator to full support, pressors ready; <Ui>Ask RT: FiO₂ 100%</Ui> sends that order to the respiratory therapist). <Ui>Clamp and change</Ui> stops the pump for about 45 seconds while the ventilator carries the patient. The oxy-RVAD console has its own <Ui>Exchange oxygenator</Ui>. The debrief credits a change done with the vent at full support and the new membrane checked afterwards.
              </p>
            </Step>

            <Step id="voice" title="6. Talk to your team and the AI team">
              <p>
                Hold <Kbd>Space</Kbd> (or the <Ui>Hold SPACE to talk</Ui> button) and speak, or type into the order box and press <Ui>Send</Ui>. Address the right person, use numbers and units, and listen for the read-back.
              </p>
              <div className="overflow-hidden rounded-xl border border-white/10">
                <table className="w-full text-sm">
                  <thead className="bg-white/5 text-left text-xs uppercase tracking-wider text-white/50">
                    <tr><th className="px-4 py-2">Say or type</th><th className="px-4 py-2">What happens</th></tr>
                  </thead>
                  <tbody>
                    {ORDERS.map(([say, does]) => (
                      <tr key={say} className="border-t border-white/10">
                        <td className="px-4 py-2 font-medium text-white">{say}</td>
                        <td className="px-4 py-2 text-white/65">{does}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <Tip tone="amber">
                The AI team pushes back like a good colleague. A large jump, a risky change (for example sweep to zero) or an order that does not fit the patient gets a question first. Answer “confirm” to go ahead or “cancel” to drop it. The AI never invents doses and cannot override the physiology.
              </Tip>
              <p>Everything said and done appears in the <strong className="text-white">closed-loop transcript</strong> in the team panel, with the sim time. Press <Ui>Hide ▸</Ui> to give the monitor and consoles the full width: the talk and callout buttons stay on a slim strip, new messages show briefly in the corner, and 💬 brings the panel back.</p>
              <p>
                <strong className="text-white">Talking to each other.</strong> Everyone who joins the same room shows on the <strong className="text-white">team roster</strong> at the top of the team panel, with their role, and lights up while they talk.
              </p>
              <ul className="list-disc space-y-1.5 pl-5">
                <li>
                  <strong className="text-white">Voice:</strong> the <Ui>Talk to</Ui> menu next to the talk button sets who hears you: everyone and the AI team, your human team only, or one person.
                </li>
                <li>
                  <strong className="text-white">Directed orders:</strong> pick a teammate in the <Ui>To</Ui> menu, keep <Ui>Order</Ui> selected and send. The order pops up on their screen with <Ui>Acknowledge</Ui>, <Ui>Done</Ui> and <Ui>Can&apos;t</Ui>. Your copy turns red if nobody acknowledges it within 15 seconds.
                </li>
                <li>
                  <strong className="text-white">Callouts:</strong> <Ui>📣 Callout</Ui> sends a one-tap alert, such as &quot;MAP below 60&quot; or &quot;Suction alarm&quot;, to everyone. The first person to press <Ui>On it</Ui> owns it.
                </li>
                <li>
                  <strong className="text-white">Team chat:</strong> choose <Ui>To: team chat</Ui>, or a person with <Ui>Message</Ui>, for anything that is not an order.
                </li>
              </ul>
              <p>The debrief scores how fast orders were acknowledged and callouts were answered, person by person, and lists any that nobody answered.</p>
            </Step>

            <Step id="diagnostics" title="7. Labs, echo and the case summary">
              <ul className="list-disc space-y-1.5 pl-5">
                <li><Ui>Labs &amp; DO₂</Ui> opens blood gases, chemistry, coagulation and oxygen delivery. Point-of-care tests come back at once, lab panels take a minute or two.</li>
                <li><Ui>PV loops</Ui> opens the pressure-volume loop panel for the left and right ventricle, redrawn after every heartbeat from the same engine that drives the monitor. The loop is shown with its ESPVR (contractility), EDPVR (filling) and Ea (afterload) lines, the four phases labelled, and ghost loops for the patient at case start and a normal heart, so a change in pump speed, volume or inotrope can be read as a shift of the loop. <Ui>Pin this loop</Ui> keeps a third loop on the chart to compare against. The numbers beside it (EDV, EDP, ESV, ESP, stroke volume, Ees, Ea, Ea/Ees, stroke work, pressure-volume area) are the ones to quote on rounds. The debrief shows the loops recorded a minute after each device or drug change.</li>
                <li><Ui>Chest X-ray</Ui> opens the film viewer. <Ui>Order portable CXR</Ui> shoots a film of the patient as they are now; it appears about a minute later with a preliminary read. The film shows heart size, pulmonary oedema, ARDS, effusions and every tube, line and device with its tip position (for example a microaxial pump pulled back into the aorta or a drainage cannula that has migrated). Order films over time to compare. Films are generated from the simulated patient, not photographs.</li>
                <li><Ui>12-lead EKG</Ui> opens the EKG viewer. <Ui>Get a 12-lead</Ui> (or say &ldquo;get a 12-lead&rdquo; to the AI nurse) records 10 seconds of the patient as they are now and prints it about 30 seconds later on standard pink paper: 25 mm/s, 10 mm/mV, 3 by 4 layout with a lead II rhythm strip. The tracing comes from the live engine (sinus, atrial fibrillation, heart block, VT, paced beats and pacing spikes with or without capture, potassium, tamponade, pulmonary pressures) plus the case background (for example an anterior or inferior/RV STEMI, an old infarct, LBBB, LVH or post-operative pericarditis). LVAD and CRRT pumps can add artifact. The cart interpretation stays hidden until you press <Ui>Show interpretation</Ui>; drag across the paper for calipers.</li>
                <li><Ui>Request TEE</Ui> opens an echo view that follows the physiology (LV size, aortic valve opening, smoke, cannula position). Every chamber moves beat to beat with the model's volumes and valve flows. As the case evolves the picture evolves with it: a distending LV gets bigger, the aortic valve opens on fewer beats, and a septal defect shows its color jet in the direction the blood is really going. Switch views with the buttons in the echo header: ME four-chamber (shared septum, RV size and septal shift), ME LAX, PLAX, RV inflow-outflow (RA, tricuspid valve, RVOT, pulmonary valve and PA, where a right-sided microaxial pump crosses from RA to PA) and bicaval (IVC, RA, SVC, femoral or dual-lumen cannula tips).</li>
                <li>Fluid balance, urine output, creatinine and potassium move faster than in real life (about six times) so that a session can show the effect of diuresis or CRRT.</li>
                <li><Ui>Case summary</Ui> brings back the briefing at any point.</li>
              </ul>
            </Step>

            <Step id="ending" title="8. Pause, restart, stop, end the drill or exit">
              <ul className="list-disc space-y-1.5 pl-5">
                <li><Ui>End Drill &amp; Generate Debrief</Ui> freezes the room for everyone and builds the debrief. Use this at the end of a teaching session.</li>
                <li><Ui>■ Stop</Ui> stops the case for everyone without a debrief. From there choose <Ui>Back to main menu</Ui> or <Ui>Restart this scenario</Ui>.</li>
                <li>The case controls sit together at the top left: the <strong className="text-white">case clock</strong> (T+MM:SS since you pressed Begin case), Pause, Restart, Stop, End Drill &amp; Generate Debrief and Exit.</li>
                <li><Ui>❚❚ Pause</Ui> freezes the patient clock for everyone in the room, for a teaching point or a time-out. Orders and device changes wait until someone presses <Ui>▶ Resume</Ui>.</li>
                <li><Ui>↺ Restart</Ui> starts the same case again from T+00:00 for everyone, with a fresh patient, transcript and scoring. No debrief is saved.</li>
                <li><Ui>✕ Exit</Ui> takes you straight back to the case library with no debrief and no question asked. Anyone else in the room carries on; the room pauses when the last person leaves. <Ui>← Main menu</Ui> above the room does the same.</li>
              </ul>
            </Step>

            <Step id="debrief" title="9. Debrief">
              <p>
                The debrief shows the event timeline, a critical-action checklist with how long each action took, what went well, what to improve and the guideline each point comes from. Walk through it together, then download it as a PDF if you want to keep it.
              </p>
              <p>
                In a cardiogenic shock case the debrief also opens with a <strong className="text-white">shock framework</strong> panel. It plots the
                SCAI stage minute by minute from the lactate, the blood pressure, the drug doses and the devices in the log, names the phenotype
                (LV-dominant, RV-dominant or biventricular) from the filling pressures, PAPi and cardiac power output, and then walks the steps the
                guidelines ask for: stage, profile, call the shock team, use drugs at the lowest dose that works, support at the right time with the
                right device, unload the left ventricle on VA-ECMO, and reassess. Each step shows what the session recorded beside the recommendation
                it is judged against, with its class of recommendation where the society document states one. This panel is for the discussion: it
                does not change the score.
              </p>
            </Step>

            <Step id="cme" title="10. Continuing education">
              <p>
                Every case except the sandbox is also a continuing-education activity. Open <Ui>CME</Ui> in the top bar, create your learner
                profile once, and pick a case. The activity walks you through the objectives and disclosures, a short pre-test, the case itself
                (the room opens with a <Ui>CME activity in progress</Ui> button), the debrief, the same questions as a post-test, and an
                evaluation. Then you claim your hours and print the certificate.
              </p>
              <p>
                Time on task is measured: case time plus the time on each step, so you can only claim what you spent. Team members who enrolled
                separately can each link the same drill.
              </p>
              <Tip tone="amber">
                Credit (AMA PRA Category 1, ANCC, AAPA, IPCE, MOC) is shown only once an accredited provider has approved the activity and entered
                its statements on the coordinator page. Until then the certificate is a certificate of participation.
              </Tip>
            </Step>
            <Step id="facilitators" title="Tips for facilitators">
              <ul className="list-disc space-y-1.5 pl-5">
                <li>Read the case summary aloud before you begin and ask one of its “think about” questions to open the discussion.</li>
                <li>Let the team make the mistake: the model will show the consequence, and the debrief is where the learning sticks.</li>
                <li>Take the <em>instructor</em> role and tick <Ui>instructor events</Ui> in the transcript to see the scripted events as they fire.</li>
                <li>The learning objectives sit under <em>Learning objectives (facilitator)</em> in the case summary.</li>
              </ul>
            </Step>

            <div className="rounded-2xl border border-sky-400/25 bg-gradient-to-br from-sky-500/15 to-transparent p-8 text-center">
              <h2 className="text-2xl font-semibold text-white">Ready?</h2>
              <p className="mt-2 text-white/65">Pick a case, brief your team and press Begin case.</p>
              <Link href="/cases" className="mt-5 inline-block rounded-xl bg-sky-500 px-5 py-3 font-semibold text-slate-950 hover:bg-sky-400">Go to cases →</Link>
            </div>
          </article>
        </div>
      </main>
      <SiteFooter />
    </>
  );
}
