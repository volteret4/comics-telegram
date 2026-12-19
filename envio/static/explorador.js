// Elegir una carpeta de este equipo (el navegador no da rutas): elegirCarpeta(titulo, desde) -> Promise<ruta|null>.
// En la app de Android, el selector de carpetas del sistema; si no, un explorador con /api/configurar/carpetas
// (que solo responde desde el propio equipo, o con usuario y contraseña).
(() => {
  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
  let dlg, resolver;
  const q = s => dlg.querySelector(s);

  function montar() {
    dlg = document.createElement("dialog");
    dlg.className = "explorador";
    dlg.innerHTML = `<b class="exp_titulo">Elige una carpeta</b>
      <div class="exp_fila"><input class="exp_ruta" type="text" spellcheck="false"><button class="exp_ir">Ir</button></div>
      <div class="exp_lista"></div>
      <div class="exp_fila exp_botones"><button class="exp_cancelar">Cancelar</button>
        <span><button class="exp_subir">↑ Subir</button> <button class="exp_elegir pri">Elegir esta carpeta</button></span></div>`;
    document.body.append(dlg);
    q(".exp_ir").onclick = () => explorar(q(".exp_ruta").value);
    q(".exp_ruta").onkeydown = e => { if (e.key === "Enter") explorar(q(".exp_ruta").value); };
    q(".exp_cancelar").onclick = () => { dlg.close(); resolver(null); };
    q(".exp_elegir").onclick = () => { const r = q(".exp_ruta").value.trim(); if (!r) return; dlg.close(); resolver(r); };
    dlg.addEventListener("cancel", () => resolver(null));
  }

  async function explorar(ruta) {
    let j;
    try {
      const r = await fetch("/api/configurar/carpetas?ruta=" + encodeURIComponent(ruta || ""));
      if (r.status === 403) throw new Error("Las carpetas solo se pueden explorar desde el propio equipo (http://localhost): escribe la ruta.");
      j = await r.json();
    } catch (e) { j = {error: e.message}; }
    if (j.error) { alert(j.error); return; }
    q(".exp_ruta").value = j.ruta;
    q(".exp_subir").disabled = j.padre === null;
    q(".exp_subir").onclick = () => explorar(j.padre);
    q(".exp_lista").innerHTML = j.carpetas.length ? j.carpetas.map(c => `<div data-r="${esc(c)}">📁 ${esc(j.ruta ? c.replace(/[\\/]+$/, "").split(/[\\/]/).pop() : c)}</div>`).join("")
      : `<p class="mute" style="padding:10px">No hay carpetas dentro.</p>`;
    q(".exp_lista").querySelectorAll("div").forEach(x => x.onclick = () => explorar(x.dataset.r));
  }

  window.elegirCarpeta = (titulo, desde) => {
    if (window.ComicsAndroid && ComicsAndroid.elegirCarpeta) {      // el selector de Android
      return new Promise(res => {
        window.__carpetaElegida = r => { window.__carpetaElegida = null; res(r || null); };
        ComicsAndroid.elegirCarpeta();
      });
    }
    if (!dlg) montar();
    q(".exp_titulo").textContent = titulo || "Elige una carpeta";
    dlg.showModal();
    explorar(desde || "");
    return new Promise(res => resolver = res);
  };
})();
