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
.banner{position:sticky;top:0;z-index:9;background:#fff4e5;color:#7a4100;border:1px solid #f0b46a;border-radius:8px;padding:10px 12px;margin:8px 0;font-weight:600;display:flex;gap:8px;align-items:center}.banner span{flex:1}.banner button{flex:0 0 auto;padding:4px 10px}
.banner.ok{background:#e7f6ec;color:#14632f;border-color:#8fd3a7}.banner.bad{background:#fdecea;color:#8a1f15;border-color:#f1a39b}
button:disabled{opacity:.6;cursor:wait}.pst{flex:0 0 auto!important;font-size:13px;color:var(--mut)}.pst.on{color:var(--ok);font-weight:600}
details{margin-top:10px}summary{cursor:pointer;color:var(--acc);font-weight:600}.warn{color:var(--bad);font-size:13px}
</style></head><body><main>
<h1>AquaNode</h1><div class="mut" id="net">…</div>
<div class="banner" id="banner" hidden><span id="btxt"></span><button type="button" onclick="$('banner').hidden=true">Đã xem</button></div>
<section><h2>Trạng thái</h2><div class="grid">
<div class="tile">Nhiệt độ nước<b id="t">–</b></div>
<div class="tile">Khoảng cách mặt nước<b id="d">–</b><span class="mut" id="dr"></span></div>
<div class="tile">Dưới mức đầy<b id="bf">–</b></div>
<div class="tile">Đầu dò tràn<b id="lv">–</b><span id="of"></span></div>
<div class="tile">Quạt<b id="fan">–</b><span class="mut" id="fm"></span></div>
<div class="tile">Bơm vào / ra<b id="pp">–</b></div>
<div class="tile">Thay nước<b id="wc">–</b><span class="mut" id="wcr"></span></div>
<div class="tile">Lần dừng bơm gần nhất<b id="ps">–</b><span class="mut" id="psr"></span></div>
<div class="tile">Firmware<b id="fwv">–</b><span class="mut" id="ota"></span></div>
</div></section>
<section><h2>Quạt</h2>
<div class="big" id="fstat">…</div>
<div class="opts"><button type="button" class="opt" data-m="setpoint" onclick="showMode('setpoint')"><b>Tự động</b><span class="mut">Giữ nước ở nhiệt độ đặt, quạt tự tính tốc độ</span></button>
<button type="button" class="opt" data-m="fixed" onclick="showMode('fixed')"><b>Cố định</b><span class="mut">Quạt chạy một mức cố định</span></button></div>
<div id="pane_fixed" hidden><label>Mức quạt (%)</label><input id="m_fixed" type="number" min="0" max="100" step="5">
<div class="row"><button onclick="saveFixed()">Áp dụng · chạy cố định</button></div><div class="mut">100 % không có tiếng rít PWM; 0 % là tắt quạt.</div></div>
<div id="pane_setpoint" hidden><label>Giữ nước ở (°C)</label><div class="sp"><button type="button" onclick="stepSp(-0.5)">−</button><input id="m_sp" type="number" step="0.5" min="22" max="32"><button type="button" onclick="stepSp(0.5)">+</button></div>
<label>Tốc độ hạ nhiệt khi nước nóng hơn mức đặt</label><div class="opts">
<button type="button" class="opt" data-r="0.25" onclick="pickRate(this)"><b>Rất êm · 0,25 °C / 30 phút</b><span class="mut">Cá nhạy cảm, tép, cá đĩa, bể nhỏ dưới 30 L</span></button>
<button type="button" class="opt" data-r="0.5" onclick="pickRate(this)"><b>Êm · 0,5 °C / 30 phút (khuyên dùng)</b><span class="mut">Đa số bể cá nhiệt đới, bể cộng đồng</span></button>
<button type="button" class="opt" data-r="1" onclick="pickRate(this)"><b>Nhanh · 1 °C / 30 phút</b><span class="mut">Chỉ khi chưa có cá, hoặc cá khoẻ trong ngày quá nóng</span></button>
</div><div class="warn" id="m_rwarn"></div>
<label>Sưởi đang đặt ở (°C, không bắt buộc)</label><input id="m_heater" type="number" step="0.5" min="0" max="40" placeholder="để trống nếu không có sưởi">
<div class="warn" id="m_hwarn"></div>
<div class="row"><button onclick="saveSp()">Áp dụng · tự động giữ nhiệt độ này</button></div>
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
<div><label>Quạt tối thiểu %</label><input id="s_fan_min_duty" type="number" min="0" max="100"></div>
</div><div class="row"><button onclick="saveS(this)">Lưu nâng cao</button></div></details></div>
</section>
<section><h2>Điều khiển tay</h2>
<div class="row"><span>Bơm vào %</span><input id="pin" type="number" min="0" max="100" value="0"><button onclick="ctl('pump_in',v('pin'))">Đặt</button><span class="pst" id="pin_st">–</span></div>
<div class="row"><span>Bơm ra %</span><input id="pout" type="number" min="0" max="100" value="0"><button onclick="ctl('pump_out',v('pout'))">Đặt</button><span class="pst" id="pout_st">–</span></div>
<div class="mut">Nhập mức % (ví dụ 40) rồi bấm Đặt để bật; nhập 0 rồi bấm Đặt để tắt.</div>
<div class="row"><button class="stop" onclick="post('/api/water_change',{action:'stop'},0,'Đã dừng tất cả bơm')">DỪNG TẤT CẢ BƠM</button></div>
</section>
<section><h2>Thay nước (cm mực nước)</h2>
<div class="row"><div><label>Bơm ra (cm)</label><input id="dcm" type="number" step="0.5" min="0" value="3"></div>
<div><label>Bơm vào (cm)</label><input id="fcm" type="number" step="0.5" min="0" value="3"></div></div>
<div class="row"><button onclick="wcGo('change')">Thay nước</button>
<button class="sec" onclick="wcGo('drain')">Chỉ bơm ra</button>
<button class="sec" onclick="wcGo('fill')">Chỉ bơm vào</button></div>
<div class="mut">Bơm vào không vượt quá mức đầy và dừng ngay khi đầu dò báo tràn. Mỗi pha tự dừng nếu chạy quá "Giới hạn mỗi pha thay nước" (mặc định 15 phút) mà chưa đạt mức. Bơm bật tay (ở đây, Home Assistant hay Jarvis) có giới hạn riêng: "Bơm tay tự tắt sau" (mặc định 30 giây).</div>
</section>
<section><h2>Giữ mức nước tự động</h2>
<div class="row"><span>Trạng thái</span><b id="hst">–</b></div><div class="mut" id="hinfo"></div>
<div class="row"><div><label>Bơm bù khi hụt (cm)</label><input id="h_drop" type="number" step="0.5" min="0.5" max="10" value="1"></div></div>
<div class="row"><button onclick="holdOn()">Bật, giữ mức hiện tại</button><button class="sec" onclick="holdDrop()">Lưu mức hụt</button><button class="sec" onclick="post('/api/settings',{hold_enabled:false},1,'Đã tắt giữ mức nước')">Tắt</button></div>
<div class="mut">Khi bật, board lấy mực nước lúc đó làm mức cần giữ. Nước hụt quá số cm ở trên liên tục 30 giây thì bơm vào (từ bể chứa) tới lại mức đó, không vượt mức đầy. Hai lần bơm bù cách nhau ít nhất 10 phút. Board tự ngừng giữ mức và báo lỗi nếu bơm quá "Giới hạn mỗi pha" mà chưa đủ (bể chứa hết nước?), mất cảm biến, đầu dò báo tràn, hoặc nước hụt hơn 10 cm; bấm Bật lại để chạy tiếp. Đang bật mà dùng "Chỉ bơm ra" thì board sẽ bơm bù lại.</div></section>
<section><h2>Cài đặt hồ</h2><div class="grid">
<div><label>Khoảng cách khi đầy cm</label><input id="s_full_distance_cm" type="number" step="0.1"></div>
<div><label>Ngưỡng tràn (mV)</label><input id="s_overflow_mv" type="number"></div>
<div><label>Giới hạn mỗi pha thay nước (giây)</label><input id="s_max_phase_s" type="number" min="10" max="3600" placeholder="mặc định 900 = 15 phút" title="Mỗi pha bơm ra/bơm vào tự dừng nếu chạy quá thời gian này mà chưa đạt mức"></div>
<div><label>Công suất bơm vào %</label><input id="s_fill_duty" type="number" placeholder="mặc định 40"></div>
<div><label>Công suất bơm ra %</label><input id="s_drain_duty" type="number" placeholder="mặc định 40"></div>
<div><label>Bơm tay tự tắt sau (giây)</label><input id="s_manual_max_s" type="number" min="5" max="600" placeholder="mặc định 30" title="Chỉ áp dụng cho bơm bật tay, không áp dụng khi thay nước"></div>
<div><label>Chu kỳ gửi MQTT (giây)</label><input id="s_publish_period_s" type="number"></div>
</div><div class="row"><button onclick="saveS(this)">Lưu cài đặt</button>
<button class="sec" onclick="post('/api/settings',{full_distance_cm:'current'},1,'Đã lấy khoảng cách hiện tại làm mức đầy')">Lấy khoảng cách hiện tại làm mức đầy</button></div></section>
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
<div class="mut">Giữ nút BOOT 5 giây để xoá toàn bộ cấu hình, tài khoản về admin / admin.</div></main><script>
const $=id=>document.getElementById(id),v=id=>$(id).value;let loaded=false;
// Every button reports back at the top: sending, done (green), refused with the reason (red), no answer (orange).
let bTimer=0;function note(t,kind){clearTimeout(bTimer);$('btxt').textContent=t;$('banner').className='banner'+(kind?' '+kind:'');$('banner').hidden=false;if(kind=='ok')bTimer=setTimeout(()=>{$('banner').hidden=true},8000)}
function say(t,bad){note(t,bad?'bad':'ok')}
const ERR={OVERFLOW:'đầu dò đang báo tràn',OTA_IN_PROGRESS:'board đang cập nhật firmware',FULL_LEVEL_NOT_SET:'chưa đặt mức đầy (mục Cài đặt hồ)',BAD_AMOUNT:'số cm không hợp lệ',DISTANCE_INVALID:'cảm biến khoảng cách chưa đọc được',BAD_VALUE:'giá trị không hợp lệ',OUT_OF_RANGE:'giá trị ngoài giới hạn',INVALID_SETTINGS:'cài đặt ngoài giới hạn cho phép',NVS_WRITE_FAILED:'không ghi được bộ nhớ board',BUSY:'board đang bận, thử lại sau',NOT_RUNNING:'chưa bấm Bắt đầu kiểm tra quạt',BAD_JSON:'dữ liệu gửi bị lỗi',UNKNOWN_ACTION:'lệnh không hợp lệ',UNKNOWN_TARGET:'lệnh không hợp lệ',TINYML_NOT_AVAILABLE:'board này không có TinyML',401:'phiên đăng nhập hết hạn, hãy tải lại trang'};
async function post(url,body,reload,okText){const b=document.activeElement&&document.activeElement.tagName=='BUTTON'?document.activeElement:null,label=b&&b.textContent;
if(b){b.disabled=true;b.textContent='Đang gửi…'}note('Đang gửi lệnh tới board…','');const ac=new AbortController(),to=setTimeout(()=>ac.abort(),5000);
try{const r=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body),signal:ac.signal});
const j=await r.json().catch(()=>({}));if(!r.ok)throw new Error(j.error||r.status);say('✓ '+(okText||'Đã lưu')+(j.restart?' – board đang khởi động lại…':''));if(reload)loaded=false;refresh();return true}
catch(e){if(e.name=='AbortError')note('⚠ Không nhận được phản hồi từ board sau 5 giây. Kiểm tra Wi-Fi rồi thử lại.','');else say('✗ Không thực hiện được: '+(ERR[e.message]||e.message),1);return false}
finally{clearTimeout(to);if(b){b.disabled=false;b.textContent=label}}}
let st={},manualOn={},last={};
// The board caps filling at the full level (water_change.h); say so instead of promising the full amount.
function fillCap(drain,fill){const d=last.distance_cm,full=st.full_distance_cm;if(!(fill>0&&full>0&&d!=null))return '';const room=d+drain-full;
if(room<=0.1)return 'nước đã ở mức đầy nên board không bơm vào thêm (tránh tràn)';if(fill>room+0.1)return 'chỉ bơm vào được khoảng '+room.toFixed(1)+' cm tới mức đầy, không bơm đủ '+fill+' cm để tránh tràn';return ''}
function wcGo(a){const dc=+v('dcm'),fc=+v('fcm'),drain=a=='fill'?0:dc,fill=a=='drain'?0:fc,cap=fillCap(drain,fill);
const body=a=='change'?{action:a,drain_cm:dc,fill_cm:fc}:{action:a,cm:a=='fill'?fc:dc};
const ok={change:'Đã bắt đầu thay nước: bơm ra '+dc+' cm rồi bơm vào '+fc+' cm',drain:'Đã bắt đầu bơm ra '+dc+' cm',fill:'Đã bắt đầu bơm vào '+fc+' cm'}[a];
post('/api/water_change',body,0,ok).then(r=>{if(r&&cap)note('⚠ Board đã nhận lệnh, nhưng '+cap+'.','')})}
function ctl(name,value){const n=name=='pump_in'?'bơm vào':'bơm ra',d=+value;if(!(d>=0&&d<=100)||String(value)==='')return say('✗ Mức bơm phải từ 0 đến 100 %',1);
post('/api/control',{name,value:String(d)},0,d>0?'Đã bật '+n+' '+d+' % (tự tắt sau '+st.manual_max_s+' giây)':'Đã tắt '+n).then(ok=>{if(ok)manualOn[name]=d>0?Date.now():0})}
let rate=0.5;function pickRate(b){rate=+b.dataset.r;document.querySelectorAll('.opt[data-r]').forEach(o=>o.classList.toggle('on',+o.dataset.r==rate));$('m_rwarn').textContent=rate>0.75?'Nhanh hơn khuyến cáo khoảng 1 °C/giờ: chỉ dùng khi chưa thả cá, hoặc cá khoẻ trong ngày quá nóng.':'';hw()}
function stepSp(d){const e=$('m_sp');let x=Math.round(((+e.value||28.5)+d)*2)/2;e.value=Math.min(32,Math.max(22,x));hw()}
function hw(){const sp=+v('m_sp'),h=+v('m_heater');$('m_hwarn').textContent=h>0&&sp<h+1?'Nên đặt cao hơn mức sưởi ít nhất 1 °C, nếu không quạt và sưởi sẽ chạy chống nhau.':''}
function saveSp(){const sp=+v('m_sp');if(!(sp>=22&&sp<=32))return say('Nhiệt độ phải từ 22 đến 32 °C',1);post('/api/settings',{fan_mode:'setpoint',fan_sp_c:sp,fan_cool_rate_c_per_30min:rate,fan_heater_c:+v('m_heater')||0},1,'Quạt chuyển sang Tự động, giữ nước ở '+sp+' °C')}
function showMode(m){document.querySelectorAll('.opt[data-m]').forEach(o=>o.classList.toggle('on',o.dataset.m==m));$('pane_fixed').hidden=m!='fixed';$('pane_setpoint').hidden=m=='fixed'}
function saveFixed(){const d=+v('m_fixed');if(v('m_fixed')===''||!(d>=0&&d<=100))return say('Mức quạt phải từ 0 đến 100 %',1);post('/api/settings',{fan_mode:'fixed',fan_fixed_duty:Math.round(d)},1,'Quạt chuyển sang Cố định '+Math.round(d)+' %')}
function ftest(a){post('/api/control',{name:'fan_test',value:a},a=='spinning',{start:'Bắt đầu kiểm tra quạt: quạt tăng dần từ 10 %',spinning:'Đã lưu mức quạt tối thiểu',cancel:'Đã huỷ kiểm tra quạt'}[a])}
function fsay(s,st){if(s.fan_status=='test')return '🔧 Đang kiểm tra quạt: '+s.fan_test_duty+' %';if(s.fan_mode=='fixed')return '🔒 Quạt chạy cố định '+s.fan+' %';const sp=Number(s.fan_setpoint_c).toFixed(1);switch(s.fan_status){case 'holding':return '✅ Đang giữ ổn định ở '+sp+' °C';case 'approaching':return '❄️ Đang làm mát từ từ về '+sp+' °C'+(s.fan_eta_min!=null?', còn khoảng '+s.fan_eta_min+' phút':'');case 'cannot_reach':return '⚠️ Phòng quá nóng: quạt chạy hết sức nhưng nước chưa xuống được '+sp+' °C';case 'sensor_fail':return '⚠️ Mất cảm biến nhiệt độ, quạt đang tăng dần về mức an toàn';default:return '💤 Nước mát hơn mức đặt ('+sp+' °C), quạt nghỉ'}}
const OTA={DOWNLOADING:'Đang tải',DOWNLOADED:'Đã tải, đang kiểm tra',VERIFIED:'Chữ ký hợp lệ',UPDATING:'Đang cập nhật / tự kiểm tra',UPDATED:'Đã cập nhật',FAILED:'Lỗi'};
function otasay(j){const o=j.ota||{},t=j.fw?j.fw.current_fw_title:'';if(!o.fw_state||o.fw_state=='IDLE')return t;return 'OTA '+o.fw_version+': '+(OTA[o.fw_state]||o.fw_state)+(o.fw_state=='DOWNLOADING'?' '+o.fw_progress+' %':'')+(o.fw_error?' ('+o.fw_error+')':'')}
const STOP={MANUAL_TIMEOUT:'hết thời gian bơm tay',USER_STOP:'đã tắt bằng tay',OVERFLOW:'đầu dò báo tràn',OTA:'đang cập nhật firmware',DONE:'thay nước xong, đã đạt mức',DRAIN_DONE:'bơm ra đủ, chuyển sang bơm vào',FILL_DONE:'đã đạt mức',TIMEOUT:'quá giới hạn mỗi pha mà chưa đạt mức',DISTANCE_LOST:'mất cảm biến khoảng cách',STOPPED:'bấm DỪNG TẤT CẢ BƠM',STOPPED_MANUAL:'bị thay bằng lệnh bơm tay',STOPPED_OTA:'đang cập nhật firmware',HOLD_DONE:'giữ mức: đã bơm bù đủ'};
const HST={off:'đang tắt',watching:'đang theo dõi',low:'nước đang hụt, chờ xác nhận',filling:'đang bơm bù',cooldown:'vừa bơm bù, nghỉ 10 phút',fault:'đã ngừng do lỗi'};
const HF={TIMEOUT:'bơm quá giới hạn mỗi pha mà chưa đủ mức (bể chứa hết nước?)',DISTANCE_LOST:'mất cảm biến khoảng cách',OVERFLOW:'đầu dò báo tràn',DROP_TOO_LARGE:'nước hụt hơn 10 cm (rò rỉ hay cảm biến lỗi?)'};
function hdrop(){const d=+v('h_drop');return d>=0.5&&d<=10?d:(say('Mức hụt phải từ 0,5 đến 10 cm',1),0)}
function holdOn(){const d=hdrop();if(d)post('/api/settings',{hold_enabled:true,hold_target_cm:'current',hold_drop_cm:d},1,'Đã bật giữ mức nước ở mức hiện tại')}
function holdDrop(){const d=hdrop();if(d)post('/api/settings',{hold_drop_cm:d},1,'Đã lưu mức hụt '+d+' cm')}
function hsay(h,st){if(!st.hold_enabled)return '';return 'Giữ ở '+f(st.hold_target_cm,'cm')+' (khoảng cách tới mặt nước), bơm bù khi hụt '+st.hold_drop_cm+' cm'+(h.deficit_cm!=null?' · đang hụt '+f(h.deficit_cm,'cm'):'')+' · đã bơm bù '+h.topups+' lần'+(h.fault?' · lỗi: '+(HF[h.fault]||h.fault):'')}
let lastStop=null;
function stopText(p,st){const who=p.which=='in'?'Bơm vào':'Bơm ra';let r=STOP[p.reason]||p.reason;if(p.reason=='MANUAL_TIMEOUT')r+=' ('+st.manual_max_s+' giây)';if(p.reason=='TIMEOUT')r+=' ('+Math.round(st.max_phase_s/60)+' phút)';return who+' đã dừng: '+r}
function ago(s){return s<60?s+' giây trước':s<3600?Math.round(s/60)+' phút trước':Math.round(s/3600)+' giờ trước'}
function f(x,u,d=1){return x==null?'–':Number(x).toFixed(d)+' '+u}
function saveS(btn){const b={};btn.closest('details,section').querySelectorAll('[id^=s_]').forEach(e=>{if(e.value!=='')b[e.id.slice(2)]=e.tagName=='SELECT'?e.value:+e.value});post('/api/settings',b,1,'Đã lưu cài đặt')}
function saveN(){const b={};document.querySelectorAll('[id^=n_]').forEach(e=>{b[e.id.slice(2)]=e.id=='n_mqtt_port'?+e.value:e.value});post('/api/network',b,0,'Đã lưu mạng')}
function saveA(){const u=v('a_user').trim(),p=v('a_pass');if(!u||/[\s:]/.test(u))return say('Tên đăng nhập không được trống, không có dấu cách hay dấu :',1);if(p&&p.length<4)return say('Mật khẩu cần ít nhất 4 ký tự',1);if(p!==v('a_pass2'))return say('Hai ô mật khẩu chưa giống nhau',1);
post('/api/account',{admin_user:u,admin_pass:p},1,'Đã lưu tài khoản').then(()=>{$('a_pass').value=$('a_pass2').value=''})}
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
async function refresh(){try{const j=await (await fetch('/api/status')).json(),s=j.state;last=s;
$('net').textContent='ID '+j.device_id+' · WiFi '+(j.wifi.connected?j.wifi.ip+' ('+j.wifi.rssi+' dBm)':'chưa kết nối')+(j.wifi.ap?' · AP '+j.wifi.ap_ssid:'')+' · MQTT '+j.mqtt;
$('t').textContent=s.water_temperature_c==null?(s.temperature_error||'–'):f(s.water_temperature_c,'°C',2);
$('d').textContent=f(s.distance_cm,'cm');$('dr').textContent=s.distance_raw_cm==null?'':'raw '+f(s.distance_raw_cm,'cm');
$('bf').textContent=j.settings.full_distance_cm>0?f(s.below_full_cm,'cm'):'chưa đặt mức đầy';
$('lv').textContent=s.level_mv+' mV';$('of').textContent=s.overflow?'TRÀN':'bình thường';$('of').className=s.overflow?'bad':'ok';
$('fan').textContent=s.fan+' %';$('fm').textContent=s.fan_mode=='fixed'?'cố định':('tự động · giữ '+s.fan_setpoint_c+' °C · '+({run:'chạy',off:'nghỉ',kick:'khởi động'}[s.fan_state]||s.fan_state)+(s.fan_error_c!=null?' · lệch '+f(s.fan_error_c,'°C',2):'')+(s.cool_rate_c_per_h!=null?' · '+f(s.cool_rate_c_per_h,'°C/h',2):''));
$('pp').textContent=s.pump_in+' / '+s.pump_out+' %';st=j.settings;
for(const [k,id] of [['pump_in','pin_st'],['pump_out','pout_st']]){const d=s[k],e=$(id);e.className='pst'+(d?' on':'');let t=d?'● đang chạy '+d+' %':'○ đang tắt';if(d&&s.wc.phase=='idle'&&manualOn[k]){const left=Math.max(0,st.manual_max_s-Math.round((Date.now()-manualOn[k])/1000));t+=' · còn '+left+' s'}if(!d)manualOn[k]=0;e.textContent=t}$('wc').textContent=({idle:'không chạy',draining:'đang bơm ra',filling:'đang bơm vào'}[s.wc.phase]||s.wc.phase)+(s.wc.target_cm!=null?' → '+f(s.wc.target_cm,'cm'):'');$('wcr').textContent=s.wc.result=='IDLE'?'':s.wc.result=='DONE'?'lần trước: xong':'lần trước: '+s.wc.result;
const p=s.pump_stop||{};if(p.which){const t=stopText(p,j.settings);$('ps').textContent=p.which=='in'?'Bơm vào':'Bơm ra';$('psr').textContent=t.split(': ')[1]+' · '+ago(Math.max(0,s.uptime_s-p.uptime_s));const key=p.which+p.reason+p.uptime_s;if(lastStop!==null&&key!==lastStop)note('⏹ '+t,'');lastStop=key}else{$('ps').textContent='chưa có';$('psr').textContent='từ lúc khởi động';if(lastStop===null)lastStop=''}
const h=s.hold||{};$('hst').textContent=HST[h.status]||h.status||'–';$('hst').className=h.status=='fault'?'bad':h.status&&h.status!='off'?'ok':'';$('hinfo').textContent=hsay(h,j.settings);
$('fwv').textContent=j.fw?j.fw.current_fw_version:'–';$('ota').textContent=otasay(j);
$('fstat').textContent=fsay(s);$('ftst').textContent=s.fan_status=='test'?'Quạt đang chạy '+s.fan_test_duty+' %. Thấy quạt quay thì bấm "Quạt đã quay".':'Mức quạt tối thiểu hiện tại: '+j.settings.fan_min_duty+' %';
if(!loaded){loaded=true;for(const k in j.settings){const e=$('s_'+k),x=j.settings[k];if(e)e.value=typeof x=='number'?+x.toFixed(2):x}$('m_sp').value=j.settings.fan_sp_c;$('h_drop').value=j.settings.hold_drop_cm;$('m_fixed').value=j.settings.fan_fixed_duty;showMode(j.settings.fan_mode=='fixed'?'fixed':'setpoint');$('m_heater').value=j.settings.fan_heater_c||'';const b=document.querySelector('.opt[data-r="'+(+j.settings.fan_cool_rate_c_per_30min)+'"]');if(b)pickRate(b);else{rate=+j.settings.fan_cool_rate_c_per_30min}hw();for(const k in j.network){const e=$('n_'+k);if(e)e.value=j.network[k]}if(j.account)$('a_user').value=j.account.user}
if(j.account)$('a_factory').hidden=!j.account.factory;
}catch(e){$('net').textContent='Mất kết nối tới board'}}
refresh();setInterval(refresh,2000);
</script></body></html>)HTML";
