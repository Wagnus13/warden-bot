import io

import discord
from discord import app_commands
from discord.ext import commands

from core.punish import describe, parse_duration
from core.util import brand, channel_mention
from core.textformat import words_from_file, words_from_lines, words_to_file
from core.wordfilter import normalize_word

ADMIN = discord.Permissions(manage_guild=True)


PUNISH_OPTIONS = ["timeout:10m", "timeout:1h", "timeout:6h", "timeout:1d", "timeout:7d", "kick", "ban", "none"]


async def _punish_choices(interaction: discord.Interaction, current: str):
    return [app_commands.Choice(name=describe(o) if o != "none" else "nothing (remove this step)", value=o) for o in PUNISH_OPTIONS if current.lower() in o][:25]


LEVELS = [
    app_commands.Choice(name="severe (slurs, kys, sexual): severe punishments", value="severe"),
    app_commands.Choice(name="mild (insults): normal warning", value="mild"),
    app_commands.Choice(name="light (crude stuff): deleted, no warning", value="light"),
]
LEVEL_INFO = {
    "severe": ("Severe words", "Slurs, kys, sexual content. Severe punishments"),
    "mild": ("Mild words", "Insults aimed at people. Normal warning"),
    "light": ("Light words", "Crude stuff. Message deleted, no warning"),
}


def _counts(cfg) -> str:
    return f"{len(cfg.severe_words)} severe, {len(cfg.filter_words)} mild and {len(cfg.light_words)} light"


class WordsModal(discord.ui.Modal, title="Blocked words"):
    def __init__(self, cfg):
        super().__init__()
        self.cfg = cfg
        self.inputs = {}
        for level, (label, desc) in LEVEL_INFO.items():
            box = discord.ui.TextInput(style=discord.TextStyle.paragraph, default="\n".join(cfg.words(level))[:4000], required=False, max_length=4000)
            self.inputs[level] = box
            self.add_item(discord.ui.Label(text=label, description=f"{desc}. One per line, word* = starts with", component=box))

    async def on_submit(self, interaction: discord.Interaction):
        self.cfg.set_words({level: words_from_lines(box.value) for level, box in self.inputs.items()})
        await interaction.response.send_message(f"Saved: {_counts(self.cfg)} word(s).", ephemeral=True)


