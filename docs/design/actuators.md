# Fan and pump speed control: what exists and what is missing

## What is already implemented (AquaNode)

**Speed control is implemented** for all three outputs. Each one is a D4184 MOSFET module driven by PWM:

- **Hardware:** LEDC channels 0–2, 1 kHz, 10-bit (`src/actuators.cpp`). GPIO1 = pump in, GPIO2 = pump out, GPIO4 = 12 V fan. `actuator_write(a, percent)` maps 0–100 % to a duty from 0 to 1023.
- **Pumps:**
  - Set by hand to 0–100 % from the on-board web page (`/api/control`), from aquarium-web, from MQTT `set/pump_in` / `set/pump_out`, or from the HA `number.aquanode_pump_*` sliders.
  - During a water change they run at `fill_duty` / `drain_duty`, which you can set (default 100 %).
  - Moving a pump by hand cancels a running water change.
  - Overflow forces pump IN to 0.
- **Fan:**
  - **Auto** (`fan_auto_duty`): 0 % below 27 °C, a straight line from 35 % to 100 % between 27 and 30 °C, 0.3 °C of hysteresis, and 100 % if the temperature reading is stale.
  - **Fixed** duty from 0 to 100 %, set with `set/fan`; the setting is saved to NVS.
  - The curve itself can be changed with `settings`.
- **Home Assistant** shows the fan duty as a sensor and has no fan control. (A separate HA automation switches the fan *socket* on and off; that is a different device.)

## Gaps

| Gap | Effect | Fix |
| --- | --- | --- |
| No minimum or kick-start duty | Many small DC pumps and fans stall at about 30–40 % duty: they hum but don't spin, which heats the motor and doesn't move water | Add `pump_min_duty` per output. Any non-zero request gets clamped up to it, after a 100 % kick for 300 ms on start |
| PWM at 1 kHz | Motors whine audibly at 1 kHz | Try 20–25 kHz. **But** the D4184 gate is driven straight from 3.3 V: it is only partly on at that gate voltage, so faster switching wastes more power in the MOSFET. Measure its temperature at the new frequency, or add a gate driver or logic-level MOSFET |
| No feedback | A 2-wire fan has no tach line, and the pumps have no flow sensor, so the firmware can't tell a stalled motor from one that is running | Use a 3-wire fan with tach on a spare GPIO (pulse counter). For the pumps, compare the expected level change against the ultrasonic reading (a water change that times out already hints at a failed pump) |
| No flyback note in the docs | Inductive loads on low-side MOSFETs need a diode across the motor | Check the D4184 modules; add a diode if the motor leads don't have one |
| HA has no fan control | You can't set the fan from HA or by voice | Add a `number.aquanode_fan` entity (with `auto` as a separate `select`), or have the Jarvis plugin call `set/fan` |
| `set/fan` writes NVS every time | Flash wear if an automation sends it often | Write only when the value changes, or on a delay |
