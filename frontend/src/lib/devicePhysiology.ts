import snapshots from "@/data/deviceSnapshots.json";

/**
 * Text of the "Device physiology" page (/devices). Numbers and charts are not written here: they come
 * from deviceSnapshots.json, recorded from the engine by backend/app/engine/device_snapshots.py.
 * Learner-facing text uses generic device names only (no trade names).
 */
export type SnapshotKey = keyof typeof snapshots;
export type Snapshot = (typeof snapshots)[SnapshotKey];
export const SNAPSHOTS = snapshots as Record<SnapshotKey, Snapshot>;

export type Direction = "up" | "down" | "same";
export type Effect = { what: string; dir: Direction; why: string };
/** One before / after comparison. `notice` says what to look for in the charts. */
export type Comparison = { label: string; before: SnapshotKey; after: SnapshotKey; beforeLabel: string; afterLabel: string; patient: string; notice: string };
export type NumberKey = "map" | "pulse_pressure" | "pcwp" | "cvp" | "native_co" | "total_flow" | "sao2" | "paco2" | "svo2";

export type Device = {
  id: string;
  name: string;
  short: string;
  /** Case library family, for the practice link. */
  family: string;
  /** Narrows the practice link to cases that list this device (library search text). */
  caseSearch?: string;
  line: string;
  path: string[];
  effects: Effect[];
  comparisons: Comparison[];
  numbers: NumberKey[];
  dependsOn: string;
  console: string;
  watch: { see: string; think: string }[];
  caution: string;
  check: { q: string; a: string };
  /** Where to find the device in the simulator when few cases start with it. */
  tryIt?: string;
};

const SHOCK = "Virtual patient in cardiogenic shock, both ventricles weak";
const HEART: NumberKey[] = ["map", "pulse_pressure", "pcwp", "cvp", "native_co", "total_flow"];

