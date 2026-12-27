"""Jinx DJ: música para la llamada, con comentarios cortos cuando nadie habla."""
import asyncio
import json
import os
import sys
from pathlib import Path

import discord
from discord import app_commands

sys.path.insert(0, os.environ.get("DJ_SERVER_DIR", str(Path.home() / "jinx-dj")))  # el server.py del DJ del cel
sys.path.append(str(Path(__file__).resolve().parent.parent / "dj"))
import server  # noqa: E402  solo sus piezas genéricas: modelos, catálogo y voz
from cerebro import Cerebro  # noqa: E402
from mezcla import Mezcla  # noqa: E402
from sala import Sala  # noqa: E402
from youtube import bajar  # noqa: E402

ESTADO = Path(os.environ.get("DJ_DISCORD_STATE", Path.home() / ".local/share/jinx-dj-discord"))


class Gustos:
    """Lo que el grupo ha pedido; es lo único que se recuerda de ellos."""

    def __init__(self, ruta: Path):
        self.ruta = ruta
        try:
            self.datos = json.loads(ruta.read_text())
        except (OSError, ValueError):
            self.datos = {}

    def de(self, servidor: int) -> dict:
        return self.datos.setdefault(str(servidor), {"pedidas": [], "artistas": []})

    def sumar(self, servidor: int, pedido: str) -> None:
        g = self.de(servidor)
        g["pedidas"] = (g["pedidas"] + [pedido[:100]])[-30:]
        self.ruta.write_text(json.dumps(self.datos, ensure_ascii=False))


class Bot(discord.Client):
    def __init__(self, cerebro: Cerebro):
        intents = discord.Intents.none()
        intents.guilds = intents.voice_states = True
        super().__init__(intents=intents, allowed_mentions=discord.AllowedMentions.none())
        self.tree = app_commands.CommandTree(self)
        self.cerebro, self.salas, self.tareas = cerebro, {}, {}
        self.candados = {}
        self.gustos = Gustos(ESTADO / "gustos.json")

    async def _registrar(self, g) -> None:
        self.tree.clear_commands(guild=g)
        self.tree.copy_global_to(guild=g)
        await self.tree.sync(guild=g)

    async def on_guild_join(self, g):
        await self._registrar(g)

    async def on_ready(self):
        for g in self.guilds:
            await self._registrar(g)
        print("listo como", self.user, flush=True)

    async def on_voice_state_update(self, miembro, antes, despues):
        if miembro.id == self.user.id and despues.channel is None:
            self.quitar(miembro.guild.id)

    def quitar(self, servidor: int) -> None:
        sala = self.salas.pop(servidor, None)
        tarea = self.tareas.pop(servidor, None)
        if sala:
            sala.cerrada = True
        if tarea:
            tarea.cancel()

    async def sala_de(self, i: discord.Interaction, crear: bool = False):
        """La sala del que manda, o None con la explicación ya respondida."""
        canal = getattr(i.user.voice, "channel", None)
        sala = self.salas.get(i.guild.id)
        if canal is None:
            await decir(i, "Entra a un canal de voz primero.")
        elif sala and sala.vc.channel != canal:
            await decir(i, "Estoy en otro canal; entra conmigo.")
        elif sala:
            return sala
        elif not crear:
            await decir(i, "No estoy sonando. Usa /dj o /pon.")
        else:
            async with self.candados.setdefault(i.guild.id, asyncio.Lock()):
                if i.guild.id not in self.salas:
                    await self._abrir(i, canal)
            return self.salas.get(i.guild.id)
        return None

    async def _abrir(self, i: discord.Interaction, canal) -> None:
        if i.guild.voice_client:
            await i.guild.voice_client.disconnect(force=True)
        vc = await canal.connect(self_deaf=False)
        texto, servidor = i.channel, i.guild.id

        async def avisar(mensaje: str) -> None:
            try:
                await texto.send(mensaje)
            except discord.HTTPException:
                pass

        sala = Sala(vc, self.cerebro, bajar, discord.FFmpegPCMAudio, discord.FFmpegPCMAudio, Mezcla,
                    self.gustos.de(servidor), avisar)
        vc._connection.add_socket_listener(sala.escucha)
        self.salas[servidor] = sala

        async def sesion() -> None:
            await asyncio.sleep(0.5)  # deja que el comando que abrió la sala llene la cola
            try:
                await sala.correr()
            finally:
                if self.salas.get(servidor) is sala:
                    self.salas.pop(servidor)
                    self.tareas.pop(servidor, None)
                    await vc.disconnect(force=True)

        self.tareas[servidor] = asyncio.create_task(sesion())


async def decir(i: discord.Interaction, texto: str, privado: bool = True) -> None:
    if i.response.is_done():
        await i.followup.send(texto, ephemeral=privado)
    else:
        await i.response.send_message(texto, ephemeral=privado)


def nombre(p: dict) -> str:
    texto = " — ".join(x for x in (p.get("title"), p.get("artist")) if x) or p["pedido"]
    return discord.utils.escape_markdown(texto[:100])


