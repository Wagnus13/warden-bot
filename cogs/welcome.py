import discord
from discord import app_commands
from discord.ext import commands

from core.cards import welcome_card
from core.util import send_log


class Welcome(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot or not self.bot.allowed(member.guild):
            return
        cfg = self.bot.cfg(member.guild)
        w = cfg.get("welcome", {})
        results = []

        if w.get("channel_id"):
            channel = member.guild.get_channel(int(w["channel_id"]))
            if channel:
                view, files = welcome_card(member, cfg)
                try:
                    await channel.send(view=view, files=files, allowed_mentions=discord.AllowedMentions(users=True))
                    results.append(f"posted in {channel.mention}")
                except discord.HTTPException:
                    results.append(f"couldn't post in {channel.mention}")

        if w.get("dm", True):
            view, files = welcome_card(member, cfg)
            try:
                await member.send(view=view, files=files)
                results.append("DM sent")
            except discord.HTTPException:
                results.append("DMs closed")

        age_days = (discord.utils.utcnow() - member.created_at).days
        await send_log(
            self.bot,
            member.guild,
            "👋 Member joined",
            f"{member.mention} (`{member.id}`)",
            color=discord.Color.green(),
            fields=[("Account age", f"{age_days} day(s)"), ("Welcome", ", ".join(results) or "off")],
        )

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        # Optional bridge: when a verification bot gives the "Verified" role, also give the member role.
        if not self.bot.allowed(after.guild):
            return
        cfg = self.bot.cfg(after.guild)
        verified_id = cfg.get("verified_role_id")
        member_id = cfg.get("member_role_id")
        if not verified_id or not member_id or verified_id == member_id:
            return
        had = any(r.id == verified_id for r in before.roles)
        has = any(r.id == verified_id for r in after.roles)
        if has and not had and not any(r.id == member_id for r in after.roles):
            role = after.guild.get_role(member_id)
            if role:
                try:
                    await after.add_roles(role, reason="Verified")
                    await send_log(self.bot, after.guild, "✅ Member verified", f"{after.mention} got {role.mention}", color=discord.Color.green())
                except discord.Forbidden:
                    await send_log(self.bot, after.guild, "Verification problem", f"Couldn't give {role.mention} to {after.mention}. Move my role above it.")

    @app_commands.command(name="testwelcome", description="See the welcome card as if you just joined")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def testwelcome(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        view, files = welcome_card(interaction.user, self.bot.cfg(interaction.guild))
        await interaction.followup.send(view=view, files=files, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Welcome(bot))
