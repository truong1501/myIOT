# AquaNode PCB notes

Rules for the next AquaNode board, taken from the bench tests of 2026-11-29: YOLO UNO ESP32-S3 on a hand-wired
board, then an ESP32 NodeMCU-32S. The demo runs on the teacher's board; these notes are for the redesign.
Pins and firmware details: [../firmware/README.md](../firmware/README.md).

## Pins

The firmware picks the pin set from the PlatformIO env (`include/board_pins.h`), so the PCB only has to match one of
these columns. The two chips cannot share one GPIO set (the classic ESP32 has its flash on GPIO 6–11 and usable ADC
only on 32–39; the S3 has no GPIO 22–25).

| Signal | YOLO UNO (`yolo_uno`) | NodeMCU (`nodemcu32`) | Part on the net |
| --- | --- | --- | --- |
| Pump in, PWM | GPIO1 (A0) | GPIO25 | D4184 IN + 10 kΩ to GND |
| Pump out, PWM | GPIO2 (A1) | GPIO26 | D4184 IN + 10 kΩ to GND |
| Fan 12 V, PWM | GPIO4 (A3) | GPIO27 | D4184 IN + 10 kΩ to GND |
| DS18B20 DATA | GPIO5 (D2) | GPIO4 | 4.7 kΩ to **3V3** |
| HY-SRF05 TRIG | GPIO6 (D3) | GPIO18 | direct |
| HY-SRF05 ECHO | GPIO7 (D4) | GPIO19 | ECHO → 1 kΩ → GPIO → 2 kΩ → GND |
| Level probe S | GPIO8 (D5, ADC1_CH7) | GPIO34 (ADC1_CH6, input only) | 47 kΩ to GND |
| BOOT / factory reset | GPIO0 | GPIO0 | on the dev board |

On a classic ESP32 keep off the strapping pins (0, 2, 5, 12, 15), the flash pins (6–11), UART0 (1, 3) and ADC2
(it does not work while Wi-Fi is on).

## Power

- 12 V input feeds the pumps and the fan through the D4184 modules. A buck converter makes 5 V for the dev board
  (**VIN/5V** pin) and the HY-SRF05. Check the buck output (5.0 V) before the first power-up: an adjustable buck can
  be set to anything.
- The dev board must never get 5 V from the buck and from USB at the same time. Put a Schottky diode in the buck → VIN
  line or a jumper that selects USB or buck. Never back-feed the buck output while its 12 V input is off.
- 3V3 from the dev board powers the DS18B20, the level probe and the pull-ups. Nothing that drives a GPIO may be
  powered from 5 V (the level probe on 5 V put about 5 V on the ADC pin during the test).
- Bulk + decoupling: 100 µF + 100 nF at the dev board's 5 V input, 100 nF at each sensor connector, and bulk capacity
  at the 12 V input sized for the pump start-up current.

## Ground and motor wiring

- Return the 12 V pump/fan current to the supply on its own wide trace or pour; join it to the logic ground at one
  point near the 12 V input, not through the dev board.
- Flyback diode across each pump and the fan if the D4184 modules do not have one.
- 10 kΩ pull-down on each D4184 gate net, so the pumps stay off while the ESP32 boots, resets or is being flashed
  (the pins float until the firmware drives them).

## PWM and output filter

- PWM is **20 kHz, 10-bit** on all three outputs (`kPwmFrequencyHz` in `include/board_pins.h`; it was 1 kHz).
- Each output has a low-side D4184 followed by an LC filter and a freewheel diode: L = 300 µH, C = 220 µF,
  1N5819 (Schottky). Corner frequency f0 = 1 / (2π·√(L·C)) ≈ **620 Hz**. Keep the PWM at least 10× above f0;
  20 kHz is about 32× f0 and above the audible range.
- Inductor ripple at 50 % duty: ΔI ≈ V·D·(1−D) / (L·f) = 12 × 0.25 / (300 µH × 20 kHz) ≈ **0.5 A** (it was about
  10 A at 1 kHz). Pick an inductor whose saturation current is above the motor current plus half the ripple.
- The **1N5819 is a 1 A part**: check the pump's running and start-up current; use a 3 A Schottky (SS34 / 1N5822) if
  it is higher. The 220 µF must be rated above 12 V (25 V or more) with a low-ESR type for the ripple current.
- Faster switching with a 3.3 V gate drive heats the D4184 more: measure the MOSFET temperature at 50 % duty with
  the real pump and fan. If it runs hot, use a logic-level MOSFET or a gate driver, or lower the PWM (but stay well
  above f0).

## Sensors

- **Level probe** (red "Water Sensor", NPN emitter follower): power from 3V3, 47 kΩ from S to GND. It is very
  non-linear (about 1800 mV at 1 cm, saturating near 2.5–2.7 V), and its tracks corrode if powered all the time.
  Worth considering on the new board: power it from a spare GPIO only while sampling, or use a float switch or
  stainless electrodes for the overflow cut-off.
- **DS18B20**: three wires (VCC on 3V3, not parasite mode), 4.7 kΩ to 3V3 at the board end. Expect clones.
- **HY-SRF05**: 5 V supply, ECHO through the 1 kΩ / 2 kΩ divider (5 V → 3.3 V).

## Connectors

- Keyed, labelled connectors for each sensor and load (signal name printed next to the pins), so the dev board or
  any sensor can be swapped without reading the schematic.
- Socket the dev board (YOLO UNO or NodeMCU footprint, or both) and break out USB so it can still be flashed in
  place. The NodeMCU uploads at 460800 baud over its CH340.
- Test points for 12 V, 5 V, 3V3, GND, the level probe S and ECHO after the divider.
