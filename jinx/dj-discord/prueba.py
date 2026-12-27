"""Prototipo: /prueba <canción> entra a tu canal, la toca y cuenta los paquetes de voz de quienes hablan."""
import asyncio
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import discord
from discord import app_commands

YTDLP = str(Path(__file__).parent / "venv/bin/yt-dlp")
INTENTOS = 7
MAX_SEGUNDOS, MAX_BYTES, ESPERA_S = 900, "40M", 20


def bajar(pedido: str, carpeta: str) -> str | None:
    """Baja el audio entero (YouTube bloquea parte de los intentos) y devuelve la ruta."""
    for _ in range(INTENTOS):
        try:
            r = subprocess.run([YTDLP, "-q", "--no-warnings", "--no-playlist", "--js-runtimes", "node",
                                "--max-filesize", MAX_BYTES, "--match-filters", "duration<%d & !is_live" % MAX_SEGUNDOS,
                                "-f", "bestaudio/best", "-o", carpeta + "/%(id)s.%(ext)s",
                                "--print", "after_move:filepath", "--", "ytsearch1:" + pedido],
                               capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            continue
        if r.returncode == 0:
            # sin ruta: el filtro lo descartó (muy largo, en vivo o muy pesado); repetir no cambia nada
            return r.stdout.strip().splitlines()[-1] if r.stdout.strip() else None
    return None


class Bot(discord.Client):
    def __init__(self):
        intents = discord.Intents.none()
        intents.guilds = intents.voice_states = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.tree = app_commands.CommandTree(self)
        self.paquetes, self.ultimo, self.recibidos = 0, 0.0, 0
        self.pedido_en = {}  # servidor -> cuándo fue el último pedido

    async def on_guild_join(self, g):
        self.tree.copy_global_to(guild=g)
        await self.tree.sync(guild=g)

    async def on_ready(self):
        for g in self.guilds:
            self.tree.copy_global_to(guild=g)
            await self.tree.sync(guild=g)
        print("listo como", self.user, flush=True)

    def escucha(self, data: bytes):
        # RTP de voz (tipo 120): Discord solo lo manda mientras alguien habla. No se descifra.
        self.recibidos += 1
        if len(data) > 44 and data[1] & 0x7F == 120:
            self.paquetes, self.ultimo = self.paquetes + 1, time.monotonic()


bot = Bot()


def fuera_de_mi_canal(i: discord.Interaction) -> bool:
    """El bot ya está en un canal y quien manda no está en él."""
    vc = i.guild.voice_client
    return vc is not None and getattr(i.user.voice, "channel", None) != vc.channel


def estado(vc) -> str:
    """Lo que hace falta para saber por qué no se oye (cifrado DAVE, permisos, envío)."""
    c, yo = vc._connection, vc.guild.me.voice
    d = c.dave_session
    return "dave v%s lista=%s cifra=%s enviados=%s recibidos=%d mute=%s suppress=%s canal=%s gente=%d sonando=%s" % (
        c.dave_protocol_version, d.ready if d else None, c.can_encrypt, getattr(vc, "sequence", "?"), bot.recibidos,
        yo and yo.mute, yo and yo.suppress, vc.channel.type, len(vc.channel.voice_states), vc.is_playing())


@bot.tree.command(description="Entra a tu canal y toca una canción")
@app_commands.guild_only()
async def prueba(i: discord.Interaction, cancion: app_commands.Range[str, 1, 150]):
    canal = getattr(i.user.voice, "channel", None)
    if canal is None:
        return await i.response.send_message("Entra a un canal de voz primero.", ephemeral=True)
    if fuera_de_mi_canal(i):
        return await i.response.send_message("Estoy en otro canal; entra conmigo.", ephemeral=True)
    if time.monotonic() - bot.pedido_en.get(i.guild.id, -ESPERA_S) < ESPERA_S:
        return await i.response.send_message("Espera tantito antes de pedir otra.", ephemeral=True)
    bot.pedido_en[i.guild.id] = time.monotonic()
    await i.response.defer(thinking=True)
    carpeta = tempfile.mkdtemp(prefix="jinxdj-")
    try:
        ruta = await asyncio.to_thread(bajar, cancion, carpeta)
        if ruta is None:
            return await i.followup.send("No la pude bajar (YouTube, o es muy larga). Prueba otra.")
        vc = i.guild.voice_client
        if vc is None:
            vc = await canal.connect(self_deaf=False)
            vc._connection.add_socket_listener(bot.escucha)
        elif vc.is_playing():
            vc.stop()
        fuente = discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(ruta), volume=0.4)
        vc.play(fuente)
        print("empieza | %s" % estado(vc), flush=True)
        await i.followup.send("Sonando: " + discord.utils.escape_markdown(cancion))
        while vc.source is fuente and (vc.is_playing() or vc.is_paused()):
            await asyncio.sleep(5)
            callados = time.monotonic() - bot.ultimo if bot.ultimo else -1
            print("paquetes de voz %d, silencio %.0f s | %s" % (bot.paquetes, callados, estado(vc)), flush=True)
    finally:
        shutil.rmtree(carpeta, ignore_errors=True)


@bot.tree.command(description="Jinx se sale del canal")
@app_commands.guild_only()
async def adios(i: discord.Interaction):
    if fuera_de_mi_canal(i):
        return await i.response.send_message("Solo desde mi canal.", ephemeral=True)
    if i.guild.voice_client:
        await i.guild.voice_client.disconnect()
    await i.response.send_message("Me voy.")


if __name__ == "__main__":
    bot.run(os.environ["DISCORD_TOKEN"])
