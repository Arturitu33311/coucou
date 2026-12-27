# Jinx DJ en Discord

## Para qué
Música con una DJ para las llamadas de Alan con amigos mientras juegan.

## Decidido por Alan (2026-12-26)
- Bot aparte ("Jinx DJ") en el server. No usa el bot de Hermes ni nada de su memoria.
- Tono: carrilla ligera; groserías raras, para que den risa y no molesten.
- No inventa: nada de rangos, marcadores ni cosas que no tenga forma de saber.
- No interrumpe: habla cuando nadie está hablando.
- Al hablar, la música solo baja; no se apaga.

## Enfoques
- A (elegido): bot nuevo que pide las tandas al servicio `jinx-dj`.
- B: el bot de Hermes. Descartado por privacidad.
- C: sonar desde la PC por el micrófono. Gasta recursos al jugar y pide la PC encendida.

## Piezas
- `jinx/dj-discord/`: discord.py 2.7 (cifrado DAVE), yt-dlp (node) → ffmpeg.
- YouTube bloquea parte de los intentos: reintentar y preparar la siguiente canción antes de que acabe la actual.
- "Modo grupo" en `jinx-dj`: sin casa, PC, memoria ni historial de Alan, y sin escribir en ellos.
- Comandos: /dj /pon /ambiente /salta (votos) /cola /volumen /callate /limpio /adios.

## Reglas de lo que dice
- Solo con datos que el bot tiene: canción, quién la pidió, saltos, tiempo en la llamada, hora.
  La lista de datos va en cada petición; lo demás está prohibido.
- Grosería: máximo una cada 6-8 frases, nunca en la primera ni seguidas. La cuenta el bot, no el modelo.
- Ninguna frase empieza igual que las últimas; lo comprueba el código y se regenera o se descarta.
- Una frase que anuncia una canción ("no vas a poder dejar de cantar") solo suena antes o al inicio.
  Si el momento pasó, se descarta.
- Silencio: se sabe quién habla por la llegada de paquetes de voz (no se descifra ni se guarda audio).
  Habla tras ~2 s sin nadie; si no hay hueco, omite la frase.
- Variedad: no repetir canción en 7 días y máximo 2 del mismo artista por hora.

## Fallas vistas en el DJ actual (no heredar)
- "Confieso que…" y "A que no…": `ANGLES` pide "una confesión" y "un reto o apuesta"; el modelo lo copia.
- Variedad: 267 canciones propuestas en 56 tandas (incluye tandas de reserva), 87 artistas;
  "Tu Boda" 21 veces, Delukelele 32.
- Anunciar a media canción: `FACT_FORMS` incluye "para que le dé ganas de oír la canción" aunque `when` sea mid/end.
- Música apagada: el cel baja a 22 % (`DjVoice.DuckedVolume`), y a veces la voz arranca durante un fundido,
  con la música en 0 (registro 2026-12-26 22:09:20).

## Canciones nuevas y en tendencia (pedido 2026-12-26)
- Fuente: `ytmusicapi` en el server: `get_charts("MX")` (Trending 20, top diario) y `get_explore()`
  (`trending`, `new_releases`). Probado: devuelve canciones de México.
- Cada tanda mezcla pedidos y gustos del grupo con 1 de cada 4 en tendencia o nueva; `/nuevas` pide solo esas.
- Jinx solo dice "está en tendencia" o "es nueva" si la canción salió de esa lista.
- `new_releases` trae álbumes, a menudo desconocidos: se filtra por artistas parecidos a lo que suena.

## Orden
1. Prototipo: entra al canal, suena una canción y registra quién habla.
2. Cola, tandas en modo grupo, mezcla de voz y música.
3. Comandos y reglas de frases.
4. Prueba en una partida.
