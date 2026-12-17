import discord
from discord.ext import commands

from core.util import is_staff, send_log
from core.wordfilter import find_blocked


class AutoMod(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    async def check(self, message: discord.Message):
        if message.guild is None or message.author.bot or not isinstance(message.author, discord.Member):
            return
        if not self.bot.allowed(message.guild):
            return
        cfg = self.bot.cfg(message.guild)
        flt = cfg.get("filter", {})
        if not flt.get("enabled", True) or not (cfg.filter_words or cfg.severe_words or cfg.light_words):
            return
        channel_ids = {message.channel.id, getattr(message.channel, "parent_id", None)}
        if channel_ids & set(flt.get("ignored_channel_ids", [])):
            return
        if is_staff(message.author, cfg):
            return
        level = None
        for name in ("severe", "mild", "light"):
            hit = find_blocked(message.content, cfg.words(name))
            if hit:
                level = name
                break
        if level is None:
            return
        try:
            await message.delete()
        except discord.HTTPException:
            pass
        if level == "light":
            # light words: just remove the message and remind them, no warning
            try:
                await message.channel.send(f"{message.author.mention} keep it clean please, that word isn't allowed here.", delete_after=10, allowed_mentions=discord.AllowedMentions(users=True))
            except discord.HTTPException:
                pass
            await send_log(self.bot, message.guild, "🧹 Message removed", f"{message.author.mention} in {message.channel.mention}", color=discord.Color.light_grey(), fields=[("Word", f"||{hit}||"), ("Level", "Light (no warning)")])
            return
        mod = self.bot.get_cog("Moderation")
        if mod:
            await mod.apply_warning(message.author, self.bot.user, f"Blocked word in #{message.channel.name}", channel=message.channel, severe=(level == "severe"))

    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        await self.check(message)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if before.content != after.content:
            await self.check(after)


async def setup(bot):
    await bot.add_cog(AutoMod(bot))
