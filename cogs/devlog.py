"""
Errors go to a private channel in the test server, so they can be fixed without
asking for a print of the bot window. Nothing from here shows up in other servers.
"""
import asyncio
import io
import logging
import socket
import time
import traceback
from collections import deque

import discord
from discord.ext import commands, tasks

from core import updater
from core.config import ROOT

CRASH_FILE = ROOT / "data" / "last_crash.txt"
GOOD_AFTER = 120  # seconds online before an update counts as working


class Collector(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.ERROR)
        self.queue = deque(maxlen=50)

    def emit(self, record):
        try:
            text = record.getMessage()
            if record.exc_info:
                text += "\n" + "".join(traceback.format_exception(*record.exc_info))
            self.queue.append((record.name, record.getMessage(), text))
        except Exception:
            pass


class DevLog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.collector = Collector()
        self.seen = {}  # same error again within 10 min only bumps a counter
        self.channel = None
        self.started = False
        logging.getLogger().addHandler(self.collector)

    def cog_unload(self):
        logging.getLogger().removeHandler(self.collector)
        self.flush.cancel()

    async def get_channel(self):
        if self.channel:
            return self.channel
        guild = self.bot.get_guild(self.bot.settings.get("dev_guild_id") or 0)
        if guild is None:
            return None
        name = self.bot.settings.get("dev_channel_name") or "bot-errors"
        channel = discord.utils.get(guild.text_channels, name=name)
        if channel is None:
            try:
                overwrites = {guild.default_role: discord.PermissionOverwrite(view_channel=False),
                              guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True, attach_files=True)}
                channel = await guild.create_text_channel(name, overwrites=overwrites, reason="Bot error reports")
            except discord.HTTPException:
                return None
        self.channel = channel
        return channel

    async def send(self, title: str, text: str = "", color=discord.Color.red(), code=True):
        channel = await self.get_channel()
        if channel is None:
            return
        version = updater.short(updater.read_state().get("version"))
        embed = discord.Embed(title=title[:250], color=color, timestamp=discord.utils.utcnow())
        embed.set_footer(text=f"version {version} · {socket.gethostname()}")
        file = None
        if text:
            if len(text) > 3800:
                embed.description = f"```py\n...{text[-3500:]}\n```"
                file = discord.File(io.BytesIO(text.encode()), filename="error.txt")
            else:
                embed.description = f"```py\n{text}\n```" if code else text
        try:
            await channel.send(embed=embed, file=file) if file else await channel.send(embed=embed)
        except discord.HTTPException:
            pass

    @tasks.loop(seconds=5)
    async def flush(self):
        now = time.time()
        while self.collector.queue:
            name, message, text = self.collector.queue.popleft()
            key = (name, message[:100], text[-300:])
            last, count = self.seen.get(key, (0, 0))
            if now - last < 600:
                self.seen[key] = (last, count + 1)
                continue
            if count:
                message += f" (happened {count} more times in the last 10 min)"
            self.seen[key] = (now, 0)
            await self.send(f"⚠️ {message}", text)

    @commands.Cog.listener()
    async def on_ready(self):
        if self.started:
            return
        self.started = True
        self.flush.start()
        state = updater.read_state()
        if state.get("rolled_back"):
            await self.send("↩️ Update didn't work", f"Version {updater.short(state['rolled_back'])} kept crashing, went back to {updater.short(state.get('version'))}.", code=False)
            updater.write_state(rolled_back=None)
        if CRASH_FILE.is_file():
            await self.send("💥 Crashed before this start", CRASH_FILE.read_text(encoding="utf-8", errors="replace"))
            try:
                CRASH_FILE.unlink()
            except OSError:
                pass
        if state.get("pending"):
            await asyncio.sleep(GOOD_AFTER)
            if not self.bot.is_closed():
                updater.write_state(pending=False, starts=0)
                await self.send(f"✅ Updated to {updater.short(state.get('version'))}", state.get("title", ""), discord.Color.green(), code=False)


async def setup(bot):
    await bot.add_cog(DevLog(bot))