export const DEVICES: Device[] = [
  {
    id: "va-ecmo",
    name: "VA-ECMO (femoral)",
    short: "VA-ECMO",
    family: "VA-ECMO",
    line: "Takes over the heart and the lungs, but makes the left ventricle push against more pressure.",
    path: ["Right atrium", "Pump", "Oxygenator", "Femoral artery"],
    effects: [
      { what: "Systemic flow", dir: "up", why: "The pump adds its flow to whatever the heart still ejects." },
      { what: "LV afterload", dir: "up", why: "Blood returned to the femoral artery runs back up the aorta toward the aortic valve." },
      { what: "LV filling pressure", dir: "up", why: "A weak LV cannot eject against that pressure, so blood backs up into the lungs." },
      { what: "RV preload", dir: "down", why: "Blood is drained before it reaches the RV." },
      { what: "Oxygen delivery", dir: "up", why: "The circuit has an oxygenator: FdO₂ sets oxygen, sweep gas clears CO₂." },
    ],
    comparisons: [
      {
        label: "Starting VA-ECMO", before: "shock", after: "va_ecmo", beforeLabel: "No device", afterLabel: "VA-ECMO", patient: SHOCK,
        notice: "The loop moves up and to the right and gets narrow. MAP and total flow are better, yet the wedge is higher and the pulse pressure is smaller.",
      },
      {
        label: "Adding an LV vent", before: "va_ecmo", after: "va_ecmo_vented", beforeLabel: "VA-ECMO alone", afterLabel: "VA-ECMO + microaxial pump", patient: `${SHOCK}, already on VA-ECMO`,
        notice: "Same ECMO speed. The microaxial pump empties the LV, so the loop moves back to the left and the wedge falls. The arterial line goes flat because the pumps now carry all the flow.",
      },
    ],
    numbers: HEART,
    dependsOn: "Venous drainage. The pump can only return what it can drain, so an empty patient, tamponade or a kinked cannula drops the flow.",
    console: "RPM is what you set and flow is what you get. Flow falls when drainage is poor or when arterial pressure is high.",
    watch: [
      { see: "Pulse pressure under about 10 mmHg, wedge rising, aortic valve barely opening", think: "LV distension. Can ECMO flow come down? Does the LV need a vent?" },
      { see: "Right hand saturation low, leg saturation normal", think: "Differential hypoxemia. The heart is recovering and ejecting blood from sick lungs to the brain. Always sample the right radial." },
      { see: "Drainage line shaking, flow dropping", think: "Chatter: not enough blood to drain. Look for the cause before adding RPM." },
      { see: "Cannulated leg cold or pale", think: "Limb ischemia. Check for a distal perfusion cannula and its flow." },
    ],
    caution: "Significant aortic regurgitation (the returned flow fills the LV), aortic dissection, or no route to recovery, transplant or durable support.",
    check: { q: "You raise ECMO flow and MAP improves. Why might the chest X-ray get worse?", a: "Higher aortic pressure is higher afterload. If the LV cannot eject against it, LV and left atrial pressure climb and fluid moves into the lungs." },
  },
  {
    id: "central-va-ecmo",
    name: "Central VA-ECMO",
    short: "Central VA-ECMO",
    family: "VA-ECMO",
    caseSearch: "central VA-ECMO",
    line: "The same circuit as femoral VA-ECMO, but the surgeon places the cannulas directly in the right atrium and the ascending aorta. Most often used when a heart cannot come off bypass after surgery.",
    path: ["Right atrium", "Pump", "Oxygenator", "Ascending aorta"],
    effects: [
      { what: "Systemic flow", dir: "up", why: "Large cannulas close to the heart drain and return blood easily, so full flow is easier to reach." },
      { what: "Oxygen to the brain and right arm", dir: "up", why: "Oxygenated blood enters before the arch vessels, so differential hypoxemia is not expected." },
      { what: "LV afterload", dir: "up", why: "Blood runs forward along the aorta, but aortic pressure still rises and the LV still has to beat it." },
      { what: "LV filling pressure", dir: "up", why: "A weak LV distends here too. With the chest open, the surgeon can add a vent directly." },
      { what: "RV preload", dir: "down", why: "Blood is drained before it reaches the RV." },
    ],
    comparisons: [
      { label: "Starting central VA-ECMO", before: "shock", after: "central_va_ecmo", beforeLabel: "No device", afterLabel: "Central VA-ECMO", patient: SHOCK, notice: "For the LV this looks like femoral VA-ECMO: MAP and flow improve, but the loop is narrow and the wedge is higher. Forward flow in the aorta does not mean an unloaded LV." },
      { label: "Adding a surgical LV vent", before: "central_va_ecmo", after: "central_va_ecmo_vented", beforeLabel: "Central VA-ECMO", afterLabel: "Central VA-ECMO + LV vent", patient: `${SHOCK}, already on central VA-ECMO`, notice: "Same ECMO speed. The vent drains the LV into the venous line, so the wedge falls and the LV is less full. The heart ejects even less, because the vent takes the blood first." },
      { label: "Femoral or central return", before: "femoral_return_sick_lungs", after: "central_return_sick_lungs", beforeLabel: "Femoral return", afterLabel: "Central return", patient: "Virtual patient whose weak heart still ejects blood from sick lungs", notice: "Same patient, same speed. The pressures are identical, so the two curves overlap. Only the saturation changes. It is measured at the right hand. With femoral return it is low, because the heart sends poorly oxygenated blood to the head and arms. With central return it is normal." },
    ],
    numbers: ["map", "pulse_pressure", "pcwp", "cvp", "native_co", "total_flow", "sao2"],
    dependsOn: "Venous drainage, as with any VA-ECMO. After heart surgery, a sudden drop in drainage is bleeding or tamponade until proven otherwise.",
    console: "Same console: RPM is what you set and flow is what you get. Track chest tube output with every flow check.",
    watch: [
      { see: "Chatter, flow dropping, CVP high after surgery", think: "Tamponade, even if the chest is open and packed. Echo and call the surgeon now." },
      { see: "Chatter with a low CVP and full chest drains", think: "Bleeding. It is the main price of central cannulation. Replace blood, check clotting and call the surgeon." },
      { see: "Pulse pressure under about 10 mmHg, wedge rising, aortic valve barely opening", think: "LV distension. Does the LV need a vent, or can flow come down?" },
      { see: "Any tension or movement of the cannulas", think: "They are held by sutures in the heart and aorta. Dislodgement is immediate and catastrophic. Turn the patient only with the team." },
      { see: "Fever, rising white cells, cloudy drainage", think: "Mediastinal infection, more likely the longer the chest stays open." },
    ],
    caution: "It needs a surgeon and an open or reopened chest, both to start and to remove. Major bleeding is more common than with femoral cannulation, limb ischemia less common. Significant aortic regurgitation, aortic dissection and a heavily calcified aorta are problems here too.",
    check: { q: "On central VA-ECMO the right hand saturation is 100% and flow is forward in the aorta. Can the LV still distend?", a: "Yes. The LV faces the raised aortic pressure wherever the blood is returned. Watch pulse pressure, wedge and aortic valve opening, just as with femoral VA-ECMO." },
    tryIt: "In any case without ECMO: Escalate / change support, then Central VA-ECMO.",
  },
  {
    id: "vv-ecmo",
    name: "VV-ECMO",
    short: "VV-ECMO",
    family: "VV-ECMO",
    line: "Supports the lungs only. The heart still does all the pumping.",
    path: ["Vena cava", "Pump", "Oxygenator", "Right atrium"],
    effects: [
      { what: "Arterial oxygen", dir: "up", why: "Blood reaches the lungs already oxygenated. The share matters: ECMO flow compared with cardiac output." },
      { what: "PaCO₂", dir: "down", why: "Controlled by sweep gas. More sweep, less CO₂." },
      { what: "Systemic flow", dir: "same", why: "Blood is taken from and returned to the venous side, so no flow is added." },
      { what: "LV and RV load", dir: "same", why: "Little direct change. Better oxygen and gentler ventilation can help the RV indirectly." },
    ],
    comparisons: [
      {
        label: "Starting VV-ECMO", before: "ards", after: "vv_ecmo", beforeLabel: "Ventilator only", afterLabel: "VV-ECMO", patient: "Virtual patient with severe ARDS and a normal heart",
        notice: "The loop and the arterial line hardly move. The gases are what change.",
      },
    ],
    numbers: ["sao2", "paco2", "svo2", "map", "total_flow"],
    dependsOn: "The patient's own heart. If the heart fails, VV-ECMO delivers no extra pressure or flow.",
    console: "Low oxygen: think ECMO flow, cardiac output and hemoglobin. High CO₂: think sweep gas. Read the pressure drop across the oxygenator as its health.",
    watch: [
      { see: "Pre-oxygenator saturation rising while the patient's saturation falls", think: "Recirculation: the drainage cannula is taking back oxygenated blood. Check cannula position. More RPM can make it worse." },
      { see: "Pressure drop across the oxygenator climbing, post-oxygenator gas worsening", think: "The membrane is clotting. Plan an exchange." },
      { see: "Saturation falls while the circuit looks unchanged", think: "Cardiac output may have gone up (fever, sepsis), so ECMO now covers a smaller share of it." },
    ],
    caution: "Shock from a failing heart. That patient needs circulatory support, not only gas exchange.",
    check: { q: "The PaCO₂ is 70 on VV-ECMO. Which control do you reach for first?", a: "Sweep gas. CO₂ removal follows sweep. Oxygenation follows blood flow. Bring CO₂ down gradually." },
  },
  {
    id: "microaxial",
    name: "Percutaneous microaxial pump (left-sided)",
    short: "Percutaneous microaxial",
    family: "Microaxial pump",
    caseSearch: "Percutaneous microaxial pump",
    line: "Sits across the aortic valve and moves blood out of the LV into the aorta. It supports flow and unloads the LV at the same time.",
    path: ["Left ventricle", "Pump across the aortic valve", "Ascending aorta"],
    effects: [
      { what: "LV filling pressure", dir: "down", why: "The pump draws from the LV through the whole beat, not only in systole." },
      { what: "LV work and oxygen demand", dir: "down", why: "The loop shifts left and its area shrinks." },
      { what: "Systemic flow", dir: "up", why: "Depends on P-level and on the pressure difference between aorta and LV." },
      { what: "Pulse pressure", dir: "down", why: "The more the pump does, the less the aortic valve opens. Flat is expected at high support." },
      { what: "RV preload", dir: "up", why: "More flow out means more blood returning to the right side. A weak RV may not cope." },
    ],
    comparisons: [
      { label: "Starting the pump", before: "shock", after: "microaxial", beforeLabel: "No device", afterLabel: "Percutaneous pump", patient: SHOCK, notice: "The right edge of the loop moves left (the LV is less full) and the square corners go, because the pump removes blood even while the valves are closed. The wedge falls as MAP rises." },
    ],
    numbers: HEART,
    dependsOn: "A filled LV. That needs volume and an RV able to send blood across the lungs. It does not oxygenate.",
    console: "Placement signal shows where the pump sits. Motor current should pulse with the heartbeat. Purge fluid keeps blood out of the motor, so watch purge flow and pressure.",
    watch: [
      { see: "Suction alarm, flow drops", think: "The inlet has run out of blood. Lower the P-level, then ask why: volume, RV failure, tamponade or position." },
      { see: "Ventricular waveform on the placement signal, or a flat motor current with a pulsing patient", think: "The pump has moved. Confirm with echo before repositioning." },
      { see: "Dark urine, rising plasma free hemoglobin", think: "Hemolysis. Check position, suction and P-level." },
      { see: "CVP rising while pump flow falls", think: "The RV cannot fill the LV. The problem is on the right side." },
    ],
    caution: "LV thrombus, a mechanical aortic valve, or severe aortic stenosis or regurgitation.",
    check: { q: "Suction alarm at P8 with a CVP of 18. Is fluid the answer?", a: "Probably not. A high CVP with an empty LV points to RV failure or tamponade. Lower the P-level, get an echo and treat the right side." },
  },
  {
    id: "microaxial-surgical",
    name: "Surgical microaxial pump (5.5 L/min class)",
    short: "Surgical microaxial",
    family: "Microaxial pump",
    caseSearch: "Surgical microaxial pump",
    line: "A larger version of the left-sided microaxial pump. A surgeon places it through a graft on the axillary artery, so it can carry the full output of the LV and the patient can get out of bed.",
    path: ["Left ventricle", "Pump across the aortic valve", "Ascending aorta"],
    effects: [
      { what: "Systemic flow", dir: "up", why: "Up to about 5.5 L/min, enough to replace the output of the LV in many adults." },
      { what: "LV filling pressure", dir: "down", why: "More flow out of the LV means stronger unloading than with the percutaneous pump." },
      { what: "LV work and oxygen demand", dir: "down", why: "The loop shifts left and its area shrinks." },
      { what: "Pulse pressure", dir: "down", why: "The aortic valve often stays shut. A flat line with a good MAP can be normal here." },
      { what: "RV preload", dir: "up", why: "The RV must now send all of that flow across the lungs. A weak RV shows itself quickly." },
    ],
    comparisons: [
      { label: "Starting the surgical pump", before: "shock", after: "microaxial_surgical", beforeLabel: "No device", afterLabel: "Surgical pump", patient: SHOCK, notice: "MAP and flow rise while the wedge falls. The arterial line goes flat because the pump carries all the flow and the aortic valve stays shut." },
      { label: "Percutaneous or surgical", before: "microaxial", after: "microaxial_surgical", beforeLabel: "Percutaneous pump", afterLabel: "Surgical pump", patient: SHOCK, notice: "Same patient, both pumps at P8. The larger pump gives more flow, a higher MAP and a lower wedge." },
    ],
    numbers: HEART,
    dependsOn: "A filled LV, which needs volume and a working RV. The bigger the pump, the more blood the RV has to deliver. It does not oxygenate.",
    console: "Same console as the percutaneous pump: P-level, placement signal, motor current and purge. The inlet sits deeper, about 5 cm below the aortic valve, and there is no pigtail.",
    watch: [
      { see: "Suction alarm, flow drops", think: "The inlet has run out of blood. Lower the P-level, then ask why: volume, RV failure, tamponade or position." },
      { see: "CVP rising while pump flow falls", think: "The RV cannot keep up. Treat the right side before turning the pump up." },
      { see: "Swelling or bleeding at the shoulder or upper chest", think: "Hematoma at the axillary graft. Check hemoglobin and the arm's nerves and pulses, and call the surgeon." },
      { see: "Flow or placement signal changes after the patient moves or walks", think: "The pump may have moved. Confirm with echo before repositioning." },
      { see: "Dark urine, rising plasma free hemoglobin", think: "Hemolysis. Less common with the larger pump, so look hard for malposition, suction or clot." },
    ],
    caution: "LV thrombus, a mechanical aortic valve, or severe aortic stenosis or regurgitation. The axillary artery must be large enough, about 7 mm (some centers accept 6). It takes a trip to the operating room, so it is not the first choice in a crashing patient. In the US it is labeled for up to 14 days.",
    check: { q: "Surgical pump at P8: MAP 80, wedge 14, arterial line flat, lactate falling. Is the flat line a problem?", a: "Not by itself. The pump is doing the work of the LV, so the aortic valve may not open. Judge it by MAP, perfusion and pump signals, and check by echo for clot and whether the valve opens at times." },
    tryIt: "Surgical microaxial pump, day 6: waiting for a heart. Or, in any case without a left-sided pump: Escalate / change support, then Surgical microaxial pump.",
  },
  {
    id: "right-microaxial",
    name: "Right-sided microaxial pump",
    short: "RV microaxial pump",
    family: "Microaxial pump",
    caseSearch: "Right-sided microaxial pump",
    line: "The same idea turned around for the RV: a pump on a venous catheter takes blood before the right ventricle and delivers it into the pulmonary artery.",
    path: ["Inferior vena cava / right atrium", "Pump across the tricuspid and pulmonary valves", "Pulmonary artery"],
    effects: [
      { what: "CVP", dir: "down", why: "Blood leaves the right atrium without needing the RV, so the liver and kidneys decongest." },
      { what: "RV work", dir: "down", why: "The RV has less to pump while it recovers." },
      { what: "LV preload", dir: "up", why: "Blood finally crosses the lungs. The LV can only pump what reaches it." },
      { what: "Systemic flow", dir: "up", why: "Indirectly: the pump feeds the LV, and the LV does the rest. Pulse pressure rises too, unlike with left-sided pumps." },
      { what: "Oxygen", dir: "same", why: "No oxygenator. Sick lungs still need another plan." },
    ],
    comparisons: [
      { label: "RV failure, good LV", before: "rv_infarct", after: "right_microaxial", beforeLabel: "No device", afterLabel: "Right-sided pump", patient: "Virtual patient with isolated RV failure and a good LV", notice: "This is the LV loop. The LV was healthy but empty. With the pump feeding it, the loop widens, MAP and pulse pressure rise, and CVP falls. The wedge goes up, but only from very low to normal." },
      { label: "Weak LV as well", before: "shock", after: "right_microaxial_weak_lv", beforeLabel: "No device", afterLabel: "Right-sided pump alone", patient: SHOCK, notice: "Same pump, wrong patient. The weak LV cannot pass the extra blood on, so flow and MAP hardly change while the wedge climbs. This patient needs the left side supported first, or both sides." },
    ],
    numbers: HEART,
    dependsOn: "Volume in the right atrium, lungs that let blood through, and an LV that can accept the flow.",
    console: "Same console as the left-sided pump: P-level, flow, motor current and purge. The displayed flow is an estimate and has been wrong when the pump's sensor drifts, so check it against the patient and imaging.",
    watch: [
      { see: "Pump flow turned up, wedge rising, oxygen falling, pink frothy secretions", think: "The LV cannot keep up. Lower the P-level and support the left side." },
      { see: "Suction alarm with a low CVP", think: "The right atrium is empty. Lower the P-level and give volume if the patient needs it." },
      { see: "Pump runs but CVP climbs and MAP falls", think: "The outlet may have slipped back into the RV. Check position with echo or X-ray." },
      { see: "Dark urine, rising plasma free hemoglobin", think: "Hemolysis. Check position, suction and P-level." },
      { see: "CVP low, pulse pressure good, flow steady at a low P-level", think: "The RV may be recovering. Discuss a wean." },
    ],
    caution: "Clot in the right atrium or vena cava, a mechanical right-sided valve, severe tricuspid or pulmonary valve disease, or a vena cava filter in the way of a femoral pump. Meant for days, labeled up to 14. The femoral version keeps the patient in bed. The jugular version leaves the legs free.",
    check: { q: "After an inferior infarct: CVP 18, wedge 5, MAP 54, clear lungs. Why would a left-sided pump disappoint here?", a: "The LV is empty because the RV is not filling it. A left-sided pump would only suck down on an empty chamber. Support the right side and the LV has blood to pump." },
  },
  {
    id: "dual-lumen-rvad",
    name: "Percutaneous dual-lumen RVAD",
    short: "Dual-lumen RVAD",
    family: "Temporary VAD / BiVAD",
    caseSearch: "Temporary RVAD",
    line: "One cannula through the neck, with one channel inside the other. It drains the right atrium, and a pump outside the body sends the blood back down into the pulmonary artery, past the RV.",
    path: ["Right atrium (outer channel)", "Pump outside the body", "Oxygenator, if added", "Pulmonary artery (inner channel)"],
    effects: [
      { what: "CVP", dir: "down", why: "The outer channel empties the right atrium, so the liver and kidneys decongest." },
      { what: "RV work", dir: "down", why: "Blood goes around the RV, which has less to pump while it recovers." },
      { what: "LV preload", dir: "up", why: "Blood crosses the lungs again. Good if the LV works, flooding if it does not." },
      { what: "Systemic flow", dir: "up", why: "Indirectly: the pump feeds the LV, and the LV does the rest." },
      { what: "Oxygen", dir: "same", why: "No change with the pump alone. An oxygenator can be added to the circuit, and then it also supports the lungs." },
    ],
    comparisons: [
      { label: "RV failure, good LV", before: "rv_infarct", after: "rvad", beforeLabel: "No device", afterLabel: "Dual-lumen RVAD", patient: "Virtual patient with isolated RV failure and a good LV", notice: "This is the LV loop. The LV was healthy but empty. Once the pump delivers blood across the lungs, the loop widens, MAP and pulse pressure rise, and CVP falls. The wedge goes from very low to normal." },
      { label: "Adding an oxygenator", before: "rvad_sick_lungs", after: "rvad_oxygenator", beforeLabel: "RVAD alone", afterLabel: "RVAD + oxygenator", patient: "Same RV failure, now with sick lungs too, already on the RVAD", notice: "Same speed. Saturation rises and PaCO₂ falls because blood is oxygenated before it reaches the lungs. Flow and MAP drop slightly because the oxygenator adds resistance, so the speed may need to go up." },
    ],
    numbers: ["map", "pulse_pressure", "pcwp", "cvp", "total_flow", "sao2", "paco2"],
    dependsOn: "Volume in the right atrium, the tip staying in the main pulmonary artery, lungs that let blood through, and an LV that can accept the flow.",
    console: "RPM is what you set and flow is what you get, usually up to about 4.5 L/min. With an oxygenator, sweep gas controls CO₂. Note the cannula depth at the neck every shift.",
    watch: [
      { see: "Pump runs but CVP climbs and MAP falls", think: "The tip may have slipped back into the RV, so blood is no longer going past it. Check with echo or X-ray before repositioning." },
      { see: "Flow turned up, wedge rising, oxygen falling, pink frothy secretions", think: "The LV cannot keep up. Lower the speed and support the left side." },
      { see: "Line shaking, flow dropping, low CVP", think: "The right atrium is empty. Lower the speed, then ask why: volume or bleeding." },
      { see: "Swollen face, neck or arms", think: "The large cannula may be blocking the superior vena cava, or there is clot around it. Get imaging." },
      { see: "Dark urine, rising plasma free hemoglobin", think: "Hemolysis. Check speed, position and clot in the circuit." },
    ],
    caution: "A blocked or clotted right internal jugular vein or superior vena cava, clot in the right heart, a mechanical right-sided valve, severe pulmonary regurgitation, or fixed high pulmonary vascular resistance. It crosses the tricuspid valve and can make it leak. A weak LV needs its own support. The groins stay free, so selected patients can sit up and walk.",
    check: { q: "RV failure and severe ARDS after a big infarct, with a good LV. Why might one neck cannula be enough?", a: "The pump takes over for the RV, and an oxygenator in the same circuit takes over for the lungs. The LV can still do its own work, so nothing has to push against it, unlike VA-ECMO." },
  },
  {
    id: "iabp",
    name: "Intra-aortic balloon pump",
    short: "IABP",
    family: "IABP",
    line: "A balloon in the descending aorta that inflates in diastole and deflates just before systole. It helps the heart but does not replace it.",
    path: ["Inflates at the dicrotic notch", "Pushes blood to the coronaries", "Deflates before systole", "Lower afterload"],
    effects: [
      { what: "Diastolic pressure", dir: "up", why: "Inflation raises pressure when the coronary arteries fill." },
      { what: "LV afterload", dir: "down", why: "Deflation leaves a lower pressure for the next beat to eject against." },
      { what: "Systemic flow", dir: "up", why: "Modest: usually about 0.5 L/min, up to 1." },
      { what: "LV filling pressure", dir: "down", why: "A small fall, because the LV empties a little better." },
    ],
    comparisons: [
      { label: "Starting the balloon 1:1", before: "shock", after: "iabp", beforeLabel: "No device", afterLabel: "IABP", patient: SHOCK, notice: "Look at the arterial line first: a second peak appears in diastole. The loop gets slightly shorter and wider, a small change next to the pumps." },
    ],
    numbers: HEART,
    dependsOn: "A heart that still ejects and a rhythm the console can follow. With no native output there is nothing to assist.",
    console: "Trigger, ratio and timing. Switch to 1:2 to check timing, so you can compare an assisted beat with an unassisted one.",
    watch: [
      { see: "Diastolic peak starts before the notch", think: "Early inflation: the aortic valve is forced shut and stroke volume falls." },
      { see: "Diastolic peak starts well after the notch", think: "Late inflation: less augmentation." },
      { see: "Next systolic upstroke is slow and its peak is high", think: "Late deflation: the heart is ejecting against a full balloon. The most harmful error." },
      { see: "Gas loss alarm, or blood in the helium line", think: "Balloon rupture. Stop pumping and call for removal." },
    ],
    caution: "Significant aortic regurgitation (inflation pushes blood back into the LV), aortic dissection, or severe peripheral artery disease.",
    check: { q: "Why is the balloon harmful in aortic regurgitation?", a: "It raises aortic pressure in diastole, exactly when the leaking valve lets blood fall back into the LV." },
  },
  {
    id: "durable-lvad",
    name: "Durable LVAD",
    short: "Durable LVAD",
    family: "Durable LVAD",
    line: "An implanted pump from the LV apex to the aorta. The patient goes home with it, often with little or no pulse.",
    path: ["LV apex", "Centrifugal pump", "Outflow graft", "Ascending aorta"],
    effects: [
      { what: "LV filling pressure", dir: "down", why: "Continuous drainage from the apex." },
      { what: "Systemic flow", dir: "up", why: "Rises with speed, falls when the aortic pressure is high." },
      { what: "Pulse pressure", dir: "down", why: "Use a Doppler opening pressure or an arterial line. A cuff may not read." },
      { what: "RV preload", dir: "up", why: "The RV must now handle the full pump output with no help of its own." },
    ],
    comparisons: [
      { label: "Pump running", before: "advanced_hf", after: "durable_lvad", beforeLabel: "No device", afterLabel: "Durable LVAD", patient: "Virtual patient with advanced heart failure and a working RV", notice: "The loop shifts left and turns into a triangle: blood leaves through the pump for the whole beat, not only in systole. The small ripples on the arterial line come from the pump's own speed changes, not from the heart." },
    ],
    numbers: HEART,
    dependsOn: "LV preload in, reasonable pressure out. It is preload dependent and afterload sensitive.",
    console: "Speed is set. Power is measured. Flow is estimated from speed and power, so it can be wrong. Pulsatility index (PI) shows how much the LV still fills and squeezes.",
    watch: [
      { see: "Low flow, low PI", think: "Not enough filling: bleeding, dehydration, RV failure, tamponade or suction." },
      { see: "Low flow with a high MAP", think: "Afterload. Treat the blood pressure." },
      { see: "Power climbing or spiking, estimated flow falsely high, dark urine", think: "Pump thrombosis." },
      { see: "Flow and PI drifting down over weeks", think: "Outflow graft obstruction or twist. Needs imaging." },
    ],
    caution: "Do not judge perfusion by the pulse. Check MAP, mental status, skin, lactate and the controller. Ask for help early.",
    check: { q: "The controller shows flow of 8 L/min and high power, but the patient looks poorly perfused. Do you trust the flow?", a: "No. Flow is calculated from power. If clot makes the motor work harder, power rises and the displayed flow is falsely high." },
  },
  {
    id: "temporary-vad",
    name: "Temporary VADs (RVAD, LVAD, BiVAD)",
    short: "Temporary VAD",
    family: "Temporary VAD / BiVAD",
    line: "Short-term pumps for one ventricle or both. Decide which side is failing before choosing.",
    path: ["RVAD: right atrium → pulmonary artery", "LVAD: left atrium or LV → aorta", "BiVAD: both"],
    effects: [
      { what: "RVAD: CVP", dir: "down", why: "Blood is taken from the right atrium past the failing RV." },
      { what: "RVAD: LV preload", dir: "up", why: "Blood finally reaches the left side. Good if the LV works, flooding if it does not." },
      { what: "LVAD: LV filling pressure", dir: "down", why: "Drains the left side directly." },
      { what: "LVAD: RV preload", dir: "up", why: "Extra venous return can unmask RV failure." },
      { what: "Oxygen", dir: "same", why: "No change unless an oxygenator is added, usually on the RVAD circuit." },
    ],
    comparisons: [
      { label: "RVAD", before: "rv_infarct", after: "rvad", beforeLabel: "No device", afterLabel: "RVAD", patient: "Virtual patient with isolated RV failure and a good LV", notice: "This is the LV loop. The LV was healthy but empty. Once the RVAD delivers blood to it, the loop widens and pressure returns." },
      { label: "LVAD from the LV", before: "shock", after: "temp_lvad", beforeLabel: "No device", afterLabel: "Temporary LVAD", patient: SHOCK, notice: "Strong unloading. The loop moves left, the wedge falls, and the aortic valve stays shut." },
    ],
    numbers: HEART,
    dependsOn: "The other ventricle. An RVAD needs a left side that can accept the flow. An LVAD needs an RV that can supply it.",
    console: "RPM and flow for each pump. With a BiVAD, keep right flow at or a little below left flow.",
    watch: [
      { see: "RVAD flow turned up, wedge rising, pink frothy secretions", think: "The left side cannot keep up. Lower the RVAD or support the LV." },
      { see: "LVAD chatter with a high CVP", think: "RV failure or tamponade, not low volume." },
      { see: "Both pumps losing flow after surgery, CVP high", think: "Tamponade until proven otherwise. Echo and call the surgeon." },
      { see: "Pump stops", think: "Clamp, hand crank, call for help. A stopped pump lets blood run backward." },
    ],
    caution: "Fixed high pulmonary vascular resistance (the RVAD pushes against it), or severe tricuspid or pulmonary valve disease when the cannula has to cross those valves.",
    check: { q: "CVP 20, wedge 6, MAP 55. Which side needs help?", a: "The right. High pressure before the RV and low pressure after it means blood is not crossing. LV support alone would only cause suction." },
  },
  {
    id: "la-fa",
    name: "Percutaneous LA-FA VAD",
    short: "LA-FA VAD",
    family: "LA-FA VAD",
    line: "Drains the left atrium through a hole made in the atrial septum and returns blood to the femoral artery. It bypasses the LV instead of emptying it directly.",
    path: ["Left atrium (transseptal cannula)", "Pump", "Femoral artery"],
    effects: [
      { what: "Left atrial pressure", dir: "down", why: "Drained directly, so the lungs decompress." },
      { what: "LV afterload", dir: "up", why: "Femoral return raises aortic pressure, as with VA-ECMO." },
      { what: "Systemic flow", dir: "up", why: "Up to about 4 to 5 L/min." },
      { what: "Flow through the aortic valve", dir: "down", why: "Less blood reaches the LV and the pressure it faces is higher." },
      { what: "Oxygen", dir: "same", why: "It pumps blood already oxygenated by the lungs. No oxygenator unless added." },
    ],
    comparisons: [
      { label: "Starting LA-FA support", before: "shock", after: "la_fa", beforeLabel: "No device", afterLabel: "LA-FA VAD", patient: SHOCK, notice: "Compare with VA-ECMO: both raise MAP and narrow the loop, but here the wedge falls because the left atrium is being drained." },
    ],
    numbers: HEART,
    dependsOn: "A working RV and working lungs. The pump moves only what reaches the left atrium.",
    console: "RPM, flow and the pump infusate. Look at the color of the inflow blood: it should be bright red.",
    watch: [
      { see: "Inflow blood turns dark, saturation falls, wedge rises", think: "The cannula has slipped back into the right atrium and is sending venous blood to the body. Lower the speed and reposition under imaging." },
      { see: "Chatter, low flow", think: "Empty left atrium: volume or RV failure. More speed will not help." },
      { see: "Cannulated leg cold, NIRS falling", think: "Limb ischemia." },
    ],
    caution: "Left atrial thrombus, severe RV failure, significant aortic regurgitation, or severe peripheral artery disease.",
    check: { q: "Both VA-ECMO and LA-FA return blood to the femoral artery. Why does the wedge behave differently?", a: "VA-ECMO drains the right atrium, so the left side has no direct outlet. LA-FA drains the left atrium itself." },
  },
];

