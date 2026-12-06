# « Hey Jinx » (el celular escucha la frase)

Todo ocurre en el teléfono: un detector de palabras clave (sherpa-onnx, Apache-2.0, modelo zipformer de 3 M de parámetros)
lee el sonido en memoria y solo dice si se pronunció la frase. No se guarda ni se envía audio.

## Piezas (`coucou/assist/wake/`)
- `WakeEngine` — el detector. La frase, su refuerzo y su umbral están en `assets/wake/keywords.txt`
  (`▁HE Y ▁ J IN X :3.0 #0.2`; se generan con `sherpa-onnx-cli text2token`).
- `WakeGate` — cuándo escucha: activado, **la laptop no tiene la presencia**, sin llamada, sin otra app grabando, sin la hoja de Jinx abierta.
  Así gasta poca batería y la laptop contesta « OK Coucou » cuando está en uso. Al cerrarse la regla suelta el micrófono (y desaparece el punto verde).
- `WakeService` — servicio en primer plano (tipo micrófono). Al oír la frase suelta el micrófono y abre a Jinx por la vía del asistente
  (`VoiceInteractionService.showSession`, que Android permite desde segundo plano); la hoja se abre escuchando.
- `WakeSettings` — interruptor (Ajustes de Coucou → « 6 · Hey Jinx »). Apagado de fábrica.

## Presencia
`DeviceActivity.pcActive` (nuevo) es verdadero cuando el árbitro dio la presencia a la laptop. Es solo lectura del árbitro:
los contratos de presencia no cambian.

## Descarga del motor y el modelo
`scripts/fetch-wake-assets.sh` (lo corre Gradle en `preBuild`) baja el AAR y el modelo, verifica el SHA-256 y deja
`app/libs/sherpa-onnx.jar`, `jniLibs/arm64-v8a/` y `assets/wake/` (todo ignorado por git). Solo arm64.

## Afinación
Probado con voces sintéticas (Piper, 3 voces inglesas): refuerzo 3.5, umbral 0.1 y seis pronunciaciones (hey/hi/ey jinx, jinks, ginx, yinx) detectan 11 de 12 frases y no se activan con
41 frases distintas (« Hey Ginger », « He thinks it works », « Hey Siri »…). Falta medirlo con la voz real y con música sonando.
Si se activa de más, subir el umbral (0.25); si no te oye, bajarlo (0.15) o subir el refuerzo.

## Límites de Android
Un servicio de micrófono no puede arrancar desde segundo plano: tras reiniciar el teléfono empieza al abrir la app
(el receptor de arranque lo intenta y lo deja anotado si Android lo rechaza).

## Cómo detecta la PC (y por qué el teléfono ahora también el nombre solo)
En la PC « OK Coucou » transcribe y compara con grafías sueltas: el nombre « Jinx » solo ya despierta, y « hey / ey / oye / ok / hola » son
opcionales. En el teléfono el detector de frase con « hey » fallaba cuando la persona decía « ey » sin la h, así que el archivo de
frases lleva también el nombre solo (JINX, JINKS, GINX, YINX). En voces sintéticas: 14 de 15 frases con el nombre, 0 falsos con otras palabras.
