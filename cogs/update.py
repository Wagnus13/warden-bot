"""
New versions come from GitHub: the bot checks every few minutes by itself,
and /update checks right away. Before restarting it waits for anyone filling a form
(bug report, rules editor...) so nobody loses what they were typing.
"""
import asyncio
import logging
import time

import discord
from discord import app_commands
from discord.ext import commands, tasks

from core import updater
from core.util import forms_open, is_bot_owner

CHECK_EVERY = 15    # minutes
MAX_WAIT = 900      # seconds to wait for open forms before restarting anyway
COOLDOWN = 60       # seconds between /update uses


class Update(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self.busy = False
        self.last_used = 0

    async def cog_load(self):
        if self.bot.settings.get("auto_update", True):
            self.auto.start()

    def cog_unload(self):
        self.auto.cancel()

    @property
    def ready(self) -> bool:
        return bool(self.bot.settings.get("update_repo") and self.bot.github_token)

    async def report(self, title, text="", color=discord.Color.blurple()):
        devlog = self.bot.get_cog("DevLog")
        if devlog:
            await devlog.send(title, text, color, code=False)

    async def check(self, force=False) -> str:
        """Downloads a new version if there is one and schedules the restart. Returns what happened."""
        if self.busy:
            return "An update is already running."
        self.busy = True
        try:
            repo = self.bot.settings.get("update_repo")
            sha, title = await updater.latest(repo, self.bot.settings.get("update_branch") or "main", self.bot.github_token)
            current = updater.read_state().get("version")
            if current is None and not force:
                # first start from the zip, which already has this code
                updater.write_state(version=sha, title=title, pending=False)
                return f"Already on the newest version (`{updater.short(sha)}` {title})."
            if sha == current and not force:
                return f"Already on the newest version (`{updater.short(sha)}` {title})."
            archive = await updater.download(repo, sha, self.bot.github_token)
        except updater.UpdateError as e:
            self.busy = False
            return str(e)
        except Exception:
            self.busy = False
            raise
        # stays busy until the restart, so checks in the meantime don't start a second update
        asyncio.create_task(self.restart(archive, sha, title, current))
        if forms_open():
            return f"Version `{updater.short(sha)}` ({title}) downloaded. Restarting once nobody has a form open (max 15 min)."
        return f"Updating to `{updater.short(sha)}` ({title}). Back in a few seconds."

    async def restart(self, archive, sha, title, current):
        waited = 0
        if forms_open():
            await self.report(f"🔄 Update {updater.short(sha)} downloaded", f"{title}\nWaiting for {forms_open()} open form(s) before restarting.")
        while forms_open() and waited < MAX_WAIT:
            await asyncio.sleep(5)
            waited += 5
        await asyncio.sleep(3)  # lets any command that's halfway done finish
        # files are only replaced now, so nothing running writes old settings over the new ones
        try:
            await asyncio.to_thread(updater.backup)
            if await asyncio.to_thread(updater.install, archive):
                await asyncio.to_thread(updater.install_requirements)
        except Exception:
            logging.getLogger("warden").exception("Update %s failed while installing, putting the old files back", updater.short(sha))
            await asyncio.to_thread(updater.restore)
            self.busy = False
            return
        updater.write_state(version=sha, previous=current, title=title, pending=True, starts=0, rolled_back=None)
        await self.report(f"🔄 Restarting for {updater.short(sha)}", title)
        self.bot.stop_reason = f"updating to {updater.short(sha)}"
        self.bot.exit_code = 4
        await self.bot.close()

    @tasks.loop(minutes=CHECK_EVERY)
    async def auto(self):
        if not self.ready or self.busy:
            return
        try:
            await self.check()
        except Exception:
            pass  # GitHub down or no internet, next check will try again

    @auto.before_loop
    async def before_auto(self):
        await self.bot.wait_until_ready()

    @app_commands.command(name="update", description="Check GitHub for a new version right now and install it")
    @app_commands.describe(force="Reinstall even if it's already on the newest version")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=False)
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.default_permissions(manage_guild=True)
    async def update(self, interaction: discord.Interaction, force: bool = False):
        if not await is_bot_owner(self.bot, interaction.user):
            return await interaction.response.send_message("Only the bot's owners can update it.", ephemeral=True)
        if not self.ready:
            return await interaction.response.send_message("Updates aren't set up on this PC (needs `update_repo` in config.json and `GITHUB_TOKEN` in .env).", ephemeral=True)
        left = int(self.last_used + COOLDOWN - time.time())
        if left > 0:
            return await interaction.response.send_message(f"Wait {left}s before checking again.", ephemeral=True)
        self.last_used = time.time()
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(await self.check(force), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Update(bot))
