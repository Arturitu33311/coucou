# Jinx DJ en Discord: plan de implementación

> Ejecución: en la sesión (superpowers:executing-plans). Alan pidió continuar sin más paradas.

**Goal:** bot de Discord que pone música para la llamada, habla poco y sin interrumpir, y sugiere tendencias.

**Architecture:** reglas puras (`reglas.py`), mezcla de audio (`mezcla.py`), cerebro (`cerebro.py`) y Discord (`bot.py`).

**Spec:** `docs/superpowers/specs/2026-12-26-jinx-dj-discord-design.md`

**Cambio respecto al diseño:** el "modo grupo" no es un endpoint de `jinx-dj`. El bot importa las piezas
genéricas de `server.py` (cadena de modelos, catálogo, voz) con estado y tope propios. Así no se reinicia
el DJ del cel y no existe ninguna ruta a casa, PC, memoria o historial de Alan.

## Global Constraints
- Grosería: máximo una cada 6 frases, nunca en la primera ni seguidas; `/limpio` la quita; insultos fuertes nunca.
- Solo datos que el bot tiene. Habla tras 2 s sin voces; si no hay hueco, se omite.
- La música solo baja (45 %) mientras habla.
- Sin repetir canción en 7 días; máximo 2 del mismo artista por hora (solo en lo que elige el bot).
- 1 de cada 4 canciones en tendencia o nueva; `/nuevas`, solo de esas.
- Voz: tope propio de 4000 caracteres al día y 20000 al mes.

## Review Focus
1. YouTube rechaza una descarga: se pasa a la siguiente sin quedarse mudo.
2. El modelo falla o inventa canciones: se sigue con tendencias.
3. Nadie más en el canal: el bot se va a los 3 minutos.
4. Reconexión o `/adios` a media descarga: no quedan reproductores ni archivos huérfanos.
5. Frase lista tarde: una presentación solo suena en los primeros 15 s de su canción.

## Tareas (cada una: prueba que falla, código, prueba que pasa, commit)
1. `reglas.py`: `grosera`, `revisar(frase, tipo, datos, previas, limpio) -> str|None`, `variada(tracks, historial, ahora)`,
   `intercalar(gusto, nuevas, cada=4)`, `votos_necesarios(n)`, `Oido`.
2. `mezcla.py`: `Mezcla(musica, volumen)` con `decir(voz)`, `ocupada`, `volumen`.
3. `cerebro.py`: `Cerebro(estado, preguntar, catalogo, tts, ytm)` con `tanda(ambiente, gustos, solo_nuevas)`,
   `frase(tipo, datos, limpio) -> Path|None`, `tendencias()`, `anotar(track)`.
4. `youtube.py` (descarga, del prototipo) y `bot.py`: cola, reproductor, comandos `/dj /pon /nuevas /ambiente /salta
   /cola /volumen /callate /limpio /adios`.
5. `deploy.sh` y `jinx-dj-discord.service`; desplegar, comprobar tanda, tendencias y voz reales en el server.
6. Prueba en la llamada con Alan (incluye verificar la detección de voces).
