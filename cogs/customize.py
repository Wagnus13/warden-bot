import re

import discord
from discord import app_commands
from discord.ext import commands

from core.cards import color_of, rule_parts, rules_embed, welcome_card

ADMIN = discord.Permissions(manage_guild=True)
HEX = re.compile(r"^#?[0-9a-fA-F]{6}$")


def _hex(value: str) -> str:
    value = value.strip()
    if not value:
        return ""
    if not HEX.match(value):
        raise ValueError("Colors look like `#9B59FF`.")
    return "#" + value.lstrip("#").upper()


def rules_to_text(rules: list) -> str:
    lines = []
    for rule in rules:
        emoji, name, text = rule_parts(rule)
        head = f"{emoji} {name}".strip()
        lines.append(f"{head}: {text}" if head else text)
    return "\n".join(lines)


def text_to_rules(text: str) -> list:
    # "🤝 Respect: be nice", the emoji is optional
    rules = []
    for line in text.splitlines():
        line = line.strip().lstrip("-•").strip()
        if not line:
            continue
        head, sep, body = line.partition(":")
        if not sep or len(head.split()) > 4:
            rules.append({"emoji": "", "name": "", "text": line})
            continue
        words = head.split()
        emoji = ""
        if words and not any(c.isalnum() for c in words[0]):
            emoji = words.pop(0)
        rules.append({"emoji": emoji, "name": " ".join(words), "text": body.strip()})
    return rules


class WelcomeModal(discord.ui.Modal, title="Customize the welcome card"):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        w = cfg.get("welcome", {})
        self.t = discord.ui.TextInput(label="Title", default=w.get("title", ""), max_length=200)
        self.text = discord.ui.TextInput(label="Message (placeholders: /help customize)", style=discord.TextStyle.paragraph, default=w.get("text", ""), max_length=2000)
        self.footer = discord.ui.TextInput(label="Small text at the bottom", default=w.get("footer", ""), required=False, max_length=200)
        self.color = discord.ui.TextInput(label="Color (like #9B59FF, empty = bot color)", default=w.get("color", ""), required=False, max_length=7)
        self.banner = discord.ui.TextInput(label="Banner (link or assets/file, empty = none)", default=w.get("banner", ""), required=False, max_length=500)
        for item in (self.t, self.text, self.footer, self.color, self.banner):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        try:
            color = _hex(self.color.value)
        except ValueError as e:
            return await interaction.response.send_message(str(e), ephemeral=True)
        w = dict(self.cfg.get("welcome", {}))
        w.update(title=self.t.value, text=self.text.value, footer=self.footer.value, color=color, banner=self.banner.value.strip())
        self.cfg.set("welcome", w)
        await interaction.response.defer(ephemeral=True)
        view, files = welcome_card(interaction.user, self.cfg)
        await interaction.followup.send(view=view, files=files, ephemeral=True)


class RulesModal(discord.ui.Modal, title="Customize the rules"):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        data = cfg.rules
        self.t = discord.ui.TextInput(label="Title", default=data.get("title", ""), max_length=200)
        self.intro = discord.ui.TextInput(label="Text under the title", default=data.get("intro", ""), required=False, max_length=500)
        self.guidelines = discord.ui.TextInput(
            label="General guidelines, one per line",
            style=discord.TextStyle.paragraph,
            default="\n".join(data.get("guidelines", [])),
            required=False,
            max_length=1000,
            placeholder="The warning steps are added at the end automatically",
        )
        self.rules = discord.ui.TextInput(
            label="Rules, one per line (🤝 Name: text)",
            style=discord.TextStyle.paragraph,
            default=rules_to_text(data.get("rules", []))[:4000],
            max_length=4000,
        )
        self.footer = discord.ui.TextInput(label="Footer", default=data.get("footer", ""), required=False, max_length=200)
        for item in (self.t, self.intro, self.guidelines, self.rules, self.footer):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        rules = text_to_rules(self.rules.value)
        if len(rules) > 24:
            return await interaction.response.send_message("Max 24 rules (Discord's limit).", ephemeral=True)
        data = dict(self.cfg.rules)
        data.update(
            title=self.t.value,
            intro=self.intro.value,
            guidelines=[g.strip().lstrip("-•").strip() for g in self.guidelines.value.splitlines() if g.strip()],
            rules=rules,
            footer=self.footer.value,
        )
        self.cfg.set("rules", data)
        await interaction.response.defer(ephemeral=True)
        embed, files = rules_embed(self.cfg, interaction.guild)
        await interaction.followup.send("Saved! This is how it looks. Use `/rules post` to post it.", embed=embed, files=files, ephemeral=True)


class Customize(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    group = app_commands.Group(name="customize", description="Change the bot's texts and looks", guild_only=True, default_permissions=ADMIN)

    @group.command(name="welcome", description="Edit the welcome card (opens a form)")
    async def welcome(self, interaction: discord.Interaction):
        await interaction.response.send_modal(WelcomeModal(self.bot.cfg(interaction.guild)))

    @group.command(name="welcomechannel", description="Also post the welcome card in a channel (leave empty to only DM)")
    async def welcomechannel(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        cfg = self.bot.cfg(interaction.guild)
        w = dict(cfg.get("welcome", {}))
        w["channel_id"] = channel.id if channel else 0
        cfg.set("welcome", w)
        msg = f"Welcome cards will be posted in {channel.mention} too." if channel else "Welcome cards won't be posted in a channel anymore."
        await interaction.response.send_message(msg, ephemeral=True)

    @group.command(name="rules", description="Edit the rules text (opens a form)")
    async def rules(self, interaction: discord.Interaction):
        await interaction.response.send_modal(RulesModal(self.bot.cfg(interaction.guild)))

    @group.command(name="rulesbanner", description="Image at the bottom of the rules (link or assets/file, empty = welcome banner)")
    async def rulesbanner(self, interaction: discord.Interaction, image: str = ""):
        cfg = self.bot.cfg(interaction.guild)
        data = dict(cfg.rules)
        data["banner"] = image.strip()
        cfg.set("rules", data)
        await interaction.response.send_message("Rules banner updated. Check it with `/rules preview`.", ephemeral=True)

    @group.command(name="color", description="Main color of the bot's messages, like #9B59FF")
    async def color(self, interaction: discord.Interaction, hex_color: str):
        try:
            value = _hex(hex_color)
        except ValueError as e:
            return await interaction.response.send_message(str(e), ephemeral=True)
        self.bot.cfg(interaction.guild).set("color", value)
        embed = discord.Embed(description=f"Color set to `{value}`.", color=color_of(value))
        await interaction.response.send_message(embed=embed, ephemeral=True)


async def setup(bot):
    await bot.add_cog(Customize(bot))