/** At-a-glance table. Flows are usual clinical ranges, not model output. */
export const GLANCE: { id: string; name: string; from: string; flow: string; lvFilling: Direction; afterload: Direction; rv: string; gas: string; snapshot?: SnapshotKey }[] = [
  { id: "iabp", name: "IABP", from: "Balloon in the aorta", flow: "+0.5 to 1", lvFilling: "down", afterload: "down", rv: "No", gas: "No", snapshot: "iabp" },
  { id: "microaxial", name: "Microaxial, percutaneous", from: "LV → aorta", flow: "up to about 4", lvFilling: "down", afterload: "same", rv: "No", gas: "No", snapshot: "microaxial" },
  { id: "microaxial-surgical", name: "Microaxial, surgical", from: "LV → aorta", flow: "up to about 5.5", lvFilling: "down", afterload: "same", rv: "No", gas: "No", snapshot: "microaxial_surgical" },
  { id: "la-fa", name: "LA-FA VAD", from: "LA → femoral artery", flow: "4 to 5", lvFilling: "down", afterload: "up", rv: "No", gas: "Only if added", snapshot: "la_fa" },
  { id: "va-ecmo", name: "VA-ECMO, femoral", from: "RA → femoral artery", flow: "3 to 6", lvFilling: "up", afterload: "up", rv: "Yes, bypasses it", gas: "Yes", snapshot: "va_ecmo" },
  { id: "central-va-ecmo", name: "VA-ECMO, central", from: "RA → ascending aorta", flow: "3 to 6", lvFilling: "up", afterload: "up", rv: "Yes, bypasses it", gas: "Yes", snapshot: "central_va_ecmo" },
  { id: "temporary-vad", name: "Temporary LVAD", from: "LA or LV → aorta", flow: "4 to 6", lvFilling: "down", afterload: "up", rv: "No", gas: "No", snapshot: "temp_lvad" },
  { id: "right-microaxial", name: "Microaxial, right-sided", from: "RA → pulmonary artery", flow: "up to about 4", lvFilling: "up", afterload: "same", rv: "Yes", gas: "No" },
  { id: "dual-lumen-rvad", name: "RVAD, dual-lumen cannula", from: "RA → pulmonary artery", flow: "up to about 4.5", lvFilling: "up", afterload: "same", rv: "Yes", gas: "Only if added" },
  { id: "temporary-vad", name: "RVAD, surgical", from: "RA → pulmonary artery", flow: "up to about 5", lvFilling: "up", afterload: "same", rv: "Yes", gas: "Only if added" },
  { id: "durable-lvad", name: "Durable LVAD", from: "LV apex → aorta", flow: "4 to 6", lvFilling: "down", afterload: "up", rv: "No", gas: "No" },
  { id: "vv-ecmo", name: "VV-ECMO", from: "Vena cava → RA", flow: "3 to 6, none added", lvFilling: "same", afterload: "same", rv: "No", gas: "Yes" },
];

