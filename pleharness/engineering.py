"""Independent engineering calculation plugins (M4/T14).

Each plugin validates units and boundaries, returns explicit findings and
calculations, and is tested with a positive example plus a mutation.
"""

from __future__ import annotations

import math
from typing import Any

from .joins import UnitError, convert_unit, unit_dimension


class ConvergenceError(RuntimeError):
    pass


def _require_dim(unit: str, dim: str) -> None:
    got = unit_dimension(unit)
    if got != dim:
        raise UnitError(f"expected {dim} unit, got {unit!r} ({got})")


def _finding(code: str, detail: str) -> dict:
    return {"code": code, "severity": "hard", "detail": detail}


def check_footing(*, load: float, load_unit: str = "kip",
                  length: float, width: float, dim_unit: str = "ft",
                  allowable_bearing: float, bearing_unit: str = "psf",
                  settlement_in: float | None = None,
                  settlement_limit_in: float | None = None,
                  tolerance: float = 1e-6) -> dict:
    _require_dim(load_unit, "force")
    _require_dim(dim_unit, "length")
    _require_dim(bearing_unit, "pressure")
    load_kip = convert_unit(load, load_unit, "kip")
    L = convert_unit(length, dim_unit, "ft")
    W = convert_unit(width, dim_unit, "ft")
    allow_psf = convert_unit(allowable_bearing, bearing_unit, "psf")
    if L <= 0 or W <= 0:
        raise ValueError("footing dimensions must be positive")
    pressure_psf = load_kip * 1000.0 / (L * W)
    findings = []
    if pressure_psf > allow_psf + tolerance:
        findings.append(_finding("BEARING_EXCEEDED", f"{pressure_psf:.2f} > {allow_psf:.2f} psf"))
    if settlement_in is not None and settlement_limit_in is not None:
        if settlement_in > settlement_limit_in + tolerance:
            findings.append(_finding("SETTLEMENT_EXCEEDED",
                                     f"{settlement_in} in > {settlement_limit_in} in"))
    return {"ok": not findings, "findings": findings,
            "results": {"bearing_pressure_psf": pressure_psf, "area_sf": L * W,
                        "load_kip": load_kip, "allowable_psf": allow_psf}}


def converge_friction(rel_roughness: float, reynolds: float, *,
                      tol: float = 1e-8, max_iter: int = 100) -> dict:
    """Fixed-point Colebrook iteration with explicit convergence evidence."""
    if reynolds <= 0:
        raise ValueError("reynolds must be positive")
    f = 0.02
    for i in range(1, max_iter + 1):
        rhs = 0.25 / (math.log10(rel_roughness / 3.7 + 2.51 / (reynolds * math.sqrt(f)))) ** 2
        residual = abs(rhs - f)
        f = rhs
        if residual <= tol:
            return {"friction_factor": f, "iterations": i, "residual": residual,
                    "converged": True, "tolerance": tol}
    raise ConvergenceError(f"friction iteration did not converge within {max_iter} iterations")


def check_pipe(*, flow: float, flow_unit: str = "gpm",
               diameter: float, diameter_unit: str = "in",
               length: float, length_unit: str = "ft",
               c_factor: float = 120.0, available_head_ft: float = 100.0,
               max_velocity_fps: float = 10.0,
               tolerance: float = 1e-6) -> dict:
    if flow_unit.strip().lower() not in ("gpm", "gpm-us"):
        raise UnitError("flow must be in gpm")
    _require_dim(diameter_unit, "length")
    _require_dim(length_unit, "length")
    d_in = convert_unit(diameter, diameter_unit, "in")
    L = convert_unit(length, length_unit, "ft")
    if d_in <= 0 or L <= 0 or flow < 0:
        raise ValueError("invalid pipe inputs")
    velocity_fps = 0.4085 * flow / (d_in ** 2)
    head_ft = 10.67 * L * (flow ** 1.852) / ((c_factor ** 1.852) * (d_in ** 4.87))
    findings = []
    if velocity_fps > max_velocity_fps + tolerance:
        findings.append(_finding("VELOCITY_EXCEEDED", f"{velocity_fps:.3f} > {max_velocity_fps} fps"))
    if head_ft > available_head_ft + tolerance:
        findings.append(_finding("HEAD_EXCEEDED", f"{head_ft:.3f} > {available_head_ft} ft"))
    return {"ok": not findings, "findings": findings,
            "results": {"velocity_fps": velocity_fps, "required_head_ft": head_ft,
                        "available_head_ft": available_head_ft,
                        "diameter_in": d_in, "length_ft": L}}


