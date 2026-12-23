/**
 * Real photographs and X-rays of the devices on /devices. Files are in public/devices/.
 * Only openly licensed (CC BY) images taken by the article's authors may be added here; not images
 * "used with permission" or supplied by a manufacturer. Captions use generic device names only.
 */
export type PhotoCredit = { by: string; journal: string; doi: string; license: "CC BY 4.0" | "CC BY 2.0" };
export type DevicePhoto = { file: string; width: number; height: number; alt: string; caption: string; credit: PhotoCredit; changes?: string };

export const LICENSE_URL: Record<PhotoCredit["license"], string> = {
  "CC BY 4.0": "https://creativecommons.org/licenses/by/4.0/",
  "CC BY 2.0": "https://creativecommons.org/licenses/by/2.0/",
};

const WILCOX: PhotoCredit = { by: "Wilcox C, et al.", journal: "Diagnostics 2022", doi: "10.3390/diagnostics12112871", license: "CC BY 4.0" };
const RAMAN: PhotoCredit = { by: "Raman J, et al.", journal: "Indian J Thorac Cardiovasc Surg 2023", doi: "10.1007/s12055-023-01523-6", license: "CC BY 4.0" };
const TULMAN: PhotoCredit = { by: "Tulman DB, et al.", journal: "BMC Anesthesiol 2014", doi: "10.1186/1471-2253-14-65", license: "CC BY 2.0" };
const DANGELO: PhotoCredit = { by: "D'Angelo RN, et al.", journal: "HeartRhythm Case Rep 2023", doi: "10.1016/j.hrcr.2023.04.014", license: "CC BY 4.0" };
const BERTOLIN: PhotoCredit = { by: "Bertolin S, et al.", journal: "J Clin Med 2022", doi: "10.3390/jcm11195917", license: "CC BY 4.0" };
const CHOLEVAS: PhotoCredit = { by: "Cholevas N, et al.", journal: "Artif Organs 2025", doi: "10.1111/aor.70072", license: "CC BY 4.0" };
const TSCHOPE: PhotoCredit = { by: "Tschöpe C, et al.", journal: "J Cardiovasc Transl Res 2018", doi: "10.1007/s12265-018-9820-2", license: "CC BY 4.0" };
const TYDECKS: PhotoCredit = { by: "Tydecks M, et al.", journal: "Clin Case Rep 2026", doi: "10.1002/ccr3.72320", license: "CC BY 4.0" };
const KODACK: PhotoCredit = { by: "Kodack E, et al.", journal: "J Surg Case Rep 2024", doi: "10.1093/jscr/rjae092", license: "CC BY 4.0" };
const ZALUCKA: PhotoCredit = { by: "Załucka L, et al.", journal: "Sensors 2024", doi: "10.3390/s24041124", license: "CC BY 4.0" };
const ITALIANO: PhotoCredit = { by: "Italiano EG, et al.", journal: "ASAIO J 2024", doi: "10.1097/MAT.0000000000002069", license: "CC BY 4.0" };
const BAGATE: PhotoCredit = { by: "Bagate F, et al.", journal: "Front Med 2024", doi: "10.3389/fmed.2024.1348077", license: "CC BY 4.0" };
const GIUSTINO: PhotoCredit = { by: "Giustino G, et al.", journal: "J Soc Cardiovasc Angiogr Interv 2025", doi: "10.1016/j.jscai.2025.102615", license: "CC BY 4.0" };

