import datetime as dt

import discord
from discord import app_commands
from discord.ext import commands

from core.punish import action_for
from core.util import brand, send_log

MOD = discord.Permissions(moderate_members=True)


class Moderation(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def apply_warning(self, member: discord.Member, moderator: discord.abc.User, reason: str, channel=None, severe: bool = False) -> str:
        # normal and severe warnings are counted apart, each with its own steps
        cfg = self.bot.cfg(member.guild)
        db = self.bot.db
        warn_id = db.add_warning(member.guild.id, member.id, moderator.id, reason, severe)
        active = db.get_warnings(member.guild.id, member.id, cfg.get("warn_expire_days", 0))
        count = sum(1 for w in active if bool(w.get("severe")) == severe)
        steps = cfg.severe_punishments if severe else cfg.punishments
        kind, duration = action_for(count, steps)
        label = "severe warning" if severe else "warning"

        # DM first, so they still get it if they end up kicked/banned
        dm = discord.Embed(
            title=f"You got a {label} in {member.guild.name}",
            description=f"**Reason:** {reason}\n**Active {label}s:** {count}",
            color=discord.Color.red() if severe else brand(cfg),
        )
        if kind == "timeout":
            dm.add_field(name="Punishment", value=f"Timed out for {_fmt(duration)}")
        elif kind in ("kick", "ban"):
            dm.add_field(name="Punishment", value="Kicked from the server" if kind == "kick" else "Banned from the server")
            rejoin = self.bot.settings.get("rejoin_link") or self.bot.settings.get("invite_link")
            if kind == "kick" and rejoin:
                dm.add_field(name="Coming back", value=f"You can rejoin here: {rejoin}", inline=False)
        nxt = _next_step(count, steps, label)
        if nxt:
            dm.set_footer(text=nxt)
        try:
            await member.send(content=f"{member.mention} ⚠️ you got a {label} in **{member.guild.name}**", embed=dm)
        except discord.HTTPException:
            pass

        result = "no punishment yet"
        audit = f"Warning #{warn_id} ({count} active): {reason}"
        try:
            if kind == "timeout":
                await member.timeout(duration, reason=audit)
                result = f"timed out for {_fmt(duration)}"
            elif kind == "kick":
                await member.kick(reason=audit)
                result = "kicked"
            elif kind == "ban":
                await member.ban(reason=audit, delete_message_seconds=0)
                result = "banned"
        except discord.Forbidden:
            result = f"should have been {kind}, but my role is too low or I'm missing permissions"

        if channel is not None:
            # short public notice so they notice it right away, deleted after a few seconds
            notice = f"{member.mention} that word isn't allowed here. You got a {label} ({count} active), check your DMs."
            if kind == "timeout":
                notice = f"{member.mention} that word isn't allowed here. You're timed out for {_fmt(duration)}, check your DMs."
            if kind in ("kick", "ban"):
                notice = f"{member.display_name} was {result} for breaking the rules."
            try:
                await channel.send(notice, delete_after=15, allowed_mentions=discord.AllowedMentions(users=True))
            except discord.HTTPException:
                pass

        await send_log(
            self.bot,
            member.guild,
            "🚨 Member warned (severe)" if severe else "⚠️ Member warned",
            f"{member.mention} (`{member.id}`) was warned by {moderator.mention}",
            fields=[("Reason", reason), ("Case", f"#{warn_id}"), ("Type", "Severe" if severe else "Normal"), (f"Active {label}s", count), ("Result", result)],
        )
        return f"Case #{warn_id}: {member.mention} now has **{count}** active {label}(s), {result}."

    @app_commands.command(name="warn", description="Warn a member (punishments happen automatically)")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.describe(member="Who to warn", reason="Why (they'll see this in their DMs)", severe="Count it as a severe warning (slurs, threats, NSFW)")
    async def warn(self, interaction: discord.Interaction, member: discord.Member, reason: app_commands.Range[str, 1, 300], severe: bool = False):
        if member.bot or member == interaction.user:
            return await interaction.response.send_message("You can't warn that member.", ephemeral=True)
        if member == interaction.guild.owner or (member.top_role >= interaction.user.top_role and interaction.user != interaction.guild.owner):
            return await interaction.response.send_message("That member's role is equal to or higher than yours.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        summary = await self.apply_warning(member, interaction.user, reason, severe=severe)
        await interaction.followup.send(summary, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="warnings", description="See a member's warnings")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def warnings(self, interaction: discord.Interaction, member: discord.Member):
        cfg = self.bot.cfg(interaction.guild)
        all_warns = self.bot.db.get_warnings(interaction.guild.id, member.id)
        active_ids = {w["id"] for w in self.bot.db.get_warnings(interaction.guild.id, member.id, cfg.get("warn_expire_days", 0))}
        embed = discord.Embed(title=f"Warnings for {member.display_name}", color=brand(cfg))
        embed.set_thumbnail(url=member.display_avatar.url)
        if not all_warns:
            embed.description = "Clean record ✨"
        else:
            lines = []
            for w in all_warns[-15:]:
                status = (" 🚨" if w.get("severe") else "") + ("" if w["id"] in active_ids else " *(expired)*")
                lines.append(f"**#{w['id']}** <t:{w['created_at']}:d> by <@{w['mod_id']}>{status}\n{w['reason']}")
            embed.description = "\n\n".join(lines)[:4000]
            embed.set_footer(text=f"{len(active_ids)} active / {len(all_warns)} total · /delwarn removes one")
        await interaction.response.send_message(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @app_commands.command(name="delwarn", description="Delete one warning by its case number")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    @app_commands.describe(case="The case number shown in /warnings")
    async def delwarn(self, interaction: discord.Interaction, case: int):
        if self.bot.db.delete_warning(interaction.guild.id, case):
            await send_log(self.bot, interaction.guild, "Warning deleted", f"Case #{case} removed by {interaction.user.mention}")
            return await interaction.response.send_message(f"Deleted case #{case}.", ephemeral=True)
        await interaction.response.send_message(f"There's no case #{case}.", ephemeral=True)

    @app_commands.command(name="clearwarns", description="Remove all warnings from a member")
    @app_commands.guild_only()
    @app_commands.default_permissions(moderate_members=True)
    async def clearwarns(self, interaction: discord.Interaction, member: discord.Member):
        n = self.bot.db.clear_warnings(interaction.guild.id, member.id)
        await send_log(self.bot, interaction.guild, "Warnings cleared", f"{n} warning(s) of {member.mention} cleared by {interaction.user.mention}")
        await interaction.response.send_message(f"Cleared {n} warning(s) from {member.mention}.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


def _next_step(count: int, steps: dict, label: str = "warning") -> str:
    later = sorted(c for c in steps if c > count)
    if not later:
        return ""
    c = later[0]
    from core.punish import describe
    return f"At {c} {label}s: {describe(steps[c])}"


def _fmt(delta: dt.timedelta) -> str:
    secs = int(delta.total_seconds())
    for unit, size in (("day", 86400), ("hour", 3600), ("minute", 60)):
        if secs >= size and secs % size == 0:
            n = secs // size
            return f"{n} {unit}{'s' if n != 1 else ''}"
    return f"{secs} seconds"


async def setup(bot):
    await bot.add_cog(Moderation(bot))
