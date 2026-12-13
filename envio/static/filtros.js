// Filtros por colección (biblioteca de Komga), género, edad, tipo, guion y dibujo, comunes a «Enviar» y «Recibir».
// Cada elemento de la lista lleva x.m = {biblioteca: "", generos: [], edad: "", tipo: "", guion: [], dibujo: []}.
// Un filtro sin opciones en esa página (p. ej. la colección en «Recibir») no se muestra.
const FILTROS = [["biblioteca", "Colección"], ["generos", "Género"], ["edad", "Edad"], ["tipo", "Tipo"],
                 ["guion", "Guion"], ["dibujo", "Dibujo"]];
const ORDEN_EDAD = ["infantil", "juvenil", "adultos", "+18"];
const EDAD_KOMGA = {7: "infantil", 12: "juvenil", 16: "adultos", 18: "+18"};
const TIPOS = ["Manga", "Manhwa", "Manhua", "BD franco-belga", "Cómic español", "Cómic USA", "Cómic británico",
               "Fumetti", "Historieta argentina", "Cómic latinoamericano"];

function crearFiltros(cont, alCambiar) {
  cont.innerHTML = `<details id="filtros"><summary>Filtros <span id="filtros_n" class="etq ac" hidden></span></summary>
    <div class="filtros">${FILTROS.map(([k, t]) => `<label>${t}<select id="f_${k}"><option value="">—</option></select></label>`).join("")}
    <button id="f_limpiar">Quitar</button></div></details>`;
  const cambio = () => {
    const n = FILTROS.filter(([k]) => $("#f_" + k).value).length;
    $("#filtros_n").hidden = !n; $("#filtros_n").textContent = n;
    localStorage.setItem("filtros_" + location.pathname, JSON.stringify(valoresFiltros()));
    alCambiar();
  };
  FILTROS.forEach(([k]) => $("#f_" + k).onchange = cambio);
  $("#f_limpiar").onclick = () => { FILTROS.forEach(([k]) => $("#f_" + k).value = ""); cambio(); };
}

function valoresFiltros() {
  return Object.fromEntries(FILTROS.map(([k]) => [k, $("#f_" + k) ? $("#f_" + k).value : ""]));
}

function opcionesFiltros(lista) {
  const guardado = JSON.parse(localStorage.getItem("filtros_" + location.pathname) || "{}");
  for (const [k] of FILTROS) {
    const sel = $("#f_" + k), v = sel.value || guardado[k] || "", cuenta = {};
    for (const x of lista) for (const o of [].concat(x.m && x.m[k] || [])) if (o) cuenta[o] = (cuenta[o] || 0) + 1;
    let ops = Object.keys(cuenta);
    if (k === "edad") ops.sort((a, b) => ORDEN_EDAD.indexOf(a) - ORDEN_EDAD.indexOf(b));
    else ops.sort((a, b) => a.localeCompare(b, "es"));
    if (v && !ops.includes(v)) ops.unshift(v);
    sel.innerHTML = '<option value="">—</option>' + ops.map(o => `<option value="${esc(o)}">${esc(o)} (${cuenta[o] || 0})</option>`).join("");
    sel.value = v;
    sel.closest("label").hidden = !ops.length;
  }
  const n = FILTROS.filter(([k]) => $("#f_" + k).value).length;
  $("#filtros_n").hidden = !n; $("#filtros_n").textContent = n;
}

function pasaFiltros(x) {
  const f = valoresFiltros();
  return FILTROS.every(([k]) => !f[k] || [].concat(x.m && x.m[k] || []).includes(f[k]));
}

function chipsFicha(m) {   // etiquetas para la ficha
  if (!m) return "";
  return [m.tipo, m.edad && "Edad: " + m.edad, ...(m.generos || [])].filter(Boolean)
    .map(t => `<span class="etq">${esc(t)}</span>`).join(" ");
}

// «Komga» o, sin Komga (CARPETAS en el .env), «la biblioteca»: lo usan los textos de las páginas.
let BIB = "Komga";
function ponerBiblioteca(d) {
  if (!d || d.biblioteca !== "carpetas" || BIB !== "Komga") return;
  BIB = "la biblioteca";
  document.querySelectorAll("[data-bib]").forEach(e => e.textContent = e.dataset.bib);
}

// Pestañas de las partes que no se usan (MODOS en el .env), fuera.
fetch("/api/estado").then(r => r.json()).then(d => {
  ponerBiblioteca(d);
  const m = d.modos || ["enviar", "recibir"];
  document.querySelectorAll("nav.paginas a").forEach(a => {
    const p = a.getAttribute("href");
    if ((p === "/" && !m.includes("enviar")) || (p === "/recibir" && !m.includes("recibir"))) a.remove();
  });
}).catch(() => {});
