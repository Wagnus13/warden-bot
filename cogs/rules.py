import io

import discord
from discord import app_commands
from discord.ext import commands

from core.cards import rules_embed
from core.textformat import rules_from_file, rules_to_file


class Rules(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    group = app_commands.Group(name="rules", description="Server rules", guild_only=True, default_permissions=discord.Permissions(manage_guild=True))

    @group.command(name="post", description="Post the rules (edit the text first with /customize rules)")
    @app_commands.describe(channel="Where to post (default: the rules channel from /config)")
    async def post(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        cfg = self.bot.cfg(interaction.guild)
        channel = channel or interaction.guild.get_channel(cfg.get("rules_channel_id") or 0) or interaction.channel
        await interaction.response.defer(ephemeral=True)
        embed, files = rules_embed(cfg, interaction.guild)
        try:
            await channel.send(embed=embed, files=files)
        except discord.Forbidden:
            return await interaction.followup.send(f"I can't send messages in {channel.mention}.", ephemeral=True)
        await interaction.followup.send(f"Rules posted in {channel.mention}.", ephemeral=True)

    @group.command(name="preview", description="See the rules privately before posting")
    async def preview(self, interaction: discord.Interaction):
        await interaction.response.defer(ephemeral=True)
        embed, files = rules_embed(self.bot.cfg(interaction.guild), interaction.guild)
        await interaction.followup.send(embed=embed, files=files, ephemeral=True)


    @group.command(name="export", description="Download the rules as a text file to edit them")
    async def export(self, interaction: discord.Interaction):
        text = rules_to_file(self.bot.cfg(interaction.guild).rules)
        file = discord.File(io.BytesIO(text.encode("utf-8")), filename="rules.txt")
        await interaction.response.send_message("Edit this file and upload it back with `/rules import`.", file=file, ephemeral=True)

    @group.command(name="import", description="Upload an edited rules file (from /rules export)")
    @app_commands.describe(file="The edited rules.txt")
    async def import_(self, interaction: discord.Interaction, file: discord.Attachment):
        if file.size > 100_000 or not file.filename.lower().endswith((".txt", ".md")):
            return await interaction.response.send_message("Upload the .txt file you got from `/rules export`.", ephemeral=True)
        cfg = self.bot.cfg(interaction.guild)
        try:
            data = rules_from_file((await file.read()).decode("utf-8-sig"), cfg.rules)
        except (ValueError, UnicodeDecodeError) as e:
            return await interaction.response.send_message(f"I couldn't read that file: {e}", ephemeral=True)
        cfg.set("rules", data)
        await interaction.response.defer(ephemeral=True)
        embed, files = rules_embed(cfg, interaction.guild)
        await interaction.followup.send("Saved! This is how it looks now. Use `/rules post` to post it.", embed=embed, files=files, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Rules(bot))
