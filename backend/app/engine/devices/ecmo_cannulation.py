"""ECMO cannula configuration options and bedside cannula changes.

The catalog lists where each cannula can go (drainage, return, a second drainage cannula, a dual-lumen VV cannula,
the distal perfusion cannula) with the size range for that role. ``plan_cannula_change`` turns a request into a
:class:`CannulaProcedure` that the coupling engine carries out in real time:

* **Exchange at the same site over a wire** (up- or downsizing, replacing a kinked or malpositioned cannula): the lines
  are clamped for the whole exchange (about 90 s off pump).
* **New site** (contralateral femoral artery, moving the return to the axillary artery or ascending aorta, a femoral
  venous return for femoro-femoral VV): the new cannula is placed with the pump still running, then the circuit is
  clamped, switched over and de-aired (about 40-60 s off pump).
* **Second drainage cannula**: placed with the pump running, then joined to the venous line with a Y (about 30 s off
  pump). Drainage conductances add (size^4), so the drainage ceiling rises.
* **Dual-lumen VV**: a single right internal jugular cannula sized by outer diameter; each lumen behaves like a
  smaller single cannula.

Each switch-over loses some blood. Physics stays in :mod:`va_vv_ecmo`; this module only decides what the new cannula
set looks like and how long the circuit is interrupted.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass

from app.engine.devices.va_vv_ecmo import (
    Cannula,
    CannulaProcedure,
    CannulaSet,
    DistalPerfusionCannula,
    ECMOCircuit,
)

# Size ranges (French) by role.
ROLE_SIZES: dict[str, tuple[float, float]] = {
    "drainage": (19.0, 29.0),
    "second_drainage": (15.0, 25.0),
    "return_VA": (15.0, 24.0),
    "return_VV": (17.0, 25.0),
    "dual_lumen": (20.0, 32.0),
    "dpc": (6.0, 8.0),
}

# Timings (simulation seconds).
SAME_SITE_OFF_PUMP_S = 90.0
NEW_SITE_PREP_S = 90.0
NEW_SITE_OFF_PUMP_S = 40.0
AORTIC_PREP_S = 180.0
AORTIC_OFF_PUMP_S = 60.0
DUAL_LUMEN_PREP_S = 120.0
DUAL_LUMEN_OVER_WIRE_OFF_PUMP_S = 120.0
ADD_DRAINAGE_PREP_S = 90.0
ADD_DRAINAGE_OFF_PUMP_S = 30.0
DPC_PREP_S = 60.0


@dataclass(frozen=True)
class SiteOption:
    key: str
    site: str
    label: str
    roles: tuple[str, ...]  # drainage, second_drainage, return, dual_lumen
    modes: tuple[str, ...]
    tips: dict[str, str]  # "role:mode" or "role" -> tip
    return_site: str | None = None  # VA return: femoral / axillary / central
    vv_configuration: str | None = None  # VV return: the configuration this site makes

    def fits(self, role: str, mode: str) -> bool:
        """Can this site take this role on this mode (a VA return must be arterial, a VV return venous)?"""
        if role not in self.roles or mode not in self.modes:
            return False
        if role == "return":
            return (self.return_site is not None) if mode == "VA" else (self.vv_configuration is not None)
        return True

    def tip(self, role: str, mode: str) -> str:
        return self.tips.get(f"{role}:{mode}") or self.tips[role]


SITES: dict[str, SiteOption] = {
    s.key: s
    for s in (
        SiteOption("r_fem_vein", "Right Femoral Vein", "Right femoral vein", ("drainage", "second_drainage"), ("VA", "VV"),
                   {"drainage:VA": "IVC/RA Junction", "drainage:VV": "Intrahepatic IVC", "second_drainage": "Infrahepatic IVC"}),
        SiteOption("l_fem_vein", "Left Femoral Vein", "Left femoral vein", ("drainage", "second_drainage", "return"), ("VA", "VV"),
                   {"drainage:VA": "IVC/RA Junction", "drainage:VV": "Intrahepatic IVC", "second_drainage": "Infrahepatic IVC",
                    "return": "Right Atrium"},
                   vv_configuration="VV_Fem_Fem"),
        SiteOption("rij", "Right Internal Jugular Vein", "Right internal jugular vein", ("second_drainage", "return"), ("VA", "VV"),
                   {"second_drainage": "SVC", "return": "SVC/RA Junction"}, vv_configuration="VV_Fem_Jugular"),
        SiteOption("rij_dual", "Right Internal Jugular Vein", "Right internal jugular (dual-lumen)", ("dual_lumen",), ("VV",),
                   {"dual_lumen": "Intrahepatic IVC"}),
        SiteOption("ra", "Right Atrium", "Right atrium (open chest)", ("drainage",), ("VA",), {"drainage": "Right Atrium"}),
        SiteOption("l_fem_art", "Left Femoral Artery", "Left femoral artery", ("return",), ("VA",),
                   {"return": "Distal Abdominal Aorta"}, return_site="femoral"),
        SiteOption("r_fem_art", "Right Femoral Artery", "Right femoral artery", ("return",), ("VA",),
                   {"return": "Distal Abdominal Aorta"}, return_site="femoral"),
        SiteOption("r_axillary", "Right Axillary Artery (graft)", "Right axillary artery (side graft)", ("return",), ("VA",),
                   {"return": "Right Subclavian / Innominate"}, return_site="axillary"),
        SiteOption("aorta", "Ascending Aorta", "Ascending aorta (sternotomy)", ("return",), ("VA",),
                   {"return": "Ascending Aorta"}, return_site="central"),
    )
}


def site_key(site: str, role: str) -> str | None:
    """Catalog key for a site name in a role (the two right IJ entries differ by role)."""
    for s in SITES.values():
        if s.site == site and role in s.roles:
            return s.key
    return None


def size_range(role: str, mode: str) -> tuple[float, float]:
    return ROLE_SIZES[f"return_{mode}"] if role == "return" else ROLE_SIZES[role]


def options(mode: str) -> dict[str, list[dict[str, object]]]:
    """Choices per role for this mode (for UIs and the AI perfusionist)."""
    out: dict[str, list[dict[str, object]]] = {}
    for role in ("drainage", "second_drainage", "return", "dual_lumen"):
        lo, hi = size_range(role, mode)
        sites = [{"key": s.key, "site": s.label, "tip": s.tip(role, mode)} for s in SITES.values() if s.fits(role, mode)]
        if sites:
            out[role] = [{"sizes_fr": [lo, hi]}, *sites]
    return out


def _check_size(size: float, role: str, mode: str, what: str) -> float:
    lo, hi = size_range(role, mode)
    if not lo <= size <= hi:
        raise ValueError(f"{what} must be {lo:.0f}-{hi:.0f} Fr")
    return float(size)


def _used_sites(c: CannulaSet, skip: str | None = None) -> set[str]:
    used = set()
    if skip != "drainage":
        used.add(c.drainage.site)
    if skip != "return" and c.configuration != "VV_Dual_Lumen":
        used.add(c.ret.site)
    if skip != "second_drainage" and c.drainage2 is not None:
        used.add(c.drainage2.site)
    return used


def plan_cannula_change(
    e: ECMOCircuit,
    action: str,
    cannula: str,
    site: str | None = None,
    size_fr: float | None = None,
    with_dpc: bool = True,
) -> CannulaProcedure:
    """Build the procedure for a requested cannula change, or raise ValueError with a plain reason."""
    if e.cannula_procedure is not None or e.exchange_remaining_s > 0.0:
        raise ValueError("A circuit procedure is already in progress")
    mode = e.mode.value
    c = e.cannulae
    new = copy.deepcopy(c)
    dual = c.configuration == "VV_Dual_Lumen"

    if cannula == "dpc":
        if mode != "VA" or e.return_site != "femoral":
            raise ValueError("A distal perfusion cannula goes with femoral arterial return")
        if action == "add":
            if c.dpc is not None and c.dpc.present:
                raise ValueError("A distal perfusion cannula is already in place")
            size = _check_size(size_fr if size_fr is not None else 7.0, "dpc", mode, "Distal perfusion cannula")
            new.dpc = DistalPerfusionCannula(True, size, True)
            return CannulaProcedure("insert_dpc", f"Distal perfusion cannula {size:.0f} Fr", new, DPC_PREP_S, 0.0, 10.0)
        if action == "remove":
            if c.dpc is None or not c.dpc.present:
                raise ValueError("There is no distal perfusion cannula to remove")
            new.dpc = None
            return CannulaProcedure("remove_dpc", "Distal perfusion cannula removed", new, 0.0, 0.0)
        raise ValueError("A distal perfusion cannula is added or removed (flush it to clear a clot)")

    if cannula == "second_drainage":
        if action == "remove":
            if c.drainage2 is None:
                raise ValueError("There is no second drainage cannula")
            new.drainage2 = None
            return CannulaProcedure("remove_drainage", "Second drainage cannula clamped out and removed", new, 0.0, 0.0, 20.0)
        if action != "add":
            raise ValueError("A second drainage cannula is added or removed")
        if c.drainage2 is not None:
            raise ValueError("A second drainage cannula is already in place")
        key = site or "rij"
        opt = SITES.get(key)
        if opt is None or not opt.fits("second_drainage", mode):
            raise ValueError(f"Second drainage sites: {', '.join(k for k, s in SITES.items() if 'second_drainage' in s.roles)}")
        if opt.site in _used_sites(c) or (dual and opt.key == "rij"):
            raise ValueError(f"The {opt.label} already has a cannula")
        if opt.key == "rij" and e.venous_return_fraction > 0:
            raise ValueError("The right internal jugular vein carries the V-AV return limb")
        size = _check_size(size_fr if size_fr is not None else 19.0, "second_drainage", mode, "Second drainage cannula")
        new.drainage2 = Cannula(opt.site, size, opt.tip("second_drainage", mode))
        return CannulaProcedure("add_drainage", f"Second drainage cannula {size:.0f} Fr, {opt.label}", new,
                                ADD_DRAINAGE_PREP_S, ADD_DRAINAGE_OFF_PUMP_S, 50.0)

    if action != "exchange":
        raise ValueError("Drainage, return and dual-lumen cannulae are exchanged (add or remove applies to a second drainage cannula or the DPC)")

    if cannula == "dual_lumen":
        if mode != "VV":
            raise ValueError("A dual-lumen cannula is a VV configuration")
        size = _check_size(size_fr if size_fr is not None else (c.drainage.size_fr if dual else 27.0), "dual_lumen", mode, "Dual-lumen cannula")
        opt = SITES["rij_dual"]
        tip = opt.tip("dual_lumen", mode)
        new = CannulaSet("VV_Dual_Lumen", Cannula(opt.site, size, tip), Cannula(opt.site, size, "Right Atrium (return port)"),
                         None, 12.0, None)
        if dual:
            return CannulaProcedure("dual_lumen", f"Dual-lumen cannula exchanged for {size:.0f} Fr over a wire", new,
                                    0.0, DUAL_LUMEN_OVER_WIRE_OFF_PUMP_S, 150.0)
        if c.drainage2 is not None and c.drainage2.site == opt.site:
            raise ValueError("The right internal jugular vein already carries a drainage cannula")
        rij_busy = c.ret.site == opt.site
        if rij_busy:
            # The jugular return is exchanged over its wire for the dual-lumen cannula; the femoral cannula comes out.
            return CannulaProcedure("dual_lumen", f"Converting to a {size:.0f} Fr dual-lumen jugular cannula (jugular return exchanged over a wire)",
                                    new, 0.0, DUAL_LUMEN_OVER_WIRE_OFF_PUMP_S, 200.0)
        return CannulaProcedure("dual_lumen", f"Converting to a {size:.0f} Fr dual-lumen jugular cannula", new,
                                DUAL_LUMEN_PREP_S, NEW_SITE_OFF_PUMP_S, 100.0)

    if dual:
        raise ValueError("This patient has a dual-lumen cannula: exchange the dual-lumen cannula (resize) or reposition it")

    if cannula == "drainage":
        cur_key = site_key(c.drainage.site, "drainage")
        key = site or cur_key
        opt = SITES.get(key or "")
        if opt is None or not opt.fits("drainage", mode):
            raise ValueError(f"Drainage sites on {mode}: {', '.join(k for k, s in SITES.items() if s.fits('drainage', mode))}")
        if opt.key == "ra" and e.return_site != "central":
            raise ValueError("Right atrial drainage needs an open chest (central aortic return)")
        same = opt.site == c.drainage.site
        if not same and opt.site in _used_sites(c, skip="drainage"):
            raise ValueError(f"The {opt.label} already has a cannula")
        size = _check_size(size_fr if size_fr is not None else c.drainage.size_fr, "drainage", mode, "Drainage cannula")
        new.drainage = Cannula(opt.site, size, opt.tip("drainage", mode))
        if mode == "VV":
            new.tip_separation_cm = 12.0
        if same:
            return CannulaProcedure("exchange_drainage", f"Drainage cannula exchanged for {size:.0f} Fr over a wire", new,
                                    0.0, SAME_SITE_OFF_PUMP_S, 150.0)
        return CannulaProcedure("exchange_drainage", f"New {size:.0f} Fr drainage cannula, {opt.label}", new,
                                NEW_SITE_PREP_S, NEW_SITE_OFF_PUMP_S, 75.0)

    if cannula == "return":
        cur_key = site_key(c.ret.site, "return")
        key = site or cur_key
        opt = SITES.get(key or "")
        if opt is None or not opt.fits("return", mode):
            raise ValueError(f"Return sites on {mode}: {', '.join(k for k, s in SITES.items() if s.fits('return', mode))}")
        same = opt.site == c.ret.site
        if not same and opt.site in _used_sites(c, skip="return"):
            raise ValueError(f"The {opt.label} already has a cannula")
        if opt.key == "rij" and e.venous_return_fraction > 0:
            raise ValueError("The right internal jugular vein carries the V-AV return limb")
        size = _check_size(size_fr if size_fr is not None else c.ret.size_fr, "return", mode, f"{'Arterial' if mode == 'VA' else 'Venous'} return cannula")
        new.ret = Cannula(opt.site, size, opt.tip("return", mode))
        return_site = None
        if mode == "VA":
            return_site = opt.return_site
            new.configuration = "VA_Femoral" if return_site == "femoral" else "VA_Central"
            if return_site != "femoral":
                new.dpc = None
            elif not same:
                new.dpc = DistalPerfusionCannula(True, 7.0, True) if with_dpc else None
        else:
            new.configuration = opt.vv_configuration or c.configuration
            new.tip_separation_cm = 12.0
        if same:
            return CannulaProcedure("exchange_return", f"Return cannula exchanged for {size:.0f} Fr over a wire", new,
                                    0.0, SAME_SITE_OFF_PUMP_S, 150.0, return_site)
        if opt.key == "aorta":
            return CannulaProcedure("exchange_return", f"New {size:.0f} Fr ascending aortic return cannula (sternotomy)", new,
                                    AORTIC_PREP_S, AORTIC_OFF_PUMP_S, 300.0, return_site)
        return CannulaProcedure("exchange_return", f"New {size:.0f} Fr return cannula, {opt.label}", new,
                                NEW_SITE_PREP_S, NEW_SITE_OFF_PUMP_S, 75.0, return_site)

    raise ValueError("Cannula must be drainage, return, second_drainage, dual_lumen or dpc")


def describe_timing(p: CannulaProcedure) -> str:
    if p.prep_remaining_s <= 0 and p.off_pump_s <= 0:
        return "done"
    parts = []
    if p.prep_remaining_s > 0:
        parts.append(f"placing it with the pump running, about {p.prep_remaining_s:.0f} s")
    if p.off_pump_s > 0:
        parts.append(f"then lines clamped about {p.off_pump_s:.0f} s" if parts else f"lines clamped about {p.off_pump_s:.0f} s")
    return ", ".join(parts)
