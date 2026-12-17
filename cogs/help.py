import discord
from discord import app_commands
from discord.ext import commands

from core.util import brand, channel_mention

# Each section: (title, intro, [(command, what it does), ...])
SECTIONS = {
    "setup": (
        "📘 Setup",
        "Do this once, in order. Everything can be changed later.",
        [
            ("1. Channels", "`/config channel`: rules and logs. `/setup` creates the verify, bugs and welcome channels ready to use."),
            ("2. Roles", "`/config role`: the role your verification bot gives, the member role and the bug team."),
            ("3. Staff", "`/config staffrole add`: staff roles are not affected by the word filter."),
            ("4. Word filter", "`/filter edit`: paste the severe, mild and light words."),
            ("5. Texts", "`/customize rules` and `/customize welcome`, then `/rules post`."),
            ("6. Panels", "`/pingroles post` and `/bugpanel`."),
            ("Check it", "`/config view` shows every setting."),
        ],
    ),
    "moderation": (
        "🛡️ Moderation",
        "Punishments are applied automatically when a member reaches a step.",
        [
            ("/warn", "Give a warning. Turn on `severe` for slurs, threats or NSFW."),
            ("/warnings", "See a member's history."),
            ("/delwarn · /clearwarns", "Remove one warning, or all of them."),
            ("/filter edit", "Edit the word lists in a form. Severe and mild give warnings, light only deletes the message."),
            ("/filter add · remove · list", "Change or check single words. `word*` also blocks words starting with it."),
            ("/filter export · import", "Download or upload the lists as a text file."),
            ("/filter toggle · ignore", "Turn the filter off, or skip a channel."),
        ],
    ),
    "settings": (
        "⚙️ Settings",
        "Only members with Manage Server can use these.",
        [
            ("/config view", "Every setting on one page."),
            ("/setup", "Creates the verify, bugs, welcome or status channel with the right permissions. Needs Manage Channels on my role for a moment."),
            ("/maintenance", "Turns the bot off with a note, shown in the status channel and the log."),
            ("/config channel", "Rules, verify, logs, bugs and help channels."),
            ("/config role", "Verified role, member role and bug team."),
            ("/config staffrole", "Add or remove staff roles."),
            ("/config punishment", "What happens at X normal or severe warnings."),
            ("/config expiry", "How many days a warning stays active."),
            ("/config welcomedm", "Welcome DM on or off."),
            ("/status", "Change what the bot is playing or watching."),
            ("/links", "Invite sent to anyone who DMs the bot, and the rejoin link sent after a softban or kick."),
        ],
    ),
    "looks": (
        "🎨 Customization",
        "Placeholders for the welcome text: `{user}` `{name}` `{server}` `{count}` `{rules}` `{verify}`",
        [
            ("/customize rules", "Edit the rules in a form. One rule per line: `🤝 Respect: Be kind`."),
            ("/rules export · import", "Same thing with a text file, easier for big changes."),
            ("/rules preview · post", "See the rules privately, or post them."),
            ("/customize welcome", "Title, message, footer, color and banner of the welcome card."),
            ("/customize welcomechannel", "Channel where welcome cards are posted."),
            ("/customize rulesbanner · color", "Rules image and the bot's main color."),
            ("/profile", "Bot name, picture, banner, About Me and status. Only the bot's owners can use it, also works in the bot's DMs."),
            ("/update", "Checks GitHub for a new version right now (it also checks by itself every 15 min). Only the bot's owners."),
            ("/testwelcome", "See the welcome card as a new member."),
        ],
    ),
    "community": (
        "🌐 Community",
        "Tools for members and the team.",
        [
            ("/pingroles add · remove · post", "Panel where members pick their pings."),
            ("/bugpanel", "Posts the bug report panel and locks the bugs channel."),
            ("/bugreport", "Anyone can report a bug. It opens a private thread with the reporter and the bug team."),
            ("Report buttons", "Fixed, Known, Not a bug or Troll. Troll warns the reporter and blocks them, `/bugunblock` undoes it."),
            ("/squads add · remove · mode · roster", "Keep members in a single squad."),
            ("/newaccounts", "Flag or time out accounts that are too new."),
        ],
    ),
}

OPTIONS = [
    ("setup", "Setup", "First steps", "📘"),
    ("moderation", "Moderation", "Warnings and word filter", "🛡️"),
    ("settings", "Settings", "Channels, roles and punishments", "⚙️"),
    ("looks", "Customization", "Rules, welcome card and colors", "🎨"),
    ("community", "Community", "Pings, bug reports, squads", "🌐"),
]


def section_embed(key: str, color) -> discord.Embed:
    title, intro, rows = SECTIONS[key]
    embed = discord.Embed(title=title, description=intro, color=color)
    for name, value in rows:
        embed.add_field(name=name, value=value, inline=False)
    embed.set_footer(text="Who can use each command: Server Settings > Integrations > (the bot's name)")
    return embed


class HelpSelect(discord.ui.Select):
    def __init__(self, current: str = "setup"):
        super().__init__(
            placeholder="Choose a section",
            custom_id="help:section",
            options=[discord.SelectOption(label=l, value=v, description=d, emoji=e, default=(v == current)) for v, l, d, e in OPTIONS],
        )

    async def callback(self, interaction: discord.Interaction):
        key = self.values[0]
        embed = section_embed(key, brand(interaction.client.cfg(interaction.guild)))
        if interaction.message and interaction.message.flags.ephemeral:
            await interaction.response.edit_message(embed=embed, view=HelpView(key))
        else:
            # public guide: answer privately so the posted guide stays the same for everyone
            await interaction.response.send_message(embed=embed, view=HelpView(key), ephemeral=True)


class HelpView(discord.ui.View):
    def __init__(self, current: str = "setup"):
        super().__init__(timeout=None)
        self.add_item(HelpSelect(current))


class Help(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    @app_commands.command(name="help", description="How to use and set up the bot")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    @app_commands.choices(page=[app_commands.Choice(name=l, value=v) for v, l, _, _ in OPTIONS])
    @app_commands.describe(page="Open a section directly", post="Post the guide in this channel for everyone (default: only you see it)")
    async def help(self, interaction: discord.Interaction, page: app_commands.Choice[str] = None, post: bool = False):
        cfg = self.bot.cfg(interaction.guild)
        help_channel = cfg.get("help_channel_id")
        if help_channel and interaction.channel_id != help_channel and not post:
            return await interaction.response.send_message(f"Use this in {channel_mention(help_channel)}.", ephemeral=True)
        key = page.value if page else "setup"
        await interaction.response.send_message(embed=section_embed(key, brand(cfg)), view=HelpView(key), ephemeral=not post)


async def setup(bot):
    bot.add_view(HelpView())
    await bot.add_cog(Help(bot))