export const NUMBER_LABELS: Record<NumberKey, { label: string; unit: string }> = {
  map: { label: "MAP", unit: "mmHg" },
  pulse_pressure: { label: "Pulse pressure", unit: "mmHg" },
  pcwp: { label: "Wedge (PCWP)", unit: "mmHg" },
  cvp: { label: "CVP", unit: "mmHg" },
  native_co: { label: "Flow through aortic valve", unit: "L/min" },
  total_flow: { label: "Total flow to the body", unit: "L/min" },
  sao2: { label: "Arterial saturation", unit: "%" },
  paco2: { label: "PaCO₂", unit: "mmHg" },
  svo2: { label: "Venous saturation (SvO₂)", unit: "%" },
};

export const REFERENCES = [
  "Burkhoff D, Sayer G, Doshi D, Uriel N. Hemodynamics of Mechanical Circulatory Support. J Am Coll Cardiol. 2015;66(23):2663-2674.",
  "Wong ASK, Sin SWC. Short-term mechanical circulatory support (intra-aortic balloon pump, Impella, extracorporeal membrane oxygenation, TandemHeart): a review. Ann Transl Med. 2020;8(13):829.",
  "Lorusso R, Shekar K, MacLaren G, et al. ELSO Interim Guidelines for Venoarterial Extracorporeal Membrane Oxygenation in Adult Cardiac Patients. ASAIO J. 2021;67(8):827-844.",
  "Jayaraman AL, Cormican D, Shah P, Ramakrishna H. Cannulation strategies in adult veno-arterial and veno-venous extracorporeal membrane oxygenation: Techniques, limitations, and special considerations. Ann Card Anaesth. 2017;20(Suppl 1):S11-S18.",
  "Chilingarashvili G, Maisuradze G, Shah A, et al. Peripheral Versus Central Cannulation for Venoarterial Extracorporeal Membrane Oxygenation (VA-ECMO): A Meta-Analysis of Bleeding and Vascular Complications. Cureus. 2026;18(1):e101271.",
  "Tonna JE, Abrams D, Brodie D, et al. Management of Adult Patients Supported with Venovenous Extracorporeal Membrane Oxygenation (VV ECMO): Guideline from the Extracorporeal Life Support Organization (ELSO). ASAIO J. 2021;67(6):601-610.",
  "Salna M, Garan AR, Kirtane AJ, et al. Novel percutaneous dual-lumen cannula-based right ventricular assist device provides effective support for refractory right ventricular failure after left ventricular assist device implantation. Interact Cardiovasc Thorac Surg. 2020. PMID 31986207.",
  "Saeed D, Feldman D, El Banayosy A, et al. The 2023 International Society for Heart and Lung Transplantation Guidelines for Mechanical Circulatory Support: A 10-Year Update. J Heart Lung Transplant. 2023;42(7):e1-e222.",
];
