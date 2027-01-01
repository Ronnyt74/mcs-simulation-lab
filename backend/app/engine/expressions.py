"""Safe boolean expressions for scenario triggers and rubric success conditions.

Authors (and the LLM scenario generator) write small Python-like expressions such as
``map > 75``, ``spo2 < 88 and t > 120`` or ``action("set_infusion", drug="epinephrine")``.
They are parsed with :mod:`ast` and only a whitelist of nodes is accepted: comparisons,
``and`` / ``or`` / ``not``, arithmetic, numbers, strings, booleans, known variable names
and calls to known functions with literal arguments. Nothing is ever passed to ``eval``.

A variable whose value is ``None`` (e.g. ``hm3_flow`` without an LVAD) makes every
comparison it appears in false, so a condition about an absent device never fires.
"""

from __future__ import annotations

import ast
import operator
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

MAX_EXPRESSION_LENGTH = 300

_COMPARE: dict[type, Callable[[Any, Any], bool]] = {
    ast.Lt: operator.lt,
    ast.LtE: operator.le,
    ast.Gt: operator.gt,
    ast.GtE: operator.ge,
    ast.Eq: operator.eq,
    ast.NotEq: operator.ne,
}
_BINOP: dict[type, Callable[[Any, Any], Any]] = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
}

# Live telemetry available to scenario trigger conditions (name -> meaning, unit).
TELEMETRY_VARIABLES: dict[str, str] = {
    "t": "seconds since scenario start (T+00:00)",
    "map": "mean arterial pressure, mmHg",
    "sbp": "systolic arterial pressure, mmHg",
    "dbp": "diastolic arterial pressure, mmHg",
    "pulse_pressure": "arterial pulse pressure, mmHg",
    "hr": "heart rate, /min",
    "cvp": "central venous pressure, mmHg",
    "pcwp": "pulmonary capillary wedge pressure, mmHg",
    "pa_mean": "mean pulmonary artery pressure, mmHg",
    "lvedp": "LV end-diastolic pressure, mmHg",
    "spo2": "right radial (upper body) SpO2, %",
    "spo2_lower": "lower-body (femoral) SpO2, %",
    "svo2": "mixed venous saturation, %",
    "co": "total systemic flow (native + devices), L/min",
    "native_co": "native aortic-valve output, L/min",
    "lvef": "LV ejection fraction, %",
    "av_opening": "share of the last 15 beats on which the aortic valve opened, 0-1",
    "lvedv": "LV end-diastolic volume, mL",
    "rvedv": "RV end-diastolic volume, mL",
    "av_closed": "true when the aortic valve did not open on the last beat",
    "lactate": "arterial lactate, mmol/L",
    "paco2": "PaCO2, mmHg",
    "ecmo_flow": "ECMO blood flow, L/min (None without ECMO)",
    "ecmo_delta_p": "oxygenator transmembrane pressure, mmHg",
    "recirculation": "VV-ECMO recirculation fraction, 0-1",
    "ecmo_sweep": "ECMO sweep gas flow, L/min",
    "pre_oxy_sat": "pre-oxygenator (drained blood) saturation, %",
    "post_oxy_sat": "post-oxygenator saturation, %",
    "oxygenators": "number of oxygenators in the ECMO circuit (2 = parallel pair)",
    "ecmo_co_ratio": "VV-ECMO flow / cardiac output (mixing ratio; ~0.6 needed when the lungs do little)",
    "do2i": "indexed O2 delivery, mL/min/m2 (critical < 280)",
    "o2er": "O2 extraction ratio, %",
    "hgb": "haemoglobin, g/dL",
    "pfhb": "plasma-free haemoglobin, mg/dL",
    "platelets": "platelet count, x10^3/uL",
    "anti_xa": "anti-Xa level, IU/mL",
    "impella_flow": "Microaxial pump flow, L/min",
    "impella_suction": "true during a microaxial pump suction event",
    "rv_support_flow": "right-sided support flow (right-sided microaxial pump + temporary RVAD), L/min; 0 without",
    "hm3_flow": "Durable LVAD estimated flow, L/min",
    "hm3_pi": "Durable LVAD pulsatility index",
    "hm3_power": "Durable LVAD power, W",
    "hm3_speed": "Durable LVAD set speed, RPM",
    "iabp_augmentation": "IABP diastolic augmentation, mmHg",
    "iap": "intra-abdominal (bladder) pressure, mmHg",
    "papi": "pulmonary artery pulsatility index, (PA systolic - PA diastolic) / CVP",
    "p_ven": "ECMO drainage (pre-pump) pressure, mmHg",
    "vsd_flow": "net ventricular septal defect flow, L/min (+ left-to-right, - right-to-left; 0 without a VSD)",
    "impella_p": "Microaxial pump P-level (None without a microaxial pump)",
    "lv_vent_open": "surgical LV / LA vent clamp opening, % (None without a vent)",
    "ecmo_rpm": "ECMO pump speed set on the console, rpm (None without ECMO)",
    "ar_flow": "aortic regurgitant flow back into the LV, L/min (0 with a competent valve)",
    "lvot_gradient": "LV peak systolic minus peak aortic pressure during ejection, mmHg (dynamic LVOT obstruction)",
    "has_ecmo": "true while an ECMO circuit is running",
    "has_impella": "true while a left-sided microaxial pump is in place",
    "has_rvad": "true while a temporary RVAD is in place",
    "has_lv_vent": "true while a surgical LV / LA vent is in place",
    "has_iabp": "true while an intra-aortic balloon pump is in place",
    "vis": "vasoactive-inotropic score of the running infusions",
    "norepinephrine": "norepinephrine infusion, mcg/kg/min",
    "epinephrine": "epinephrine infusion, mcg/kg/min",
    "dobutamine": "dobutamine infusion, mcg/kg/min",
    "milrinone": "milrinone infusion, mcg/kg/min",
    "dopamine": "dopamine infusion, mcg/kg/min",
    "vasopressin": "vasopressin infusion, units/min",
    "nicardipine": "nicardipine infusion, mg/hr",
}

