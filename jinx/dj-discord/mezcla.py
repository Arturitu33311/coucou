"""La música y la voz en un solo audio: al hablar, la música baja en rampa y luego vuelve."""
import warnings

with warnings.catch_warnings():
    warnings.simplefilter("ignore", DeprecationWarning)
    import audioop

try:
    from discord import AudioSource
except ImportError:  # las pruebas no necesitan discord
    AudioSource = object

CUADRO = 3840  # 20 ms de PCM 16 bits estéreo a 48 kHz
BAJA = 0.45
VOZ = 0.9
PASO = 0.04  # por cuadro: la bajada tarda ~0.3 s


class Mezcla(AudioSource):
    def __init__(self, musica, volumen: float = 0.35):
        self.musica, self.volumen = musica, volumen
        self.voz, self.ganancia = None, 1.0

    @property
    def ocupada(self) -> bool:
        return self.voz is not None

    def decir(self, voz) -> None:
        self._callar()
        self.voz = voz

    def _callar(self) -> None:
        voz, self.voz = self.voz, None
        if voz is not None:
            voz.cleanup()

    def read(self) -> bytes:
        musica = self.musica.read()
        if len(musica) < CUADRO:
            return b""
        dicho = None
        if self.voz is not None:
            dicho = self.voz.read()
            if len(dicho) < CUADRO:
                self._callar()
                dicho = None
        meta = BAJA if dicho else 1.0
        self.ganancia = max(meta, self.ganancia - PASO) if meta < self.ganancia else min(meta, self.ganancia + PASO)
        salida = audioop.mul(musica, 2, self.ganancia * self.volumen)
        return audioop.add(salida, audioop.mul(dicho, 2, VOZ), 2) if dicho else salida

    def cleanup(self) -> None:
        self._callar()
        self.musica.cleanup()
