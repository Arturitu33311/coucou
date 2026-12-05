#!/usr/bin/env python3
"""Pagina local para elegir que fondos rota cada perfil: `elegir.py` la abre en el navegador y escribe
rotacion.json (el servicio lo relee solo). Solo escucha en 127.0.0.1 y pide una clave que va en la direccion, para
que ninguna otra pagina abierta pueda leer ni cambiar nada."""
import json
import secrets
import subprocess
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import rotacion

PERFILES = ["daily", "work", "game", "school", "night"]
VISTAS = {".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".png": "image/png", ".gif": "image/gif"}


def ficha(carpeta):
    try:
        d = json.loads((Path(carpeta) / "project.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return d if isinstance(d, dict) else {}


def vista(carpeta):
    """La imagen de vista previa, sin salir de la carpeta del fondo."""
    nombre = Path(str(ficha(carpeta).get("preview", ""))).name
    ruta = Path(carpeta) / nombre
    return ruta if ruta.suffix.lower() in VISTAS and ruta.is_file() else None


def datos(cat, cfg):
    fondos = []
    for ident, (carpeta, tipo, titulo) in cat.items():
        d = ficha(carpeta)
        fondos.append({"id": ident, "tipo": tipo, "titulo": titulo, "etiquetas": [str(t) for t in d.get("tags", [])],
                       "clase": str(d.get("contentrating", ""))})
    perfiles = cfg.get("profiles", {})
    return {"fondos": sorted(fondos, key=lambda f: (f["etiquetas"][:1], f["titulo"].lower())),
            "perfiles": {p: [str(i) for i in perfiles.get(p, [])] for p in PERFILES}}


def guardar(ruta, cat, pedido):
    """Deja los patrones de video escritos a mano y cambia solo los ids del catalogo."""
    if not isinstance(pedido, dict):
        raise ValueError("pedido")
    try:
        cfg = json.loads(ruta.read_text())
    except FileNotFoundError:
        cfg = dict(rotacion.POR_DEFECTO)
    perfiles = dict(cfg.get("profiles", {}))
    for p in PERFILES:
        elegidos = pedido.get(p)
        if p == "night" and elegidos is None:
            elegidos = []
        if not isinstance(elegidos, list):
            raise ValueError(p)
        a_mano = [x for x in perfiles.get(p, []) if x not in cat and not str(x).isdigit()]
        perfiles[p] = [str(i) for i in elegidos if str(i) in cat] + a_mano
    cfg["profiles"] = perfiles
    ruta.parent.mkdir(parents=True, exist_ok=True)
    nuevo = ruta.with_suffix(".tmp")
    nuevo.write_text(json.dumps(cfg, indent=2) + "\n")
    nuevo.replace(ruta)


PAGINA = """<!doctype html><html lang="es"><meta charset="utf-8"><title>Fondos por modo</title>
<style>
body{margin:0;background:#121214;color:#eee;font:14px system-ui,sans-serif}
header{position:sticky;top:0;background:#1b1b1f;padding:12px 16px;display:flex;gap:12px;align-items:center;flex-wrap:wrap;z-index:1}
button{font:inherit;border:1px solid #444;background:#26262b;color:#eee;border-radius:8px;padding:6px 12px;cursor:pointer}
button.on{background:#2f6f4f;border-color:#4fa87a}
main{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:14px;padding:16px}
article{background:#1b1b1f;border-radius:10px;overflow:hidden}
img{width:100%;aspect-ratio:16/9;object-fit:cover;display:block;background:#000}
h2{font-size:13px;margin:8px 10px 2px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
p{margin:0 10px 8px;color:#999;font-size:12px}
.modos{display:flex;gap:4px;padding:0 8px 10px}.modos button{flex:1;padding:5px 0;font-size:12px}
#estado{color:#9c9}
</style>
<header><strong>Fondos por modo</strong><span id="cuenta"></span><button id="guardar">Guardar</button><span id="estado"></span>
<span style="color:#999">Un modo sin nada marcado usa todos.</span></header><main></main>
<script>
const clave = location.pathname.split("/")[1], NOMBRES = {daily:"Diario",work:"Trabajo",game:"Juego",school:"Escuela",night:"Noche"};
const el = (t, x) => { const e = document.createElement(t); if (x !== undefined) e.textContent = x; return e; };
fetch(`/${clave}/datos`).then(r => r.json()).then(({fondos, perfiles}) => {
  const marcados = Object.fromEntries(Object.entries(perfiles).map(([p, l]) => [p, new Set(l)]));
  const cuenta = () => document.getElementById("cuenta").textContent =
    Object.keys(NOMBRES).map(p => `${NOMBRES[p]}: ${marcados[p].size || "todos"}`).join(" · ");
  for (const f of fondos) {
    const a = el("article"), img = el("img"), modos = el("div");
    img.loading = "lazy"; img.src = `/${clave}/vista/${f.id}`; modos.className = "modos";
    const h = el("h2", f.titulo || f.id); h.title = f.titulo;
    const info = [f.tipo === "video" ? "video" : "escena", ...f.etiquetas, f.clase !== "Everyone" ? f.clase : ""];
    for (const p of Object.keys(NOMBRES)) {
      const b = el("button", NOMBRES[p]); b.className = marcados[p].has(f.id) ? "on" : "";
      b.onclick = () => { marcados[p].has(f.id) ? marcados[p].delete(f.id) : marcados[p].add(f.id);
        b.classList.toggle("on"); cuenta(); document.getElementById("estado").textContent = "sin guardar"; };
      modos.append(b);
    }
    a.append(img, h, el("p", info.filter(Boolean).join(" · ")), modos);
    document.querySelector("main").append(a);
  }
  cuenta();
  document.getElementById("guardar").onclick = async () => {
    const r = await fetch(`/${clave}/guardar`, {method: "POST",
      body: JSON.stringify(Object.fromEntries(Object.entries(marcados).map(([p, s]) => [p, [...s]])))});
    document.getElementById("estado").textContent = r.ok ? "guardado" : "no se pudo guardar";
  };
});
</script></html>"""


def servidor(clave, raices, config, puerto=0):
    class Manejador(BaseHTTPRequestHandler):
        def responder(self, codigo, cuerpo=b"", tipo="text/plain; charset=utf-8"):
            self.send_response(codigo)
            self.send_header("Content-Type", tipo)
            self.send_header("Content-Length", str(len(cuerpo)))
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(cuerpo)

        def partes(self):
            trozos = self.path.split("/")[1:]
            propio = "127.0.0.1:%d" % self.server.server_address[1]
            if self.headers.get("Host") != propio or not trozos or not secrets.compare_digest(trozos[0], clave):
                return None
            return trozos[1:]

        def do_GET(self):
            p = self.partes()
            if p is None:
                return self.responder(404)
            if p == [""] or p == []:
                return self.responder(200, PAGINA.encode(), "text/html; charset=utf-8")
            cat = rotacion.catalogo(raices)
            if p == ["datos"]:
                try:
                    cfg = json.loads(config.read_text())
                except (OSError, ValueError):
                    cfg = {}
                return self.responder(200, json.dumps(datos(cat, cfg)).encode(), "application/json")
            if len(p) == 2 and p[0] == "vista" and p[1] in cat and (ruta := vista(cat[p[1]][0])):
                return self.responder(200, ruta.read_bytes(), VISTAS[ruta.suffix.lower()])
            self.responder(404)

        def do_POST(self):
            largo = int(self.headers.get("Content-Length") or 0)
            cuerpo = self.rfile.read(min(largo, 1 << 20))
            if self.partes() != ["guardar"]:
                return self.responder(404)
            try:
                guardar(config, rotacion.catalogo(raices), json.loads(cuerpo))
            except (ValueError, OSError) as e:
                return self.responder(400, str(e).encode())
            self.responder(200, b"ok")

        def log_message(self, *args):
            pass

    return ThreadingHTTPServer(("127.0.0.1", puerto), Manejador)


def main():
    clave = secrets.token_urlsafe(18)
    s = servidor(clave, rotacion.RAICES, rotacion.CONFIG, 8797)
    url = "http://127.0.0.1:%d/%s/" % (s.server_address[1], clave)
    print(url, flush=True)
    if "--sin-abrir" not in sys.argv:
        subprocess.Popen(["xdg-open", url])
    s.serve_forever()


if __name__ == "__main__":
    main()
