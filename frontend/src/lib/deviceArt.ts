import paths from "@/data/deviceArtPaths.json";

/**
 * Anatomical illustrations on /devices: 3D renders of simplified devices inside a heart and vessels built
 * from real scans (HuBMAP Human Reference Atlas, Visible Human male, CC BY 4.0). The scenes are in
 * tools/device-art. Coordinates are in thousandths of the square image; blood paths come from the 3D
 * scene (deviceArtPaths.json), so flow stays inside the device. Generic device names only.
 */
type Pt = [number, number];
export type ArtLabel = { text: string; sub?: string; at: Pt; side: "left" | "right"; y: number; tone?: "device" | "flow" };
export type Arrow = { from: Pt; via: Pt; to: Pt };
export type ArtPhase = { title: string; text: string; arrows: Arrow[] };
export type DeviceArt = {
  image: string;
  alt: string;
  detail: { image: string; alt: string; title: string; caption: string };
  /** Main function, one sentence. */
  fn: string;
  labels: ArtLabel[];
  chambers: { text: string; at: Pt }[];
  /** Blood paths through the device, in the direction of flow. */
  flow: Pt[][];
  arrows: Arrow[];
  /** For a device that works in time with the heartbeat: `on` is drawn over `image`. */
  pulse?: { image: string; on: ArtPhase; off: ArtPhase };
};

const flow = paths as unknown as Record<string, Pt[][]>;
const art = (file: string) => `/devices/art/${file}.webp`;

