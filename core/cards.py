from pathlib import Path

import discord

from core.config import ROOT
from core.punish import describe

DEFAULT_COLOR = "#9B59FF"


class _Safe(dict):
    def __missing__(self, key):
        return "{" + key + "}"


def fill(text: str, **values) -> str:
    return (text or "").format_map(_Safe(values))


def color_of(value) -> discord.Colour:
    try:
        return discord.Colour.from_str(str(value or DEFAULT_COLOR))
    except ValueError:
        return discord.Colour.from_str(DEFAULT_COLOR)


def banner_media(value: str, name: str = "banner"):
    # value is a link or a path inside the bot folder
    value = (value or "").strip()
    if not value:
        return None, None
    if value.startswith(("http://", "https://")):
        return value, None
    path = ROOT / value
    if not path.is_file():
        return None, None
    filename = name + Path(value).suffix.lower()
    return f"attachment://{filename}", discord.File(path, filename=filename)


def placeholders(member: discord.Member, cfg) -> dict:
    rules_id, verify_id = cfg.get("rules_channel_id"), cfg.get("verify_channel_id")
    return dict(
        user=member.mention,
        name=member.display_name,
        server=member.guild.name,
        count=member.guild.member_count or "?",
        rules=f"<#{rules_id}>" if rules_id else "#rules",
        verify=f"<#{verify_id}>" if verify_id else "the verify channel",
    )


def welcome_card(member: discord.Member, cfg) -> tuple:
    w = cfg.get("welcome", {})
    values = placeholders(member, cfg)
    media, file = banner_media(w.get("banner", ""))
    container = discord.ui.Container(accent_colour=color_of(w.get("color") or cfg.get("color")))
    if media:
        container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media)))
    body = f"## {fill(w.get('title', 'Welcome, {name}!'), **values)}\n{fill(w.get('text', ''), **values)}"
    container.add_item(discord.ui.Section(discord.ui.TextDisplay(body[:3500]), accessory=discord.ui.Thumbnail(member.display_avatar.url)))
    footer = fill(w.get("footer", ""), **values)
    if footer:
        container.add_item(discord.ui.Separator())
        container.add_item(discord.ui.TextDisplay(f"-# {footer}"))
    view = discord.ui.LayoutView(timeout=None)
    view.add_item(container)
    return view, [file] if file else []


def rule_parts(rule):
    # old rules files used [name, text] instead of a dict
    if isinstance(rule, dict):
        return rule.get("emoji", ""), rule.get("name", ""), rule.get("text", "")
    if isinstance(rule, list):
        rule = (rule + ["", ""])[:2]
        return "", rule[0], rule[1]
    return "", "", str(rule)


def warning_lines(cfg) -> list:
    lines = [f"{c} warnings = {describe(a)}" for c, a in sorted(cfg.punishments.items())]
    severe = sorted(cfg.severe_punishments.items())
    if severe:
        lines.append("Slurs, NSFW or telling someone to kys: " + ", ".join(f"{'1st time' if c == 1 else f'{c} times'} = {describe(a)}" for c, a in severe))
    days = cfg.get("warn_expire_days", 0)
    if lines and days:
        lines.append(f"Warnings expire after {days} days")
    return lines


def rules_embed(cfg, guild: discord.Guild = None) -> tuple:
    data = cfg.rules
    embed = discord.Embed(title=data.get("title", "Rules")[:256], color=color_of(data.get("color") or cfg.get("color")))

    desc = data.get("intro", "")
    guidelines = list(data.get("guidelines", []))
    if data.get("show_warnings", True):
        guidelines += warning_lines(cfg)
    if guidelines:
        block = [f"> {data.get('guidelines_title') or '⚖️ **General Guidelines:**'}"] + [f"> • {g}" for g in guidelines]
        desc = (desc + "\n\n" if desc else "") + "\n".join(block)
    embed.description = desc[:4096]

    for rule in data.get("rules", [])[:24]:
        emoji, name, text = rule_parts(rule)
        embed.add_field(name=(f"{emoji} {name}".strip() or "\u200b")[:256], value=(text or "\u200b")[:1024], inline=True)

    media, file = banner_media(data.get("banner") or cfg.get("welcome", {}).get("banner", ""), "rules")
    if media:
        embed.set_image(url=media)
    if data.get("footer"):
        embed.set_footer(text=data["footer"][:2048], icon_url=guild.icon.url if guild is not None and guild.icon else None)
    return embed, [file] if file else []
