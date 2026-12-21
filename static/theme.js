"use strict";
(() => {
  const button=document.getElementById("themeToggle");
  let choice;
  try { choice=localStorage.getItem("fotoarchiv-theme"); } catch {}
  const apply=dark=>{
    document.documentElement.dataset.theme=dark?"dark":"light";
    if(button){
      button.setAttribute("aria-pressed",String(dark));
      button.setAttribute("aria-label",dark?"Hellen Modus aktivieren":"Dunkelmodus aktivieren");
      button.title=dark?"Heller Modus":"Dunkelmodus";
    }
  };
  apply(choice==="dark" || (!choice && matchMedia("(prefers-color-scheme: dark)").matches));
  if(button)button.onclick=()=>{
    const dark=document.documentElement.dataset.theme!=="dark";
    apply(dark);
    try { localStorage.setItem("fotoarchiv-theme",dark?"dark":"light"); } catch {}
  };
})();