def check_voltage_drop(*, length: float, length_unit: str = "ft",
                       current: float, resistance: float, reactance: float = 0.0,
                       r_unit: str = "ohm/kft", x_unit: str = "ohm/kft",
                       pf: float = 0.9, voltage: float = 240.0,
                       limit_pct: float = 3.0, three_phase: bool = False,
                       tolerance: float = 1e-6) -> dict:
    _require_dim(length_unit, "length")
    for unit in (r_unit, x_unit):
        if unit.strip().lower() != "ohm/kft":
            raise UnitError(f"impedance must be ohm/kft, got {unit!r}")
    if not (0.0 <= pf <= 1.0):
        raise ValueError("power factor must be in [0,1]")
    if voltage <= 0 or length < 0 or current < 0:
        raise ValueError("invalid electrical inputs")
    L = convert_unit(length, length_unit, "ft")
    sin_phi = math.sqrt(max(0.0, 1.0 - pf * pf))
    factor = math.sqrt(3.0) if three_phase else 2.0
    vd = factor * (L / 1000.0) * current * (resistance * pf + reactance * sin_phi)
    pct = 100.0 * vd / voltage
    findings = []
    if pct > limit_pct + tolerance:
        findings.append(_finding("VOLTAGE_DROP_EXCEEDED", f"{pct:.3f}% > {limit_pct}%"))
    return {"ok": not findings, "findings": findings,
            "results": {"voltage_drop_v": vd, "voltage_drop_pct": pct,
                        "limit_pct": limit_pct, "length_ft": L}}


def check_diaphragm(*, shear: float, shear_unit: str = "kip",
                    length: float, length_unit: str = "ft",
                    capacity_plf: float, deflection_in: float | None = None,
                    deflection_limit_in: float | None = None,
                    tolerance: float = 1e-6) -> dict:
    _require_dim(shear_unit, "force")
    _require_dim(length_unit, "length")
    shear_kip = convert_unit(shear, shear_unit, "kip")
    L = convert_unit(length, length_unit, "ft")
    if L <= 0:
        raise ValueError("length must be positive")
    unit_shear = shear_kip * 1000.0 / L
    findings = []
    if unit_shear > capacity_plf + tolerance:
        findings.append(_finding("UNIT_SHEAR_EXCEEDED",
                                 f"{unit_shear:.2f} > {capacity_plf} plf"))
    if deflection_in is not None and deflection_limit_in is not None:
        if deflection_in > deflection_limit_in + tolerance:
            findings.append(_finding("DEFLECTION_EXCEEDED",
                                     f"{deflection_in} > {deflection_limit_in} in"))
    return {"ok": not findings, "findings": findings,
            "results": {"unit_shear_plf": unit_shear, "capacity_plf": capacity_plf,
                        "shear_kip": shear_kip, "length_ft": L}}


def check_scenarios(plugin, scenarios: list[dict]) -> dict:
    """Runs a plugin over all boundary/scenario combinations."""
    findings = []
    runs = []
    for i, sc in enumerate(scenarios):
        res = plugin(**sc)
        runs.append({"scenario": i, "ok": res["ok"], "findings": res["findings"]})
        if not res["ok"]:
            findings.extend([{**f, "scenario": i} for f in res["findings"]])
    return {"ok": not findings, "findings": findings, "runs": runs}


DEFAULT_PLUGINS = {
    "civil_footing": check_footing,
    "mechanical_pipe": check_pipe,
    "electrical_voltage_drop": check_voltage_drop,
    "structural_diaphragm": check_diaphragm,
}

def run_engineering_tool(plugin: str, inputs: dict) -> dict:
    """Runtime adapter: dispatches only registered deterministic plugins/kwargs."""
    if not isinstance(plugin, str) or not isinstance(inputs, dict):
        raise ValueError("plugin must be a string and inputs an object")
    fn = DEFAULT_PLUGINS.get(plugin)
    if fn is None and plugin == "converge_friction":
        fn = converge_friction
    if fn is None:
        raise KeyError(f"unknown engineering plugin: {plugin!r}")
    result = fn(**inputs)
    result["plugin"] = plugin
    return result


ENGINEERING_PLUGIN_NAMES = sorted(list(DEFAULT_PLUGINS) + ["converge_friction"])


def engineering_tool_definition() -> dict:
    return {
        "type": "function",
        "function": {
            "name": "engineering_calculator",
            "description": (
                "Run a registered deterministic engineering calculation plugin. "
                "Available plugins: " + ", ".join(ENGINEERING_PLUGIN_NAMES) +
                ". Inputs must match the plugin's named parameters and explicit units."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "plugin": {"type": "string", "enum": ENGINEERING_PLUGIN_NAMES},
                    "inputs": {"type": "object"},
                },
                "required": ["plugin", "inputs"],
            },
        },
    }