/** Keyed by device id. The first photo is the one that best answers "what does it look like?". */
export const DEVICE_PHOTOS: Record<string, DevicePhoto[]> = {
  "va-ecmo": [
    { file: "va-ecmo-bedside", width: 666, height: 500, credit: WILCOX, changes: "cropped, a phone label blurred", alt: "ICU bedside with an ECMO console, pump head, diamond-shaped oxygenator full of blood and a balloon pump console", caption: "ECMO at the bedside. Console in front with RPM and flow, silver pump head at left center, diamond-shaped oxygenator above it. The screen on the blue-gray cart behind is a balloon pump console: this patient has both." },
    { file: "ecmo-groin", width: 401, height: 354, credit: RAMAN, changes: "cropped", alt: "Right groin with ECMO cannulae and a thin distal perfusion cannula", caption: "Groin cannulation. The small extra line is the distal perfusion cannula, which keeps blood going to the leg." },
    { file: "ecmo-pump-head", width: 289, height: 369, credit: RAMAN, changes: "cropped", alt: "Close view of an ECMO pump motor and blood-filled tubing", caption: "Close view of a circuit. The ribbed metal motor spins the clear pump head below it. The thin lines were added for hemofiltration." },
  ],
  "vv-ecmo": [
    { file: "vv-ecmo-groins", width: 231, height: 307, credit: TULMAN, changes: "cropped", alt: "Both groins with a venous ECMO cannula on each side", caption: "Femoral to femoral VV-ECMO: one cannula in each femoral vein, one draining and one returning. Neither is in an artery." },
    { file: "ecmo-portable", width: 510, height: 449, credit: TULMAN, changes: "cropped", alt: "Portable ECMO system with handle, red pump unit and oxygen cylinder next to a patient", caption: "A portable ECMO system next to the patient. VV and VA use the same pump and oxygenator. What differs is where the blood is returned." },
  ],
  microaxial: [
    { file: "microaxial-tips", width: 351, height: 288, credit: DANGELO, changes: "cropped", alt: "Tips of two microaxial pumps on a blue drape, the lower one with a curled pigtail", caption: "Two left-sided pumps on the table. Top: surgical pump, thicker, no pigtail. Bottom: percutaneous pump with its pigtail. The open cage near the tip is the inlet that sits in the LV." },
    { file: "microaxial-controller", width: 270, height: 273, credit: CHOLEVAS, changes: "cropped, label changed to a generic name", alt: "Microaxial pump controller with a waveform screen, control knob and purge fluid bag", caption: "The controller. Waveforms and flow on the screen, buttons at its side, purge fluid hanging above." },
    { file: "microaxial-exit", width: 679, height: 901, credit: BERTOLIN, alt: "Catheter leaving the skin near the base of the neck, sutured in place", caption: "Exit site of a surgical pump placed through the innominate artery. No cannula in the groin, so the patient may be able to walk." },
  ],
  "right-microaxial": [
    { file: "rv-microaxial-xray", width: 768, height: 673, credit: TSCHOPE, changes: "cropped, labels changed to generic names", alt: "Chest X-ray with a large curved right-sided pump from the inferior vena cava to the pulmonary artery and a smaller left-sided pump", caption: "The whole right-sided pump on X-ray, placed from the groin. The motor and inlet are at lower left, near the inferior vena cava. The wide cannula curves through the RV and opens in the pulmonary artery at the top. This patient also has a left-sided pump." },
    { file: "rv-microaxial-fluoro", width: 661, height: 665, credit: TYDECKS, alt: "Numbered fluoroscopy view with left-sided and right-sided microaxial pumps", caption: "Another patient with both pumps. 7: right-sided pump, outlet in the pulmonary artery. 6: left-sided pump, inlet in the LV. The rest: pacing and mapping leads (1, 3, 5), shock coil (2), left atrial appendage occluder (4)." },
  ],
  iabp: [
    { file: "iabp-catheter", width: 527, height: 380, credit: WILCOX, changes: "cropped", alt: "Thin gray balloon catheter hanging out of its sheath", caption: "The balloon catheter outside the body, here being tested at an MRI scanner. The balloon is the slightly wider gray part near the tip, still wrapped around the catheter. It is this thin going in." },
    { file: "iabp-screen", width: 578, height: 431, credit: KODACK, alt: "Balloon pump console screen with ECG, arterial and balloon pressure waveforms at 1:2", caption: "A real console at 1:2. A: unassisted beat. B: diastolic augmentation. C: the next, assisted beat. D and E: the balloon inflating and deflating. Helium level at lower right." },
  ],
  "durable-lvad": [
    { file: "durable-lvad-parts", width: 778, height: 611, credit: ZALUCKA, alt: "Durable LVAD parts laid out on a green drape with colored arrows", caption: "Every part before implant. Green arrow: inflow cannula. Yellow: pump. Red: outflow graft. Blue: driveline. White: controller, in a sterile bag. Black: power cable." },
    { file: "durable-lvad-heart", width: 395, height: 423, credit: ITALIANO, changes: "cropped", alt: "Metal centrifugal pump seated on the apex of the heart during surgery", caption: "The pump seated on the LV apex during surgery, outflow graft leaving to the right. The pump looks large because this patient is a child." },
  ],
  "temporary-vad": [
    { file: "centrifugal-console", width: 438, height: 302, credit: RAMAN, changes: "cropped", alt: "Console of a centrifugal pump showing RPM and liters per minute", caption: "Centrifugal pump console. RPM is what you set, LPM is what you get. The same pump can run an RVAD, an LVAD or an ECMO circuit." },
    { file: "rvad-circuit", width: 251, height: 243, credit: CHOLEVAS, changes: "cropped", alt: "RVAD circuit with two blood-filled oxygenators and a console", caption: "An RVAD circuit in the operating room, with two oxygenators added in the line." },
    { file: "rvad-cannula-fluoro", width: 708, height: 677, credit: BAGATE, changes: "cropped", alt: "Numbered fluoroscopy view of a dual-lumen cannula from the superior vena cava to the pulmonary artery", caption: "A single dual-lumen RVAD cannula from the neck. 1: in the superior vena cava. 2: drains the right atrium. 3: returns blood to the pulmonary artery. 4: echo probe. 5 and 6: ECMO cannulae." },
  ],
  "la-fa": [
    { file: "la-cannula-fluoro", width: 676, height: 739, credit: GIUSTINO, alt: "Fluoroscopy view of a venous cannula that crosses the atrial septum into the left atrium", caption: "The key step: a cannula passed up the femoral vein and through the atrial septum, with its tip in the left atrium. This patient was on left atrial ECMO, which uses the same transseptal route with an oxygenator added." },
  ],
};