# Variables a rubric success_condition can use: the session log keeps a 1 Hz trend of these.
TREND_VARIABLES: dict[str, str] = {
    "do2i": "indexed O2 delivery, mL/min/m2",
    "lactate": "arterial lactate, mmol/L",
    "hgb": "haemoglobin, g/dL",
    "pfhb": "plasma-free haemoglobin, mg/dL",
    "t": "seconds since scenario start",
    "map": "mean arterial pressure, mmHg",
    "pcwp": "PCWP, mmHg",
    "co": "total systemic flow, L/min",
    "spo2": "right radial SpO2, %",
    "spo2_lower": "lower-body SpO2, %",
    "hr": "heart rate, /min",
    "cvp": "CVP, mmHg",
    "pulse_pressure": "arterial pulse pressure, mmHg",
    "paco2": "PaCO2, mmHg",
    "ecmo_flow": "ECMO blood flow, L/min",
    "ecmo_sweep": "ECMO sweep gas flow, L/min",
    "post_oxy_sat": "post-oxygenator saturation, %",
    "oxygenators": "number of oxygenators in the ECMO circuit",
    "ecmo_co_ratio": "VV-ECMO flow / cardiac output",
    "iap": "intra-abdominal (bladder) pressure, mmHg",
    "papi": "pulmonary artery pulsatility index",
    "p_ven": "ECMO drainage pressure, mmHg",
    "delta_p": "oxygenator transmembrane pressure, mmHg",
    "pre_sat": "pre-oxygenator saturation, %",
    "svo2": "true mixed venous saturation, %",
    "sbp": "systolic arterial pressure, mmHg",
    "vis": "vasoactive-inotropic score of the running infusions",
    "impella_p": "microaxial pump P-level",
}


class ExpressionError(ValueError):
    pass


@dataclass(frozen=True)
class FunctionSpec:
    """A function callable from an expression. ``check`` validates literal arguments at parse time."""

    description: str
    min_args: int = 0
    max_args: int = 1
    check: Callable[[list[Any], dict[str, Any]], None] | None = None


@dataclass(frozen=True)
class Expression:
    source: str
    tree: ast.Expression
    names: frozenset[str]

    def evaluate(self, variables: Mapping[str, Any], functions: Mapping[str, Callable[..., Any]] | None = None) -> bool:
        try:
            return bool(_eval(self.tree.body, variables, functions or {}))
        except _Undefined:
            return False


class _Undefined(Exception):
    """A comparison touched a None value: the whole condition is false."""


