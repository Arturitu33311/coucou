# Jinx DJ en Discord

Bot aparte que pone música en una llamada de un **servidor** (Discord no deja entrar bots a grupos).

`/dj [ambiente]` · `/pon canción` · `/nuevas` · `/ambiente estilo` · `/salta` · `/cola` · `/volumen` · `/callate` ·
`/limpio` · `/adios`

- Habla poco (al entrar y en 2 de cada 3 canciones), solo tras 2 s sin voces; la música baja mientras habla.
- No sabe nada del juego ni de la casa: solo canción, quién la pidió, saltos, minutos en la llamada y hora.
- Recuerda lo pedido por servidor (`~/.local/share/jinx-dj-discord/gustos.json`) y no repite en 7 días.
- Voz: tope propio de 4000 caracteres al día y 20000 al mes (comparte el plan de ElevenLabs).
- `davey<0.2`: con 0.2 la voz sale sin cifrar y nadie la oye.

Desplegar: `./deploy.sh`. Registro: `journalctl --user -u jinx-dj-discord`.
