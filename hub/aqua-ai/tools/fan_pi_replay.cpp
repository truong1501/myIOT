// Closed-loop replay: the firmware's own FanPi (modules/aquarium/firmware/include/fan_control.h) drives the
// identified grey-box tank model, with the room temperature, humidity, heater, lamp and AC taken minute by minute
// from logged data. Used by pi_tuning.py; nothing is sent to the board.
//
//   fan_pi_replay <inputs.csv> <out.csv> tau k_fan a k_ac q_heater T_h q_light b theta_min T0
//                 sp rate_30min kp ti_s k_outer min_duty
// inputs.csv: header line, then Troom,rh,heater,light,ac per minute.
// out.csv: minute,T,reading,duty,state,integral
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

#include <vector>

#include "fan_control.h"

int main(int argc, char** argv) {
    if (argc != 20) {
        fprintf(stderr, "usage: see the header of fan_pi_replay.cpp\n");
        return 2;
    }
    const double tau = atof(argv[3]), k_fan = atof(argv[4]), a = atof(argv[5]), k_ac = atof(argv[6]);
    const double q_heater = atof(argv[7]), T_h = atof(argv[8]), q_light = atof(argv[9]), b = atof(argv[10]);
    const int theta_s = static_cast<int>(atof(argv[11]) * 60 + 0.5);
    double T = atof(argv[12]);
    FanPiSettings s = default_fan_pi();
    s.setpoint_c = static_cast<float>(atof(argv[13]));
    s.cool_rate_30min = static_cast<float>(atof(argv[14]));
    s.kp = static_cast<float>(atof(argv[15]));
    s.ti_s = static_cast<uint16_t>(atoi(argv[16]));
    s.k_outer = static_cast<float>(atof(argv[17]));
    const uint8_t min_duty = static_cast<uint8_t>(atoi(argv[18]));
    (void)argv[19];  // reserved (keeps the argument count fixed)

    FILE* in = fopen(argv[1], "r");
    FILE* out = fopen(argv[2], "w");
    if (!in || !out) return 3;
    char line[512];
    fgets(line, sizeof line, in);  // header
    struct Row { double troom, rh, heater, light, ac; };
    std::vector<Row> rows;
    Row r;
    while (fscanf(in, "%lf,%lf,%lf,%lf,%lf", &r.troom, &r.rh, &r.heater, &r.light, &r.ac) == 5) rows.push_back(r);
    fclose(in);

    FanPi pi;
    pi.reset(0, 0);
    std::vector<uint8_t> applied(theta_s + 1, 0);  // duty history: the tank sees the duty theta seconds late
    size_t head = 0;
    uint8_t duty = 0;
    float reading = static_cast<float>(roundf(static_cast<float>(T) / 0.0625f) * 0.0625f);
    fprintf(out, "minute,T,reading,duty,state,integral\n");
    for (size_t m = 0; m < rows.size(); ++m) {
        const Row& x = rows[m];
        for (int sec = 0; sec < 60; ++sec) {
            const uint32_t now = static_cast<uint32_t>((m * 60 + sec) * 1000);
            if (sec % 2 == 0) reading = roundf(static_cast<float>(T) / 0.0625f) * 0.0625f;  // DS18B20, 12 bit
            duty = pi.update(reading, true, s, min_duty, now);
            applied[head] = duty;
            head = (head + 1) % applied.size();
            const double u = applied[head] / 100.0;  // oldest entry = duty theta seconds ago
            const double heat = fmin(fmax((T_h - T) / 0.3 + 0.5, 0.0), 1.0);
            const double dT = (x.troom - T) * (1.0 / tau + k_ac * x.ac) - k_fan * pow(u, a) * (1 - x.rh) +
                              q_heater * x.heater * heat + q_light * x.light + b;  // °C per minute
            T += dT / 60.0;
        }
        fprintf(out, "%zu,%.4f,%.4f,%u,%d,%.2f\n", m, T, reading, duty, static_cast<int>(pi.state()), pi.integral());
    }
    fclose(out);
    return 0;
}