export const DEVICE_ART: Record<string, DeviceArt> = {
  "va-ecmo": {
    image: art("va-ecmo"),
    alt: "Body outline with heart and vessels. A blue cannula runs from the right atrium down to the right groin, through a pump and an oxygenator, and a red cannula returns blood to the left femoral artery.",
    detail: { image: art("va-ecmo-detail"), title: "Where the drainage tip sits", alt: "Opened right atrium with a multi-hole drainage cannula coming up from the inferior vena cava", caption: "Up the inferior vena cava into the right atrium. The side holes drain blood before it reaches the RV." },
    fn: "Drains blood from the right atrium, adds oxygen, removes CO₂ and pumps it back into the arteries. It replaces the work of both heart and lungs.",
    labels: [
      { text: "Drainage tip", sub: "right atrium", at: [567, 250], side: "right", y: 200, tone: "device" },
      { text: "Flow runs backward", sub: "up the aorta, toward the heart", at: [618, 411], side: "right", y: 400, tone: "flow" },
      { text: "Return tip", sub: "iliac artery", at: [660, 757], side: "right", y: 690, tone: "device" },
      { text: "Left femoral artery", sub: "red blood goes in", at: [703, 911], side: "right", y: 880 },
      { text: "Oxygenator", sub: "adds O₂, clears CO₂", at: [243, 640], side: "left", y: 610, tone: "device" },
      { text: "Pump", sub: "sets the flow", at: [229, 869], side: "left", y: 760, tone: "device" },
      { text: "Right femoral vein", sub: "dark blood comes out", at: [521, 895], side: "left", y: 890 },
    ],
    chambers: [],
    flow: flow["va-ecmo"],
    arrows: [],
  },
  "central-va-ecmo": {
    image: art("central-va-ecmo"),
    alt: "Heart cut open from the front. A blue cannula with side holes sits in the right atrium, and a red cannula enters the ascending aorta. Both leave through the front of the chest.",
    detail: { image: art("central-va-ecmo-route"), title: "The whole circuit", alt: "Body outline with a blue tube from the right atrium to a pump and an oxygenator, and a red tube back to the ascending aorta", caption: "Placed by a surgeon through the open chest. Nothing goes through the groin." },
    fn: "Drains blood from the right atrium, adds oxygen, removes CO₂ and pumps it straight into the ascending aorta. It replaces the work of both heart and lungs.",
    labels: [
      { text: "Blood in", sub: "side holes in the right atrium", at: [362, 578], side: "left", y: 640, tone: "flow" },
      { text: "Blood out", sub: "ascending aorta, before the arch vessels", at: [452, 205], side: "right", y: 90, tone: "flow" },
      { text: "From the oxygenator", at: [75, 500], side: "left", y: 440, tone: "device" },
      { text: "To the pump", at: [165, 850], side: "left", y: 820, tone: "device" },
      { text: "LV", sub: "still has to beat the higher aortic pressure", at: [735, 560], side: "right", y: 480 },
    ],
    chambers: [{ text: "RA", at: [365, 660] }, { text: "RV", at: [545, 685] }],
    flow: flow["central-va-ecmo"],
    arrows: [{ from: [470, 165], via: [490, 125], to: [525, 80] }],
  },
  "vv-ecmo": {
    image: art("vv-ecmo"),
    alt: "Body outline with heart and vessels. A blue cannula drains the inferior vena cava through the right groin into a pump and an oxygenator, and a red cannula returns blood through the right side of the neck to the right atrium.",
    detail: { image: art("vv-ecmo-detail"), title: "Where the tips sit", alt: "Opened right atrium: return cannula tip from above, drainage cannula tip in the inferior vena cava below", caption: "Return in the right atrium, drainage below it in the vena cava. Too close together, and oxygenated blood is drained again (recirculation)." },
    fn: "Drains venous blood, adds oxygen, removes CO₂ and returns it to the right atrium. The patient's own heart must still pump it to the body.",
    labels: [
      { text: "Right internal jugular vein", sub: "red blood goes in", at: [534, 76], side: "right", y: 60 },
      { text: "Return tip", sub: "right atrium", at: [562, 269], side: "right", y: 200, tone: "device" },
      { text: "Drainage tip", sub: "inferior vena cava, just below the heart", at: [566, 372], side: "right", y: 400, tone: "device" },
      { text: "Oxygenator", sub: "adds O₂, clears CO₂", at: [243, 691], side: "left", y: 640, tone: "device" },
      { text: "Pump", sub: "sets the flow", at: [229, 920], side: "left", y: 800, tone: "device" },
      { text: "Right femoral vein", sub: "dark blood comes out", at: [521, 945], side: "right", y: 900 },
    ],
    chambers: [],
    flow: flow["vv-ecmo"],
    arrows: [],
  },
  microaxial: {
    image: art("microaxial"),
    alt: "Heart cut open from the front. A slim pump lies across the aortic valve: its inlet is in the left ventricle, its outlet in the ascending aorta, and its catheter runs over the aortic arch and down the aorta.",
    detail: { image: art("microaxial-route"), title: "How it gets there", alt: "Body outline with the catheter path from the right groin up the aorta to the heart", caption: "Up from the femoral artery, around the aortic arch and back down through the aortic valve." },
    fn: "Pulls blood out of the left ventricle and pushes it into the aorta, all through the heartbeat.",
    labels: [
      { text: "Catheter", sub: "leads to the console", at: [497, 113], side: "left", y: 120, tone: "device" },
      { text: "Motor", at: [400, 411], side: "left", y: 330, tone: "device" },
      { text: "Blood out", sub: "ascending aorta", at: [432, 464], side: "left", y: 450, tone: "flow" },
      { text: "Aortic valve", sub: "pump lies across it", at: [470, 540], side: "left", y: 580 },
      { text: "Blood in", sub: "inlet, about 3.5 cm below the valve", at: [624, 664], side: "right", y: 560, tone: "flow" },
      { text: "Pigtail", sub: "rests in the ventricle", at: [682, 745], side: "right", y: 730, tone: "device" },
    ],
    chambers: [{ text: "RA", at: [255, 610] }, { text: "RV", at: [500, 850] }, { text: "LV", at: [715, 815] }, { text: "Aorta", at: [322, 268] }],
    flow: flow.microaxial,
    arrows: [
      { from: [735, 690], via: [690, 630], to: [640, 650] },
      { from: [560, 735], via: [570, 690], to: [602, 672] },
      { from: [418, 452], via: [372, 400], to: [350, 335] },
    ],
  },
  "microaxial-surgical": {
    image: art("microaxial-surgical"),
    alt: "Heart cut open from the front. A pump lies across the aortic valve with its inlet deep in the left ventricle and no pigtail. Its catheter leaves the aorta through the innominate artery toward the right shoulder.",
    detail: { image: art("microaxial-surgical-route"), title: "How it gets there", alt: "Body outline with the catheter path from the right axillary artery near the shoulder to the heart", caption: "Through a graft sewn to the right axillary artery, below the collarbone. The legs stay free, so the patient can walk." },
    fn: "Pulls blood out of the left ventricle and pushes it into the aorta, with enough flow to do the whole job of the LV.",
    labels: [
      { text: "Catheter", sub: "to the axillary artery and console", at: [396, 53], side: "left", y: 90, tone: "device" },
      { text: "Motor", at: [430, 386], side: "left", y: 330, tone: "device" },
      { text: "Blood out", sub: "ascending aorta", at: [450, 439], side: "left", y: 450, tone: "flow" },
      { text: "Aortic valve", sub: "pump lies across it", at: [470, 498], side: "left", y: 590 },
      { text: "Blood in", sub: "inlet, about 5 cm below the valve", at: [667, 682], side: "right", y: 600, tone: "flow" },
      { text: "No pigtail", sub: "the tip is short and blunt", at: [697, 714], side: "right", y: 780, tone: "device" },
    ],
    chambers: [{ text: "RA", at: [285, 690] }, { text: "RV", at: [480, 900] }, { text: "LV", at: [700, 830] }, { text: "Aorta", at: [470, 215] }],
    flow: flow["microaxial-surgical"],
    arrows: [
      { from: [742, 647], via: [722, 637], to: [687, 670] },
      { from: [436, 433], via: [402, 379], to: [390, 324] },
    ],
  },
  "right-microaxial": {
    image: art("right-microaxial"),
    alt: "Heart cut open from the front. A curved pump runs from the inferior vena cava through the right atrium, tricuspid valve, right ventricle and pulmonary valve, with its outlet in the pulmonary artery.",
    detail: { image: art("right-microaxial-route"), title: "How it gets there", alt: "Body outline with the catheter path from the right femoral vein up the inferior vena cava to the heart", caption: "Up from the femoral vein through the inferior vena cava. Another version comes down from the right internal jugular vein." },
    fn: "Takes blood before the right ventricle and delivers it into the pulmonary artery, so the left side has blood to pump.",
    labels: [
      { text: "Blood out", sub: "pulmonary artery", at: [615, 182], side: "right", y: 120, tone: "flow" },
      { text: "Pulmonary valve", at: [545, 345], side: "right", y: 330 },
      { text: "Tricuspid valve", at: [482, 600], side: "left", y: 480 },
      { text: "Blood in", sub: "inlet, where the vena cava meets the right atrium", at: [297, 698], side: "left", y: 640, tone: "flow" },
      { text: "Motor", at: [286, 745], side: "left", y: 800, tone: "device" },
      { text: "Catheter", sub: "to the groin and console", at: [285, 930], side: "left", y: 890, tone: "device" },
    ],
    chambers: [{ text: "RA", at: [300, 520] }, { text: "RV", at: [515, 755] }, { text: "LV", at: [735, 745] }, { text: "Aorta", at: [450, 130] }],
    flow: flow["right-microaxial"],
    arrows: [
      { from: [390, 780], via: [350, 775], to: [322, 722] },
      { from: [632, 172], via: [690, 150], to: [735, 185] },
    ],
  },
  "dual-lumen-rvad": {
    image: art("dual-lumen-rvad"),
    alt: "Heart cut open from the front. One cannula comes down the superior vena cava. Its wide outer channel ends in the right atrium with side holes, and a thinner inner channel continues through the tricuspid valve, right ventricle and pulmonary valve into the pulmonary artery.",
    detail: { image: art("dual-lumen-rvad-route"), title: "How it gets there", alt: "Body outline with one cannula entering the right side of the neck and two tubes connecting it to a pump outside the chest", caption: "In through the right internal jugular vein, then two tubes to and from the pump. The groins stay free. An oxygenator can be added." },
    fn: "Takes blood from the right atrium and returns it to the pulmonary artery through the same cannula, so blood goes around a failing right ventricle.",
    labels: [
      { text: "Dual lumen", sub: "narrow channel inside a wide one", at: [276, 129], side: "left", y: 110, tone: "device" },
      { text: "Superior vena cava", at: [232, 262], side: "left", y: 330 },
      { text: "Blood in", sub: "side holes in the right atrium", at: [318, 645], side: "left", y: 600, tone: "flow" },
      { text: "Tricuspid valve", at: [438, 822], side: "left", y: 860 },
      { text: "Blood out", sub: "main pulmonary artery", at: [579, 283], side: "right", y: 130, tone: "flow" },
      { text: "Pulmonary valve", at: [542, 443], side: "right", y: 400 },
      { text: "Inner channel", sub: "passes through the RV", at: [530, 600], side: "right", y: 550, tone: "device" },
    ],
    chambers: [{ text: "RA", at: [250, 720] }, { text: "RV", at: [525, 800] }, { text: "LV", at: [735, 720] }, { text: "Aorta", at: [470, 130] }],
    flow: flow["dual-lumen-rvad"],
    arrows: [{ from: [268, 780], via: [272, 730], to: [310, 690] }],
  },
  iabp: {
    image: art("iabp-deflated"),
    alt: "See-through heart and aorta. A long balloon lies in the descending aorta behind the heart, from just below the arch to just above the kidney arteries.",
    detail: { image: art("iabp-route"), title: "How it gets there", alt: "Body outline with the balloon catheter path from the right groin to the descending aorta", caption: "Up from the femoral artery into the descending aorta. It never enters the heart." },
    fn: "Inflates in diastole to push blood toward the coronaries and the body, then deflates just before systole so the heart ejects against less pressure.",
    labels: [
      { text: "Left subclavian artery", sub: "tip stays 1 to 2 cm below it", at: [522, 22], side: "right", y: 60 },
      { text: "Balloon tip", at: [501, 125], side: "left", y: 130, tone: "device" },
      { text: "Coronary arteries", sub: "fill in diastole", at: [545, 232], side: "right", y: 230 },
      { text: "Balloon", sub: "descending aorta, behind the heart", at: [500, 540], side: "left", y: 510, tone: "device" },
      { text: "Kidney arteries", sub: "balloon ends above them", at: [586, 862], side: "right", y: 640 },
      { text: "Catheter", sub: "carries helium from the console", at: [495, 960], side: "left", y: 900, tone: "device" },
    ],
    chambers: [{ text: "Heart", at: [650, 420] }],
    flow: [],
    arrows: [],
    pulse: {
      image: art("iabp-inflated"),
      on: { title: "Diastole", text: "balloon inflates", arrows: [{ from: [462, 330], via: [455, 260], to: [462, 185] }, { from: [462, 590], via: [458, 660], to: [462, 730] }] },
      off: { title: "Systole", text: "balloon deflates", arrows: [{ from: [575, 330], via: [530, 260], to: [478, 185] }, { from: [462, 590], via: [458, 660], to: [462, 730] }] },
    },
  },
  "durable-lvad": {
    image: art("durable-lvad"),
    alt: "Heart cut open from the front. A round metal pump is attached to the tip of the left ventricle, and a ribbed graft curves around the right side of the heart to the ascending aorta.",
    detail: { image: art("durable-lvad-route"), title: "What the patient carries", alt: "Body outline with the implanted pump, a driveline leaving the abdomen, a controller and two batteries", caption: "The driveline leaves through the skin of the abdomen and connects to a controller and two batteries, worn all day." },
    fn: "Drains the left ventricle from its apex and sends the blood through a graft to the ascending aorta, continuously.",
    labels: [
      { text: "Blood out", sub: "ascending aorta", at: [326, 216], side: "left", y: 170, tone: "flow" },
      { text: "Outflow graft", at: [158, 520], side: "left", y: 500, tone: "device" },
      { text: "Blood in", sub: "inflow cannula in the LV", at: [650, 590], side: "right", y: 480, tone: "flow" },
      { text: "Pump", sub: "sits on the LV apex, inside the chest", at: [800, 720], side: "right", y: 660, tone: "device" },
      { text: "Driveline", sub: "power and control", at: [952, 881], side: "right", y: 870, tone: "device" },
    ],
    chambers: [{ text: "RA", at: [290, 510] }, { text: "RV", at: [480, 690] }, { text: "LV", at: [600, 525] }, { text: "Aorta", at: [372, 260] }],
    flow: flow["durable-lvad"],
    arrows: [{ from: [345, 205], via: [385, 165], to: [390, 105] }],
  },
  "temporary-vad": {
    image: art("temporary-vad"),
    alt: "Heart cut open from the front with four cannulas. Blue: right atrium to pulmonary artery. Red: left ventricle to ascending aorta.",
    detail: { image: art("temporary-vad-route"), title: "Where the pumps are", alt: "Body outline with two pumps outside the body, one for each side of the heart", caption: "The pumps stay outside the body, one per side. This is a surgical BiVAD. An RVAD can also be a single cannula from the neck (see Dual-lumen RVAD)." },
    fn: "An RVAD (blue) moves blood from the right atrium to the pulmonary artery. An LVAD (red) moves it from the left ventricle to the aorta. Together they are a BiVAD.",
    labels: [
      { text: "RVAD in", sub: "drains the right atrium", at: [310, 530], side: "left", y: 480, tone: "flow" },
      { text: "RVAD out", sub: "pulmonary artery", at: [484, 225], side: "left", y: 200, tone: "flow" },
      { text: "To the right pump", at: [110, 830], side: "left", y: 820, tone: "device" },
      { text: "LVAD out", sub: "ascending aorta", at: [388, 170], side: "right", y: 60, tone: "flow" },
      { text: "LVAD in", sub: "drains the LV through the apex", at: [625, 545], side: "right", y: 480, tone: "flow" },
      { text: "To the left pump", at: [777, 940], side: "right", y: 900, tone: "device" },
    ],
    chambers: [{ text: "RA", at: [290, 460] }, { text: "RV", at: [470, 655] }, { text: "LV", at: [660, 478] }],
    flow: flow["temporary-vad"],
    arrows: [],
  },
  "la-fa": {
    image: art("la-fa"),
    alt: "Heart cut open to show both atria. A cannula comes up the inferior vena cava into the right atrium and crosses the wall between the atria, with its tip in the left atrium.",
    detail: { image: art("la-fa-route"), title: "The whole circuit", alt: "Body outline with a cannula from the right femoral vein to the left atrium, a pump at the thigh, and a return cannula in the left femoral artery", caption: "In through the femoral vein, out to a pump by the leg, and back into a femoral artery." },
    fn: "Drains oxygenated blood directly from the left atrium and pumps it into the femoral artery, bypassing the left ventricle.",
    labels: [
      { text: "Blood in", sub: "tip and side holes in the left atrium", at: [535, 441], side: "right", y: 300, tone: "flow" },
      { text: "Mitral valve", at: [640, 560], side: "right", y: 520 },
      { text: "Atrial septum", sub: "crossed with a needle puncture", at: [395, 490], side: "left", y: 440 },
      { text: "Inferior vena cava", at: [235, 760], side: "left", y: 720 },
      { text: "Cannula", sub: "to the femoral vein and pump", at: [284, 900], side: "left", y: 860, tone: "device" },
    ],
    chambers: [{ text: "LA", at: [545, 545] }, { text: "RA", at: [402, 655] }, { text: "LV", at: [715, 625] }, { text: "Aorta", at: [460, 110] }],
    flow: flow["la-fa"],
    arrows: [{ from: [640, 400], via: [615, 440], to: [580, 440] }],
  },
};
