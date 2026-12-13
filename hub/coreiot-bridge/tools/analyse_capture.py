"""Summarise a capture_mqtt.py log: message period, sequence gaps, delay jitter, sensor noise. Read-only."""
import json, sys, statistics as st, numpy as np
rows=[json.loads(l) for l in open(sys.argv[1],encoding='utf-8')]
live=[r for r in rows if not r['retain']]
node='aquanode_a02b18ebd724'
def sel(sub): return [r for r in live if r['topic'].endswith(sub)]
state=sel(f'nodes/{node}/state'); dist=sel(f'telemetry/distance/{node}'); wt=sel(f'telemetry/water_temperature/{node}')
room=[r for r in live if r['topic'].endswith('room_environment')]
t0=live[0]['t']; t1=live[-1]['t']; dur=t1-t0
print('capture %.1f min, live msgs %d (state %d, distance %d, water %d, room %d)'%(dur/60,len(live),len(state),len(dist),len(wt),len(room)))
for name,m in (('distance',dist),('water',wt)):
    # seq counts sensor readings, not publishes, so a jump is not a lost message; loss shows as a gap in the period
    iv=np.diff([r['t'] for r in m]); step=np.diff([r['seq'] for r in m]); per=np.median(iv)
    print(f'{name}: received {len(m)}, period median {per:.2f} s p95 {np.percentile(iv,95):.2f} max {iv.max():.2f}, '
          f'missing (gap > 1.5 periods) {int((iv > 1.5*per).sum())}; seq step per message median {np.median(step):.0f}')
iv=np.diff([r['t'] for r in state]); per=[r for r in state]
print(f'state: {len(state)} msgs, interval median {np.median(iv):.2f} s, p5 {np.percentile(iv,5):.2f} p95 {np.percentile(iv,95):.2f} max {iv.max():.2f}; gaps >10.5 s: {(iv>10.5).sum()}')
up=[r['uptime_s'] for r in state]; print('uptime from',up[0],'to',up[-1],'resets',sum(1 for a,b in zip(up,up[1:]) if b<a))
# one-way delay jitter: Pi receive time minus node clock (uptime_ms) for telemetry, relative to its minimum
for name,m in (('distance',dist),('water',wt)):
    off=np.array([r['t']-r['uptime_ms']/1000 for r in m]); d=(off-off.min())*1000
    # remove linear clock drift between ESP32 and Pi
    k=np.polyfit([r['t'] for r in m],off,1); dd=(off-np.polyval(k,[r['t'] for r in m])); dd=(dd-dd.min())*1000
    print(f'{name}: delay variation above the fastest message: median {np.median(dd):.1f} ms p95 {np.percentile(dd,95):.1f} max {dd.max():.1f} (clock drift {k[0]*1e6:.0f} ppm)')
T=np.array([r['water_temperature_c'] for r in wt]); D=np.array([r['raw_cm'] for r in dist if r.get('raw_cm') is not None]); M=np.array([r['median_cm'] for r in dist if r.get('median_cm') is not None])
tt=np.array([r['t'] for r in wt]); k=np.polyfit(tt-tt[0],T,1)
print(f'DS18B20: n {len(T)}, mean {T.mean():.4f}, std {T.std():.4f} °C, detrended std {np.std(T-np.polyval(k,tt-tt[0])):.4f}, trend {k[0]*3600:.3f} °C/h, distinct {sorted(set(T))}')
print(f'HY-SRF05 raw: n {len(D)}, mean {D.mean():.3f} cm, std {D.std():.3f}, min {D.min():.2f} max {D.max():.2f}; median-filtered std {M.std():.3f}')
fan=[r.get('fan') for r in state]; print('fan duty values', sorted(set(fan)), 'status', sorted(set(r.get('fan_status') for r in state)))
lv=[r.get('level_mv') for r in state if r.get('level_mv') is not None]; print('level_mv mean %.0f std %.1f min %d max %d'%(np.mean(lv),np.std(lv),min(lv),max(lv)))
print('state payload bytes', int(np.mean([r['len'] for r in state])), 'distance', int(np.mean([r['len'] for r in dist])), 'water', int(np.mean([r['len'] for r in wt])))
print('rate', len(live)/dur*60, 'msgs/min')
json.dump({'state_t':[r['t'] for r in state],'state_up':up},open(sys.argv[1]+'.state.json','w'))
