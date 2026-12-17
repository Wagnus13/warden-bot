"""
Pinned "bot status" message in each log channel, updated every 20 seconds.
On startup the bot checks it first: if another copy updated it in the
last minute, this one doesn't start. Stops two PCs running the same bot.
"""
import asyncio
import datetime as dt
import logging
import secrets

import discord
from discord.ext import commands, tasks

from core.util import AlreadyRunning

log = logging.getLogger("warden")

FOOTER = "Bot status"
BEAT = 20          # seconds between status updates
CHANNEL_NAMES = {
    "online": "{label}: Online",
    "restarting": "{label}: Restarting",
    "issues": "{label}: Having issues",
    "maintenance": "{label}: Maintenance",
    "offline": "{label}: Offline",
}
STALE_AFTER = 50   # seconds without an update before a status counts as dead


def _now():
    return dt.datetime.now(dt.timezone.utc)


class Heartbeat(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.instance = secrets.token_hex(3)
        self.started = _now()
        self.messages = {}  # channel id -> status message
        self.last_ok = None
        self.state = "online"
        self.renames = {}  # channel id -> times it was renamed

    def log_channels(self):
        ids = []
        for guild_id in self.bot.settings.allowed_guilds:
            cfg = self.bot.cfg(guild_id) if self.bot.settings.exists(guild_id) else None
            channel_id = (cfg.get("log_channel_id") if cfg else 0) or self.bot.settings.preset(guild_id).get("log_channel_id", 0)
            if channel_id:
                ids.append(int(channel_id))
        return ids

    def _is_status(self, msg):
        return msg.author.id == self.bot.user.id and msg.embeds and (msg.embeds[0].footer.text or "").startswith(FOOTER)

    async def find_status(self, channel_id):
        # pinned first, then the recent messages in case pinning isn't allowed
        try:
            channel = self.bot.get_channel(channel_id) or await self.bot.fetch_channel(channel_id)
        except discord.HTTPException:
            return None, None
        for source in (lambda: channel.pins(limit=50), lambda: channel.history(limit=100)):
            try:
                async for msg in source():
                    if self._is_status(msg):
                        return channel, msg
            except discord.HTTPException:
                pass
        return channel, None

    @staticmethod
    def read_status(msg):
        # footer: "Bot status · <copy id> · <started at, unix time>"
        embed = msg.embeds[0]
        parts = [p.strip() for p in (embed.footer.text or "").split("·")]
        instance = parts[1] if len(parts) > 1 else ""
        started = int(parts[2]) if len(parts) > 2 and parts[2].isdigit() else 0
        fresh = bool(embed.timestamp) and (_now() - embed.timestamp).total_seconds() < STALE_AFTER and embed.title.startswith("🟢")
        return instance, fresh, started

    def owner_of(self, msg):
        return self.read_status(msg)[:2]

    async def check_other_copy(self):
        # runs before connecting, see setup_hook in bot.py
        for channel_id in self.log_channels():
            _, msg = await self.find_status(channel_id)
            if not msg:
                continue
            instance, fresh = self.owner_of(msg)
            if not fresh or instance == self.instance:
                continue
            # could be a copy that just crashed or got closed, it would have stopped updating
            last = msg.embeds[0].timestamp
            log.info("The status says another copy (%s) is online, checking if it's really running...", instance)
            await asyncio.sleep(BEAT + 5)
            _, msg = await self.find_status(channel_id)
            if msg and msg.embeds[0].timestamp != last and self.owner_of(msg) == (instance, True):
                raise AlreadyRunning(f"another copy ({instance}) is online, see the status in #{msg.channel}")
            log.info("It isn't, starting normally.")

    def status_embed(self, online=True, reason=None):
        if online:
            embed = discord.Embed(
                title="🟢 Online",
                description=f"Running since <t:{int(self.started.timestamp())}:f>\nLast check <t:{int(_now().timestamp())}:R>",
                color=discord.Color.green(),
            )
        else:
            text = f"Stopped <t:{int(_now().timestamp())}:f>"
            if reason:
                text += f"\nReason: {reason}"
            embed = discord.Embed(title="🔴 Offline", description=text, color=discord.Color.red())
        embed.timestamp = _now()
        embed.set_footer(text=f"{FOOTER} · {self.instance} · {int(self.started.timestamp())}")
        return embed

    @commands.Cog.listener()
    async def on_ready(self):
        if not self.beat.is_running():
            self.beat.start()

    @tasks.loop(seconds=BEAT)
    async def beat(self):
        # a long gap since the last good update means the internet dropped for a while
        if self.last_ok and (_now() - self.last_ok).total_seconds() > STALE_AFTER:
            minutes = int((_now() - self.last_ok).total_seconds() // 60)
            await self.notice("⚠️ The bot lost its connection", f"It was offline for about {minutes} min and it's back now.", discord.Color.orange())
        self.last_ok = _now()
        await self.update_status_channels()
        for channel_id in self.log_channels():
            msg = self.messages.get(channel_id)
            channel = msg.channel if msg else None
            if msg is None:
                channel, msg = await self.find_status(channel_id)
                if msg:
                    await self.report_downtime(msg)
            elif msg:
                try:
                    msg = await msg.channel.fetch_message(msg.id)
                except discord.HTTPException:
                    msg = None
            if msg:
                instance, fresh, their_start = self.read_status(msg)
                if fresh and instance != self.instance and their_start <= int(self.started.timestamp()):
                    # two copies got past the startup check at once: the one that started last steps back
                    log.error("Another copy of the bot (%s) was already running. Closing this one.", instance)
                    self.bot.stop_reason = f"another copy ({instance}) was already running"
                    self.beat.cancel()
                    await self.bot.close()
                    return
                try:
                    await msg.edit(embed=self.status_embed())
                except discord.HTTPException:
                    msg = None
            if msg is None:
                channel = channel or self.bot.get_channel(channel_id)
                if channel is None:
                    continue
                try:
                    msg = await channel.send(embed=self.status_embed())
                except discord.HTTPException:
                    continue
                try:
                    await msg.pin(reason="Bot status")
                except discord.HTTPException:
                    log.warning("Couldn't pin the status message in #%s, give my role Pin Messages there.", channel)
            self.messages[channel_id] = msg

    async def report_downtime(self, msg):
        # the last copy never marked itself offline, so it crashed or the PC went down
        embed = msg.embeds[0]
        instance, _ = self.owner_of(msg)
        if instance == self.instance or not embed.title.startswith("🟢") or not embed.timestamp:
            return
        last = int(embed.timestamp.timestamp())
        minutes = max(1, int((_now() - embed.timestamp).total_seconds() // 60))
        down = f"{minutes} min" if minutes < 60 else f"{minutes // 60}h {minutes % 60}min"
        alert = discord.Embed(
            title="⚠️ The bot was offline",
            description=f"It stopped unexpectedly around <t:{last}:f> and was down for about {down}.\nIt's back now.",
            color=discord.Color.orange(),
            timestamp=_now(),
        )
        try:
            await msg.channel.send(embed=alert)
        except discord.HTTPException:
            pass

    async def update_status_channels(self, state=None):
        """
        Renames the "Bot: Online" style channel from /setup status.
        Discord only allows 2 renames every 10 minutes, so it never waits on that:
        if it's limited the next beat tries again.
        """
        if state:
            self.state = state
        name = CHANNEL_NAMES[self.state].format(label=self.bot.settings.get("status_label") or "Warden")
        for guild in self.bot.guilds:
            if not self.bot.allowed(guild):
                continue
            channel = guild.get_channel(self.bot.cfg(guild).get("status_channel_id") or 0)
            if channel is None or channel.name == name:
                continue
            recent = [t for t in self.renames.get(channel.id, []) if (_now() - t).total_seconds() < 600]
            if len(recent) >= 2:
                continue
            self.renames[channel.id] = recent + [_now()]
            try:
                await asyncio.wait_for(channel.edit(name=name, reason="Bot status"), timeout=3)
            except asyncio.TimeoutError:
                # Discord is holding the rename back (rate limit), leave this channel alone for 10 minutes
                self.renames[channel.id] = [_now(), _now()]
            except discord.HTTPException:
                pass

    async def notice(self, title, text, color):
        embed = discord.Embed(title=title, description=text, color=color, timestamp=_now())
        for msg in self.messages.values():
            try:
                await msg.channel.send(embed=embed)
            except discord.HTTPException:
                pass

    async def mark_offline(self, reason=None):
        for msg in self.messages.values():
            try:
                await msg.edit(embed=self.status_embed(online=False, reason=reason))
            except discord.HTTPException:
                pass

    async def cog_unload(self):
        self.beat.cancel()


async def setup(bot):
    await bot.add_cog(Heartbeat(bot))
