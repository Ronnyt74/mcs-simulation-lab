import { readFile } from "node:fs/promises";
import path from "node:path";

/** One landing-page device photo, as recorded in public/devices/credits.json. */
export type DevicePhoto = {
  key: string;
  src: string;
  author: string;
  license: string;
  licenseUrl: string;
  pageUrl: string;
  name: string;
  caption: string;
};

type CreditEntry = {
  key: string;
  none?: boolean;
  saved_as?: string;
  author?: string;
  license?: string;
  license_url?: string;
  page_url?: string;
};

/** Display text per device. A photo shows only if credits.json lists a file for it (drop a file + entry in to add one). */
const TEXT: Record<string, { name: string; caption: string }> = {
  ecmo: { name: "ECMO at the bedside", caption: "Centrifugal pump, membrane oxygenator and circuit in an ICU room. Flow, sweep and FdO2 change the whole patient." },
  impella: { name: "Impella", caption: "Microaxial pump across the aortic valve: P-levels, placement and suction." },
  iabp: { name: "Intra-aortic balloon pump", caption: "Inflates in diastole and deflates before systole. Get the timing right on the arterial waveform." },
  "temporary-vad": { name: "Extracorporeal VAD", caption: "A paracorporeal blood pump. The lab models temporary centrifugal LVAD, RVAD and BiVAD support." },
  "durable-lvad": { name: "Durable LVAD", caption: "An early implantable LVAD with its inflow and outflow conduits. The lab models a modern centrifugal LVAD." },
};
const ORDER = ["ecmo", "impella", "iabp", "temporary-vad", "durable-lvad"];

export async function loadDevicePhotos(): Promise<DevicePhoto[]> {
  let entries: CreditEntry[] = [];
  try {
    entries = JSON.parse(await readFile(path.join(process.cwd(), "public", "devices", "credits.json"), "utf8"));
  } catch {
    return [];
  }
  return entries
    .filter((e) => !e.none && e.saved_as && TEXT[e.key])
    .sort((a, b) => ORDER.indexOf(a.key) - ORDER.indexOf(b.key))
    .map((e) => ({
      key: e.key,
      src: `/devices/${e.saved_as}`,
      author: e.author ?? "Unknown",
      license: e.license ?? "",
      licenseUrl: e.license_url ?? "",
      pageUrl: e.page_url ?? "",
      ...TEXT[e.key],
    }));
}
