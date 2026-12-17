import discord
from discord import app_commands
from discord.ext import commands

from core.util import is_bot_owner

STATUS_TYPES = [app_commands.Choice(name=n.title(), value=n) for n in ("playing", "watching", "listening", "competing", "custom")]
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")


async def read_image(file: discord.Attachment, label: str) -> bytes:
    if file.content_type not in IMAGE_TYPES:
        raise ValueError(f"The {label} has to be a PNG, JPG, GIF or WEBP.")
    if file.size > 8 * 1024 * 1024:
        raise ValueError(f"The {label} is too big, keep it under 8 MB.")
    return await file.read()


class Profile(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="profile", description="Change the bot's name, picture, banner, About Me or status")
    @app_commands.describe(
        name="New name (Discord only allows 2 changes per hour)",
        avatar="New profile picture",
        banner="New banner",
        about="New About Me text",
        status_type="Playing, Watching...",
        status_text="Status text, type 'none' to remove it",
    )
    @app_commands.choices(status_type=STATUS_TYPES)
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=False)
    @app_commands.allowed_installs(guilds=True, users=False)
    @app_commands.default_permissions(manage_guild=True)
    async def profile(self, interaction: discord.Interaction, name: str = None, avatar: discord.Attachment = None,
                      banner: discord.Attachment = None, about: str = None,
                      status_type: app_commands.Choice[str] = None, status_text: str = None):
        if not await is_bot_owner(self.bot, interaction.user):
            return await interaction.response.send_message("Only the bot's owners can change its profile.", ephemeral=True)
        if not any(v is not None for v in (name, avatar, banner, about, status_type, status_text)):
            return await interaction.response.send_message("Fill at least one option to change.", ephemeral=True)

        await interaction.response.defer(ephemeral=True)
        done, failed = [], []

        user_changes = {}
        if name is not None:
            name = name.strip()
            if not 2 <= len(name) <= 32:
                failed.append("name: it has to be 2 to 32 characters")
            else:
                user_changes["username"] = name
        for key, file in (("avatar", avatar), ("banner", banner)):
            if file is None:
                continue
            try:
                user_changes[key] = await read_image(file, key)
            except ValueError as e:
                failed.append(str(e))
        if user_changes:
            try:
                await self.bot.user.edit(**user_changes)
                done += [k.replace("username", "name") for k in user_changes]
            except discord.HTTPException as e:
                why = "Discord says it's changing too fast, try again later" if e.status == 429 or "too fast" in str(e).lower() else e.text or str(e)
                failed.append(f"{', '.join(k.replace('username', 'name') for k in user_changes)}: {why}")

        if about is not None:
            try:
                app = await self.bot.application_info()
                await app.edit(description=about.strip()[:400] or None)
                done.append("About Me")
            except discord.HTTPException as e:
                failed.append(f"About Me: {e.text or e}")

        if status_type is not None or status_text is not None:
            current = dict(self.bot.settings.get("status") or {})
            if status_type is not None:
                current["type"] = status_type.value
            if status_text is not None:
                current["text"] = "" if status_text.strip().lower() == "none" else status_text.strip()[:128]
            self.bot.settings.set("status", current)
            await self.bot.apply_status()
            done.append("status")

        lines = []
        if done:
            lines.append("Changed: " + ", ".join(done) + ".")
        if failed:
            lines.append("Didn't change:\n" + "\n".join(f"- {f}" for f in failed))
        await interaction.followup.send("\n".join(lines), ephemeral=True)


async def setup(bot):
    await bot.add_cog(Profile(bot))
