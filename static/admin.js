"use strict";
const $=id=>document.getElementById(id);
const show=(n,yes=true)=>n.classList.toggle("hidden",!yes);
const el=(tag,cls,txt)=>{const a=document.createElement(tag);if(cls)a.className=cls;if(txt!==undefined)a.textContent=txt;return a;};
let me={},settings={},chosen=[],currentPath="",editing=null;
const roles={admin:"Administrator",operator:"Bearbeiter",viewer:"Betrachter"};
const titles={account:"Mein Konto",users:"Benutzerverwaltung",targets:"Scanordner",mode:"Betriebsmodus",updates:"Software-Updates",protocol:"Protokoll"};
async function api(path,data,raw=false){
  const options=data===undefined?{}:{method:"POST",headers:{"X-Foto-Action":"1","Content-Type":raw?"application/zip":"application/json"},body:raw?data:JSON.stringify(data)};
  const r=await fetch(path,options);
  if(r.status===401){location.replace("/login");throw Error("Bitte erneut anmelden.");}
  let payload={};try{payload=await r.json();}catch{}
  if(!r.ok)throw Error(typeof payload.detail==="string"?payload.detail:"Anfrage fehlgeschlagen ("+r.status+").");
  return payload;
}
function message(text,error=false){$("message").textContent=text;$("message").className=error?"notice error":"notice";show($("message"));}
function section(name){for(const key of Object.keys(titles))show($("section-"+key),name===key);document.querySelectorAll("[data-section]").forEach(n=>{const active=n.dataset.section===name;n.classList.toggle("active",active);if(active)n.setAttribute("aria-current","page");else n.removeAttribute("aria-current");});$("pageTitle").textContent=titles[name];show($("message"),false);}
async function run(form,fn){const submit=form.querySelector('button[type="submit"]');if(submit.disabled)return;submit.disabled=true;try{await fn();}catch(e){message(e.message,true);}finally{submit.disabled=false;}}
async function loadUsers(){
  const data=await api("/api/admin/users");$("userList").replaceChildren();
  for(const u of data.users){const row=el("div","user-row");const info=el("div");info.append(el("strong","",u.username+(u.id===me.id?" (du)":"")),el("small","",roles[u.role]+" · "+(u.active?"Aktiv":"Gesperrt")+(u.must_change?" · Passwortwechsel erforderlich":"")));row.append(info);
    if(u.id!==me.id){const b=el("button","secondary","Bearbeiten");b.onclick=()=>{editing=u;$("editTitle").textContent=u.username+" bearbeiten";$("editRole").value=u.role;$("editActive").checked=!!u.active;$("resetPassword").value="";$("editError").textContent="";$("editDialog").showModal();};row.append(b);} $("userList").append(row);}
}
function renderChosen(){
  $("selectedFolders").replaceChildren();
  for(const p of chosen){const row=el("div","selected-item");row.append(el("span","",p?"Photos / "+p:"Photos (gesamtes Archiv)"));const b=el("button","","×");b.setAttribute("aria-label","Ordner entfernen");b.onclick=()=>{chosen=chosen.filter(x=>x!==p);renderChosen();};row.append(b);$("selectedFolders").append(row);}
  if(!chosen.length)$("selectedFolders").append(el("p","muted","Noch kein Ordner ausgewählt."));
}
async function loadFolders(path=""){
  const res=await api("/api/admin/folders?path="+encodeURIComponent(path));currentPath=res.path;$("currentFolder").textContent="Photos / "+path;$("parentFolder").disabled=!path;$("folderList").replaceChildren();
  for(const f of res.folders){const b=el("button","folder-item","▣  "+f.name);b.append(el("span","","›"));b.onclick=()=>loadFolders(f.path).catch(e=>message(e.message,true));$("folderList").append(b);}
  if(!res.folders.length)$("folderList").append(el("p","muted","Keine weiteren Unterordner."));
}
async function loadSettings(){settings=await api("/api/admin/settings");chosen=settings.targets.slice();renderChosen();document.querySelectorAll('input[name="mode"]').forEach(r=>{r.checked=r.value===settings.mode;r.disabled=r.value==="quarantine"&&!settings.worker_available;});updateModeWarning();$("activeVersion").textContent=settings.version;$("aboutVersion").textContent=settings.version;$("previousVersion").textContent=settings.release.previous||"Keine";$("rollback").disabled=!settings.release.previous||!settings.update_enabled;$("updateForm").querySelector("button").disabled=!settings.update_enabled;}
document.querySelectorAll("[data-section]").forEach(b=>b.onclick=async()=>{section(b.dataset.section);try{if(b.dataset.section==="protocol")await loadProtocol();if(b.dataset.section==="users")await loadUsers();if(["targets","mode","updates"].includes(b.dataset.section))await loadSettings();if(b.dataset.section==="targets")await loadFolders();}catch(e){message(e.message,true);}});
let protocolEntries=[],protocolRequest=0,protocolBusy=false;
function renderProtocol(){
  const query=$("protocolFilter").value.toLocaleLowerCase("de");
  const lines=protocolEntries.filter(line=>!query||line.toLocaleLowerCase("de").includes(query));
  const output=$("protocolOutput"),atBottom=output.scrollHeight-output.scrollTop-output.clientHeight<60;
  const content=lines.join("\n")|| (query?"Keine passenden Einträge.":"Keine Protokolleinträge.");
  if(output.textContent!==content){output.textContent=content;if(atBottom)output.scrollTop=output.scrollHeight;}
}
async function loadProtocol(){
  const id=++protocolRequest,service=$("protocolService").value;
  protocolBusy=true;
  const status=$("protocolStatus");
  try{
    const result=await api("/api/admin/protocol?service="+encodeURIComponent(service)+"&lines="+$("protocolLines").value);
    if(id!==protocolRequest)return;
    protocolEntries=result.lines||[];
    status.textContent=result.available
      ?protocolEntries.length+" Zeilen · "+Math.ceil(result.size/1024)+" KiB"+(result.truncated?" · Ausschnitt":"")+" · aktualisiert "+new Date().toLocaleTimeString("de-DE")
      :service==="quarantine"?"Noch keine Datei vorhanden. Der optionale Dienst muss mindestens einmal gestartet sein.":"Noch keine Logdatei vorhanden. Start und Datenrechte prüfen.";
    $("protocolDownload").href="/api/admin/protocol/download?service="+encodeURIComponent(service);
    show($("protocolDownload"),result.available);
    renderProtocol();
  }catch(e){if(id===protocolRequest){protocolEntries=[];renderProtocol();status.textContent=e.message;show($("protocolDownload"),false);}}
  finally{if(id===protocolRequest)protocolBusy=false;}
}
$("protocolFilter").oninput=renderProtocol;
$("protocolService").onchange=()=>{protocolEntries=[];renderProtocol();show($("protocolDownload"),false);$("protocolStatus").textContent="Lade Protokoll …";loadProtocol();};
$("protocolLines").onchange=loadProtocol;
$("protocolRefresh").onclick=loadProtocol;
$("protocolTest").onclick=async()=>{
  const b=$("protocolTest"),result=$("protocolTestResult");b.disabled=true;
  try{
    const r=await api("/api/admin/protocol/test",{});
    result.textContent="Testreferenz "+r.reference+" an STDOUT und STDERR gesendet. Suche sie unter Container → Details → Protokoll.";
    result.className="notice";
    $("protocolService").value="web";$("protocolFilter").value="";await loadProtocol();
  }catch(e){result.textContent=e.message;result.className="notice error";}
  finally{show(result);b.disabled=false;}
};
setInterval(()=>{if(!$("section-protocol").classList.contains("hidden")&&$("protocolAuto").checked&&!protocolBusy&&!document.hidden)loadProtocol();},5000);
$("passwordForm").onsubmit=e=>{e.preventDefault();run(e.currentTarget,async()=>{if($("new").value!==$("repeat").value)throw Error("Die neuen Passwörter stimmen nicht überein.");await api("/api/password",{current:$("current").value,new:$("new").value});e.target.reset();if(me.must_change){location.replace("/");return;}message("Passwort geändert.");});};
$("addForm").onsubmit=e=>{e.preventDefault();run(e.currentTarget,async()=>{await api("/api/admin/users",{username:$("newUser").value,password:$("newUserPassword").value,role:$("newRole").value});e.target.reset();await loadUsers();message("Benutzer angelegt. Beim ersten Login ist ein Passwortwechsel erforderlich.");});};
$("closeEdit").onclick=()=>$("editDialog").close();
$("editForm").onsubmit=e=>{e.preventDefault();const button=e.target.querySelector("button");button.disabled=true;(async()=>{try{await api("/api/admin/users/"+editing.id,{role:$("editRole").value,active:$("editActive").checked,reset_password:$("resetPassword").value||null});$("editDialog").close();await loadUsers();message("Benutzer aktualisiert.");}catch(err){$("editError").textContent=err.message;}finally{button.disabled=false;}})();};
$("parentFolder").onclick=()=>loadFolders(currentPath.split("/").slice(0,-1).join("/")).catch(e=>message(e.message,true));
$("selectFolder").onclick=()=>{
  if(!currentPath)chosen=[""];
  else{
    chosen=chosen.filter(p=>p!=="");
    if(!chosen.some(p=>currentPath===p||currentPath.startsWith(p+"/"))){
      chosen=chosen.filter(p=>!p.startsWith(currentPath+"/"));
      chosen.push(currentPath);
    }
  }
  renderChosen();
};
$("saveTargets").onclick=async()=>{try{const r=await api("/api/admin/targets",{paths:chosen});chosen=r.targets;renderChosen();message("Scanordner gespeichert. Bitte einen neuen Scan starten.");}catch(e){message(e.message,true);}};
function updateModeWarning(){
  const quarantine=document.querySelector('input[name="mode"]:checked')?.value==="quarantine";
  show($("workerNotice"),!settings.worker_available);
  show($("riskWarning"),quarantine);
  show($("backupLabel"),quarantine);
  if(!quarantine)$("backupCheck").checked=false;
}
document.querySelectorAll('input[name="mode"]').forEach(r=>r.onchange=updateModeWarning);
$("modeForm").onsubmit=e=>{e.preventDefault();run(e.currentTarget,async()=>{const mode=document.querySelector('input[name="mode"]:checked')?.value;if(!mode)throw Error("Modus wählen.");if(mode==="quarantine"&&!$("backupCheck").checked)throw Error("Bitte Backup und Datenverlustrisiko ausdrücklich bestätigen.");if(!confirm(mode==="quarantine"?"Warnung: Im Schreibmodus können Dateien und Verknüpfungen verloren gehen. Wirklich aktivieren?":"Zum Nur-Lese-Modus wechseln?"))return;await api("/api/admin/mode",{mode,password:$("modePassword").value,confirm:true,backup_confirmed:$("backupCheck").checked});$("modePassword").value="";$("backupCheck").checked=false;message("Betriebsmodus gespeichert.");});};
function restartNotice(r){message("Version "+r.version+" wurde ausgewählt. Die Anwendung startet neu. Bitte melde dich erneut an.");setTimeout(()=>location.replace("/login"),6500);}
$("updateForm").onsubmit=e=>{e.preventDefault();run(e.currentTarget,async()=>{const file=$("updateFile").files[0];if(!file||file.size>12*1024*1024)throw Error("Bitte ein signiertes ZIP-Paket bis 12 MB wählen.");if(!confirm("Signiertes Update installieren und Anwendung neu starten?"))return;restartNotice(await api("/api/admin/update",file,true));});};
$("rollback").onclick=async()=>{if(!confirm("Vorherige Version aktivieren und Anwendung neu starten?"))return;try{restartNotice(await api("/api/admin/rollback",{confirm:true}));}catch(e){message(e.message,true);}};
$("logout").onclick=async()=>{try{await api("/api/logout",{});location.replace("/login");}catch(e){message(e.message,true);}};
(async()=>{try{me=await api("/api/me");$("identity").textContent=me.username+" · "+roles[me.role];$("version").textContent="Version "+me.version;show($("setupNotice"),!!me.must_change);show($("back"),!me.must_change);document.querySelectorAll(".admin-only").forEach(n=>show(n,me.role==="admin"&&!me.must_change));if(!me.must_change&&me.role==="admin"&&location.pathname==="/admin"){section("users");await loadUsers();}}catch(e){message(e.message,true);}})();
