# Fan and pump speed control: what exists and what is missing

## What is already implemented (AquaNode)

**Speed control is implemented** for all three outputs. Each one is a D4184 MOSFET module driven by PWM:

- **Hardware:** LEDC channels 0–2, 20 kHz (was 1 kHz), 10-bit (`src/actuators.cpp`). GPIO1 = pump in, GPIO2 = pump out, GPIO4 = 12 V fan. `actuator_write(a, percent)` maps 0–100 % to a duty from 0 to 1023.
- **Pumps:**
  - Set by hand to 0–100 % from the on-board web page (`/api/control`), from aquarium-web, from MQTT `set/pump_in` / `set/pump_out`, or from the HA `number.aquanode_pump_*` sliders.
  - During a water change they run at `fill_duty` / `drain_duty`, which you can set (default 100 %).
  - Moving a pump by hand cancels a running water change.
  - Overflow forces pump IN to 0.
- **Fan:**
  - **Auto** (`fan_auto_duty`): 0 % below 27 °C, a straight line from 35 % to 100 % between 27 and 30 °C, 0.3 °C of hysteresis, and 100 % if the temperature reading is stale.
  - **Fixed** duty from 0 to 100 %, set with `set/fan`; the setting is saved to NVS.
  - The curve itself can be changed with `settings`.
  - **Setpoint** (`fan_mode=setpoint`, `include/fan_control.h`, added 2026-12-12). The user chooses only two things:
    the water temperature to hold (`fan_sp_c`) and how fast it may cool (`fan_cool_rate_c_per_30min`: 0.25 for sensitive
    fish, shrimp, discus or tanks under 30 L; 0.5 by default for most tropical tanks; 1.0 only without fish, or hardy
    fish on a very hot day). The firmware works out the duty:
    - Cascade on the 60 s EMA of the DS18B20: the outer loop asks for a cooling rate
      c* = clamp(`fan_k_outer` × (T − sp), ±2 × rate per 30 min), 0 inside ±`fan_db_c`, so the water lands on the setpoint
      smoothly; the inner PI (`fan_kp` % per °C/h, `fan_ti_s`) drives the duty until the measured rate (linear regression
      over 20 min; DS18B20 steps are 0.0625 °C) matches c*. Its integral is the "base" duty that holds the temperature.
    - Duty stays in [`fan_min_duty` … `fan_max_duty`] and changes at most `fan_slew` %/min (doubled for the 1.0 choice).
    - Anti short-cycle: OFF → start when T > sp + `fan_hyst_c` and it has been off ≥ `fan_min_off_s` (100 % kick for
      1.5 s), RUN → stop only when the loop is pinned at the minimum and T < sp − `fan_hyst_c` for `fan_off_delay_s`.
    - Sensor lost: ramps to 100 % at 5 %/min. Entering the mode with the fan running carries on from its duty.
    - Status for the UI: `holding` (|T − sp| ≤ 0.3 °C), `approaching` (+ `fan_eta_min`), `cannot_reach` (full fan for an
      hour and the water no longer cools: the room is too hot), `idle` (water cooler than the setpoint, fan resting),
      `sensor_fail`, `test`.
    - Limits: the minimum duty alone may already cool faster than 0.25 °C/30 min in a small tank; evaporative cooling
      usually reaches only 2–4 °C below the room. Set the setpoint 1–2 °C above the heater (`fan_heater_c` is only used
      for the web warning).
    - Defaults: sp 28.5 °C, rate 0.5 °C/30 min, kp 20, ti 300 s, k_outer 3 /h, deadband 0.1 °C, hysteresis 0.2 °C, max
      100 %, slew 2 %/min, min off 600 s, off delay 600 s.
  - **Fan test** (web page only, "Cài đặt ban đầu"): ramps the fan from 10 % by 5 % every 2 s; "Quạt đã quay" saves
    `fan_min_duty` = that duty + 5 % (at most 80 %); cancel or 60 s without an answer restores the saved mode.
- **Home Assistant** shows the fan duty as a sensor and has no fan control. (A separate HA automation switches the fan *socket* on and off; that is a different device.)

## Gaps

| Gap | Effect | Fix |
| --- | --- | --- |
| No minimum or kick-start duty | Many small DC pumps and fans stall at about 30–40 % duty: they hum but don't spin, which heats the motor and doesn't move water | Add `pump_min_duty` per output. Any non-zero request gets clamped up to it, after a 100 % kick for 300 ms on start |
| PWM at 1 kHz (**done 2026-11-30: now 20 kHz**, with an LC filter 300 µH + 220 µF and a 1N5819 freewheel diode per output) | Motors whine audibly at 1 kHz, and 1 kHz sits too close to the LC corner (~620 Hz) | 20 kHz chosen. **But** the D4184 gate is driven straight from 3.3 V: it is only partly on at that gate voltage, so faster switching wastes more power in the MOSFET. Measure its temperature at the new frequency, or add a gate driver or logic-level MOSFET |
| No feedback | A 2-wire fan has no tach line, and the pumps have no flow sensor, so the firmware can't tell a stalled motor from one that is running | Use a 3-wire fan with tach on a spare GPIO (pulse counter). For the pumps, compare the expected level change against the ultrasonic reading (a water change that times out already hints at a failed pump) |
| No flyback note in the docs | Inductive loads on low-side MOSFETs need a diode across the motor | Check the D4184 modules; add a diode if the motor leads don't have one |
| HA has no fan control | You can't set the fan from HA or by voice | Add a `number.aquanode_fan` entity (with `auto` as a separate `select`), or have the Jarvis plugin call `set/fan` |
| `set/fan` writes NVS every time | Flash wear if an automation sends it often | Write only when the value changes, or on a delay |
