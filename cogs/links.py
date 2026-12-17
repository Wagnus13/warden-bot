import time

import discord
from discord import app_commands
from discord.ext import commands

from core.util import brand, send_log

DM_COOLDOWN = 300      # seconds between answers to the same person
SOFTBAN_WINDOW = 120   # a ban removed within this many seconds counts as a softban


def link_view(url: str, label: str) -> discord.ui.View:
    view = discord.ui.View()
    view.add_item(discord.ui.Button(label=label, url=url, emoji="🔗"))
    return view


class Links(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._answered = {}
        self._bans = {}

    def _home_color(self):
        guild = next((g for g in self.bot.guilds if self.bot.allowed(g)), None)
        return brand(self.bot.cfg(guild)) if guild else discord.Color.from_str("#9B59FF")

    # anyone who DMs the bot gets the server link
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if message.guild is not None or message.author.bot:
            return
        link = self.bot.settings.get("invite_link")
        if not link:
            return
        now = time.time()
        if now - self._answered.get(message.author.id, 0) < DM_COOLDOWN:
            return
        self._answered[message.author.id] = now
        embed = discord.Embed(
            title="Join the server",
            description="I'm just a bot, so I can't answer messages here.\nNeed the server link? Here it is, see you there! You can also use `/invite` here anytime.",
            color=self._home_color(),
        )
        try:
            await message.channel.send(embed=embed, view=link_view(link, "Join the server"))
        except discord.HTTPException:
            pass

    @app_commands.command(name="invite", description="Get the link to join the server")
    @app_commands.allowed_contexts(guilds=True, dms=True, private_channels=False)
    @app_commands.allowed_installs(guilds=True, users=False)
    async def invite(self, interaction: discord.Interaction):
        link = self.bot.settings.get("invite_link")
        if not link:
            return await interaction.response.send_message("There's no invite link set right now.", ephemeral=True)
        embed = discord.Embed(title="Join the server", description="Here's the server link, see you there!", color=self._home_color())
        await interaction.response.send_message(embed=embed, view=link_view(link, "Join the server"), ephemeral=interaction.guild is not None)

    # softban: banned and unbanned right away, so they can come back
    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        self._bans[(guild.id, user.id)] = time.time()

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        banned_at = self._bans.pop((guild.id, user.id), None)
        if banned_at is None or time.time() - banned_at > SOFTBAN_WINDOW or not self.bot.allowed(guild):
            return
        link = self.bot.settings.get("rejoin_link") or self.bot.settings.get("invite_link")
        if not link:
            return
        sent = await self.send_rejoin(user, guild, link, "You were removed from")
        await send_log(self.bot, guild, "🔁 Softban", f"{user.mention} (`{user.id}`) was banned and unbanned.", fields=[("Rejoin link", "sent by DM" if sent else "couldn't DM them (DMs closed or no shared server)")])

    async def send_rejoin(self, user, guild, link, text) -> bool:
        embed = discord.Embed(
            title=f"{text} {guild.name}",
            description="You're allowed to come back. Please read the rules again before chatting.",
            color=brand(self.bot.cfg(guild)),
        )
        try:
            await user.send(embed=embed, view=link_view(link, "Rejoin the server"))
            return True
        except discord.HTTPException:
            return False

    # settings
    @app_commands.command(name="links", description="Set the server invite (sent by DM) and the rejoin link (sent after a softban or kick)")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(invite="Invite sent to anyone who DMs the bot (type none to turn it off)", rejoin="Invite sent after a softban or a kick (type none to use the normal invite)")
    async def links(self, interaction: discord.Interaction, invite: str = None, rejoin: str = None):
        def clean(value):
            value = value.strip()
            if value.lower() == "none":
                return ""
            if not value.startswith(("https://discord.gg/", "https://discord.com/invite/")):
                raise ValueError("Use a full invite link, like https://discord.gg/abc123")
            return value
        try:
            if invite is not None:
                self.bot.settings.set("invite_link", clean(invite))
            if rejoin is not None:
                self.bot.settings.set("rejoin_link", clean(rejoin))
        except ValueError as e:
            return await interaction.response.send_message(str(e), ephemeral=True)
        s = self.bot.settings
        await interaction.response.send_message(
            f"**Invite (DMs):** {s.get('invite_link') or 'off'}\n**Rejoin (softban/kick):** {s.get('rejoin_link') or 'same as invite'}",
            ephemeral=True, suppress_embeds=True,
        )


async def setup(bot):
    await bot.add_cog(Links(bot))