class Settings(commands.Cog):

    def __init__(self, bot):
        self.bot = bot

    config = app_commands.Group(name="config", description="Bot settings", guild_only=True, default_permissions=ADMIN)
    filt = app_commands.Group(name="filter", description="Blocked words", guild_only=True, default_permissions=ADMIN)

    # /config
    @config.command(name="view", description="Show current settings")
    async def view(self, interaction: discord.Interaction):
        cfg = self.bot.cfg(interaction.guild)

        def role(rid):
            return f"<@&{rid}>" if rid else "not set"

        steps = cfg.punishments
        embed = discord.Embed(title=f"Bot settings · {interaction.guild.name}", color=brand(cfg))
        embed.add_field(name="Rules channel", value=channel_mention(cfg.get("rules_channel_id"), "not set"))
        embed.add_field(name="Verify channel", value=channel_mention(cfg.get("verify_channel_id"), "not set"))
        embed.add_field(name="Log channel", value=channel_mention(cfg.get("log_channel_id"), "not set"))
        embed.add_field(name="Bug channel", value=channel_mention(cfg.get("bug_channel_id"), "not set"))
        embed.add_field(name="Help channel", value=channel_mention(cfg.get("help_channel_id"), "any"))
        embed.add_field(name="Verified role", value=role(cfg.get("verified_role_id")))
        embed.add_field(name="Community member role", value=role(cfg.get("member_role_id")))
        embed.add_field(name="Bug reports team", value=role(cfg.get("bug_role_id")))
        embed.add_field(name="Staff roles", value=", ".join(role(r) for r in cfg.get("staff_role_ids", [])) or "none (anyone with Manage Messages counts)")
        embed.add_field(
            name="Punishments (normal warnings)",
            value="\n".join(f"{c} warnings: {describe(a)}" for c, a in sorted(steps.items())) or "none",
        )
        embed.add_field(
            name="Punishments (severe words)",
            value="\n".join(f"{c}: {describe(a)}" for c, a in sorted(cfg.severe_punishments.items())) or "none",
        )
        days = cfg.get("warn_expire_days", 0)
        embed.add_field(name="Warnings expire", value=f"after {days} days" if days else "never")
        embed.add_field(name="Word filter", value=f"{'on' if cfg.get('filter', {}).get('enabled', True) else 'off'}, {_counts(cfg)} word(s)")
        w = cfg.get("welcome", {})
        embed.add_field(name="Welcome", value=f"DM {'on' if w.get('dm', True) else 'off'}, channel {channel_mention(w.get('channel_id'), 'off')}")
        embed.add_field(name="Ping roles", value=str(len(cfg.get("ping_roles", []))) + " on the panel")
        embed.add_field(name="Squad roles", value=", ".join(role(r) for r in cfg.get("squad_role_ids", [])) or "none")
        na = cfg.get("new_account_action", "flag")
        embed.add_field(name="New accounts", value="off" if na == "off" else f"{na} if younger than {cfg.get('new_account_days', 7)} days")
        await interaction.response.send_message(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @config.command(name="channel", description="Set one of the bot's channels")
    @app_commands.choices(
        which=[
            app_commands.Choice(name="rules", value="rules_channel_id"),
            app_commands.Choice(name="verify", value="verify_channel_id"),
            app_commands.Choice(name="logs", value="log_channel_id"),
            app_commands.Choice(name="bugs", value="bug_channel_id"),
            app_commands.Choice(name="help", value="help_channel_id"),
        ]
    )
    @app_commands.describe(channel="Bugs can also go to a forum channel (each report becomes a post)")
    async def set_channel(self, interaction: discord.Interaction, which: app_commands.Choice[str], channel: discord.TextChannel | discord.ForumChannel):
        if isinstance(channel, discord.ForumChannel) and which.value != "bug_channel_id":
            return await interaction.response.send_message("Only the bugs channel can be a forum.", ephemeral=True)
        self.bot.cfg(interaction.guild).set(which.value, channel.id)
        await interaction.response.send_message(f"{which.name} channel set to {channel.mention}.", ephemeral=True)

    @config.command(name="role", description="Set the verified, community member or bug team role")
    @app_commands.choices(
        which=[
            app_commands.Choice(name="verified role (from a verification bot)", value="verified_role_id"),
            app_commands.Choice(name="community member role", value="member_role_id"),
            app_commands.Choice(name="bug reports team (added to every report)", value="bug_role_id"),
        ]
    )
    async def set_role(self, interaction: discord.Interaction, which: app_commands.Choice[str], role: discord.Role):
        self.bot.cfg(interaction.guild).set(which.value, role.id)
        await interaction.response.send_message(f"{which.name} set to {role.mention}.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @config.command(name="staffrole", description="Add or remove a staff role (staff are ignored by the filter)")
    @app_commands.choices(action=[app_commands.Choice(name="add", value="add"), app_commands.Choice(name="remove", value="remove")])
    async def staffrole(self, interaction: discord.Interaction, action: app_commands.Choice[str], role: discord.Role):
        roles = list(self.bot.cfg(interaction.guild).get("staff_role_ids", []))
        if action.value == "add" and role.id not in roles:
            roles.append(role.id)
        elif action.value == "remove" and role.id in roles:
            roles.remove(role.id)
        self.bot.cfg(interaction.guild).set("staff_role_ids", roles)
        await interaction.response.send_message(f"Staff roles updated ({action.value} {role.mention}).", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @config.command(name="punishment", description="What happens when someone reaches X warnings")
    @app_commands.describe(level="Which kind of warnings this step is for", warnings="Number of active warnings of that kind", action="Pick one, or type timeout:30m / timeout:3d for other lengths")
    @app_commands.autocomplete(action=_punish_choices)
    @app_commands.choices(level=[
        app_commands.Choice(name="normal warnings (mild words + /warn)", value="punishments"),
        app_commands.Choice(name="severe words", value="severe_punishments"),
    ])
    async def punishment(self, interaction: discord.Interaction, level: app_commands.Choice[str], warnings: app_commands.Range[int, 1, 50], action: str):
        action = action.strip().lower()
        cfg = self.bot.cfg(interaction.guild)
        steps = {str(k): v for k, v in (cfg.punishments if level.value == "punishments" else cfg.severe_punishments).items()}
        if action == "none":
            steps.pop(str(warnings), None)
        else:
            if action.startswith("timeout"):
                try:
                    parse_duration(action.partition(":")[2] or "10m")
                except ValueError as e:
                    return await interaction.response.send_message(str(e), ephemeral=True)
            elif action not in ("kick", "ban"):
                return await interaction.response.send_message("Use timeout:10m, timeout:1h, kick, ban or none.", ephemeral=True)
            steps[str(warnings)] = action
        cfg.set(level.value, dict(sorted(steps.items(), key=lambda kv: int(kv[0]))))
        kind = "severe" if level.value == "severe_punishments" else "normal"
        await interaction.response.send_message(f"At {warnings} {kind} warning(s): {describe(action) if action != 'none' else 'nothing'}. The rules message shows the new steps after `/rules post`.", ephemeral=True)

    @config.command(name="expiry", description="Days until a warning stops counting (0 = never)")
    async def expiry(self, interaction: discord.Interaction, days: app_commands.Range[int, 0, 365]):
        self.bot.cfg(interaction.guild).set("warn_expire_days", days)
        await interaction.response.send_message(f"Warnings now expire after {days} days." if days else "Warnings never expire now.", ephemeral=True)

    @config.command(name="welcomedm", description="Turn the welcome DM on or off")
    async def welcome(self, interaction: discord.Interaction, enabled: bool):
        w = dict(self.bot.cfg(interaction.guild).get("welcome", {}))
        w["dm"] = enabled
        self.bot.cfg(interaction.guild).set("welcome", w)
        await interaction.response.send_message(f"Welcome DM {'on' if enabled else 'off'}.", ephemeral=True)

    # /filter
    @filt.command(name="add", description="Block a word (end it with * to also block words starting with it)")
    @app_commands.choices(level=LEVELS)
    async def add(self, interaction: discord.Interaction, word: str, level: app_commands.Choice[str]):
        cfg = self.bot.cfg(interaction.guild)
        word = word.strip().lower()
        if not normalize_word(word).strip("*"):
            return await interaction.response.send_message("That word is empty after cleanup.", ephemeral=True)
        lists = {lv: [w for w in cfg.words(lv) if w != word] for lv in LEVEL_INFO}
        lists[level.value].append(word)
        cfg.set_words(lists)
        await interaction.response.send_message(f"Blocked `{word}` ({level.value}).", ephemeral=True)

    @filt.command(name="addmany", description="Block several words at once, separated by commas or spaces")
    @app_commands.choices(level=LEVELS)
    async def addmany(self, interaction: discord.Interaction, words: str, level: app_commands.Choice[str]):
        cfg = self.bot.cfg(interaction.guild)
        new = words_from_lines(words.replace(" ", "\n"))
        lists = {lv: [w for w in cfg.words(lv) if w not in new] for lv in LEVEL_INFO}
        lists[level.value].extend(new)
        cfg.set_words(lists)
        await interaction.response.send_message(f"Added {len(new)} {level.value} word(s). Now {_counts(cfg)}.", ephemeral=True)

    @filt.command(name="edit", description="Edit all blocked word lists in a form")
    async def edit_words(self, interaction: discord.Interaction):
        cfg = self.bot.cfg(interaction.guild)
        if any(len("\n".join(cfg.words(lv))) > 4000 for lv in LEVEL_INFO):
            return await interaction.response.send_message("A list is too long for the form, use `/filter export` and `/filter import`.", ephemeral=True)
        await interaction.response.send_modal(WordsModal(cfg))

    @filt.command(name="export", description="Download the blocked words as a text file")
    async def export_words(self, interaction: discord.Interaction):
        cfg = self.bot.cfg(interaction.guild)
        text = words_to_file({lv: cfg.words(lv) for lv in LEVEL_INFO})
        file = discord.File(io.BytesIO(text.encode("utf-8")), filename="blocked-words.txt")
        await interaction.response.send_message("Edit the file and upload it back with `/filter import`.", file=file, ephemeral=True)

    @filt.command(name="import", description="Replace the blocked words with an uploaded text file")
    @app_commands.describe(file="The .txt from /filter export (sections [severe], [mild] and [light])")
    async def import_words(self, interaction: discord.Interaction, file: discord.Attachment):
        if file.size > 200_000 or not file.filename.lower().endswith(".txt"):
            return await interaction.response.send_message("Upload a .txt file with one word per line.", ephemeral=True)
        try:
            lists = words_from_file((await file.read()).decode("utf-8-sig"))
        except UnicodeDecodeError:
            return await interaction.response.send_message("I couldn't read that file, save it as UTF-8 text.", ephemeral=True)
        cfg = self.bot.cfg(interaction.guild)
        cfg.set_words(lists)
        await interaction.response.send_message(f"Blocked words replaced: {_counts(cfg)}.", ephemeral=True)

    @filt.command(name="remove", description="Unblock a word")
    async def remove(self, interaction: discord.Interaction, word: str):
        cfg = self.bot.cfg(interaction.guild)
        word = word.strip().lower()
        if not any(word in cfg.words(lv) for lv in LEVEL_INFO):
            return await interaction.response.send_message("That word isn't on the list.", ephemeral=True)
        cfg.set_words({lv: [w for w in cfg.words(lv) if w != word] for lv in LEVEL_INFO})
        await interaction.response.send_message(f"Unblocked `{word}`.", ephemeral=True)

    @filt.command(name="list", description="Show blocked words")
    async def list_words(self, interaction: discord.Interaction):
        cfg = self.bot.cfg(interaction.guild)
        embed = discord.Embed(title="Blocked words", color=brand(cfg))
        for level, (label, desc) in LEVEL_INFO.items():
            words = cfg.words(level)
            embed.add_field(name=f"{label} ({len(words)})", value=(", ".join(f"||{w}||" for w in words) or "none")[:1024], inline=False)
        embed.set_footer(text="/filter edit or /filter export to see and change the full lists")
        await interaction.response.send_message(embed=embed, ephemeral=True)

    @filt.command(name="toggle", description="Turn the word filter on or off")
    async def toggle(self, interaction: discord.Interaction, enabled: bool):
        flt = self.bot.cfg(interaction.guild).data.setdefault("filter", {})
        flt["enabled"] = enabled
        self.bot.cfg(interaction.guild).save()
        await interaction.response.send_message(f"Word filter {'on' if enabled else 'off'}.", ephemeral=True)

    @filt.command(name="ignore", description="Make the filter ignore (or stop ignoring) a channel")
    async def ignore(self, interaction: discord.Interaction, channel: discord.TextChannel):
        flt = self.bot.cfg(interaction.guild).data.setdefault("filter", {})
        ignored = flt.setdefault("ignored_channel_ids", [])
        if channel.id in ignored:
            ignored.remove(channel.id)
            msg = f"Filter is active in {channel.mention} again."
        else:
            ignored.append(channel.id)
            msg = f"Filter now ignores {channel.mention}."
        self.bot.cfg(interaction.guild).save()
        await interaction.response.send_message(msg, ephemeral=True)


class Status(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="status", description="Change what the bot shows under its name")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(kind="Playing, Watching... or just text", text="Like: over the server (leave empty to remove the status)")
    @app_commands.choices(kind=[
        app_commands.Choice(name="Playing ...", value="playing"),
        app_commands.Choice(name="Watching ...", value="watching"),
        app_commands.Choice(name="Listening to ...", value="listening"),
        app_commands.Choice(name="Competing in ...", value="competing"),
        app_commands.Choice(name="Just text (custom status)", value="custom"),
    ])
    async def status(self, interaction: discord.Interaction, kind: app_commands.Choice[str], text: app_commands.Range[str, 0, 120] = ""):
        self.bot.settings.set("status", {"type": kind.value, "text": text})
        await self.bot.apply_status()
        shown = f"{kind.name.replace('...', text).strip()}" if kind.value != "custom" else text
        await interaction.response.send_message(f"Status updated: **{shown}**." if text else "Status removed.", ephemeral=True)


async def setup(bot):
    await bot.add_cog(Status(bot))
    await bot.add_cog(Settings(bot))
