import unittest

import youtube as y


class Video(unittest.TestCase):
    def test_nombres(self):
        con = y.nombres({"track": "Suzuki", "artist": "Fuerza Regida, Otro", "title": "x", "uploader": "z"}, "p")
        self.assertEqual(con, ("Suzuki", "Fuerza Regida"))
        tema = y.nombres({"title": "Suzuki", "uploader": "Fuerza Regida - Topic"}, "p")
        self.assertEqual(tema, ("Suzuki", "Fuerza Regida"))
        # el título ya trae al artista y quien lo subió no lo es
        suelto = y.nombres({"title": "Suzuki - Fuerza Regida (Video Oficial)", "uploader": "Daniel Montana"}, "p")
        self.assertEqual(suelto, ("Suzuki - Fuerza Regida", ""))


if __name__ == "__main__":
    unittest.main()
