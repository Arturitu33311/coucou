import json
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

import elegir


class Elegir(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        base = Path(d.name)
        fondo = base / "w" / "111"
        fondo.mkdir(parents=True)
        (fondo / "preview.jpg").write_bytes(b"jpg")
        (fondo / "project.json").write_text(json.dumps({"type": "scene", "title": "Uno", "preview": "preview.jpg"}))
        self.config = base / "rotacion.json"
        self.config.write_text(json.dumps({"idle_minutes": 7, "profiles": {"daily": ["~/v/*.mp4", "999"]}}))
        self.s = elegir.servidor("clave", [base / "w"], self.config)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def pedir(self, ruta, cuerpo=None, host=None):
        url = "http://127.0.0.1:%d%s" % (self.s.server_address[1], ruta)
        req = urllib.request.Request(url, data=cuerpo, headers={"Host": host} if host else {})
        try:
            with urllib.request.urlopen(req, timeout=5) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as e:
            return e.code, b""

    def test_vista_y_datos(self):
        self.assertEqual(self.pedir("/clave/vista/111"), (200, b"jpg"))
        self.assertEqual(json.loads(self.pedir("/clave/datos")[1])["fondos"][0]["titulo"], "Uno")

    def test_guardar_conserva_lo_demas_y_solo_acepta_ids_instalados(self):
        pedido = {"daily": ["111", "../../x"], "work": [], "game": ["111"], "school": []}
        self.assertEqual(self.pedir("/clave/guardar", json.dumps(pedido).encode())[0], 200)
        cfg = json.loads(self.config.read_text())
        self.assertEqual(cfg["idle_minutes"], 7)
        self.assertEqual(cfg["profiles"]["daily"], ["111", "~/v/*.mp4"])
        self.assertEqual(cfg["profiles"]["game"], ["111"])

    def test_sin_clave_o_con_otro_host_no_hay_nada(self):
        antes = self.config.read_text()
        self.assertEqual(self.pedir("/otra/datos")[0], 404)
        self.assertEqual(self.pedir("/clave/datos", host="malo.example")[0], 404)
        self.assertEqual(self.pedir("/otra/guardar", b"{}")[0], 404)
        self.assertEqual(self.pedir("/clave/guardar", b"[]")[0], 400)
        self.assertEqual(self.config.read_text(), antes)


if __name__ == "__main__":
    unittest.main()
