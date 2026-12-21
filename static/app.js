"use strict";
const $=id=>document.getElementById(id);
const fmt=new Intl.NumberFormat("de-DE");
const el=(tag,cls,txt)=>{const a=document.createElement(tag);if(cls)a.className=cls;if(txt!==undefined)a.textContent=txt;return a;};
const show=(a,yes=true)=>a.classList.toggle("hidden",!yes);
let tab="exact",page=1,status={},statusKey="",loading=0,viewSequence=0,searchTimer,toastTimer,dialogResolve=null,pollInFlight=null;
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
    $("start").disabled=s.running||!s.root_ok||!s.can_scan;
    $("stop").disabled=s.cancel_requested;
    show($("stop"),s.running&&s.can_scan);
    $("threshold").disabled=s.running||!s.can_scan;
    show($("download"),s.ready);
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
function confirmAction(title,text,label){
  const b=modal(title);b.append(el("p","confirm-copy",text));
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
async function move(group,member){
  if(!await confirmAction("In Quarantäne verschieben?","Die Datei „"+member.path+"“ wird aus Synology Photos in den separaten Quarantäneordner verschoben. Alben und Freigaben können betroffen sein. Fehlbedienung oder eine später geleerte Quarantäne kann zu Datenverlust führen. Prüfe dein unabhängiges Backup und die Behalten-Datei.","Datei verschieben"))return;
  try{await request("/api/quarantine",{group_id:group.id,file_id:member.id,generation:group.generation,confirm:true});toast("Datei in Quarantäne verschoben.");await poll();await refreshSummary();await loadView();}catch(e){toast(e.message);await poll();}
}
async function restore(item){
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
function memberCard(g,m){
  const card=el("article","member"+(m.keeper?" keeper":""));
  card.append(photoElement(m));
  const info=el("div","member-info"),filename=m.path.split("/").pop();
  const badge=g?(m.keeper?"✓ Behalten-Vorschlag":g.kind==="exact"?"Exakte Kopie":"pHash-Abstand: "+m.distance+" / 64 Bit"):(m.wa_hint?"WhatsApp-Hinweis":(blurName[m.blur_status]||"Datei"));
  if(g)info.append(el("span","pill",badge));
  info.append(el("div","filename",filename),el("div","filepath",m.path),tags(m));
  const specs=el("div","specs");
  for(const [label,value] of [
    ["Größe",bytes(m.size)],["Auflösung",resolution(m)],["KI-Qualität",score(m.ai_quality)],["Behalten-Wert",score(m.score)],
    ["EXIF-Felder",number(m.exif_points)],["Kantenschärfe",number(m.sharp)],["Nicht geclippt",exposure(m)]
  ]){
    const n=el("div","",label);n.append(el("b","",value));specs.append(n);
  }
  info.append(specs);
  if(m.origin_hint)info.append(el("p","filepath",m.origin_hint));
  if(m.date_taken)info.append(el("div","filepath","Aufnahme: "+m.date_taken));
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
  card.append(info);return card;
}
function groupCard(g){
  const section=el("section","group card"),head=el("div","group-head"),title=el("div"),name=g.kind==="exact"?"Identische Dateien":"Visuell ähnliche Fotos";
  title.append(el("h3","",name+" · "+g.count+" Dateien"),el("p","group-sub",g.kind==="exact"?"Inhaltsgleichheit über SHA-256":"Alle Kandidaten wurden direkt mit der empfohlenen Referenz verglichen."));
  head.append(title,el("span","group-tag",g.kind==="exact"?bytes(g.saving)+" potenziell frei":bytes(g.potential_saving)+" · nur nach Prüfung"));
  const grid=el("div","member-grid");
  for(const m of g.members)grid.append(memberCard(g,m));
  section.append(head,grid);
  let shown=g.members.length;
  if(shown<g.count){
    const bar=el("div","morebar"),button=el("button","secondary","Weitere Dateien anzeigen ("+(g.count-shown)+")");
    button.onclick=async()=>{
      button.disabled=true;
      try{
        const result=await request("/api/groups/"+g.id+"?offset="+shown+"&generation="+encodeURIComponent(g.generation));
        for(const m of result.members)grid.append(memberCard(g,m));
        shown+=result.members.length;
        if(shown>=result.count||!result.members.length)bar.remove();else button.textContent="Weitere Dateien anzeigen ("+(result.count-shown)+")";
      }catch(e){toast(e.message);}finally{button.disabled=false;}
    };
    bar.append(button);section.append(bar);
  }
  return section;
}
function historyRecord(item){
  const r=el("div","record"),a=el("div"),actions=el("div","actions"),labels={quarantined:"In Quarantäne",restored:"Wiederhergestellt",failed:"Nicht verschoben",pending:"Ausstehend",restore_pending:"Ausstehend",manual:"Manuell prüfen"};
  a.append(el("strong","",item.original),el("p","",item.created+" · "+item.destination));if(item.note)a.append(el("p","",item.note));
  actions.append(el("span","status-label",labels[item.state]||item.state));
  if(item.state==="quarantined"&&status.allow_moves&&status.quarantine_ok){const btn=el("button","secondary","Wiederherstellen");btn.onclick=()=>restore(item);actions.append(btn);}
  r.append(a,actions);return r;
}
function issueRecord(item){const r=el("div","record"),a=el("div");a.append(el("strong","",item.path),el("p","",item.reason));r.append(a);return r;}
const views={
  exact:["Identische Dateien","Gleicher Dateiinhalt, unabhängig von Dateiname und Ordner."],
  similar:["Ähnliche Fotos","Visuelle Kandidaten mit Behalten-Vorschlag. Auch unterschiedliche Fotos können ähnlich sein."],
  quality:["Bildqualität","Technische Bewertung aller analysierten Fotos. Unschärfe-Hinweise sind keine sicheren Fehlernachweise."],
  whatsapp:["WhatsApp-Hinweise","Dateinamen, Ordner und mögliche verkleinerte Kopien, die in ähnlichen Gruppen auffallen."],
  moves:["Quarantäne","Verlauf kontrollierter, wiederherstellbarer Verschiebungen. Kein endgültiges Löschen."],
  issues:["Scan-Hinweise","Dateien oder Verzeichnisse, die nicht vollständig ausgewertet werden konnten."]
};
function configureFilter(){
  const kind=filters[tab];
  show($("filterWrap"),!!kind);
  if(kind){
    $("qualityFilter").replaceChildren();
    for(const [value,name] of kind){const option=el("option","",name);option.value=value;$("qualityFilter").append(option);}
  }
}
async function loadView(){
  const key=++viewSequence,which=tab;loading=key;
  const v=views[which];
  $("viewTitle").textContent=v[0];$("viewDescription").textContent=v[1];
  const groups=which==="exact"||which==="similar",review=which==="quality"||which==="whatsapp";
  show($("search").parentElement,groups||review);show($("filterWrap"),review);show($("pagination"),false);
  const banner=$("banner");
  banner.textContent=which==="similar"?"Behalten ist eine Empfehlung aus KI-Qualität (wenn verfügbar), Auflösung, Kantenschärfe, EXIF und Belichtung. Ähnliche Fotos können eigenständige Erinnerungen sein.":
    which==="quality"?"Unschärfe kann gewollt sein. Die KI bewertet technische Bildqualität, nicht Motiv oder Erinnerungswert. Einzelbilder ohne Vergleichsgruppe werden hier nicht verschoben.":
    which==="whatsapp"?"WhatsApp-Hinweise beruhen auf Pfad und Dateiname. Verkleinerte Kopien ohne Metadaten können auch aus anderen Quellen stammen.":
    which==="moves"&&!status.allow_moves?"Verschieben und Wiederherstellen sind nur für Administratoren im Quarantänemodus möglich.":"";
  show(banner,!!banner.textContent);
  if((groups||review)&&!status.ready){
    empty(status.running?"Analyse läuft":"Bereit für einen Scan",status.running?"Die Ergebnisse erscheinen nach Abschluss.":"Starte die vollständige Analyse, um Fotoergebnisse zu erhalten.");loading=0;return;
  }
  try{
    const q=encodeURIComponent($("search").value);
    const query=groups?"/api/groups?kind="+which+"&page="+page+"&q="+q:
      review?"/api/quality?kind="+encodeURIComponent($("qualityFilter").value)+"&page="+page+"&q="+q:"/api/"+which+"?page="+page;
    const d=await request(query);
    if(key!==loading||which!==tab)return;
    const total=d.total,limit=groups?8:review?12:100,pages=Math.max(1,Math.ceil(total/limit));
    if(page>pages){page=pages;loading=0;return loadView();}
    if(!total){
      empty(groups?"Keine Gruppen gefunden":review?"Keine passenden Dateien":which==="moves"?"Quarantäne ist leer":"Keine Scan-Hinweise",
            groups?"Ein anderer Suchpfad oder eine andere Ähnlichkeitseinstellung kann weitere Kandidaten finden.":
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
    }
    show($("pagination"),pages>1);
    $("pageInfo").textContent="Seite "+page+" / "+pages+" · "+fmt.format(total)+" "+(groups?"Gruppen":"Einträge");
    $("prev").disabled=page===1;$("next").disabled=page>=pages;
  }catch(e){if(key===loading)empty("Ergebnisse nicht verfügbar",e.message);}finally{if(key===loading)loading=0;}
}
for(const b of document.querySelectorAll(".nav"))b.onclick=()=>{
  for(const n of document.querySelectorAll(".nav")){n.classList.toggle("active",n===b);if(n===b)n.setAttribute("aria-current","page");else n.removeAttribute("aria-current");}
  tab=b.dataset.tab;page=1;$("search").value="";configureFilter();loadView();
};
$("qualityFilter").onchange=()=>{page=1;loadView();};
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
