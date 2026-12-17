import asyncio
import hashlib
import logging
import os
import socket
import sys
import traceback

import discord
from discord import app_commands
from discord.ext import commands
from dotenv import load_dotenv

from core.config import ROOT, Settings
from core.db import Database
from core.token import load_github_token, load_token
from core.util import AlreadyRunning, form_closed, form_opened, recent_crashes

COGS = ["cogs.moderation", "cogs.automod", "cogs.welcome", "cogs.rules", "cogs.settings", "cogs.extras", "cogs.help", "cogs.customize", "cogs.links", "cogs.setup", "cogs.heartbeat", "cogs.profile", "cogs.update", "cogs.devlog"]

log = logging.getLogger("warden")

_send_modal = discord.InteractionResponse.send_modal


async def _send_modal_tracked(self, modal, /):
    # every form that opens is noted, so /update waits for people to finish typing
    result = await _send_modal(self, modal)
    form_opened(self._parent.user.id)
    return result

discord.InteractionResponse.send_modal = _send_modal_tracked


def make_activity(kind: str, text: str):
    if not text:
        return None
    if kind == "custom":
        return discord.CustomActivity(name=text)
    types = {"playing": discord.ActivityType.playing, "watching": discord.ActivityType.watching,
             "listening": discord.ActivityType.listening, "competing": discord.ActivityType.competing}
    return discord.Activity(type=types.get(kind, discord.ActivityType.playing), name=text)


class Tree(app_commands.CommandTree):
    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        # only answer in the servers listed in config.json
        if interaction.guild_id and not self.client.settings.is_allowed(interaction.guild_id):
            await interaction.response.send_message("This bot isn't set up for this server.", ephemeral=True)
            return False
        # checked here too, not only by Discord: Integrations settings can open a command to anyone
        cmd, needed = interaction.command, None
        while cmd is not None and needed is None:
            needed = getattr(cmd, "default_permissions", None)
            cmd = cmd.parent
        if needed and isinstance(interaction.user, discord.Member) and not needed <= interaction.user.guild_permissions:
            names = {"manage_guild": "Manage Server", "moderate_members": "Timeout Members"}
            missing = [names.get(n, n.replace("_", " ").title()) for n, on in needed if on and not getattr(interaction.user.guild_permissions, n)]
            await interaction.response.send_message(f"You need {', '.join(missing)} to use this.", ephemeral=True)
            return False
        return True

    async def on_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        if isinstance(error, app_commands.CommandOnCooldown):
            text = f"Slow down, try again in {int(error.retry_after) + 1}s."
        elif isinstance(error, (app_commands.MissingPermissions, app_commands.CheckFailure)):
            text = "You can't use this command."
        elif isinstance(error, app_commands.BotMissingPermissions):
            text = f"I'm missing permissions: {', '.join(error.missing_permissions)}."
        elif isinstance(getattr(error, "original", None), discord.NotFound) and error.original.code == 10062:
            log.warning("An interaction expired before I answered (/%s). If this keeps happening, check that only one copy of the bot is running.", interaction.command.qualified_name if interaction.command else "?")
            return
        else:
            log.exception("Command error in /%s", interaction.command.qualified_name if interaction.command else "?", exc_info=error)
            text = "Something went wrong, staff can check the bot window for details."
        try:
            if interaction.response.is_done():
                await interaction.followup.send(text, ephemeral=True)
            else:
                await interaction.response.send_message(text, ephemeral=True)
        except discord.HTTPException:
            pass


class WardenBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.members = True          # join events + role updates
        intents.message_content = True  # word filter
        settings = Settings()
        status = settings.get("status") or {}
        super().__init__(
            command_prefix=commands.when_mentioned, intents=intents, help_command=None, tree_cls=Tree,
            status=discord.Status.online, activity=make_activity(status.get("type", "playing"), status.get("text", "")),
        )
        self.settings = settings
        self.db = Database()
        self._synced = False
        self.stop_reason = None
        self.exit_code = 0
        self.github_token = ""
        self._stopping = False

    def cfg(self, guild):
        return self.settings.guild(getattr(guild, "id", guild))

    def allowed(self, guild) -> bool:
        return guild is not None and self.settings.is_allowed(guild.id)

    async def setup_hook(self):
        for cog in COGS:
            await self.load_extension(cog)
        # runs before the gateway connects, so a second copy never handles anything
        await self.get_cog("Heartbeat").check_other_copy()

    async def close(self):
        # can be called twice when the window closes, only report once
        heartbeat = self.get_cog("Heartbeat")
        if heartbeat and heartbeat.messages and not self._stopping:
            self._stopping = True
            reason = self.stop_reason or "stopped by hand"
            if reason.startswith("crashed again"):
                state = "issues"
                await heartbeat.notice("💥 The bot keeps crashing", "It crashed 3 times in 10 minutes, so restarting isn't fixing it. It'll try again every 5 minutes, check the bot window for the error.", discord.Color.red())
            elif reason.startswith("crashed"):
                state = "restarting"
                await heartbeat.notice("💥 The bot crashed", f"{reason[0].upper()}{reason[1:]}.", discord.Color.red())
            elif reason.startswith("updating"):
                state = "restarting"
            elif reason.startswith("maintenance"):
                state = "maintenance"
            else:
                state = "offline"
            await heartbeat.update_status_channels(state)
            await heartbeat.mark_offline(reason)
        await super().close()

    async def sync_commands(self, guild: discord.Guild = None):
        """
        Commands are global so /invite also works in DMs.
        Passing a guild wipes the per-server copies older versions left behind.
        """
        if guild is not None:
            self.tree.clear_commands(guild=guild)
            await self.tree.sync(guild=guild)
            return
        synced = await self.tree.sync()
        log.info("Synced %d slash commands", len(synced))

    async def prepare_guild(self, guild: discord.Guild):
        # first time in a server: copy presets/<id>.json if there is one
        if self.settings.exists(guild.id):
            return
        cfg = self.cfg(guild)
        preset = self.settings.preset(guild.id)
        if not preset:
            return

        def role_id(name):
            role = discord.utils.get(guild.roles, name=name)
            if role is None:
                log.warning("Preset role %r not found in %s", name, guild.name)
            return role.id if role else 0

        for key in ("rules_channel_id", "log_channel_id", "help_channel_id", "bug_channel_id", "verify_channel_id"):
            if key in preset:
                cfg.data[key] = preset[key]
        if "welcome_channel_id" in preset:
            cfg.data.setdefault("welcome", {})["channel_id"] = preset["welcome_channel_id"]
        if "verified_role" in preset:
            cfg.data["verified_role_id"] = role_id(preset["verified_role"])
        if "bug_role" in preset:
            cfg.data["bug_role_id"] = role_id(preset["bug_role"])
        if "member_role" in preset:
            cfg.data["member_role_id"] = role_id(preset["member_role"])
        if "staff_roles" in preset:
            cfg.data["staff_role_ids"] = [i for i in map(role_id, preset["staff_roles"]) if i]
        if "ping_roles" in preset:
            cfg.data["ping_roles"] = [
                {"role_id": rid, "label": p["label"], "description": p.get("description", ""), "emoji": p.get("emoji")}
                for p in preset["ping_roles"]
                if (rid := role_id(p["role"]))
            ]
        if preset.get("words_file") and (ROOT / preset["words_file"]).is_file():
            from core.textformat import words_from_file
            cfg.set_words(words_from_file((ROOT / preset["words_file"]).read_text(encoding="utf-8")))
        cfg.save()
        log.info("Applied the preset settings for %s", guild.name)

    async def on_ready(self):
        log.info("Logged in as %s (%s)", self.user, self.user.id)
        if not self._synced:
            self._synced = True
            for guild in list(self.guilds):
                if not self.allowed(guild):
                    log.warning("Leaving %s (%s): not in allowed_guild_ids", guild.name, guild.id)
                    await guild.leave()
                    continue
                await self.prepare_guild(guild)
                await self.sync_commands(guild)
            await self.sync_commands()
        await self.apply_status()
        await self.apply_profile()

    async def on_interaction(self, interaction: discord.Interaction):
        if interaction.type == discord.InteractionType.modal_submit:
            form_closed(interaction.user.id)

    async def on_guild_join(self, guild: discord.Guild):
        if not self.allowed(guild):
            log.warning("Leaving %s (%s): not in allowed_guild_ids", guild.name, guild.id)
            return await guild.leave()
        await self.prepare_guild(guild)

    async def apply_status(self):
        status = self.settings.get("status") or {}
        await self.change_presence(status=discord.Status.online, activity=make_activity(status.get("type", "playing"), status.get("text", "")))

    async def apply_profile(self):
        # only uploads again when the files in assets/ change
        files = {}
        for key in ("avatar", "banner"):
            path = ROOT / (self.settings.get(f"{key}_file") or "")
            if path.is_file():
                files[key] = path.read_bytes()
        if not files:
            return
        digest = hashlib.sha1(b"".join(files.values())).hexdigest()
        marker = ROOT / "data" / "profile.sha1"
        if marker.is_file() and marker.read_text().strip() == digest:
            return
        try:
            await self.user.edit(**files)
            marker.write_text(digest)
            log.info("Updated bot profile (%s)", ", ".join(files))
        except discord.HTTPException as e:
            log.warning("Couldn't update the bot profile: %s", e)


