"""Single-zone building: one heat-loss coefficient H and one heat capacity C, minute steps.

Heating holds the indoor temperature at the set point while a set point is given (nan = off), up to the heating
capacity; cooling holds it at the cooling set point, up to the cooling capacity available that minute. The day is run
twice and the second pass kept (a periodic day).
"""
from dataclasses import dataclass

import numpy as np

DT = 60.0
# ASSUMPTIONS: heat-loss coefficient per m2 of floor area by fabric class (SEAI's heat-pump-ready threshold is
# 2.3 W/K per m2; most older Irish homes are above it), medium thermal mass, an effective solar aperture of 4% of the
# floor area, a frost-protection floor when heating is off.
HLI_W_PER_K_M2 = {"good": 1.6, "average": 2.6, "poor": 3.6}
MASS_J_PER_K_M2 = 150e3
SOLAR_APERTURE_SHARE = 0.04
FROST_C = 5.0


@dataclass(frozen=True)
class Zone:
    h_w_per_k: float
    c_j_per_k: float
    solar_m2: float

    @classmethod
    def from_floor_area(cls, floor_m2, fabric="average"):
        return cls(HLI_W_PER_K_M2[fabric] * floor_m2, MASS_J_PER_K_M2 * floor_m2, SOLAR_APERTURE_SHARE * floor_m2)


def simulate(zone, outdoor_c, ghi, gains_w, heat_setpoint, heat_capacity_w, cool_setpoint, cool_capacity_w, start_c=18.0):
    """Returns heat delivered W[1440], cooling delivered W[1440], indoor temperature C[1440]."""
    heat, cool, indoor = np.zeros(1440), np.zeros(1440), np.zeros(1440)
    temp = start_c
    for _ in range(2):
        for t in range(1440):
            free = temp + DT / zone.c_j_per_k * (gains_w[t] + zone.solar_m2 * ghi[t] - zone.h_w_per_k * (temp - outdoor_c[t]))
            target_low = heat_setpoint[t] if not np.isnan(heat_setpoint[t]) else FROST_C
            q_h = q_c = 0.0
            if free < target_low:
                q_h = min(heat_capacity_w, (target_low - free) * zone.c_j_per_k / DT)
            if not np.isnan(cool_setpoint[t]) and free > cool_setpoint[t] and cool_capacity_w[t] > 0:
                q_c = min(cool_capacity_w[t], (free - cool_setpoint[t]) * zone.c_j_per_k / DT)
            temp = free + DT / zone.c_j_per_k * (q_h - q_c)
            heat[t], cool[t], indoor[t] = q_h, q_c, temp
    return heat, cool, indoor