def comandos(bot: Bot) -> None:
    def comando(nombre_, descripcion):
        def poner(f):
            return bot.tree.command(name=nombre_, description=descripcion)(app_commands.guild_only()(f))
        return poner

    @comando("dj", "Entra y arma la música")
    async def dj(i: discord.Interaction, ambiente: app_commands.Range[str, 1, 200] | None = None):
        await i.response.defer(ephemeral=True, thinking=True)
        sala = await bot.sala_de(i, crear=True)
        if sala:
            if ambiente:
                sala.cambiar(ambiente=ambiente)
            await decir(i, "Va. Armo la música.")

    @comando("pon", "Pide una canción")
    async def pon(i: discord.Interaction, cancion: app_commands.Range[str, 1, 150]):
        await i.response.defer(thinking=True)
        sala = await bot.sala_de(i, crear=True)
        if not sala:
            return
        if not sala.pedir(cancion, i.user.display_name, i.user.id):
            return await decir(i, "La cola está llena.")
        bot.gustos.sumar(i.guild.id, cancion)
        await decir(i, "En la cola: " + discord.utils.escape_markdown(cancion), privado=False)

    @comando("nuevas", "Solo canciones nuevas o en tendencia")
    async def nuevas(i: discord.Interaction):
        await i.response.defer(ephemeral=True, thinking=True)
        sala = await bot.sala_de(i, crear=True)
        if sala:
            sala.cambiar(solo_nuevas=True)
            await decir(i, "Va: puras nuevas y en tendencia.")

    @comando("ambiente", "Cambia el estilo de la música")
    async def ambiente(i: discord.Interaction, estilo: app_commands.Range[str, 1, 200]):
        sala = await bot.sala_de(i)
        if sala:
            sala.cambiar(ambiente=estilo)
            await decir(i, "Cambio de ambiente: " + discord.utils.escape_markdown(estilo), privado=False)

    @comando("salta", "Vota para saltar la canción")
    async def salta(i: discord.Interaction):
        sala = await bot.sala_de(i)
        if sala:
            hecho, votos, hacen_falta = sala.votar(i.user.id)
            await decir(i, "Saltada." if hecho else "Voto %d de %d." % (votos, hacen_falta) if votos
                        else "No hay nada sonando.", privado=False)

    @comando("cola", "Qué suena y qué sigue")
    async def cola(i: discord.Interaction):
        sala = await bot.sala_de(i)
        if not sala:
            return
        sigue = [sala.siguiente.item] if sala.siguiente else []
        lineas = ["Suena: " + nombre(sala.actual) if sala.actual else "Todavía no suena nada."]
        lineas += ["%d. %s" % (n, nombre(p)) for n, p in enumerate((sigue + sala.pedidas + sala.auto)[:8], 1)]
        await decir(i, "\n".join(lineas))

    @comando("volumen", "Volumen de la música (0 a 100)")
    async def volumen(i: discord.Interaction, nivel: app_commands.Range[int, 0, 100]):
        sala = await bot.sala_de(i)
        if sala:
            sala.volumen = nivel / 100
            if sala.mezcla:
                sala.mezcla.volumen = sala.volumen
            await decir(i, "Volumen %d." % nivel, privado=False)

    @comando("callate", "Calla o devuelve los comentarios de Jinx")
    async def callate(i: discord.Interaction):
        sala = await bot.sala_de(i)
        if sala:
            sala.callado = not sala.callado
            await decir(i, "Me callo, sigue la música." if sala.callado else "Vuelvo a comentar.", privado=False)

    @comando("limpio", "Sin groserías (o de vuelta)")
    async def limpio(i: discord.Interaction):
        sala = await bot.sala_de(i)
        if sala:
            sala.limpio = not sala.limpio
            await decir(i, "Modo limpio." if sala.limpio else "Modo normal.", privado=False)

    @comando("adios", "Jinx se sale del canal")
    async def adios(i: discord.Interaction):
        vc = i.guild.voice_client
        if vc is None:
            return await decir(i, "No estoy en ningún canal.")
        if getattr(i.user.voice, "channel", None) != vc.channel:
            return await decir(i, "Solo desde mi canal.")
        await decir(i, "Me voy.", privado=False)  # primero responder: salir puede tardar más de lo que espera Discord
        bot.quitar(i.guild.id)
        await vc.disconnect(force=True)


def main() -> None:
    from ytmusicapi import YTMusic
    ESTADO.mkdir(parents=True, exist_ok=True, mode=0o700)
    cadena = server.askers(server.CHAIN, server.secret)
    if not cadena:
        sys.exit("dj: ningún modelo tiene llave")
    cerebro = Cerebro(ESTADO, cadena, server.Catalog(), server.elevenlabs(server.secret("ELEVENLABS_API_KEY")),
                      YTMusic())
    bot = Bot(cerebro)
    comandos(bot)
    bot.run(os.environ["DISCORD_TOKEN"])


if __name__ == "__main__":
    main()