def watch_close(bot, loop):
    """
    Windows gives a console app a few seconds when its window is closed or the PC shuts down.
    That's enough to post the "bot was stopped" message before going away.
    """
    if sys.platform != "win32":
        return None
    import ctypes

    reasons = {2: "the window was closed", 5: "Windows logged off", 6: "Windows is shutting down"}

    @ctypes.WINFUNCTYPE(ctypes.c_int, ctypes.c_uint)
    def handler(event):
        if event not in reasons:
            return 0
        bot.stop_reason = reasons[event]
        try:
            asyncio.run_coroutine_threadsafe(bot.close(), loop).result(timeout=4)
        except Exception:
            pass
        return 1

    ctypes.windll.kernel32.SetConsoleCtrlHandler(handler, True)
    return handler  # has to stay referenced or Windows calls freed memory


def single_instance():
    """
    One copy per machine, otherwise every action happens twice.
    Binding a local port works as a lock on any OS.
    (copies on other machines are stopped by cogs/heartbeat.py)
    """
    lock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        lock.bind(("127.0.0.1", int(os.getenv("WARDEN_LOCK_PORT", "47613"))))
    except OSError:
        print("The bot is already running in another window. Close it first (only one copy can run).")
        sys.exit(2)
    return lock


async def main():
    load_dotenv()
    token = load_token()
    if not token:
        print("DISCORD_TOKEN is missing. Copy .env.example to .env and paste the bot token in it.")
        sys.exit(2)
    discord.utils.setup_logging(level=logging.INFO)
    async with WardenBot() as bot:
        bot.github_token = load_github_token()
        _handler = watch_close(bot, asyncio.get_running_loop())
        try:
            await bot.start(token)
        except AlreadyRunning as e:
            log.error("Not starting: %s. Close the other one first.", e)
            sys.exit(2)
        except Exception as e:
            # sent to the error channel on the next start
            (ROOT / "data" / "last_crash.txt").write_text("".join(traceback.format_exception(e))[-15000:], encoding="utf-8")
            if recent_crashes(add=True) >= 3:
                bot.stop_reason = f"crashed again ({type(e).__name__}), 3 times in 10 minutes. Trying again every 5 minutes"
                await bot.close()
                log.exception("The bot keeps crashing, waiting 5 minutes before trying again", exc_info=e)
                sys.exit(3)
            bot.stop_reason = f"crashed ({type(e).__name__}), restarting in 10 seconds"
            raise
    if bot.exit_code:
        sys.exit(bot.exit_code)


if __name__ == "__main__":
    _lock = single_instance()
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
