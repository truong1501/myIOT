#pragma once
#include <pgmspace.h>

// Local setup/control page served by the ESP32 (works without the Pi).
static const char kIndexHtml[] PROGMEM = R"HTML(<!doctype html>
<html lang="vi"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AquaNode</title>
<style>
:root{--bg:#f4f6f8;--card:#fff;--fg:#1d2329;--mut:#66717c;--line:#dde3e8;--acc:#0b7a75;--bad:#c0392b;--ok:#1e8e3e}
@media(prefers-color-scheme:dark){:root{--bg:#12161a;--card:#1b2026;--fg:#e6eaee;--mut:#94a0ab;--line:#2c333b;--acc:#3cc4bd;--bad:#ff6b5b;--ok:#4cd07d}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.45 system-ui,sans-serif}
main{max-width:860px;margin:0 auto;padding:16px}h1{font-size:20px;margin:4px 0 2px}h2{font-size:16px;margin:0 0 10px}
.mut{color:var(--mut);font-size:13px}section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:14px;margin:12px 0}
.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}.grid>div{display:flex;flex-direction:column;justify-content:flex-end}
.tile{border:1px solid var(--line);border-radius:8px;padding:8px 10px}.tile b{display:block;font-size:20px;font-variant-numeric:tabular-nums}
label{display:block;font-size:13px;color:var(--mut);margin-top:8px}input,select{width:100%;padding:7px;border:1px solid var(--line);border-radius:6px;background:var(--bg);color:var(--fg);font:inherit}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:6px 0}.row>*{flex:1 1 120px}
button{padding:8px 12px;border:0;border-radius:6px;background:var(--acc);color:#fff;font:inherit;cursor:pointer}
button.sec{background:transparent;color:var(--acc);border:1px solid var(--acc)}button.stop{background:var(--bad)}
.nets{display:grid;gap:6px;margin-top:10px}.net{display:flex;align-items:center;gap:10px;width:100%;text-align:left;background:var(--bg);color:var(--fg);border:1px solid var(--line);padding:8px 10px}.net:hover{border-color:var(--acc)}.net .nm{flex:1;font-weight:600;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.bars{display:inline-flex;align-items:flex-end;gap:2px;height:14px}.bars i{width:4px;background:var(--line);border-radius:1px}.bars i.on{background:var(--acc)}.bad{color:var(--bad);font-weight:600}.ok{color:var(--ok);font-weight:600}#msg{min-height:20px}
.big{font-size:18px;font-weight:600;margin:4px 0 8px}.sp{display:flex;gap:8px;align-items:center}.sp input{font-size:24px;text-align:center;max-width:120px}.sp button{font-size:22px;width:48px}
.opts{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px;margin:8px 0}.opt{text-align:left;background:var(--bg);color:var(--fg);border:2px solid var(--line);padding:10px}.opt b{display:block;font-size:15px}.opt.on{border-color:var(--acc)}
details{margin-top:10px}summary{cursor:pointer;color:var(--acc);font-weight:600}.warn{color:var(--bad);font-size:13px}
</style></head><body><main>
<h1>AquaNode</h1><div class="mut" id="net">…</div>
<section><h2>Trạng thái</h2><div class="grid">
<div class="tile">Nhiệt độ nước<b id="t">–</b></div>
<div class="tile">Khoảng cách mặt nước<b id="d">–</b><span class="mut" id="dr"></span></div>
<div class="tile">Dưới mức đầy<b id="bf">–</b></div>
<div class="tile">Đầu dò tràn<b id="lv">–</b><span id="of"></span></div>
<div class="tile">Quạt<b id="fan">–</b><span class="mut" id="fm"></span></div>
<div class="tile">Bơm vào / ra<b id="pp">–</b></div>
<div class="tile">Thay nước<b id="wc">–</b><span class="mut" id="wcr"></span></div>
<div class="tile">Firmware<b id="fwv">–</b><span class="mut" id="ota"></span></div>
</div></section>
<section><h2>Nhiệt độ nước</h2>
<div class="big" id="fstat">…</div>
<label>Giữ nước ở (°C)</label><div class="sp"><button type="button" onclick="stepSp(-0.5)">−</button><input id="m_sp" type="number" step="0.5" min="22" max="32"><button type="button" onclick="stepSp(0.5)">+</button></div>
<label>Tốc độ hạ nhiệt khi nước nóng hơn mức đặt</label><div class="opts">
<button type="button" class="opt" data-r="0.25" onclick="pickRate(this)"><b>Rất êm · 0,25 °C / 30 phút</b><span class="mut">Cá nhạy cảm, tép, cá đĩa, bể nhỏ dưới 30 L</span></button>
<button type="button" class="opt" data-r="0.5" onclick="pickRate(this)"><b>Êm · 0,5 °C / 30 phút (khuyên dùng)</b><span class="mut">Đa số bể cá nhiệt đới, bể cộng đồng</span></button>
<button type="button" class="opt" data-r="1" onclick="pickRate(this)"><b>Nhanh · 1 °C / 30 phút</b><span class="mut">Chỉ khi chưa có cá, hoặc cá khoẻ trong ngày quá nóng</span></button>
</div><div class="warn" id="m_rwarn"></div>
<label>Sưởi đang đặt ở (°C, không bắt buộc)</label><input id="m_heater" type="number" step="0.5" min="0" max="40" placeholder="để trống nếu không có sưởi">
<div class="warn" id="m_hwarn"></div>
<div class="row"><button onclick="saveSp()">Áp dụng · giữ nhiệt độ này</button></div>
<div class="mut">Quạt tự tính tốc độ. Quạt làm mát bằng bay hơi, thường chỉ hạ được 2–4 °C dưới nhiệt độ phòng.</div>
<details><summary>Cài đặt ban đầu</summary>
<div class="mut">Tìm mức quạt thấp nhất còn quay: bấm Bắt đầu, quạt tăng dần từ 10 %; khi thấy quạt quay thì bấm "Quạt đã quay".</div>
<div class="row"><button type="button" onclick="ftest('start')">Bắt đầu kiểm tra quạt</button><button type="button" onclick="ftest('spinning')">Quạt đã quay</button><button type="button" class="sec" onclick="ftest('cancel')">Huỷ</button></div>
<div class="mut" id="ftst"></div></details>
<details><summary>Nâng cao (không cần chỉnh)</summary><div class="grid">
<div><label>Kp vòng tốc độ (%/(°C/giờ))</label><input id="s_fan_kp" type="number" step="1"></div>
<div><label>Thời gian tích phân (giây)</label><input id="s_fan_ti_s" type="number"></div>
<div><label>Hạ cánh (°C/giờ mỗi °C lệch)</label><input id="s_fan_k_outer" type="number" step="0.5"></div>
<div><label>Vùng chết ±°C</label><input id="s_fan_db_c" type="number" step="0.05"></div>
<div><label>Trễ bật/tắt ±°C</label><input id="s_fan_hyst_c" type="number" step="0.05"></div>
<div><label>Quạt tối đa %</label><input id="s_fan_max_duty" type="number" min="0" max="100"></div>
<div><label>Đổi tốc độ tối đa %/phút</label><input id="s_fan_slew" type="number" min="1"></div>
<div><label>Nghỉ tối thiểu (giây)</label><input id="s_fan_min_off_s" type="number"></div>
<div><label>Chờ trước khi tắt (giây)</label><input id="s_fan_off_delay_s" type="number"></div>
</div><div class="row"><button onclick="saveS()">Lưu nâng cao</button></div></details>
</section>
<section><h2>Điều khiển tay</h2>
<div class="row"><span>Bơm vào %</span><input id="pin" type="number" min="0" max="100" value="0"><button onclick="ctl('pump_in',v('pin'))">Đặt</button></div>
<div class="row"><span>Bơm ra %</span><input id="pout" type="number" min="0" max="100" value="0"><button onclick="ctl('pump_out',v('pout'))">Đặt</button></div>
<div class="row"><button class="stop" onclick="post('/api/water_change',{action:'stop'})">DỪNG TẤT CẢ BƠM</button></div>
</section>
<section><h2>Thay nước (cm mực nước)</h2>
<div class="row"><div><label>Bơm ra (cm)</label><input id="dcm" type="number" step="0.5" min="0" value="3"></div>
<div><label>Bơm vào (cm)</label><input id="fcm" type="number" step="0.5" min="0" value="3"></div></div>
<div class="row"><button onclick="post('/api/water_change',{action:'change',drain_cm:+v('dcm'),fill_cm:+v('fcm')})">Thay nước</button>
<button class="sec" onclick="post('/api/water_change',{action:'drain',cm:+v('dcm')})">Chỉ bơm ra</button>
<button class="sec" onclick="post('/api/water_change',{action:'fill',cm:+v('fcm')})">Chỉ bơm vào</button></div>
<div class="mut">Bơm vào không vượt quá mức đầy và dừng ngay khi đầu dò báo tràn. Bơm bật tay (ở đây, Home Assistant hay Jarvis) tự tắt sau thời gian đặt ở mục Cài đặt (mặc định 30 giây).</div>
</section>
<section><h2>Cài đặt hồ</h2><div class="grid">
<div><label>Khoảng cách khi đầy cm</label><input id="s_full_distance_cm" type="number" step="0.1"></div>
<div><label>Ngưỡng tràn (mV)</label><input id="s_overflow_mv" type="number"></div>
<div><label>Tối đa mỗi pha (giây)</label><input id="s_max_phase_s" type="number"></div>
<div><label>Công suất bơm vào %</label><input id="s_fill_duty" type="number" placeholder="mặc định 40"></div>
<div><label>Công suất bơm ra %</label><input id="s_drain_duty" type="number" placeholder="mặc định 40"></div>
<div><label>Bơm tay tự tắt sau (giây)</label><input id="s_manual_max_s" type="number" min="5" max="600" placeholder="mặc định 30"></div>
<div><label>Chế độ quạt</label><select id="s_fan_mode"><option value="auto">Tự động</option><option value="fixed">Cố định</option><option value="setpoint">Giữ nhiệt độ</option></select></div>
<div><label>Quạt cố định %</label><input id="s_fan_fixed_duty" type="number" min="0" max="100" placeholder="100 = không rít" title="Dùng khi chế độ quạt là Cố định; 100 % không có tiếng rít PWM"></div>
<div><label>Quạt bật từ (°C)</label><input id="s_fan_on_c" type="number" step="0.1"></div>
<div><label>Quạt 100% tại (°C)</label><input id="s_fan_full_c" type="number" step="0.1"></div>
<div><label>Duty quạt tối thiểu %</label><input id="s_fan_min_duty" type="number"></div>
<div><label>Chu kỳ gửi MQTT (giây)</label><input id="s_publish_period_s" type="number"></div>
</div><div class="row"><button onclick="saveS()">Lưu cài đặt</button>
<button class="sec" onclick="post('/api/settings',{full_distance_cm:'current'},1)">Lấy khoảng cách hiện tại làm mức đầy</button></div></section>
<section><h2>Mạng</h2><div class="grid">
<div><label>WiFi SSID</label><input id="n_wifi_ssid" list="ssids"><datalist id="ssids"></datalist></div>
<div><label>Mật khẩu WiFi</label><input id="n_wifi_pass" type="password" placeholder="để trống = giữ"></div>
<div><label>MQTT broker (IPv4)</label><input id="n_mqtt_host"></div>
<div><label>MQTT port</label><input id="n_mqtt_port" type="number"></div>
<div><label>MQTT user</label><input id="n_mqtt_user"></div>
<div><label>MQTT password</label><input id="n_mqtt_pass" type="password" placeholder="để trống = giữ"></div>
<div><label>Tank ID</label><input id="n_tank_id"></div>
</div><div class="row"><button class="sec" onclick="scan()">Quét WiFi</button><button onclick="saveN()">Lưu &amp; khởi động lại</button></div><div class="nets" id="nets"></div><div class="mut">ESP32 chỉ thấy mạng 2,4 GHz; mạng 5 GHz không hiện.</div></section>
<section><h2>Tài khoản đăng nhập web</h2><div id="a_factory" class="bad" hidden>Đang dùng tài khoản mặc định admin / admin. Nên đổi để người khác trong mạng không vào được.</div><div class="grid">
<div><label>Tên đăng nhập</label><input id="a_user" autocomplete="username" placeholder="không dấu, không có dấu :"></div>
<div><label>Mật khẩu mới</label><input id="a_pass" type="password" autocomplete="new-password" placeholder="ít nhất 4 ký tự, để trống = giữ"></div>
<div><label>Nhập lại mật khẩu mới</label><input id="a_pass2" type="password" autocomplete="new-password"></div>
</div><div class="row"><button onclick="saveA()">Lưu tài khoản</button></div><div class="mut">Đổi xong, trình duyệt sẽ hỏi đăng nhập lại bằng tài khoản mới. Điểm phát cài đặt AquaNode-XXXX không có mật khẩu WiFi; trang cài đặt vẫn hỏi đăng nhập.</div></section>
<div id="msg"></div>
<div class="mut">Giữ nút BOOT 5 giây để xoá toàn bộ cấu hình, tài khoản về admin / admin.</div></main><script>
const $=id=>document.getElementById(id),v=id=>$(id).value;let loaded=false;
function say(t,bad){const m=$('msg');m.textContent=t;m.className=bad?'bad':'ok'}
async function post(url,body,reload){try{const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||r.status);say('OK'+(j.restart?' – đang khởi động lại…':''));if(reload)loaded=false;refresh()}catch(e){say('Lỗi: '+e.message,1)}}
function ctl(name,value){post('/api/control',{name,value:String(value)})}
let rate=0.5;function pickRate(b){rate=+b.dataset.r;document.querySelectorAll('.opt').forEach(o=>o.classList.toggle('on',+o.dataset.r==rate));$('m_rwarn').textContent=rate>0.75?'Nhanh hơn khuyến cáo khoảng 1 °C/giờ: chỉ dùng khi chưa thả cá, hoặc cá khoẻ trong ngày quá nóng.':'';hw()}
function stepSp(d){const e=$('m_sp');let x=Math.round(((+e.value||28.5)+d)*2)/2;e.value=Math.min(32,Math.max(22,x));hw()}
function hw(){const sp=+v('m_sp'),h=+v('m_heater');$('m_hwarn').textContent=h>0&&sp<h+1?'Nên đặt cao hơn mức sưởi ít nhất 1 °C, nếu không quạt và sưởi sẽ chạy chống nhau.':''}
function saveSp(){const sp=+v('m_sp');if(!(sp>=22&&sp<=32))return say('Nhiệt độ phải từ 22 đến 32 °C',1);post('/api/settings',{fan_mode:'setpoint',fan_sp_c:sp,fan_cool_rate_c_per_30min:rate,fan_heater_c:+v('m_heater')||0},1)}
function ftest(a){post('/api/control',{name:'fan_test',value:a},a=='spinning')}
function fsay(s,st){if(s.fan_status=='test')return '🔧 Đang kiểm tra quạt: '+s.fan_test_duty+' %';if(s.fan_mode!='setpoint')return 'Quạt đang ở chế độ '+(s.fan_mode=='auto'?'tự động theo đường cong':'cố định')+'. Bấm Áp dụng để chuyển sang giữ nhiệt độ.';const sp=Number(s.fan_setpoint_c).toFixed(1);switch(s.fan_status){case 'holding':return '✅ Đang giữ ổn định ở '+sp+' °C';case 'approaching':return '❄️ Đang làm mát từ từ về '+sp+' °C'+(s.fan_eta_min!=null?', còn khoảng '+s.fan_eta_min+' phút':'');case 'cannot_reach':return '⚠️ Phòng quá nóng: quạt chạy hết sức nhưng nước chưa xuống được '+sp+' °C';case 'sensor_fail':return '⚠️ Mất cảm biến nhiệt độ, quạt đang tăng dần về mức an toàn';default:return '💤 Nước mát hơn mức đặt ('+sp+' °C), quạt nghỉ'}}
const OTA={DOWNLOADING:'Đang tải',DOWNLOADED:'Đã tải, đang kiểm tra',VERIFIED:'Chữ ký hợp lệ',UPDATING:'Đang cập nhật / tự kiểm tra',UPDATED:'Đã cập nhật',FAILED:'Lỗi'};
function otasay(j){const o=j.ota||{},t=j.fw?j.fw.current_fw_title:'';if(!o.fw_state||o.fw_state=='IDLE')return t;return 'OTA '+o.fw_version+': '+(OTA[o.fw_state]||o.fw_state)+(o.fw_state=='DOWNLOADING'?' '+o.fw_progress+' %':'')+(o.fw_error?' ('+o.fw_error+')':'')}
function f(x,u,d=1){return x==null?'–':Number(x).toFixed(d)+' '+u}
function saveS(){const b={};document.querySelectorAll('[id^=s_]').forEach(e=>{if(e.value!=='')b[e.id.slice(2)]=e.tagName=='SELECT'?e.value:+e.value});post('/api/settings',b,1)}
function saveN(){const b={};document.querySelectorAll('[id^=n_]').forEach(e=>{b[e.id.slice(2)]=e.id=='n_mqtt_port'?+e.value:e.value});post('/api/network',b)}
function saveA(){const u=v('a_user').trim(),p=v('a_pass');if(!u||/[\s:]/.test(u))return say('Tên đăng nhập không được trống, không có dấu cách hay dấu :',1);if(p&&p.length<4)return say('Mật khẩu cần ít nhất 4 ký tự',1);if(p!==v('a_pass2'))return say('Hai ô mật khẩu chưa giống nhau',1);
post('/api/account',{admin_user:u,admin_pass:p},1).then(()=>{$('a_pass').value=$('a_pass2').value=''})}
function sig(r){return r>=-55?[4,'Rất mạnh']:r>=-67?[3,'Tốt']:r>=-75?[2,'Trung bình']:[1,'Yếu']}
function pick(s){$('n_wifi_ssid').value=s;$('n_wifi_pass').focus();say('Đã chọn '+s+', nhập mật khẩu rồi bấm Lưu')}
async function scan(){say('Đang quét… (vài giây)');let l;try{l=await (await fetch('/api/scan')).json()}catch(e){return say('Quét thất bại',1)}
const best={};l.forEach(n=>{if(n.ssid&&(!best[n.ssid]||n.rssi>best[n.ssid].rssi))best[n.ssid]=n});
const nets=Object.values(best).sort((a,b)=>b.rssi-a.rssi),d=$('ssids'),box=$('nets');d.textContent='';box.textContent='';
nets.forEach(n=>{const o=document.createElement('option');o.value=n.ssid;d.appendChild(o);const [lv,word]=sig(n.rssi);
const b=document.createElement('button');b.type='button';b.className='net';b.onclick=()=>pick(n.ssid);
const bars=document.createElement('span');bars.className='bars';for(let i=1;i<=4;i++){const x=document.createElement('i');x.style.height=(i*3+2)+'px';if(i<=lv)x.className='on';bars.appendChild(x)}
const nm=document.createElement('span');nm.className='nm';nm.textContent=(n.lock?'🔒 ':'')+n.ssid;
const info=document.createElement('span');info.className='mut';info.textContent=word+' · '+n.rssi+' dBm · kênh '+n.ch;
b.append(bars,nm,info);box.appendChild(b)});
say(nets.length?'Tìm thấy '+nets.length+' mạng 2,4 GHz, bấm để chọn':'Không thấy mạng nào',!nets.length)}
async function refresh(){try{const j=await (await fetch('/api/status')).json(),s=j.state;
$('net').textContent='ID '+j.device_id+' · WiFi '+(j.wifi.connected?j.wifi.ip+' ('+j.wifi.rssi+' dBm)':'chưa kết nối')+(j.wifi.ap?' · AP '+j.wifi.ap_ssid:'')+' · MQTT '+j.mqtt;
$('t').textContent=s.water_temperature_c==null?(s.temperature_error||'–'):f(s.water_temperature_c,'°C',2);
$('d').textContent=f(s.distance_cm,'cm');$('dr').textContent=s.distance_raw_cm==null?'':'raw '+f(s.distance_raw_cm,'cm');
$('bf').textContent=j.settings.full_distance_cm>0?f(s.below_full_cm,'cm'):'chưa đặt mức đầy';
$('lv').textContent=s.level_mv+' mV';$('of').textContent=s.overflow?'TRÀN':'bình thường';$('of').className=s.overflow?'bad':'ok';
$('fan').textContent=s.fan+' %';$('fm').textContent=s.fan_mode=='auto'?'tự động theo nhiệt độ':s.fan_mode=='setpoint'?('giữ '+s.fan_setpoint_c+' °C · '+s.fan_state+(s.fan_error_c!=null?' · lệch '+f(s.fan_error_c,'°C',2):'')+(s.cool_rate_c_per_h!=null?' · '+f(s.cool_rate_c_per_h,'°C/h',2):'')):'cố định';
$('pp').textContent=s.pump_in+' / '+s.pump_out+' %';$('wc').textContent=s.wc.phase+(s.wc.target_cm!=null?' → '+f(s.wc.target_cm,'cm'):'');$('wcr').textContent=s.wc.result;
$('fwv').textContent=j.fw?j.fw.current_fw_version:'–';$('ota').textContent=otasay(j);
$('fstat').textContent=fsay(s);$('ftst').textContent=s.fan_status=='test'?'Quạt đang chạy '+s.fan_test_duty+' %. Thấy quạt quay thì bấm "Quạt đã quay".':'Mức quạt tối thiểu hiện tại: '+j.settings.fan_min_duty+' %';
if(!loaded){loaded=true;for(const k in j.settings){const e=$('s_'+k);if(e)e.value=j.settings[k]}$('m_sp').value=j.settings.fan_sp_c;$('m_heater').value=j.settings.fan_heater_c||'';const b=document.querySelector('.opt[data-r="'+(+j.settings.fan_cool_rate_c_per_30min)+'"]');if(b)pickRate(b);else{rate=+j.settings.fan_cool_rate_c_per_30min}hw();for(const k in j.network){const e=$('n_'+k);if(e)e.value=j.network[k]}if(j.account)$('a_user').value=j.account.user}
if(j.account)$('a_factory').hidden=!j.account.factory;
}catch(e){$('net').textContent='Mất kết nối tới board'}}
refresh();setInterval(refresh,2000);
</script></body></html>)HTML";
