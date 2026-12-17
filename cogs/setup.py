import discord
from discord import app_commands
from discord.ext import commands

from cogs.extras import post_bug_panel
from core.util import brand

KINDS = {
    "verify": "verify",
    "bugs": "bug-reports",
    "welcome": "welcome",
}


class Setup(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="setup", description="Create the verify, bugs or welcome channel with the right permissions")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.choices(kind=[
        app_commands.Choice(name="verify (only people who aren't verified see it)", value="verify"),
        app_commands.Choice(name="bugs (report panel, members only talk in their threads)", value="bugs"),
        app_commands.Choice(name="welcome (only the bot posts)", value="welcome"),
        app_commands.Choice(name="status (shows if the bot is online, like server stats)", value="status"),
    ])
    @app_commands.describe(category="Category to put it in", name="Channel name (optional)")
    async def setup(self, interaction: discord.Interaction, kind: app_commands.Choice[str], category: discord.CategoryChannel = None, name: str = None):
        guild = interaction.guild
        cfg = self.bot.cfg(guild)
        if not guild.me.guild_permissions.manage_channels:
            return await interaction.response.send_message(
                "I need **Manage Channels** to create it. Give it to my role, run this again, then you can take it away.",
                ephemeral=True,
            )

        bot_perms = discord.PermissionOverwrite(
            view_channel=True, send_messages=True, embed_links=True, attach_files=True, read_message_history=True,
            manage_messages=True, create_private_threads=True, send_messages_in_threads=True,
        )
        overwrites = {guild.me: bot_perms}
        everyone = guild.default_role

        if kind.value == "verify":
            hide = [guild.get_role(cfg.get(key) or 0) for key in ("member_role_id", "verified_role_id")]
            hide = [r for r in hide if r]
            if not hide:
                return await interaction.response.send_message("Set the member role first with `/config role`.", ephemeral=True)
            overwrites[everyone] = discord.PermissionOverwrite(view_channel=True, send_messages=True, read_message_history=True)
            for role in hide:
                overwrites[role] = discord.PermissionOverwrite(view_channel=False)
        elif kind.value == "bugs":
            overwrites[everyone] = discord.PermissionOverwrite(send_messages=False, send_messages_in_threads=True, create_public_threads=False, create_private_threads=False, add_reactions=False)
        else:
            overwrites[everyone] = discord.PermissionOverwrite(send_messages=False)

        await interaction.response.defer(ephemeral=True)
        if kind.value == "status":
            return await self.create_status_channel(interaction, category, cfg)
        try:
            channel = await guild.create_text_channel(
                name or KINDS[kind.value],
                category=category,
                overwrites=overwrites,
                slowmode_delay=10 if kind.value == "verify" else 0,
                reason=f"/setup {kind.value} by {interaction.user}",
            )
        except discord.HTTPException as e:
            return await interaction.followup.send(f"Couldn't create the channel: {e.text or e}", ephemeral=True)

        if kind.value == "verify":
            cfg.set("verify_channel_id", channel.id)
            embed = discord.Embed(
                title="✅ Verify your account",
                description=(
                    "Verify your account to see the rest of the server.\n\n"
                    "1. Use your verification bot's `/verify` here and follow the steps.\n"
                    "2. Once you're verified you get the **member role** and this channel goes away.\n\n"
                    "-# Stuck? Check your DMs from the verification bot or ask a staff member."
                ),
                color=brand(cfg),
            )
            await channel.send(embed=embed)
            note = "The welcome card now points here."
        elif kind.value == "bugs":
            cfg.set("bug_channel_id", channel.id)
            note = await post_bug_panel(guild, channel, cfg)
        else:
            w = dict(cfg.get("welcome", {}))
            w["channel_id"] = channel.id
            cfg.set("welcome", w)
            note = "Welcome cards will be posted here and still sent by DM."

        await interaction.followup.send(f"Created {channel.mention}. {note}\nYou can take **Manage Channels** away from my role now.", ephemeral=True)

    async def create_status_channel(self, interaction, category, cfg):
        from cogs.heartbeat import CHANNEL_NAMES
        guild = interaction.guild
        overwrites = {
            guild.default_role: discord.PermissionOverwrite(view_channel=True, connect=False),
            # rename rights only on this channel, so Manage Channels can be taken back after
            guild.me: discord.PermissionOverwrite(view_channel=True, manage_channels=True),
        }
        try:
            channel = await guild.create_voice_channel(CHANNEL_NAMES["online"].format(label=self.bot.settings.get("status_label") or "Warden"), category=category, overwrites=overwrites, reason=f"/setup status by {interaction.user}")
        except discord.HTTPException as e:
            return await interaction.followup.send(f"Couldn't create the channel: {e.text or e}", ephemeral=True)
        cfg.set("status_channel_id", channel.id)
        await interaction.followup.send(
            f"Created {channel.mention}. Its name changes when the bot goes offline, restarts or is under maintenance.\n"
            "You can take **Manage Channels** away from my role now, I can still rename this one.",
            ephemeral=True,
        )

    @app_commands.command(name="maintenance", description="Turn the bot off for maintenance, with a note for members")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(note="Optional, like: Updating the bot, back in about 10 minutes")
    async def maintenance(self, interaction: discord.Interaction, note: app_commands.Range[str, 1, 120] = "Quick maintenance, back soon"):
        await interaction.response.send_message(
            "Turning off for maintenance. Start it again with start.bat when you're done.", ephemeral=True
        )
        await self.bot.change_presence(status=discord.Status.idle, activity=discord.CustomActivity(name=f"🛠️ {note}"))
        self.bot.stop_reason = f"maintenance: {note}"
        await self.bot.close()


async def setup(bot):
    await bot.add_cog(Setup(bot))
