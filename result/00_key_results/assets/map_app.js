
'use strict';
const $=s=>document.getElementById(s);
const esc=s=>String(s).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function daysIn(y,m){return new Date(y,m,0).getDate();}
function periodDays(y,m,block){const n=daysIn(y,m);return block===6?n:Math.max(0,Math.min(7,n-7*(block-1)));}
function availableYears(D,years,m,type){return years.filter(y=>(D.availability[`${y}-${String(m).padStart(2,'0')}`]||[]).includes(type));}
function keyMonth(y,m){return `${y}-${String(m).padStart(2,'0')}`;}
// 坐标选择：所选有效年份中，同月最后一份可靠位置；不跨月填充或取坐标算术平均。
function positionSet(D,years,m){
 const pos=new Map(),versions=new Map();
 for(const y of [...years].sort((a,b)=>a-b))for(const r of D.positions[keyMonth(y,m)]||[]){
   if(!versions.has(r[0]))versions.set(r[0],[]);
   versions.get(r[0]).push({year:y,lat:r[1],lon:r[2],version:r[3]});
   pos.set(r[0],{lat:r[1],lon:r[2],year:y,version:r[3]});
 }
 return {pos,versions};
}
// 全系统该年月有此车型时，无骑行的站点/OD贡献零；未发布的年月不进入分母。
function aggregateStation(D,years,m,type,block){
 const valid=availableYears(D,years,m,type).filter(y=>periodDays(y,m,block)>0),sums=new Map();
 for(const y of valid){const den=periodDays(y,m,block)*valid.length;
   for(const [id,out,arr] of D.station[keyMonth(y,m)+'|'+type+'|'+block]||[]){
     const v=sums.get(id)||[0,0];v[0]+=out/den;v[1]+=arr/den;sums.set(id,v);
   }
 }
 return {valid,sums,...positionSet(D,valid,m)};
}
function aggregateOD(D,years,m,type){
 const valid=availableYears(D,years,m,type),sums=new Map();
 for(const y of valid)for(const [a,b,n] of D.od[keyMonth(y,m)+'|'+type]||[]){
   const k=a+'>'+b;sums.set(k,(sums.get(k)||0)+n/valid.length);
 }
 const ranked=[...sums].map(([k,n])=>{const[a,b]=k.split('>').map(Number);return {a,b,n};}).sort((a,b)=>b.n-a.n||a.a-b.a||a.b-b.b);
 return {valid,ranked,...positionSet(D,valid,m)};
}
window.IndegoEngine={periodDays,availableYears,positionSet,aggregateStation,aggregateOD};

