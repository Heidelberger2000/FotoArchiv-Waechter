"use strict";
const $=id=>document.getElementById(id);
const fmt=new Intl.NumberFormat("de-DE");
const el=(tag,cls,txt)=>{const a=document.createElement(tag);if(cls)a.className=cls;if(txt!==undefined)a.textContent=txt;return a;};
const show=(a,yes=true)=>a.classList.toggle("hidden",!yes);
const selection=new Map();
let moving=false;
let scanWasRunning=false,autoOpened=false,tab="exact",page=1,exactExtension="",status={},statusKey="",loading=0,viewSequence=0,searchTimer,toastTimer,dialogResolve=null,pollInFlight=null;
const DATA_TABS=["exact","similar","quality","whatsapp"];
const blurName={verdacht:"Unschärfeverdacht",weich:"Geringe Kantenschärfe",unauffaellig:"Unauffällig",unbestimmt:"Nicht beurteilbar"};
const filters={
  quality:[["blur","Unschärfeverdacht"],["soft","Geringe Kantenschärfe"],["low","KI-Qualität unter 40"],["all","Alle ausgewerteten Fotos"]],
  whatsapp:[["wa","WhatsApp-Dateiname / Pfad"],["copy","Mögliche verkleinerte Exportkopien"]]
};
function bytes(n){n=Number(n||0);const units=["B","KB","MB","GB","TB"];let i=0;while(n>=1000&&i<4){n/=1000;i++;}return n.toLocaleString("de-DE",{maximumFractionDigits:i?1:0})+" "+units[i];}
const missing=v=>v===null||v===undefined||v==="";
const number=v=>missing(v)?"–":v.toLocaleString("de-DE",{maximumFractionDigits:1});
const score=v=>missing(v)?"Nicht verfügbar":number(v)+" / 100";
const resolution=m=>m.width?fmt.format(m.width)+" × "+fmt.format(m.height):"–";
const exposure=m=>missing(m.exposure)?"–":Math.round(m.exposure*100)+" %";
async function request(path,data){
  const options=data===undefined?{}:{method:"POST",headers:{"Content-Type":"application/json","X-Foto-Action":"1"},body:JSON.stringify(data)};
  const r=await fetch(path,options);
  if(r.status===401){window.location.replace("/login");throw Error("Sitzung abgelaufen. Bitte erneut anmelden.");}
  if(!r.ok){let detail;try{detail=(await r.json()).detail;}catch{}throw Error(typeof detail==="string"?detail:"Anfrage fehlgeschlagen ("+r.status+")");}
  return r.json();
}
function toast(message){$("toast").textContent=message;show($("toast"));clearTimeout(toastTimer);toastTimer=setTimeout(()=>show($("toast"),false),5500);}
function empty(title,description){
  const card=el("div","empty card");
  card.append(el("div","empty-icon","◫"),el("h3","",title),el("p","",description));
  $("content").replaceChildren(card);
  syncSelection();
}
function resetMetrics(){
  for(const key of ["metricFiles","metricExact","metricSimilar","metricSaving","metricExtraSaving","navExact","navSimilar","navQuality","navWhatsApp","navIssues"])$(key).textContent="–";
  $("metricBytes").textContent="Mediengröße";
}
async function refreshSummary(){
  try{
    const s=await request("/api/summary");
    $("metricFiles").textContent=fmt.format(s.files);
    $("metricBytes").textContent=bytes(s.bytes)+" · "+fmt.format(s.ai_evaluated||0)+" KI-Wertungen";
    $("metricExact").textContent=$("navExact").textContent=fmt.format(s.exact);
    $("metricSimilar").textContent=$("navSimilar").textContent=fmt.format(s.similar);
    $("metricSaving").textContent=bytes(s.saving);
    $("metricExtraSaving").textContent=bytes(s.similar_extra);
    $("navQuality").textContent=fmt.format(s.blurry||0);
    $("navWhatsApp").textContent=fmt.format(s.whatsapp||0);
    $("navIssues").textContent=fmt.format(s.issues);
  }catch{resetMetrics();}
}
async function poll(){
  // Während einer Sammelverschiebung ändert sich die Generation mit jeder Datei.
  if(moving)return;
  if(pollInFlight)return pollInFlight;
  pollInFlight=readStatus();
  try{return await pollInFlight;}finally{pollInFlight=null;}
}
async function readStatus(){
  try{
    const s=await request("/api/status");
    const nextKey=JSON.stringify([s.ready,s.generation,s.mode,s.role,s.allow_moves,s.quarantine_ok]);
    const changed=nextKey!==statusKey;
    if(changed&&statusKey&&$("modal").open)$("modal").close();
    // Neue Scanergebnisse oder kein Schreibzugriff: eine alte Auswahl ist ungültig.
    if(status.generation!==s.generation||!s.ready||!s.allow_moves||!s.quarantine_ok)selection.clear();
    status=s;statusKey=nextKey;
    const paths=s.scan_targets||[];
    $("scanTargetLabel").textContent=paths.length===1&&!paths[0]?"Scanordner: Gesamtes Archiv":("Scanordner: "+paths.slice(0,3).join(", ")+(paths.length>3?" + "+(paths.length-3)+" weitere":""));
    $("scanTargetLabel").title=paths.map(p=>p||"Gesamtes Archiv").join("\n");
    $("mode").textContent=s.mode==="quarantine"?"Quarantänemodus":"Nur-Lese-Modus";
    $("mode").parentElement.classList.toggle("write-mode",s.mode==="quarantine");
    $("mode").parentElement.classList.remove("offline");
    $("rootStatus").textContent=s.root_ok?"Fotoordner erreichbar":"Fotoordner nicht erreichbar";
    $("rootStatus").className="chip "+(s.root_ok?"good":"bad");
    $("aiStatus").textContent=s.ai&&s.ai.available?"KI: BRISQUE aktiv":"KI: nicht geladen – Heuristik";
    $("aiStatus").className="chip "+(s.ai&&s.ai.available?"ai-good":"ai-off");
    $("aiStatus").title=s.ai&&s.ai.available?"Lokale, trainierte BRISQUE-Qualitätsbewertung":("Nur technische Heuristik. "+(s.ai?.error||"Modell nicht verfügbar"));
    $("lastScan").textContent=s.last_scan?"Letzter vollständiger Scan: "+s.last_scan:"Noch kein vollständiger Scan";
    show($("adminLink"),s.role==="admin");
    $("releaseVersion").textContent="Version "+s.version;
    syncSelection();
    $("start").disabled=s.running||!s.root_ok||!s.can_scan;
    $("stop").disabled=s.cancel_requested;
    show($("stop"),s.running&&s.can_scan);
    $("threshold").disabled=s.running||!s.can_scan;
    show($("download"),s.ready);
    // Während eines Scans öffnen; danach nur schließen, was automatisch geöffnet wurde.
    if(s.running&&!scanWasRunning&&!$("scanDetails").open){$("scanDetails").open=true;autoOpened=true;}
    if(!s.running&&scanWasRunning&&autoOpened){$("scanDetails").open=false;autoOpened=false;}
    scanWasRunning=!!s.running;
    show($("progressWrap"),s.running||s.phase!=="Bereit");
    $("phase").textContent=s.phase;
    $("progressText").textContent=s.total?fmt.format(s.done)+" / "+fmt.format(s.total):s.done?fmt.format(s.done)+" erfasst":"";
    if(s.total){$("progress").value=Math.min(100,s.done/s.total*100);}
    else if(s.running){$("progress").removeAttribute("value");}
    else{$("progress").value=s.ready?100:0;}
    const error=s.error||(s.allow_moves&&!s.quarantine_ok?s.quarantine_error:"");
    $("statusError").textContent=error||"";show($("statusError"),!!error);
    if(changed){
      if(s.ready){await refreshSummary();}else{resetMetrics();}
      await loadView();
    }else if(s.running&&loading===0&&DATA_TABS.includes(tab)){
      empty("Analyse läuft","Die Ergebnisse erscheinen nach einem vollständigen Scan.");
    }
  }catch(e){
    if($("modal").open)$("modal").close();
    status={...status,allow_moves:false,quarantine_ok:false};
    statusKey="";
    for(const action of document.querySelectorAll(".member-actions .danger,.record .actions button"))action.disabled=true;
    syncSelection();
    $("mode").textContent="Verbindung unterbrochen";
    $("mode").parentElement.classList.add("offline");
    $("start").disabled=true;
    $("statusError").textContent=e.message;show($("statusError"));
  }
}
function modal(title,wide=false){
  $("modalTitle").textContent=title;
  $("modalBody").replaceChildren();
  $("modal").classList.toggle("wide",wide);
  if(!$("modal").open)$("modal").showModal();
  return $("modalBody");
}
$("closeModal").onclick=()=>$("modal").close();
$("modal").addEventListener("close",()=>{if(dialogResolve){dialogResolve(false);dialogResolve=null;}});
function confirmAction(title,text,label,extra=null){
  const b=modal(title);b.append(el("p","confirm-copy",text));
  if(extra)b.append(extra);
  const a=el("div","dialog-actions"),no=el("button","secondary","Abbrechen"),yes=el("button","danger",label);
  a.append(no,yes);b.append(a);
  return new Promise(resolve=>{dialogResolve=resolve;no.onclick=()=>$("modal").close();yes.onclick=()=>{dialogResolve=null;$("modal").close();resolve(true);};});
}
function preview(member,returnTo=null){
  const b=modal("Bildvorschau"),im=el("img","dialog-photo");
  im.src="/api/preview/"+member.id+"?large=true&generation="+encodeURIComponent(member.generation||"");im.alt="Bildvorschau: "+member.path;
  im.onerror=()=>im.replaceWith(el("p","notice","Vorschau nicht verfügbar. Datei eventuell geändert."));
  b.append(im,el("p","dialog-path",member.path));
  if(returnTo){const actions=el("div","dialog-actions compare-actions"),back=el("button","secondary","Zurück zum Bildvergleich");back.onclick=returnTo;actions.append(back);b.append(actions);}
}
const busy=()=>{if(moving)toast("Bitte warten, bis die ausgewählten Dateien verschoben sind.");return moving;};
function fileList(items){
  const list=el("ul","file-list");
  for(const item of items){const row=el("li","",item.path);if(item.reason)row.append(el("small","",item.reason));list.append(row);}
  return list;
}
function toggleSelection(g,m,on){
  if(!on){selection.delete(m.id);return;}
  if(g.generation!==status.generation){toast("Die Ansicht wird gerade aktualisiert. Bitte gleich erneut auswählen.");return;}
  const keeper=g.members.find(x=>x.keeper);
  // Nie zugleich eine Datei und die Referenz verschieben, auf die sich eine andere Auswahl stützt.
  const chosen=[...selection.values()];
  if(chosen.some(x=>x.keeperId===m.id)||(keeper&&selection.has(keeper.id))){toast("Nicht auswählbar: Die Datei oder ihre Behalten-Datei gehört schon anders zur Auswahl.");return;}
  selection.set(m.id,{id:m.id,groupId:g.id,keeperId:keeper?keeper.id:null,path:m.path,size:m.size});
}
function syncSelection(){
  const boxes=[...$("content").querySelectorAll(".select-box input")];
  for(const box of boxes){
    box.checked=selection.has(Number(box.dataset.file));box.disabled=moving;
    box.closest(".member").classList.toggle("selected",box.checked);
  }
  for(const btn of $("content").querySelectorAll(".select-group")){
    const own=[...btn.closest(".group").querySelectorAll(".select-box input")];
    show(btn,own.length>0);btn.disabled=moving;
    btn.textContent=own.length&&own.every(b=>b.checked)?"Gruppe abwählen":"Angezeigte auswählen";
  }
  const page=$("selectPage");
  show(page,tab==="exact"&&boxes.length>0);page.disabled=moving;
  const size=[...selection.values()].reduce((sum,x)=>sum+x.size,0);
  show($("selectionBar"),moving||selection.size>0);
  document.body.classList.toggle("has-selection",moving||selection.size>0);
  if(!moving)$("selectionInfo").textContent=fmt.format(selection.size)+(selection.size===1?" Datei":" Dateien")+" ausgewählt · "+bytes(size);
  $("clearSelection").disabled=moving;
  $("moveSelected").disabled=moving||!selection.size||!status.allow_moves||!status.quarantine_ok;
}
function selectBoxes(boxes){
  for(const box of boxes)if(!box.checked){box.checked=true;box.onchange();}
}
async function moveSelected(){
  if(moving||!selection.size)return;
  const items=[...selection.values()],generation=status.generation;
  const count=items.length===1?"1 Datei":fmt.format(items.length)+" Dateien";
  if(!await confirmAction(count+" in Quarantäne verschieben?","Die folgenden Dateien werden aus Synology Photos in den separaten Quarantäneordner verschoben. Alben und Freigaben können betroffen sein. Fehlbedienung oder eine später geleerte Quarantäne kann zu Datenverlust führen. Prüfe dein unabhängiges Backup und die Behalten-Dateien.",count+" verschieben",fileList(items)))return;
  moving=true;
  const failed=[];let done=0,inRow=0,current=generation;
  try{
    syncSelection();
    if(pollInFlight)await pollInFlight;
    $("start").disabled=true;
    if(status.generation!==generation)throw Error("Scanergebnisse wurden aktualisiert. Es wurde nichts verschoben.");
    for(const [index,item] of items.entries()){
      if(inRow>=3){failed.push({path:item.path,reason:"Nicht versucht, nach drei Fehlern in Folge angehalten."});continue;}
      $("selectionInfo").textContent="Verschiebe "+fmt.format(index+1)+" von "+fmt.format(items.length)+" …";
      try{
        const result=await request("/api/quarantine",{group_id:item.groupId,file_id:item.id,generation:current,confirm:true});
        current=result.generation;done++;inRow=0;
      }catch(e){failed.push({path:item.path,reason:e.message});inRow++;}
    }
  }catch(e){toast(e.message);}
  finally{moving=false;selection.clear();syncSelection();}
  await poll();await refreshSummary();await loadView();
  const moved=fmt.format(done)+(done===1?" Datei":" Dateien")+" in Quarantäne verschoben.";
  if(failed.length){
    const b=modal("Nicht alle Dateien verschoben");
    b.append(el("p","confirm-copy",moved+" Nicht verschoben: "+fmt.format(failed.length)+"."),fileList(failed));
  }else if(done)toast(moved);
}
async function move(group,member){
  if(busy())return;
  if(!await confirmAction("In Quarantäne verschieben?","Die Datei „"+member.path+"“ wird aus Synology Photos in den separaten Quarantäneordner verschoben. Alben und Freigaben können betroffen sein. Fehlbedienung oder eine später geleerte Quarantäne kann zu Datenverlust führen. Prüfe dein unabhängiges Backup und die Behalten-Datei.","Datei verschieben"))return;
  try{await request("/api/quarantine",{group_id:group.id,file_id:member.id,generation:group.generation,confirm:true});toast("Datei in Quarantäne verschoben.");await poll();await refreshSummary();await loadView();}catch(e){toast(e.message);await poll();}
}
async function deleteOne(item){
  if(busy())return;
  if(!await confirmAction("Datei endgültig löschen?","„"+item.original+"“ wird aus der Quarantäne gelöscht. Das lässt sich nicht rückgängig machen. Die Datei kann danach nicht wiederhergestellt werden.","Endgültig löschen"))return;
  try{await request("/api/delete/"+item.id,{confirm:true});toast("Datei endgültig gelöscht.");await poll();await loadView();}catch(e){toast(e.message);await poll();}
}
async function emptyQuarantine(ids){
  if(moving||busy())return;
  const count=ids.length===1?"1 Datei":fmt.format(ids.length)+" Dateien";
  if(!await confirmAction("Quarantäne leeren?",count+" in der Quarantäne werden endgültig gelöscht. Das lässt sich nicht rückgängig machen. Prüfe vorher dein unabhängiges Backup.",count+" endgültig löschen"))return;
  moving=true;
  let done=0,failed=0,inRow=0,reason="";
  try{
    for(const [index,id] of ids.entries()){
      if(inRow>=3)break;
      toast("Lösche "+fmt.format(index+1)+" von "+fmt.format(ids.length)+" …");
      try{await request("/api/delete/"+id,{confirm:true});done++;inRow=0;}
      catch(e){failed++;inRow++;reason=e.message;}
    }
  }finally{moving=false;}
  await poll();await loadView();
  const deleted=fmt.format(done)+(done===1?" Datei":" Dateien")+" endgültig gelöscht.";
  if(done<ids.length){
    const b=modal("Nicht alle Dateien gelöscht");
    b.append(el("p","confirm-copy",deleted+" Nicht gelöscht: "+fmt.format(ids.length-done)+". Letzte Meldung: "+reason+(inRow>=3?" Nach drei Fehlern in Folge angehalten.":"")));
  }else toast(deleted);
}
async function restore(item){
  if(busy())return;
  if(!await confirmAction("Datei wiederherstellen?","Die Datei wird nach „"+item.original+"“ zurückverschoben. Vorhandene Dateien werden nicht überschrieben. Anschließend ist ein neuer Scan nötig.","Wiederherstellen"))return;
  try{await request("/api/restore/"+item.id,{confirm:true});toast("Datei wiederhergestellt. Bitte neu scannen.");await poll();await loadView();}catch(e){toast(e.message);}
}
function canMove(m){return !m.keeper&&status.allow_moves&&status.quarantine_ok&&m.links===1;}
function photoElement(m,large=false,onPreview=null){
  const photo=el(m.preview?"button":"div",large?"compare-photo":"photo");
  if(m.preview){
    photo.type="button";photo.title="Bild größer ansehen";
    const img=el("img");img.loading="lazy";img.src="/api/preview/"+m.id+"?large="+String(large)+"&generation="+encodeURIComponent(m.generation||"");img.alt="Vorschau: "+m.path.split("/").pop();
    img.onerror=()=>{photo.replaceChildren(el("span","placeholder","Vorschau nicht verfügbar"));};
    photo.append(img);photo.onclick=()=>onPreview?onPreview(m):preview(m);
  }else photo.append(el("span","placeholder","Keine visuelle Vorschau für dieses Format"));
  return photo;
}
function tags(m){
  const area=el("div","member-tags");
  if(m.blur_status==="verdacht")area.append(el("span","pill flag-warning","Unschärfeverdacht"));
  else if(m.blur_status==="weich")area.append(el("span","pill","Geringe Kantenschärfe"));
  if(m.wa_hint)area.append(el("span","pill flag-warning","WhatsApp-Hinweis"));
  else if(m.copy_hint)area.append(el("span","pill flag-warning","Mögliche Exportkopie"));
  if(m.origin_hint==="Kamera-EXIF vorhanden")area.append(el("span","pill flag-camera","Kamera-EXIF"));
  return area;
}
async function comparePair(groupId,fileId,generation){
  try{
    const g=await request("/api/groups/"+groupId+"/compare/"+fileId+"?generation="+encodeURIComponent(generation||""));
    if(status.generation!==g.generation)throw Error("Scanergebnisse wurden aktualisiert. Bitte erneut prüfen.");
    const [keeper,candidate]=g.members;
    const body=modal("Direkter Bildvergleich",true);
    const grid=el("div","compare-grid");
    for(const m of g.members){
      const panel=el("article","compare-panel"+(m.keeper?" keeper":""));
      const heading=el("div","compare-panel-head");
      heading.append(el("span","pill",m.keeper?"✓ Behalten-Vorschlag":"Zu prüfender Kandidat"),el("strong","compare-filename",m.path.split("/").pop()));
      panel.append(heading,photoElement(m,true,item=>preview(item,()=>comparePair(groupId,fileId,g.generation))));
      const info=el("div","compare-info");
      info.append(el("div","filepath",m.path),tags(m),el("div","compare-reason",m.quality_reason||m.origin_hint||"Keine Bildbewertung verfügbar"));
      if(m.copy_hint)info.append(el("p","hint",m.copy_hint));
      panel.append(info);
      grid.append(panel);
    }
    body.append(grid);
    const explanation=el("p","hint compare-hint",g.kind==="exact"?"Beide Dateien haben identische Bytes. Bei der Empfehlung zählt daher vor allem der Pfad.":"Die Empfehlung ist ein technischer Hinweis, kein Beweis des Originals. Unterschiedliche Werte sind blau hervorgehoben.");
    body.append(explanation);
    const table=el("table","compare-table");
    const head=el("thead"),tr=el("tr");
    for(const label of ["Merkmal","Behalten-Vorschlag","Kandidat"])tr.append(el("th","",label));
    head.append(tr);table.append(head);
    const tb=el("tbody");
    const k=keeper.exif_details||{},c=candidate.exif_details||{};
    const rows=[
      ["Dateigröße",bytes(keeper.size),bytes(candidate.size)],
      ["Auflösung",resolution(keeper),resolution(candidate)],
      ["KI-Qualität",score(keeper.ai_quality),score(candidate.ai_quality)],
      ["Behalten-Wert",score(keeper.score),score(candidate.score)],
      ["Kantenschärfe",number(keeper.sharp),number(candidate.sharp)],
      ["Unschärfe-Hinweis",blurName[keeper.blur_status]||"–",blurName[candidate.blur_status]||"–"],
      ["Belichtung (nicht geclippt)",exposure(keeper),exposure(candidate)],
      ["Herkunftshinweis",keeper.origin_hint,candidate.origin_hint],
      ["EXIF-Hinweise",number(keeper.exif_points),number(candidate.exif_points)],
      ["Aufnahmezeit",k.capture,c.capture],
      ["Kamerahersteller / Modell",[k.make,k.camera].filter(Boolean).join(" / "),[c.make,c.camera].filter(Boolean).join(" / ")],
      ["Objektiv",k.lens,c.lens],
      ["ISO",k.iso,c.iso],
      ["Belichtungszeit",k.exposure_time,c.exposure_time],
      ["Blende",k.aperture,c.aperture],
      ["Brennweite",k.focal_length,c.focal_length],
      ["Software",k.software,c.software]
    ];
    for(const [label,a,b] of rows){
      const row=el("tr",String(a||"")!==String(b||"")?"different":"");
      row.append(el("th","",label),el("td","",missing(a)?"–":a),el("td","",missing(b)?"–":b));
      tb.append(row);
    }
    table.append(tb);const wrap=el("div","table-scroll");wrap.append(table);body.append(wrap);
    const actions=el("div","dialog-actions compare-actions");
    const close=el("button","secondary","Schließen");close.onclick=()=>$("modal").close();actions.append(close);
    if(canMove(candidate)){
      const btn=el("button","danger","Kandidat in Quarantäne");btn.onclick=()=>move(g,candidate);actions.append(btn);
    }
    body.append(actions);
  }catch(e){toast(e.message);}
}
const folderOf=p=>p.split("/").slice(0,-1).join("/")||"Hauptordner";
// Nur Messwerte nennen, die vom behaltenen Foto abweichen.
function differences(k,m){
  const list=[];
  for(const [label,format] of [
    ["Aufnahme",x=>x.date_taken||"–"],["Größe",x=>bytes(x.size)],["Auflösung",resolution],["KI-Qualität",x=>score(x.ai_quality)],
    ["Kantenschärfe",x=>number(x.sharp)],["Nicht geclippt",exposure],["EXIF-Felder",x=>number(x.exif_points)]
  ]){
    const own=format(m),kept=format(k);
    if(own!==kept){const row=el("div","diff",label+" ");row.append(el("b","",own),el("span",""," statt "+kept));list.push(row);}
  }
  return list;
}
function memberCard(g,m,keeper=null){
  const card=el("article","member"+(m.keeper?" keeper":""));
  card.append(photoElement(m));
  const info=el("div","member-info"),filename=m.path.split("/").pop();
  const badge=g?(m.keeper?"✓ Behalten-Vorschlag":g.kind==="exact"?"Exakte Kopie":"pHash-Abstand: "+m.distance+" / 64 Bit"):(m.wa_hint?"WhatsApp-Hinweis":(blurName[m.blur_status]||"Datei"));
  if(g)info.append(el("span","pill",badge));
  const folder=el("div","folder",folderOf(m.path));folder.title=m.path;
  info.append(folder,el("div","filename",filename),tags(m));
  if(g&&g.kind!=="exact"&&!m.keeper&&keeper){
    const diff=differences(keeper,m),box=el("div","diffs");
    if(diff.length)box.append(...diff);else box.textContent="Messwerte wie beim behaltenen Foto";
    info.append(box);
  }
  if(!g)info.append(el("div","diffs","KI-Qualität "+score(m.ai_quality)+" · Kantenschärfe "+number(m.sharp)));
  const details=el("details","card-details");details.append(el("summary","","Details"),el("div","filepath",m.path));
  const specs=el("div","specs");
  for(const [label,value] of [
    ["Größe",bytes(m.size)],["Auflösung",resolution(m)],["KI-Qualität",score(m.ai_quality)],["Behalten-Wert",score(m.score)],
    ["EXIF-Felder",number(m.exif_points)],["Kantenschärfe",number(m.sharp)],["Nicht geclippt",exposure(m)]
  ]){
    const n=el("div","",label);n.append(el("b","",value));specs.append(n);
  }
  details.append(specs);
  if(m.origin_hint)details.append(el("p","filepath",m.origin_hint));
  if(m.date_taken)details.append(el("div","filepath","Aufnahme: "+m.date_taken));
  info.append(details);
  if(m.copy_hint)info.append(el("p","filepath",m.copy_hint));
  if(m.links>1)info.append(el("p","hint","Hardlink – keine automatische Verschiebung."));
  const actions=el("div","member-actions");
  if((g&&!m.keeper)||(!g&&m.comparison_group)){
    const btn=el("button","secondary","Vergleichen");btn.onclick=()=>comparePair(g?g.id:m.comparison_group,m.id,g?g.generation:m.generation);actions.append(btn);
  }
  if(g&&canMove(m)){
    const btn=el("button","danger","In Quarantäne");btn.onclick=()=>move(g,m);actions.append(btn);
  }
  if(actions.children.length)info.append(actions);
  card.append(info);
  if(g&&canMove(m)){
    const label=el("label","select-box"),box=el("input");
    box.type="checkbox";box.dataset.file=m.id;box.checked=selection.has(m.id);
    box.setAttribute("aria-label","Auswählen: "+filename);
    box.onchange=()=>{toggleSelection(g,m,box.checked);syncSelection();};
    label.append(box);card.classList.toggle("selected",box.checked);card.append(label);
  }
  return card;
}
function groupCard(g){
  const section=el("section","group card"),head=el("div","group-head"),title=el("div"),name=g.kind==="exact"?"Dateien":"ähnliche Fotos";
  title.append(el("h3","",g.count+" "+name));
  const side=el("div","group-side"),pick=el("button","secondary select-group","Angezeigte auswählen");
  pick.type="button";
  pick.onclick=()=>{
    const boxes=[...section.querySelectorAll(".select-box input")];
    if(boxes.every(b=>b.checked))for(const b of boxes){b.checked=false;b.onchange();}
    else selectBoxes(boxes);
  };
  side.append(el("span","group-tag",g.kind==="exact"?bytes(g.saving)+" potenziell frei":bytes(g.potential_saving)+" · nur nach Prüfung"),pick);
  head.append(title,side);
  const keeper=g.members.find(m=>m.keeper)||null;
  const versus=el("div","versus"),grid=el("div","member-grid");
  if(keeper){const kept=el("div","kept");kept.append(memberCard(g,keeper,keeper));versus.append(kept);}
  else versus.classList.add("no-keeper");
  for(const m of g.members)if(m!==keeper)grid.append(memberCard(g,m,keeper));
  versus.append(grid);
  section.append(head,versus);
  let shown=g.members.length;
  if(shown<g.count){
    const bar=el("div","morebar"),button=el("button","secondary","Weitere Dateien anzeigen ("+(g.count-shown)+")");
    button.onclick=async()=>{
      button.disabled=true;
      try{
        const result=await request("/api/groups/"+g.id+"?offset="+shown+"&generation="+encodeURIComponent(g.generation));
        for(const m of result.members)grid.append(memberCard(g,m,keeper));
        shown+=result.members.length;
        syncSelection();
        if(shown>=result.count||!result.members.length)bar.remove();else button.textContent="Weitere Dateien anzeigen ("+(result.count-shown)+")";
      }catch(e){toast(e.message);}finally{button.disabled=false;}
    };
    bar.append(button);section.append(bar);
  }
  return section;
}
function historyRecord(item){
  const r=el("div","record"),a=el("div"),actions=el("div","actions"),labels={quarantined:"In Quarantäne",restored:"Wiederhergestellt",failed:"Nicht verschoben",pending:"Ausstehend",restore_pending:"Ausstehend",delete_pending:"Ausstehend",deleted:"Gelöscht",manual:"Manuell prüfen"};
  a.append(el("strong","",item.original),el("p","",item.created+" · "+item.destination));if(item.note)a.append(el("p","",item.note));
  actions.append(el("span","status-label",labels[item.state]||item.state));
  if(item.state==="quarantined"&&status.allow_moves&&status.quarantine_ok){const btn=el("button","secondary","Wiederherstellen");btn.onclick=()=>restore(item);const del=el("button","danger","Endgültig löschen");del.onclick=()=>deleteOne(item);actions.append(btn,del);}
  r.append(a,actions);return r;
}
function issueRecord(item){const r=el("div","record"),a=el("div");a.append(el("strong","",item.path),el("p","",item.reason));r.append(a);return r;}
const views={
  exact:["Identische Dateien","Gleicher Dateiinhalt, unabhängig von Dateiname und Ordner."],
  similar:["Ähnliche Fotos","Visuelle Kandidaten mit Behalten-Vorschlag. Auch unterschiedliche Fotos können ähnlich sein."],
  quality:["Bildqualität","Technische Bewertung aller analysierten Fotos. Unschärfe-Hinweise sind keine sicheren Fehlernachweise."],
  whatsapp:["WhatsApp-Hinweise","Dateinamen, Ordner und mögliche verkleinerte Kopien, die in ähnlichen Gruppen auffallen."],
  moves:["Quarantäne","Verschobene Dateien wiederherstellen oder endgültig löschen."],
  issues:["Scan-Hinweise","Dateien oder Verzeichnisse, die nicht vollständig ausgewertet werden konnten."]
};
function configureFilter(){
  const kind=filters[tab];
  show($("filterWrap"),!!kind);
  show($("extensionWrap"),tab==="exact");
  if(kind){
    $("qualityFilter").replaceChildren();
    for(const [value,name] of kind){const option=el("option","",name);option.value=value;$("qualityFilter").append(option);}
  }
}
async function loadView(){
  const key=++viewSequence,which=tab;loading=key;
  const v=views[which];
  $("viewTitle").textContent=v[0];$("viewDescription").textContent=v[1];$("viewSummary").textContent="";
  const groups=which==="exact"||which==="similar",review=which==="quality"||which==="whatsapp";
  show($("search").parentElement,groups||review);show($("filterWrap"),review);show($("extensionWrap"),which==="exact");$("extensionFilter").disabled=!status.ready;show($("pagination"),false);
  const banner=$("banner");
  banner.textContent=which==="similar"?"Behalten ist eine Empfehlung aus KI-Qualität (wenn verfügbar), Auflösung, Kantenschärfe, EXIF und Belichtung. Ähnliche Fotos können eigenständige Erinnerungen sein.":
    which==="quality"?"Unschärfe kann gewollt sein. Die KI bewertet technische Bildqualität, nicht Motiv oder Erinnerungswert. Einzelbilder ohne Vergleichsgruppe werden hier nicht verschoben.":
    which==="whatsapp"?"WhatsApp-Hinweise beruhen auf Pfad und Dateiname. Verkleinerte Kopien ohne Metadaten können auch aus anderen Quellen stammen.":
    which==="moves"&&!status.allow_moves?"Verschieben, Wiederherstellen und Löschen sind nur für Administratoren im Quarantänemodus möglich.":"";
  show(banner,!!banner.textContent);
  if((groups||review)&&!status.ready){
    empty(status.running?"Analyse läuft":"Bereit für einen Scan",status.running?"Die Ergebnisse erscheinen nach Abschluss.":"Starte die vollständige Analyse, um Fotoergebnisse zu erhalten.");loading=0;return;
  }
  try{
    const q=encodeURIComponent($("search").value);
    const query=groups?"/api/groups?kind="+which+"&page="+page+"&q="+q+(which==="exact"?"&ext="+encodeURIComponent(exactExtension):""):
      review?"/api/quality?kind="+encodeURIComponent($("qualityFilter").value)+"&page="+page+"&q="+q:"/api/"+which+"?page="+page;
    const d=await request(query);
    if(key!==loading||which!==tab)return;
    if(which==="exact"){
      const selector=$("extensionFilter"),values=Array.isArray(d.extensions)?d.extensions:[];
      // Keep selection when present; after a new scan remove stale choices and reload all.
      if(exactExtension&&!values.includes(exactExtension)){exactExtension="";page=1;loading=0;return loadView();}
      const all=el("option","","Alle Dateiendungen");all.value="";
      selector.replaceChildren(all);
      for(const value of values){const option=el("option","",value.toUpperCase());option.value=value;selector.append(option);}
      selector.value=exactExtension;selector.disabled=false;
    }
    const total=d.total,limit=groups?8:review?12:100,pages=Math.max(1,Math.ceil(total/limit));
    if(page>pages){page=pages;loading=0;return loadView();}
    const saving=$("metricSaving").textContent;
    $("viewSummary").textContent=total?fmt.format(total)+" "+(groups?"Gruppen":"Einträge")+(which==="exact"&&!exactExtension&&!$("search").value&&saving!=="–"?" · "+saving+" sparbar":""):"";
    if(!total){
      empty(groups?"Keine Gruppen gefunden":review?"Keine passenden Dateien":which==="moves"?"Quarantäne ist leer":"Keine Scan-Hinweise",
            groups?(which==="exact"?"Wähle eine andere Dateiendung oder einen anderen Suchbegriff.":"Ein anderer Suchpfad oder eine andere Ähnlichkeitseinstellung kann weitere Kandidaten finden."):
             review?"Wähle einen anderen Filter oder Suchbegriff.":which==="moves"?"Es wurden noch keine Dateien verschoben.":"Es liegen keine protokollierten Auffälligkeiten vor.");
    }else if(groups){$("content").replaceChildren(...d.groups.map(groupCard));}
    else if(review){
      const grid=el("div","review-grid");
      for(const m of d.items)grid.append(memberCard(null,{...m,generation:d.generation}));
      $("content").replaceChildren(grid);
    }else{
      const list=el("div","card records");
      for(const item of d.items)list.append(which==="moves"?historyRecord(item):issueRecord(item));
      $("content").replaceChildren(list);
      const ids=which==="moves"?d.quarantined||[]:[];
      if(ids.length&&status.allow_moves&&status.quarantine_ok){
        const bar=el("div","quarantine-toolbar"),btn=el("button","danger","Quarantäne leeren ("+fmt.format(ids.length)+")");
        btn.onclick=()=>emptyQuarantine(ids);bar.append(btn);$("content").prepend(bar);
      }
    }
    syncSelection();
    show($("pagination"),pages>1);
    $("pageInfo").textContent="Seite "+page+" / "+pages+" · "+fmt.format(total)+" "+(groups?"Gruppen":"Einträge");
    $("prev").disabled=page===1;$("next").disabled=page>=pages;
  }catch(e){if(key===loading)empty("Ergebnisse nicht verfügbar",e.message);}finally{if(key===loading)loading=0;}
}
for(const b of document.querySelectorAll(".nav"))b.onclick=()=>{
  for(const n of document.querySelectorAll(".nav")){n.classList.toggle("active",n===b);if(n===b)n.setAttribute("aria-current","page");else n.removeAttribute("aria-current");}
  if(tab!==b.dataset.tab&&!moving)selection.clear();
  tab=b.dataset.tab;page=1;$("search").value="";configureFilter();loadView();
};
$("selectPage").onclick=()=>selectBoxes($("content").querySelectorAll(".select-box input"));
$("clearSelection").onclick=()=>{selection.clear();syncSelection();};
$("moveSelected").onclick=moveSelected;
$("qualityFilter").onchange=()=>{page=1;loadView();};
$("extensionFilter").onchange=()=>{exactExtension=$("extensionFilter").value;page=1;loadView();};
$("navToggle").onclick=()=>{
  const collapsed=document.body.classList.toggle("nav-collapsed");
  $("navToggle").setAttribute("aria-expanded",String(!collapsed));
};
$("search").addEventListener("input",()=>{clearTimeout(searchTimer);searchTimer=setTimeout(()=>{page=1;loadView();},300);});
$("prev").onclick=()=>{page=Math.max(1,page-1);loadView();};$("next").onclick=()=>{page++;loadView();};
$("start").onclick=async()=>{try{await request("/api/scan",{threshold:Number($("threshold").value)});toast("Analyse gestartet. Der Browser kann geschlossen werden.");await poll();await loadView();}catch(e){toast(e.message);}};
$("stop").onclick=async()=>{try{await request("/api/stop",{});await poll();toast("Scan wird an der nächsten sicheren Stelle gestoppt.");}catch(e){toast(e.message);}};
$("logout").onclick=async()=>{const btn=$("logout");btn.disabled=true;try{await request("/api/logout",{});window.location.replace("/login");}catch(e){toast(e.message);btn.disabled=false;}};
window.addEventListener("pageshow",event=>{if(event.persisted)window.location.reload();});
(async()=>{configureFilter();await poll();if(status.threshold)$("threshold").value=status.threshold;await loadView();setInterval(poll,2300);})();
