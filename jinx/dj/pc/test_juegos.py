import tempfile
import unittest
from pathlib import Path

import juegos as j


class Deteccion(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.lib = Path(d.name)
        (self.lib / "appmanifest_42.acf").write_text('"AppState"\n{\n\t"appid"\t"42"\n\t"name"\t\t"Late Night Drive"\n}\n')
        (self.lib / "appmanifest_431960.acf").write_text('"name"\t\t"Wallpaper Engine"\n')

    def juego(self, *procesos):
        return j.juego_abierto([list(p) for p in procesos], [self.lib])

    def test_steam_por_su_lanzador(self):
        self.assertEqual(self.juego(["reaper", "SteamLaunch", "AppId=42", "--", "x"]), "Late Night Drive")

    def test_wallpaper_engine_y_lo_desconocido_no_son_juegos(self):
        self.assertIsNone(self.juego(["reaper", "SteamLaunch", "AppId=431960", "--"]))
        self.assertIsNone(self.juego(["reaper", "SteamLaunch", "AppId=999", "--"]))
        self.assertIsNone(self.juego(["/usr/bin/firefox"], ["java", "-jar", "server.jar", "nogui"]))

    def test_minecraft_roblox_y_heroic(self):
        self.assertEqual(self.juego(["java", "-cp", "x", "net.minecraft.client.main.Main", "--accessToken", "t"]),
                         "Minecraft")
        self.assertEqual(self.juego(["/app/bin/sober"]), "Roblox")
        self.assertEqual(self.juego(["wine", "Z:\\home\\alan\\Games\\Heroic\\Hollow Knight\\hk.exe"]), "Hollow Knight")


class Estilos(unittest.TestCase):
    def test_cada_juego_su_estilo_y_los_demas_los_deduce_el_modelo(self):
        reglas = j.REGLAS
        self.assertIn("tristes", j.estilo("Late Night Drive", reglas))
        self.assertIn("tristes", j.estilo("Forza Horizon 5", reglas))
        self.assertIn("tranquil", j.estilo("The Sims™ 4", reglas))
        self.assertIn("energía", j.estilo("Call of Duty", reglas))
        self.assertEqual(j.estilo("Project Zomboid", reglas), "")


if __name__ == "__main__":
    unittest.main()