(async()=>{
 const packed=Uint8Array.from(atob($('packed').textContent.trim()),c=>c.charCodeAt(0));
 const stream=new Blob([packed]).stream().pipeThrough(new DecompressionStream('gzip'));
 const D=JSON.parse(await new Response(stream).text());window.indegoData=D;
 const mode=D.mode;
 $('title').textContent=({evolution:'逐月站点网络｜2016–2026',station:'站点流量与单站时间分布',od:'有向 OD｜历史位置与流量',duration:'2025 高频 OD｜地理位置'})[mode];
 const map=L.map('map',{preferCanvas:true,zoomSnap:.25,zoomDelta:.5}).setView([39.965,-75.16],12);window.indegoMap=map;
 const tiles=L.tileLayer('https://tile.openstreetmap.org/{z}/{x}/{y}.png',{maxZoom:19,attribution:'© OpenStreetMap contributors'}).addTo(map);
 const boundary=L.geoJSON(D.boundary,{style:{color:'#92a2af',weight:1,fillOpacity:0},interactive:false}).addTo(map);
 const layer=L.layerGroup().addTo(map),old=L.layerGroup();
 L.control.layers({'OpenStreetMap':tiles},{'费城统计区边界':boundary,'历史位置候选（多年份）':old},{collapsed:true}).addTo(map);
 L.control.scale({imperial:false}).addTo(map);
 function name(id){return `${D.ids[id]} · ${D.names[id]}`;}
 function locInfo(id,state){const p=state.pos.get(id);return p?`显示坐标：${p.year} 年所选月，位置版本 ${p.version}<br>所选年份位置：`+(state.versions.get(id)||[]).map(v=>`${v.year}: ${v.lat.toFixed(5)}, ${v.lon.toFixed(5)}`).join('<br>'):'无可靠月坐标';}
 function oldPositions(state){old.clearLayers();for(const[id,vv]of state.versions)for(const v of vv){const p=state.pos.get(id);if(v.lat!==p.lat||v.lon!==p.lon)L.circleMarker([v.lat,v.lon],{radius:4,color:'#888',fillOpacity:.2}).bindPopup(esc(name(id))+`<br>${v.year} 年历史位置`).addTo(old);}}
 function route(a,b,weight,color,popup){
   // 轻微曲线将两个方向分开；曲率仅用于可视化。
   const dx=b.lon-a.lon,dy=b.lat-a.lat,c={lon:(a.lon+b.lon)/2+dy*.12,lat:(a.lat+b.lat)/2-dx*.12};
   const pts=Array.from({length:25},(_,i)=>{const t=i/24;return [(1-t)**2*a.lat+2*(1-t)*t*c.lat+t*t*b.lat,(1-t)**2*a.lon+2*(1-t)*t*c.lon+t*t*b.lon];});
   L.polyline(pts,{color,weight,opacity:.7}).bindPopup(popup).addTo(layer);
   const p=pts[15],q=pts[16],angle=Math.atan2(-(q[0]-p[0]),(q[1]-p[1])*Math.cos(p[0]*Math.PI/180))*180/Math.PI;
   L.marker(p,{interactive:false,icon:L.divIcon({className:'arrow',html:`<span style="display:block;transform:rotate(${angle}deg);color:${color}">➤</span>`,iconSize:[18,18],iconAnchor:[9,9]})}).addTo(layer);
 }
 function fit(pos){if(pos.size)map.fitBounds([...pos.values()].map(p=>[p.lat,p.lon]),{padding:[35,35],maxZoom:14});}
 const legend=L.control({position:'bottomright'});
 legend.onAdd=()=>{const el=L.DomUtil.create('div','legend');el.id='legend';return el;};legend.addTo(map);
 function color(v){const f=Math.min(1,Math.log1p(Math.max(0,v))/Math.log1p(D.scaleMax||1));return `hsl(208,70%,${94-67*f}%)`;}
 let initial=true;
 if(mode==='evolution'){
   const allCoords=Object.values(D.positions).flat().map(r=>[r[1],r[2]]);
   if(allCoords.length)map.fitBounds(allCoords,{padding:[25,25]});
   $('controls').innerHTML='<button id="play">▶ 播放</button><label>月份 <input id="frame" type="range" min="0" max="'+(D.months.length-1)+'" value="0" style="width:340px"></label><b id="monthlabel"></b>';
   let timer=null;
   function draw(){layer.clearLayers();const i=+$('frame').value,m=D.months[i],rows=D.positions[m]||[],active=new Set(D.active[m]||[]);$('monthlabel').textContent=m;
     for(const r of rows){if(!active.has(r[0]))continue;L.circleMarker([r[1],r[2]],{radius:4.5,color:r[4]?'#176f86':'#777',weight:1,fillColor:r[4]?'#2d91a9':'#aaa',fillOpacity:.8}).bindPopup(esc(name(r[0]))+'<br>'+m+(r[4]?' 月可靠位置':' 月候选位置（证据不足）')).addTo(layer);}
     const s=D.metrics[m];$('status').textContent=`${m}｜观测活跃 ${s[0]} 个 ID；有月候选坐标 ${s[1]}（其中低证据 ${s[3]}）；500 m 覆盖 ${s[2].toFixed(2)} km²。活跃口径含本站还取。`;
     $('legend').innerHTML='蓝：可靠月位置<br>灰：低证据候选位置';window.indegoState={month:m,active:s[0],mapped:s[1],lowReliability:s[3]};
   }
   $('frame').oninput=draw;$('play').onclick=()=>{if(timer){clearInterval(timer);timer=null;$('play').textContent='▶ 播放';}else{$('play').textContent='Ⅱ 暂停';timer=setInterval(()=>{$('frame').value=(+$('frame').value+1)%D.months.length;draw();},450);}};draw();window.indegoReady=true;return;
 }
 if(mode==='duration'){
   $('controls').innerHTML='<label>2025 OD <select id="case">'+D.cases.map((c,i)=>`<option value="${i}">${esc(c.key)} · n=${c.n}</option>`).join('')+'</select></label>';
   function draw(){layer.clearLayers();old.clearLayers();const c=D.cases[+$('case').value],a={lat:c.a[0],lon:c.a[1]},b={lat:c.b[0],lon:c.b[1]};
     route(a,b,5,'#b74c24',`${esc(name(c.start))} → ${esc(name(c.end))}<br>2025 ${esc(c.type)} · ${c.n} trips`);
     for(const[id,p,label]of [[c.start,a,'出发'],[c.end,b,'到达']])L.circleMarker([p.lat,p.lon],{radius:8,color:label==='出发'?'#197387':'#b74c24',fillOpacity:.9}).bindPopup(`${label}: ${esc(name(id))}<br>坐标取自 ${esc(c.coordinate_month)} 可靠月历史`).addTo(layer);
     for(const r of c.other_positions||[])L.circleMarker([r[1],r[2]],{radius:4,color:'#888',fillOpacity:.3}).bindPopup(esc(name(r[0]))+'<br>'+r[3]+' 月位置').addTo(old);
     map.fitBounds([[a.lat,a.lon],[b.lat,b.lon]],{padding:[75,75],maxZoom:15});
     $('status').innerHTML=`${esc(c.key)}｜${esc(name(c.start))} → ${esc(name(c.end))}｜2025 全年有效时长样本 n=${c.n}。主标记使用最后一个两端均可定位的共同骑行月份 ${esc(c.coordinate_month)}；其他月位置可在图层中打开。`;
     $('legend').innerHTML='蓝：出发；橙：到达<br>曲线与箭头表示 OD 方向';window.indegoState={key:c.key};
   }
   $('case').onchange=draw;draw();window.indegoReady=true;return;
 }
 $('controls').innerHTML='<div style="width:100%">年份（多选等权平均，默认 2025 + 2026）：<span class="years">'+Array.from({length:11},(_,i)=>2016+i).map(y=>`<label><input class="yr" type="checkbox" value="${y}" ${y>=2025?'checked':''}>${y}</label>`).join('')+'</span></div>'+
 '<label>车型 <select id="type"><option value="standard">普通 standard</option><option value="electric">电动 electric</option><option value="unknown">未知 unknown</option></select></label>'+
 '<label>月份 <input id="month" type="range" min="1" max="12" value="9"><b id="monthlabel">9 月</b></label>'+
 (mode==='station'?'<label>周区间 <input id="week" type="range" min="1" max="6" value="6"><b id="weeklabel">整月（默认）</b></label><label>流量 <select id="metric"><option value="0">出发量</option><option value="1">到达量</option></select></label>':'<label>Top N <input id="top" type="range" min="1" max="500" value="100"><b id="toplabel">100</b></label>');
 if(mode==='station'){
   $('profiles').hidden=false;
   $('profiles').innerHTML='<label>单站时间分布 <select id="station">'+D.ids.map((s,i)=>`<option value="${i}" ${s===D.defaultStation?'selected':''}>${esc(name(i))}</option>`).join('')+'</select></label><div id="profilelabel" class="small"></div><div class="charts"><div id="hourchart"></div><div id="weekdaychart"></div><div id="seasonchart"></div></div>';
 }
 function chart(el,title,labels,depart,arrive){
   const W=370,H=165,L=42,R=12,T=23,B=32,max=Math.max(...depart,...arrive,1e-6)*1.12;
   const x=i=>L+i*(W-L-R)/Math.max(1,labels.length-1),y=v=>H-B-v*(H-T-B)/max;
   let svg=`<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${title}"><text x="${L}" y="14" font-size="12">${title} · 次/日</text>`;
   for(let j=0;j<3;j++){const v=max*j/2;svg+=`<line x1="${L}" y1="${y(v)}" x2="${W-R}" y2="${y(v)}" stroke="#e6edf2"/><text x="2" y="${y(v)+3}" font-size="10">${v.toFixed(1)}</text>`;}
   for(const [vals,col,dash]of [[depart,'#247d9b',''],[arrive,'#c27329','4 3']])svg+=`<polyline fill="none" stroke="${col}" stroke-width="2" stroke-dasharray="${dash}" points="${vals.map((v,i)=>`${x(i)},${y(v)}`).join(' ')}"/>`;
   labels.forEach((v,i)=>{if(labels.length<10||i%4===0)svg+=`<text x="${x(i)}" y="${H-12}" text-anchor="middle" font-size="10">${v}</text>`;});svg+='</svg>';$(el).innerHTML=svg;
 }
 function drawProfiles(years,type){
   const id=+$('station').value,good=years.filter(y=>D.months.some(m=>m.startsWith(y+'-')&&D.availability[m].includes(type)));
   const counts={hour:Array.from({length:24},()=>[0,0]),weekday:Array.from({length:7},()=>[0,0]),season:Array.from({length:4},()=>[0,0])};
   const used={hour:Array(24).fill(0),weekday:Array(7).fill(0),season:Array(4).fill(0)};
   for(const y of good){
     const ms=D.months.filter(m=>m.startsWith(y+'-')&&D.availability[m].includes(type)).map(m=>+m.slice(5));
     const days=ms.reduce((s,m)=>s+daysIn(y,m),0),wd=Array(7).fill(0),sd=Array(4).fill(0);
     for(const m of ms)for(let d=1;d<=daysIn(y,m);d++){wd[(new Date(y,m-1,d).getDay()+6)%7]++;sd[({12:0,1:0,2:0,3:1,4:1,5:1,6:2,7:2,8:2,9:3,10:3,11:3})[m]]++;}
     for(const[kind,denoms]of Object.entries({hour:Array(24).fill(days),weekday:wd,season:sd})){
       denoms.forEach((den,i)=>{if(den>0)used[kind][i]++;});
       for(const[s,bin,out,arr]of D.profiles[kind][y+'|'+type]||[]){if(s!==id)continue;const den=denoms[bin];if(den){counts[kind][bin][0]+=out/den;counts[kind][bin][1]+=arr/den;}}
     }
   }
   for(const kind of Object.keys(counts))counts[kind].forEach((v,i)=>{const n=used[kind][i]||1;v[0]/=n;v[1]/=n;});
   chart('hourchart','小时',Array.from({length:24},(_,i)=>i),counts.hour.map(x=>x[0]),counts.hour.map(x=>x[1]));
   chart('weekdaychart','星期',['一','二','三','四','五','六','日'],counts.weekday.map(x=>x[0]),counts.weekday.map(x=>x[1]));
   chart('seasonchart','季节',['DJF','MAM','JJA','SON'],counts.season.map(x=>x[0]),counts.season.map(x=>x[1]));
   $('profilelabel').textContent=`蓝实线出发、橙虚线到达。单站曲线使用所选年份的全部可用月份，不随地图月/周筛选；各年先按相应日历天数归一化，再等权平均。参与年份 ${good.join(', ')||'无'}；2026 年 SON 仅 9 月。`;
 }
 function draw(){
   const years=[...document.querySelectorAll('.yr:checked')].map(x=>+x.value),m=+$('month').value,type=$('type').value;
   $('monthlabel').textContent=m+' 月';layer.clearLayers();old.clearLayers();
   const state=mode==='station'?aggregateStation(D,years,m,type,+$('week').value):aggregateOD(D,years,m,type);
   const excluded=years.filter(y=>!state.valid.includes(y));oldPositions(state);
   let text=`${m} 月 · ${type}｜参与平均年份：${state.valid.join(', ')||'无'}；未纳入：${excluded.join(', ')||'无'}（该年月未发布或未记录此车型）。`;
   if(mode==='station'){
     const block=+$('week').value,metric=+$('metric').value;$('weeklabel').textContent=block===6?'整月（默认）':`${7*(block-1)+1}–${7*block} 日（月底截断）`;
     let total=0,unmapped=0;
     for(const[id,v]of state.sums){const val=v[metric];total+=val;const p=state.pos.get(id);if(!p){unmapped+=val;continue;}
       L.circleMarker([p.lat,p.lon],{radius:6,color:'#477083',weight:.7,fillColor:color(val),fillOpacity:.88}).bindPopup(`<b>${esc(name(id))}</b><br>出发 ${v[0].toFixed(2)} 次/日；到达 ${v[1].toFixed(2)} 次/日<br>${locInfo(id,state)}`).on('click',()=>{$('station').value=id;drawProfiles(years,type);}).addTo(layer);
     }
     text+=` ${block===6?'整月':$('weeklabel').textContent}；先计算各年日均次数，再对有效年份等权平均。未定位 ${unmapped.toFixed(2)} / ${total.toFixed(2)} 次/日。`;
     const max=D.scaleMax;$('legend').innerHTML=`固定色标 · ${metric===0?'出发':'到达'} 次/日<br><span class="small">log(1 + 流量)；所有筛选共用上限</span><div class="ramp" style="background:linear-gradient(to right,${color(0)},${color(Math.sqrt(1+max)-1)},${color(max)})"></div><div class="ticks"><span>0</span><span>${(Math.sqrt(1+max)-1).toFixed(1)}</span><span>${max.toFixed(1)}</span></div>`;
     drawProfiles(years,type);window.indegoState={years,valid:state.valid,month:m,block,type,scaleMax:D.scaleMax,total,unmapped,mapped:state.pos.size};
   }else{
     const n=+$('top').value;$('toplabel').textContent=n;const top=state.ranked.slice(0,n);let drawn=0,missing=0;
     const endpoints=new Set(),max=D.odScaleMax;
     for(const r of top){const a=state.pos.get(r.a),b=state.pos.get(r.b);if(!a||!b){missing++;continue;}drawn++;endpoints.add(r.a);endpoints.add(r.b);
       route(a,b,1+5*Math.sqrt(r.n/max),'#b45d25',`${esc(name(r.a))} → ${esc(name(r.b))}<br>${r.n.toFixed(2)} 次 / 有效年份的该月<br>起点 ${a.year} / 终点 ${b.year} 年历史位置`);
     }
     for(const id of endpoints){const p=state.pos.get(id);L.circleMarker([p.lat,p.lon],{radius:4.5,color:'#176f86',weight:1,fillOpacity:.9}).bindPopup(esc(name(id))+'<br>'+locInfo(id,state)).addTo(layer);}
     const all=state.ranked.reduce((s,r)=>s+r.n,0),topTotal=top.reduce((s,r)=>s+r.n,0);
     text+=` Top ${n} / ${state.ranked.length} 条；绘出 ${drawn}，因缺位置未绘 ${missing}。Top N 占全部流量 ${all?(100*topTotal/all).toFixed(1):'0'}%。单位：各有效年份该月次数的平均（零流量年份参与）。`;
     $('legend').innerHTML='箭头：出发 → 到达<br>线宽随平均月流量增加<br>坐标：所选年份中该月最新可靠位置';
     $('odtable').hidden=false;$('odtable').innerHTML='<table><thead><tr><th>Rank</th><th>出发 → 到达（最新名称用于识别）</th><th>平均月次数</th><th>位置</th></tr></thead><tbody>'+top.map((r,i)=>`<tr><td>${i+1}</td><td>${esc(name(r.a))} → ${esc(name(r.b))}</td><td>${r.n.toFixed(2)}</td><td>${state.pos.has(r.a)&&state.pos.has(r.b)?'可定位':'缺可靠坐标'}</td></tr>`).join('')+'</tbody></table>';
     window.indegoState={years,valid:state.valid,month:m,type,top:n,drawn,missing,links:state.ranked.length,total:all};
   }
   text+=' 多年份位置取所选有效年份中该月最新可靠观测；可打开历史位置图层查看旧位置。'+(mode==='station'?'周筛选仍使用月级位置。':'');
   $('status').textContent=text;if(initial&&state.pos.size){fit(state.pos);initial=false;}
 }
 for(const el of document.querySelectorAll('#controls input,#controls select'))el.addEventListener('input',draw);
 if(mode==='station')$('station').onchange=draw;draw();window.indegoDraw=draw;window.indegoReady=true;
})().catch(e=>{$('error').textContent='地图加载失败：'+e.message;console.error(e);});
