"""Material table: conductivity (W/(m K)) and volumetric heat capacity (J/(m3 K)) with the source of each value.

Where a source gives a temperature dependence, the value is the one at 350 K (a hot junction): only silicon is read this way
(its conductivity falls by a third between 300 K and 400 K). The other values are the figure of the source at room temperature.
They are constants: no temperature dependence is modelled. `class value` means a typical figure of a
material class from manufacturer datasheets (it is not one product): override it per layer with the value of your datasheet
(`k_w_mk`, `k_xy_w_mk`, `k_z_w_mk`, `cv_j_m3k` in the layer or block, or `materials:` in a study file)."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Material:
    name: str
    k_xy: float            # in-plane conductivity, W/(m K)
    k_z: float             # through-plane conductivity, W/(m K)
    cv: float              # volumetric heat capacity rho * cp, J/(m3 K)
    source: str = ""

    def with_(self, k=None, k_xy=None, k_z=None, cv=None, name=None) -> Material:
        kxy = k_xy if k_xy is not None else (k if k is not None else self.k_xy)
        kz = k_z if k_z is not None else (k if k is not None else self.k_z)
        return Material(name or self.name, kxy, kz, cv if cv is not None else self.cv, self.source)


def _m(name, k, cv, source, k_z=None) -> Material:
    return Material(name, k, k if k_z is None else k_z, cv, source)


INCROPERA = "Incropera, DeWitt, Bergman, Lavine, Fundamentals of Heat and Mass Transfer, 7th ed., Appendix A"

MATERIALS: dict[str, Material] = {m.name: m for m in (
    _m("silicon", 124.0, 1.66e6, INCROPERA + " Table A.1: k = 148 W/(m K) at 300 K and 98.9 at 400 K, linear interpolation at 350 K = 123.5; "
       "rho 2330 kg/m3, cp 712 J/(kg K) at 300 K"),
    _m("copper", 401.0, 3.44e6, INCROPERA + " Table A.1: pure copper, k = 401 W/(m K) at 300 K, rho 8933 kg/m3, cp 385 J/(kg K)"),
    _m("aluminium", 237.0, 2.44e6, INCROPERA + " Table A.1: pure aluminium, k = 237 W/(m K) at 300 K, rho 2702 kg/m3, cp 903 J/(kg K)"),
    _m("aluminium_alloy", 177.0, 2.42e6, INCROPERA + " Table A.1: alloy 2024-T6, k = 177 W/(m K) at 300 K, rho 2770 kg/m3, cp 875 J/(kg K)"),
    _m("silicon_dioxide", 1.38, 1.65e6, INCROPERA + " (fused silica, k = 1.38 W/(m K) at 300 K, rho 2220 kg/m3, cp 745 J/(kg K)); "
       "a thin oxide film conducts about as well or a little less"),
    _m("air", 0.026, 1.2e3, INCROPERA + " Table A.4: air at 300 K, k = 0.0263 W/(m K), rho 1.16 kg/m3, cp 1007 J/(kg K) (conduction only)"),
    _m("mould_compound", 0.8, 1.9e6, "class value: filled epoxy moulding compound, datasheets quote 0.6 to 1.0 W/(m K); "
       "rho about 1900 kg/m3 and cp about 1000 J/(kg K)"),
    _m("tim", 3.0, 2.5e6, "class value: thermal grease or pad, datasheets quote 1 to 5 W/(m K) (bulk, without the contact "
       "resistance); rho about 2500 kg/m3 and cp about 1000 J/(kg K)"),
    _m("solder", 58.0, 1.70e6, "SAC305 lead-free solder, published 55 to 65 W/(m K) (Pb-free solder handbooks, for example "
       "NIST Siewert et al. 2002); rho 7400 kg/m3, cp 230 J/(kg K)"),
    _m("underfill", 0.6, 1.8e6, "class value: capillary underfill, datasheets quote 0.4 to 0.9 W/(m K); rho about 1800 kg/m3, "
       "cp about 1000 J/(kg K)"),
    _m("die_attach_epoxy", 1.5, 2.0e6, "class value: silver-filled die attach epoxy, datasheets quote 1 to 5 W/(m K) "
       "(0.3 to 1 for non-conductive); cv from rho about 2400 kg/m3 and cp about 850 J/(kg K)"),
    _m("fr4", 0.8, 1.9e6, "class value: FR-4 laminate without copper planes, in-plane 0.8 to 1 W/(m K), through-plane 0.3; "
       "rho about 1850 kg/m3, cp about 1000 J/(kg K). Copper planes of a real board raise the in-plane value a lot: override",
       k_z=0.3),
    _m("organic_substrate", 12.0, 2.0e6, "ESTIMATE of this module: package substrate with copper layers, in-plane about 12 and "
       "through-plane about 1 W/(m K) as an effective value; no source; override with the stack-up of your substrate", k_z=1.0),
)}


def get(name: str) -> Material | None:
    return MATERIALS.get(name)
