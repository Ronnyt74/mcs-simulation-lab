/**
 * ECMO cannula configuration options, mirrored from backend/app/engine/devices/ecmo_cannulation.py (keep in step).
 * Generic sites and size ranges only; the engine validates every change again.
 */
import type { CannulaeOut, CannulaRole, CannulaSiteKey } from "@/lib/telemetry";

type Mode = "VA" | "VV";
type SiteRole = "drainage" | "second_drainage" | "return";

export interface SiteOption {
  key: CannulaSiteKey;
  site: string; // engine site name
  label: string;
  roles: SiteRole[];
  modes: Mode[];
  returnSite?: "femoral" | "axillary" | "central"; // VA return
  vvConfig?: "VV_Fem_Jugular" | "VV_Fem_Fem"; // VV return
}

export const SITES: SiteOption[] = [
  { key: "r_fem_vein", site: "Right Femoral Vein", label: "Right femoral vein", roles: ["drainage", "second_drainage"], modes: ["VA", "VV"] },
  { key: "l_fem_vein", site: "Left Femoral Vein", label: "Left femoral vein", roles: ["drainage", "second_drainage", "return"], modes: ["VA", "VV"], vvConfig: "VV_Fem_Fem" },
  { key: "rij", site: "Right Internal Jugular Vein", label: "Right internal jugular vein", roles: ["second_drainage", "return"], modes: ["VA", "VV"], vvConfig: "VV_Fem_Jugular" },
  { key: "ra", site: "Right Atrium", label: "Right atrium (open chest)", roles: ["drainage"], modes: ["VA"] },
  { key: "l_fem_art", site: "Left Femoral Artery", label: "Left femoral artery", roles: ["return"], modes: ["VA"], returnSite: "femoral" },
  { key: "r_fem_art", site: "Right Femoral Artery", label: "Right femoral artery", roles: ["return"], modes: ["VA"], returnSite: "femoral" },
  { key: "r_axillary", site: "Right Axillary Artery (graft)", label: "Right axillary artery (side graft)", roles: ["return"], modes: ["VA"], returnSite: "axillary" },
  { key: "aorta", site: "Ascending Aorta", label: "Ascending aorta (sternotomy)", roles: ["return"], modes: ["VA"], returnSite: "central" },
];

export function sizeRange(role: CannulaRole, mode: Mode): [number, number] {
  switch (role) {
    case "drainage":
      return [19, 29];
    case "second_drainage":
      return [15, 25];
    case "return":
      return mode === "VA" ? [15, 24] : [17, 25];
    case "dual_lumen":
      return [20, 32];
    default:
      return [6, 8];
  }
}

export function fits(s: SiteOption, role: SiteRole, mode: Mode): boolean {
  if (!s.roles.includes(role) || !s.modes.includes(mode)) return false;
  if (role === "return") return mode === "VA" ? s.returnSite != null : s.vvConfig != null;
  return true;
}

export function siteKeyOf(site: string, role: SiteRole): CannulaSiteKey | null {
  return SITES.find((s) => s.site === site && s.roles.includes(role))?.key ?? null;
}

/** Sites already holding a cannula (the one being exchanged excepted). */
export function usedSites(c: CannulaeOut, skip?: SiteRole): Set<string> {
  const used = new Set<string>();
  if (skip !== "drainage") used.add(c.drainage.site);
  if (skip !== "return" && c.configuration !== "VV_Dual_Lumen") used.add(c.ret.site);
  if (skip !== "second_drainage" && c.drainage2) used.add(c.drainage2.site);
  return used;
}

/** Expected timing, as the engine plans it: [seconds placing with the pump running, seconds off pump]. */
export function timing(c: CannulaeOut, role: CannulaRole, action: "exchange" | "add" | "remove", site: CannulaSiteKey | null): [number, number] {
  if (action === "remove") return [0, 0];
  if (role === "dpc") return [60, 0];
  if (role === "second_drainage") return [90, 30];
  if (role === "dual_lumen") {
    if (c.configuration === "VV_Dual_Lumen" || c.ret.site === "Right Internal Jugular Vein") return [0, 120];
    return [120, 40];
  }
  const current = role === "drainage" ? c.drainage.site : c.ret.site;
  const opt = SITES.find((s) => s.key === site);
  if (!opt || opt.site === current) return [0, 90];
  if (opt.key === "aorta") return [180, 60];
  return [90, 40];
}

export function describeTiming([prep, off]: [number, number]): string {
  if (prep <= 0 && off <= 0) return "Done at once, pump keeps running.";
  if (prep <= 0) return `Over a wire at the same site: lines clamped, off pump about ${off} s.`;
  if (off <= 0) return `Placed in about ${prep} s with the pump running.`;
  return `Placed with the pump running (about ${prep} s), then lines clamped for the switch-over, off pump about ${off} s.`;
}

export const CONFIG_LABEL: Record<string, string> = {
  VA_Femoral: "VA · femoral",
  VA_Central: "VA · central / axillary",
  V_AV_Hybrid: "V-AV hybrid",
  VV_Fem_Jugular: "VV · femoral-jugular",
  VV_Fem_Fem: "VV · femoro-femoral",
  VV_Dual_Lumen: "VV · dual-lumen jugular",
};
