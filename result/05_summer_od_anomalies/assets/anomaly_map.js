
async function launch() {
  const compressed = Uint8Array.from(atob(document.getElementById('payload').textContent), c => c.charCodeAt(0));
  const buffer = await new Response(new Blob([compressed]).stream().pipeThrough(new DecompressionStream('gzip'))).text();
  const rows = JSON.parse(buffer);
  const map = L.map('map').setView([39.96,-75.17],13);
  L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png', {
    maxZoom:19, attribution:'© OpenStreetMap contributors'
  }).addTo(map);
  let layer = L.layerGroup().addTo(map), initial=true;
  const controls = ['year','period','kind','direction','top','minimum'];
  const esc = value => String(value).replace(/[&<>"']/g, c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  function arc(a,b) {
    // 相同方向的曲率符号使 A→B 和 B→A 落在相反两侧。
    const points=[], dx=b[1]-a[1],dy=b[0]-a[0];
    const mid=[(a[0]+b[0])/2+.18*dx,(a[1]+b[1])/2-.18*dy];
    for(let t=0;t<=1.001;t+=.025) points.push([(1-t)**2*a[0]+2*t*(1-t)*mid[0]+t*t*b[0],(1-t)**2*a[1]+2*t*(1-t)*mid[1]+t*t*b[1]]);
    return points;
  }
  function redraw() {
    layer.clearLayers();
    const year=+document.getElementById('year').value, period=document.getElementById('period').value;
    const kind=document.getElementById('kind').value, direction=document.getElementById('direction').value;
    const top=+document.getElementById('top').value, minimum=+document.getElementById('minimum').value;
    const minDays=period==='summer'?45:14;
    const chosen=rows.filter(r=>r.year===year && r.period===period && r.bike_type===kind && r.expected>=minimum && r.days>=minDays
      && (direction==='all'||(direction==='positive'?r.deviation>0:r.deviation<0)))
      .sort((a,b)=>Math.abs(b.z)-Math.abs(a.z)).slice(0,top);
    document.getElementById('n').textContent=`Top ${top} | shown ${chosen.length} | ≥${minDays} observed days | minimum expected ${minimum}`;
    const stations=new Map(),bounds=[];
    chosen.forEach(r=>{
      const a=[r.start_latitude,r.start_longitude],b=[r.end_latitude,r.end_longitude];
      const color=r.deviation>0?'#b64232':'#286b9b',weight=.8+Math.min(5,Math.sqrt(Math.abs(r.deviation)/50));
      const points=arc(a,b);
      const tip=`<b>${esc(r.start_station_id)} → ${esc(r.end_station_id)} | ${esc(kind)}</b><br>${esc(r.origin_name_latest)} → ${esc(r.destination_name_latest)}<br>`+
        `Observed ${r.observed}; expected ${r.expected.toFixed(1)}<br>Deviation ${r.deviation.toFixed(1)}; z ${r.z.toFixed(2)}<br>`+
        `Approx. 95% prediction: [${r.pi_low}, ${r.pi_high}]<br>${r.days} evaluated days | ${esc(r.pattern)}<br>`+
        `Coordinate month ${esc(r.month)} | versions ${r.start_location_version} → ${r.end_location_version}<br>Names are latest labels; link is not an observed route.`;
      L.polyline(points,{color,weight,opacity:.72}).bindPopup(tip).addTo(layer);
      // 箭头画在曲线 75% 处，随缩放重画，避免经纬度方向角误差。
      const j=30, before=map.latLngToLayerPoint(points[j-1]),after=map.latLngToLayerPoint(points[j+1]);
      const angle=Math.atan2(after.y-before.y,after.x-before.x),center=map.latLngToLayerPoint(points[j]);
      const wings=[-.65,.65].map(a=>map.layerPointToLatLng([center.x-9*Math.cos(angle+a),center.y-9*Math.sin(angle+a)]));
      L.polyline([wings[0],map.layerPointToLatLng(center),wings[1]],{color,weight:1.5,opacity:.95}).addTo(layer);
      ['start','end'].forEach(side=>{
        const sid=r[side+'_station_id'],pos=[r[side+'_latitude'],r[side+'_longitude']];
        const key=sid+'@'+r[side+'_location_version']+'@'+r.month;
        if(!stations.has(key)) {
          L.circleMarker(pos,{radius:3.2,color:'#333',fillColor:'white',fillOpacity:1,weight:1})
            .bindTooltip(`${esc(sid)} | ${esc(side==='start'?r.origin_name_latest:r.destination_name_latest)} | ${esc(r.month)}`).addTo(layer);
          stations.set(key,pos); bounds.push(pos);
        }
      });
    });
    window.anomalyMapState={year,period,kind,top,minimum,shown:chosen.length,
      ids:chosen.map(r=>r.unit),allHistoricalCoordinates:chosen.every(r=>r.month.startsWith(String(year)))};
    if(initial && bounds.length) {initial=false; map.fitBounds(bounds,{padding:[25,25]});}
  }
  controls.forEach(id=>document.getElementById(id).addEventListener('input',redraw));
  map.on('zoomend',redraw);
  redraw();
}
launch().catch(e=>document.getElementById('n').textContent='Map error: '+e.message);
