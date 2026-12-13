"""Bridge benchmark (report Table 4.3, rows 1-3). No network, no board: the real Bridge class with fake publishers.

    python tools/bench_bridge.py            (from hub/coreiot-bridge)

1. 20 000 AquaNode state messages at 4 Hz (simulated clock): time spent in on_local per message.
2. How many telemetry messages reach CoreIOT for those 20 000 (rate limit, telemetry_min_interval_s = 2 s).
3. 50 set RPCs (setFan 0, fake node answering after 20 ms): RPC time minus the node's 20 ms = bridge overhead.
   Plus 50 read RPCs (getState), answered from the bridge cache.
"""
from __future__ import annotations

import json
import os
import statistics
import sys
import threading
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from bridge.core import Bridge, Config  # noqa: E402

BASE = "aquarium/v1/tank_01"
NODE = "aquanode_0000aabbccdd"
STATE = {"uptime_s": 44, "water_temperature_c": 28.5, "temperature_error": None, "distance_cm": 15.3,
         "distance_raw_cm": 15.7, "below_full_cm": 0.3, "level_mv": 420, "overflow": False, "pump_in": 0,
         "pump_out": 0, "fan": 68, "fan_mode": "auto", "wc": {"phase": "idle", "target_cm": None, "result": "DONE"},
         "cmd": {"seq": 3, "name": "fan", "error": None}}


class Clock:
    def __init__(self):
        self.now = 1_700_000_000.0

    def __call__(self):
        return self.now


def pct(xs, p):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(p * (len(xs) - 1))))]


def main() -> int:
    clock = Clock()
    cloud, local = [], []
    bridge = Bridge(Config(command_timeout_s=2.0), lambda t, p: local.append((t, p)) or True,
                    lambda t, p: cloud.append(t) or True, clock=clock)
    topic = f"{BASE}/nodes/{NODE}/state".encode().decode()
    # 1-2: state messages
    times = []
    for i in range(20000):
        payload = json.dumps({**STATE, "uptime_s": i // 4, "water_temperature_c": 28.5 + (i % 7) * 0.0625}).encode()
        t0 = time.perf_counter()
        bridge.on_local(topic, payload, False)
        times.append((time.perf_counter() - t0) * 1e6)
        clock.now += 0.25
    bridge.flush(force=True)
    sent = cloud.count("v1/gateway/telemetry")
    res = {"state_us_mean": statistics.mean(times), "state_us_p99": pct(times, 0.99), "state_us_max": max(times),
           "telemetry_sent": sent, "state_received": 20000, "ratio_pct": 100 * sent / 20000}

    # 3: set RPCs with a node that answers after 20 ms
    seq = [3]

    def node():
        while True:
            while not local:
                time.sleep(0.0005)
            local.clear()
            time.sleep(0.020)
            seq[0] += 1
            bridge.on_local(topic, json.dumps({**STATE, "cmd": {"seq": seq[0], "name": "fan", "error": None}}).encode(),
                            False)

    threading.Thread(target=node, daemon=True).start()
    over = []
    for i in range(50):
        msg = json.dumps({"device": "AquaNode tank_01", "data": {"id": i, "method": "setFan", "params": 0}}).encode()
        t0 = time.perf_counter()
        bridge.on_rpc(msg)
        over.append((time.perf_counter() - t0) * 1e3 - 20.0)
    reads = []
    for i in range(50):
        msg = json.dumps({"device": "AquaNode tank_01", "data": {"id": 100 + i, "method": "getState"}}).encode()
        t0 = time.perf_counter()
        bridge.on_rpc(msg)
        reads.append((time.perf_counter() - t0) * 1e3)
    res.update({"rpc_set_overhead_ms_mean": statistics.mean(over), "rpc_set_overhead_ms_min": min(over),
                "rpc_set_overhead_ms_max": max(over), "rpc_get_ms_mean": statistics.mean(reads),
                "rpc_get_ms_max": max(reads), "python": sys.version.split()[0]})
    print(json.dumps({k: round(v, 3) if isinstance(v, float) else v for k, v in res.items()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
