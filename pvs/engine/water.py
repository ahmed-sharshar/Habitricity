"""Hot-water tank: one fully mixed node, minute steps.

Heated by an electric element while the plan switches it on (thermostat with a dead band) and/or by a fuel boiler
while the boiler's hot-water timer or the space heating is on. Draws are litres of mixed water at USE_C; the tank gives
the hot share, cold mains water refills it. Standing loss to the room. The day is run twice and the second pass kept,
so the tank starts each day as it would after an identical previous day.
"""
from dataclasses import dataclass

import numpy as np

RHO_C = 4186.0                 # J per litre per K
USE_C = 40.0                   # temperature of mixed water at the tap or shower
DEADBAND_K = 3.0


@dataclass(frozen=True)
class Tank:
    litres: float
    setpoint_c: float
    element_w: float           # electric element (0 if none)
    boiler_w: float            # heat from a fuel boiler coil (0 if none)
    loss_w_per_k: float
    room_c: float


# ASSUMPTIONS (no published source in the device library): an Irish or UK cylinder of 120 L with a 3 kW immersion loses
# about 1.5 kWh/day at 60 C with a lagging jacket and about 3 kWh/day without; a 15 L Indian geyser loses about
# 0.5 kWh/day; tanks are held at 60 C (Legionella guidance); boiler coil heat 10 kW.
CYLINDER_LITRES, GEYSER_LITRES = 120.0, 15.0
LOSS_JACKET_W_PER_K, LOSS_BARE_W_PER_K, LOSS_GEYSER_W_PER_K = 1.4, 2.8, 0.45
SETPOINT_C, BOILER_COIL_W = 60.0, 10000.0


def simulate(tank, electric_on, boiler_on, draws, cold_c):
    """electric_on, boiler_on: bool[1440]; draws: litres of mixed water per minute (float[1440]).
    Returns electricity W[1440], boiler heat W[1440], unmet heat W[1440] (draw energy the tank could not supply)."""
    elec, fuel, unmet = (np.zeros(1440) for _ in range(3))
    temp = tank.setpoint_c
    heating_elec = heating_boiler = False
    for _ in range(2):
        for t in range(1440):
            # thermostats: switch on below set point minus the dead band, off at the set point
            if electric_on[t] and tank.element_w > 0:
                heating_elec = temp < tank.setpoint_c - (0 if heating_elec else DEADBAND_K)
            else:
                heating_elec = False
            if boiler_on[t] and tank.boiler_w > 0:
                heating_boiler = temp < tank.setpoint_c - (0 if heating_boiler else DEADBAND_K)
            else:
                heating_boiler = False
            q_e = tank.element_w if heating_elec else 0.0
            q_b = tank.boiler_w if heating_boiler else 0.0
            demand_j = draws[t] * RHO_C * max(0.0, USE_C - cold_c)
            available_j = tank.litres * RHO_C * max(0.0, temp - cold_c)
            # a tank hotter than USE_C delivers the full draw (mixed with cold water); a cooler one gives what it holds
            supply_j = demand_j if temp >= USE_C else min(demand_j, available_j)
            loss_j = tank.loss_w_per_k * (temp - tank.room_c) * 60.0
            temp += ((q_e + q_b) * 60.0 - supply_j - loss_j) / (tank.litres * RHO_C)
            temp = min(temp, 100.0)
            elec[t], fuel[t], unmet[t] = q_e, q_b, (demand_j - supply_j) / 60.0
    return elec, fuel, unmet