def compile_expression(
    source: str,
    variables: Mapping[str, str],
    functions: Mapping[str, FunctionSpec] | None = None,
) -> Expression:
    """Parse and validate. Raises ExpressionError with a message an author (or LLM) can act on."""
    functions = functions or {}
    src = source.strip()
    if not src:
        raise ExpressionError("empty expression")
    if len(src) > MAX_EXPRESSION_LENGTH:
        raise ExpressionError(f"expression longer than {MAX_EXPRESSION_LENGTH} characters")
    try:
        tree = ast.parse(src, mode="eval")
    except SyntaxError as exc:
        raise ExpressionError(f"syntax error in '{src}': {exc.msg}") from None
    names: set[str] = set()

    def literal(node: ast.AST) -> Any:
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float, str, bool)):
            return node.value
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.USub) and isinstance(node.operand, ast.Constant):
            return -node.operand.value  # type: ignore[operator]
        raise ExpressionError(f"function arguments must be literals in '{src}'")

    def visit(node: ast.AST) -> None:
        match node:
            case ast.BoolOp(values=values):
                for v in values:
                    visit(v)
            case ast.UnaryOp(op=ast.Not() | ast.USub(), operand=operand):
                visit(operand)
            case ast.BinOp(op=op, left=left, right=right) if type(op) in _BINOP:
                visit(left)
                visit(right)
            case ast.Compare(left=left, ops=ops, comparators=comps) if all(type(o) in _COMPARE for o in ops):
                visit(left)
                for c in comps:
                    visit(c)
            case ast.Constant(value=value) if isinstance(value, (int, float, str, bool)):
                pass
            case ast.Name(id=name):
                if name in ("true", "false", "True", "False"):
                    return
                if name not in variables:
                    raise ExpressionError(f"unknown variable '{name}' in '{src}'. Allowed: {', '.join(sorted(variables))}")
                names.add(name)
            case ast.Call(func=ast.Name(id=fname), args=args, keywords=keywords):
                spec = functions.get(fname)
                if spec is None:
                    allowed = ", ".join(sorted(functions)) or "none"
                    raise ExpressionError(f"unknown function '{fname}' in '{src}'. Allowed: {allowed}")
                if not spec.min_args <= len(args) <= spec.max_args:
                    raise ExpressionError(f"{fname}() takes {spec.min_args}-{spec.max_args} positional arguments in '{src}'")
                values = [literal(a) for a in args]
                kw = {}
                for k in keywords:
                    if k.arg is None:
                        raise ExpressionError(f"**kwargs not allowed in '{src}'")
                    kw[k.arg] = literal(k.value)
                if spec.check:
                    try:
                        spec.check(values, kw)
                    except ValueError as exc:
                        raise ExpressionError(f"{fname}(): {exc} in '{src}'") from None
            case _:
                raise ExpressionError(f"'{ast.unparse(node)}' is not allowed in a condition ('{src}')")

    visit(tree.body)
    return Expression(src, tree, frozenset(names))


def _eval(node: ast.AST, env: Mapping[str, Any], funcs: Mapping[str, Callable[..., Any]]) -> Any:
    match node:
        case ast.BoolOp(op=ast.And(), values=values):
            return all(bool(_eval(v, env, funcs)) for v in values)
        case ast.BoolOp(op=ast.Or(), values=values):
            out = False
            for v in values:
                try:
                    out = out or bool(_eval(v, env, funcs))
                except _Undefined:
                    continue
                if out:
                    return True
            return out
        case ast.UnaryOp(op=ast.Not(), operand=operand):
            return not bool(_eval(operand, env, funcs))
        case ast.UnaryOp(op=ast.USub(), operand=operand):
            v = _eval(operand, env, funcs)
            if v is None:
                raise _Undefined
            return -v
        case ast.BinOp(op=op, left=left, right=right):
            a, b = _eval(left, env, funcs), _eval(right, env, funcs)
            if a is None or b is None:
                raise _Undefined
            if isinstance(op, ast.Div) and b == 0:
                raise _Undefined
            return _BINOP[type(op)](a, b)
        case ast.Compare(left=left, ops=ops, comparators=comps):
            a = _eval(left, env, funcs)
            for o, c in zip(ops, comps):
                b = _eval(c, env, funcs)
                if a is None or b is None:
                    raise _Undefined
                if not _COMPARE[type(o)](a, b):
                    return False
                a = b
            return True
        case ast.Constant(value=value):
            return value
        case ast.Name(id=name):
            if name in ("true", "True"):
                return True
            if name in ("false", "False"):
                return False
            return env.get(name)
        case ast.Call(func=ast.Name(id=fname), args=args, keywords=keywords):
            fn = funcs[fname]
            vals = [_eval(a, env, funcs) for a in args]
            kw = {k.arg: _eval(k.value, env, funcs) for k in keywords if k.arg}
            return fn(*vals, **kw)
    raise ExpressionError(f"cannot evaluate {ast.dump(node)}")  # pragma: no cover - rejected at compile time
