"""The "Device physiology" page: its data file matches the engine, and what the page teaches holds in the data."""

from __future__ import annotations

import json
import re

import pytest

from app.cme.service import TRADE_NAMES
from app.engine.device_snapshots import OUTPUT, SETUPS, build_all

pytestmark = pytest.mark.skipif(not OUTPUT.exists(), reason="frontend is not in this checkout")


@pytest.fixture(scope="module")
def data() -> dict[str, dict]:
    return json.loads(OUTPUT.read_text())


@pytest.mark.variability
@pytest.mark.morphology  # the file is recorded as the app runs, with natural variability on
def test_file_is_up_to_date(data: dict[str, dict]) -> None:
    fresh = build_all()
    assert set(data) == set(SETUPS)
    for key, now in fresh.items():
        for field in ("map", "pulse_pressure", "cvp", "pcwp", "native_co", "total_flow", "sao2", "paco2", "svo2"):
            assert data[key][field] == pytest.approx(now[field], abs=1.01), (
                f"{key}.{field} moved: run `python -m app.engine.device_snapshots` and re-read the page text")


def _width(s: dict) -> float:
    v = [p[0] for p in s["lv"]]
    return max(v) - min(v)


def test_va_ecmo_loads_the_lv_and_a_vent_unloads_it(data: dict[str, dict]) -> None:
    off, va, vented = data["shock"], data["va_ecmo"], data["va_ecmo_vented"]
    assert va["map"] > off["map"] and va["total_flow"] > off["total_flow"]
    assert va["pcwp"] > off["pcwp"] and va["pulse_pressure"] < off["pulse_pressure"]
    assert _width(va) < _width(off)
    assert vented["pcwp"] < va["pcwp"] and max(p[0] for p in vented["lv"]) < max(p[0] for p in va["lv"])


def test_central_va_ecmo_still_loads_the_lv_but_feeds_the_upper_body(data: dict[str, dict]) -> None:
    off, on, vented = data["shock"], data["central_va_ecmo"], data["central_va_ecmo_vented"]
    assert on["map"] > off["map"] and on["pcwp"] > off["pcwp"] and on["pulse_pressure"] < off["pulse_pressure"]
    assert vented["pcwp"] < on["pcwp"]
    femoral, central = data["femoral_return_sick_lungs"], data["central_return_sick_lungs"]
    assert femoral["sao2"] < 90 and central["sao2"] >= femoral["sao2"] + 8  # right arm
    assert central["map"] == pytest.approx(femoral["map"], abs=2)


def test_surgical_microaxial_pump_supports_more_than_the_percutaneous_one(data: dict[str, dict]) -> None:
    small, big = data["microaxial"], data["microaxial_surgical"]
    assert big["total_flow"] > small["total_flow"] and big["pcwp"] < small["pcwp"]


@pytest.mark.parametrize("key", ["microaxial", "microaxial_surgical", "la_fa", "temp_lvad", "iabp"])
def test_left_sided_devices_lower_the_wedge_and_raise_flow(data: dict[str, dict], key: str) -> None:
    assert data[key]["pcwp"] < data["shock"]["pcwp"]
    assert data[key]["total_flow"] > data["shock"]["total_flow"]


def test_microaxial_pump_lowers_oxygen_demand_and_balloon_helps_least(data: dict[str, dict]) -> None:
    assert data["microaxial"]["pva"] < data["shock"]["pva"]
    assert data["iabp"]["total_flow"] < min(data[k]["total_flow"] for k in ("microaxial", "la_fa", "va_ecmo", "temp_lvad"))
    assert data["iabp"]["pulse_pressure"] > data["shock"]["pulse_pressure"]


@pytest.mark.parametrize("key", ["rvad", "right_microaxial"])
def test_right_sided_support_fills_the_lv(data: dict[str, dict], key: str) -> None:
    off, on = data["rv_infarct"], data[key]
    assert on["cvp"] < off["cvp"] and on["pcwp"] > off["pcwp"]
    assert on["map"] > off["map"] and _width(on) > _width(off)


def test_oxygenator_on_the_rvad_supports_the_lungs(data: dict[str, dict]) -> None:
    off, on = data["rvad_sick_lungs"], data["rvad_oxygenator"]
    assert on["sao2"] > off["sao2"] + 10 and on["paco2"] < off["paco2"] - 10
    assert off["total_flow"] - 0.6 <= on["total_flow"] < off["total_flow"]  # the membrane adds resistance


def test_right_sided_pump_alone_floods_a_weak_lv(data: dict[str, dict]) -> None:
    off, on = data["shock"], data["right_microaxial_weak_lv"]
    assert on["pcwp"] >= off["pcwp"] + 4
    assert on["map"] <= off["map"] + 5 and on["total_flow"] <= off["total_flow"] + 0.5


def test_durable_lvad_unloads(data: dict[str, dict]) -> None:
    off, on = data["advanced_hf"], data["durable_lvad"]
    assert on["pcwp"] < off["pcwp"] and on["total_flow"] > off["total_flow"]
    assert on["pulse_pressure"] < off["pulse_pressure"] and not on["aortic_valve_opens"]


def test_vv_ecmo_changes_gases_not_haemodynamics(data: dict[str, dict]) -> None:
    off, on = data["ards"], data["vv_ecmo"]
    assert on["sao2"] > off["sao2"] + 5 and on["paco2"] < off["paco2"] - 20
    assert on["map"] == pytest.approx(off["map"], abs=4) and on["total_flow"] == pytest.approx(off["total_flow"], abs=0.4)


def test_page_text_uses_generic_device_names() -> None:
    lib = OUTPUT.parents[1] / "lib"
    text = (lib / "devicePhysiology.ts").read_text()
    text = text.split("export const REFERENCES")[0]  # published titles keep their wording
    text += (lib / "deviceArt.ts").read_text()
    assert not [n for n in TRADE_NAMES if re.search(re.escape(n), text, re.I)]


def test_every_device_has_an_illustration_on_disk() -> None:
    lib, public = OUTPUT.parents[1] / "lib", OUTPUT.parents[2] / "public" / "devices" / "art"
    ids = set(re.findall(r'^    id: "([\w-]+)"', (lib / "devicePhysiology.ts").read_text(), re.M))
    art = (lib / "deviceArt.ts").read_text()
    assert ids == set(re.findall(r'^  "?([\w-]+)"?: \{$', art, re.M))
    # The live ECMO case picture keeps its layers in the same folder, named layer("<name>").
    components = lib.parent / "components" / "imaging"
    case_art = {f"ecmo-case-{n}" for f in components.glob("*.tsx")
                for n in re.findall(r'layer\("([\w-]+)"\)', f.read_text())}
    assert set(re.findall(r'art\("([\w-]+)"\)', art)) | case_art == {f.stem for f in public.glob("*.webp")}
