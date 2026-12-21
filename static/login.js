"use strict";
const form=document.getElementById("loginForm");
const user=document.getElementById("username");
const password=document.getElementById("password");
const toggle=document.getElementById("togglePassword");
const error=document.getElementById("loginError");
const submit=document.getElementById("loginSubmit");
const submitText=document.getElementById("submitText");
toggle.addEventListener("click",()=>{
  const visible=password.type==="password";
  password.type=visible?"text":"password";
  toggle.textContent=visible?"Verbergen":"Anzeigen";
  toggle.setAttribute("aria-label",visible?"Passwort verbergen":"Passwort anzeigen");
  toggle.setAttribute("aria-pressed",String(visible));
  password.focus();
});
form.addEventListener("submit",async event=>{
  event.preventDefault();
  if(submit.disabled)return;
  error.hidden=true;
  submit.disabled=true;
  submitText.textContent="Anmeldung läuft …";
  try{
    const reply=await fetch("/api/login",{
      method:"POST",headers:{"Content-Type":"application/json","X-Foto-Action":"1"},
      body:JSON.stringify({username:user.value.trim(),password:password.value}),
      credentials:"same-origin",cache:"no-store"
    });
    let payload={};
    try{payload=await reply.json();}catch{}
    if(!reply.ok)throw Error(typeof payload.detail==="string"?payload.detail:"Anmeldung nicht möglich. Bitte versuche es erneut.");
    password.value="";
    window.location.replace(payload.must_change?"/account":"/");
  }catch(e){
    error.textContent=e.message==="Failed to fetch"?"Die Synology ist gerade nicht erreichbar. Bitte prüfe die Verbindung.":e.message;
    error.hidden=false;
    password.select();
    password.focus();
  }finally{
    submit.disabled=false;
    submitText.textContent="Anmelden";
  }
});
window.addEventListener("pageshow",event=>{if(event.persisted){password.value="";error.hidden=true;}});
