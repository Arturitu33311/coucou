"""Prototipo: /prueba <canción> entra a tu canal, la toca y cuenta los paquetes de voz de quienes hablan."""
import asyncio
import os
import subprocess
import tempfile
import time
from pathlib import Path

import discord
from discord import app_commands

YTDLP = str(Path(__file__).parent / "venv/bin/yt-dlp")
INTENTOS = 7


def bajar(pedido: str, carpeta: str) -> str | None:
    """Baja el audio entero (YouTube bloquea parte de los intentos) y devuelve la ruta."""
    for _ in range(INTENTOS):
        r = subprocess.run([YTDLP, "-q", "--no-warnings", "--no-playlist", "--js-runtimes", "node",
                            "-f", "bestaudio/best", "-o", carpeta + "/%(id)s.%(ext)s",
                            "--print", "after_move:filepath", "--", "ytsearch1:" + pedido],
                           capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and r.stdout.strip():
            return r.stdout.strip().splitlines()[-1]
    return None


class Bot(discord.Client):
    def __init__(self):
        intents = discord.Intents.none()
        intents.guilds = intents.voice_states = True
        super().__init__(intents=intents)
        self.tree = app_commands.CommandTree(self)
        self.paquetes, self.ultimo = 0, 0.0

    async def on_ready(self):
        for g in self.guilds:
            self.tree.copy_global_to(guild=g)
            await self.tree.sync(guild=g)
        print("listo como", self.user, flush=True)

    def escucha(self, data: bytes):
        # RTP de voz (tipo 120): Discord solo lo manda mientras alguien habla. No se descifra.
        if len(data) > 44 and data[1] & 0x7F == 120:
            self.paquetes, self.ultimo = self.paquetes + 1, time.monotonic()


bot = Bot()


@bot.tree.command(description="Entra a tu canal y toca una canción")
async def prueba(i: discord.Interaction, cancion: str):
    canal = getattr(i.user.voice, "channel", None)
    if canal is None:
        return await i.response.send_message("Entra a un canal de voz primero.", ephemeral=True)
    await i.response.defer(thinking=True)
    carpeta = tempfile.mkdtemp(prefix="jinxdj-")
    ruta = await asyncio.to_thread(bajar, cancion[:150], carpeta)
    if ruta is None:
        return await i.followup.send("YouTube no me dejó bajarla. Prueba otra vez.")
    vc = i.guild.voice_client
    if vc is None:
        vc = await canal.connect(self_deaf=False)
        vc._connection.add_socket_listener(bot.escucha)
    elif vc.is_playing():
        vc.stop()
    vc.play(discord.PCMVolumeTransformer(discord.FFmpegPCMAudio(ruta), volume=0.4))
    await i.followup.send("Sonando: " + cancion[:150])
    while vc.is_playing():
        await asyncio.sleep(5)
        callados = time.monotonic() - bot.ultimo if bot.ultimo else -1
        print("paquetes de voz %d, silencio %.0f s" % (bot.paquetes, callados), flush=True)


@bot.tree.command(description="Jinx se sale del canal")
async def adios(i: discord.Interaction):
    if i.guild.voice_client:
        await i.guild.voice_client.disconnect()
    await i.response.send_message("Me voy.")


if __name__ == "__main__":
    bot.run(os.environ["DISCORD_TOKEN"])
