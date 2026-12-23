/**
 * Anatomical illustrations on /devices: 3D renders of the device inside a heart model built from real
 * scans (HuBMAP Human Reference Atlas, Visible Human male, CC BY 4.0). Coordinates are in thousandths
 * of the square image, taken from the 3D scene, so labels and flow stay on the anatomy.
 */
type Pt = [number, number];
export type ArtLabel = { text: string; sub?: string; at: Pt; side: "left" | "right"; y: number; tone?: "device" | "flow" };
export type DeviceArt = {
  image: string;
  alt: string;
  route: { image: string; alt: string; title: string; caption: string };
  fn: string;
  labels: ArtLabel[];
  chambers: { text: string; at: Pt }[];
  /** Blood path through the device, inlet to outlet. */
  flow: Pt[];
  arrows: { from: Pt; via: Pt; to: Pt }[];
};

export const DEVICE_ART: Record<string, DeviceArt> = {
  microaxial: {
    image: "/devices/art/microaxial.webp",
    alt: "Heart cut open from the front. A slim pump lies across the aortic valve: its inlet is in the left ventricle, its outlet in the ascending aorta, and its catheter runs over the aortic arch and down the aorta.",
    route: { image: "/devices/art/microaxial-route.webp", title: "How it gets there", alt: "Body outline with the catheter path from the right groin up the aorta to the heart", caption: "Up from the femoral artery, around the aortic arch and back down through the aortic valve." },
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
    flow: [[620, 662], [599, 636], [568, 600], [523, 554], [476, 509], [442, 475]],
    arrows: [
      { from: [735, 690], via: [690, 630], to: [640, 650] },
      { from: [560, 735], via: [570, 690], to: [602, 672] },
      { from: [418, 452], via: [372, 400], to: [350, 335] },
    ],
  },
};
