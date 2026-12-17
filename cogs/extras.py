import datetime as dt

import discord
from discord import app_commands
from discord.ext import commands

from core.cards import banner_media, color_of
from core.util import brand, is_staff, send_log

ADMIN = discord.Permissions(manage_guild=True)

BUG_STATUS = {
    "bug:fixed": ("✅ Fixed", discord.Color.green()),
    "bug:known": ("🔧 Known, working on it", discord.Color.gold()),
    "bug:notabug": ("❎ Not a bug", discord.Color.dark_grey()),
}


def _reporter_id(embed: discord.Embed):
    text = embed.footer.text if embed.footer and embed.footer.text else ""
    digits = text.replace("Reporter ID: ", "").strip()
    return int(digits) if digits.isdigit() else None


def _set_status(embed: discord.Embed, value: str):
    for i, f in enumerate(embed.fields):
        if f.name == "Status":
            embed.set_field_at(i, name="Status", value=value, inline=f.inline)


# bug reports
BUG = "🪲"
IMAGE_TYPES = ("image/png", "image/jpeg", "image/gif", "image/webp")
_last_report = {}


def _labeled(text, component, description=None):
    return discord.ui.Label(text=text, description=description, component=component)


class BugReportModal(discord.ui.Modal, title="Report a bug"):
    def __init__(self, bot):
        super().__init__()
        self.bot = bot
        self.what = discord.ui.TextInput(max_length=100, placeholder="Short title, like: Inventory resets after dying")
        self.details = discord.ui.TextInput(style=discord.TextStyle.paragraph, max_length=1500, placeholder="What happened, and how do we make it happen again?")
        self.username = discord.ui.TextInput(required=False, max_length=40)
        self.people = discord.ui.UserSelect(required=False, min_values=0, max_values=5, placeholder="Pick them here")
        self.images = discord.ui.FileUpload(required=False, max_values=3)
        self.add_item(_labeled("What's the bug?", self.what))
        self.add_item(_labeled("What happened?", self.details))
        self.add_item(_labeled("In-game username", self.username, "Optional"))
        self.add_item(_labeled("Anyone else involved?", self.people, "Optional. Like a trade, a dupe or a fight. They'll be added to the report"))
        self.add_item(_labeled("Screenshots", self.images, "Optional, up to 3 images"))

    async def on_submit(self, interaction: discord.Interaction):
        cfg = self.bot.cfg(interaction.guild)
        channel = interaction.guild.get_channel(cfg.get("bug_channel_id") or 0)
        if channel is None:
            return await interaction.response.send_message("Bug reports aren't set up yet, please tell a staff member.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)

        embed = discord.Embed(title=f"{BUG} {self.what.value}", description=self.details.value, color=brand(cfg), timestamp=dt.datetime.now(dt.timezone.utc))
        others = [u for u in self.people.values if u.id != interaction.user.id and not u.bot]
        if others:
            embed.add_field(name="Also involved", value=", ".join(u.mention for u in others), inline=False)
        if self.username.value:
            embed.add_field(name="Username", value=self.username.value)
        embed.add_field(name="Status", value="🕓 Open")
        embed.set_author(name=f"{interaction.user.display_name} ({interaction.user})", icon_url=interaction.user.display_avatar.url)
        embed.set_footer(text=f"Reporter ID: {interaction.user.id}")

        files = []
        for att in self.images.values[:3]:
            if (att.content_type or "").split(";")[0] in IMAGE_TYPES and att.size <= 10 * 1024 * 1024:
                try:
                    files.append(await att.to_file())
                except discord.HTTPException:
                    pass
        if files:
            embed.set_image(url=f"attachment://{files[0].filename}")

        name = f"{BUG} {self.what.value}"[:90]
        where = channel
        try:
            if isinstance(channel, discord.ForumChannel):
                post = await channel.create_thread(name=name, embed=embed, files=files, view=BugStatusView())
                where = post.thread
            else:
                where = await self._private_report(interaction, channel, cfg, name, embed, files, others)
        except discord.HTTPException:
            return await interaction.followup.send("I couldn't send your report, please tell a staff member.", ephemeral=True)
        _last_report[(interaction.guild_id, interaction.user.id)] = discord.utils.utcnow()
        await send_log(self.bot, interaction.guild, f"{BUG} New bug report", f"{interaction.user.mention} reported **{self.what.value}** in {where.mention}")
        await interaction.followup.send(f"Thanks! Your report is in {where.mention}, only you and the team can see it. You'll get a DM when its status changes.", ephemeral=True)

    async def _private_report(self, interaction, channel, cfg, name, embed, files, others=()):
        # only the reporter, the bug team and staff with Manage Threads see it
        try:
            # invitable: the reporter can add more people later by @mentioning them in the thread
            thread = await channel.create_thread(name=name, type=discord.ChannelType.private_thread, invitable=True, auto_archive_duration=10080)
        except discord.HTTPException:
            # no permission for private threads: fall back to a public message + thread
            msg = await channel.send(embed=embed, files=files, view=BugStatusView())
            try:
                return await msg.create_thread(name=name, auto_archive_duration=4320)
            except discord.HTTPException:
                return channel
        await thread.add_user(interaction.user)
        for user in others:
            try:
                await thread.add_user(user)
            except discord.HTTPException:
                pass
        role = interaction.guild.get_role(cfg.get("bug_role_id") or 0)
        if role:
            for member in role.members[:40]:
                try:
                    await thread.add_user(member)
                except discord.HTTPException:
                    pass
        await thread.send(
            content=f"{interaction.user.mention} thanks for the report! The team will check it here. Need someone else in here? Just @mention them.",
            embed=embed,
            files=files,
            view=BugStatusView(),
            allowed_mentions=discord.AllowedMentions(users=True),
        )
        return thread


async def open_bug_report(bot, interaction: discord.Interaction):
    cfg = bot.cfg(interaction.guild)
    if interaction.user.id in cfg.get("bug_blocked_ids", []):
        return await interaction.response.send_message("You can't send bug reports anymore. Talk to staff if you think this is a mistake.", ephemeral=True)
    last = _last_report.get((interaction.guild_id, interaction.user.id))
    if last and (discord.utils.utcnow() - last).total_seconds() < 120:
        wait = 120 - int((discord.utils.utcnow() - last).total_seconds())
        return await interaction.response.send_message(f"You just sent a report. You can send another one in {wait}s.", ephemeral=True)
    await interaction.response.send_modal(BugReportModal(bot))


class BugOpenButton(discord.ui.DynamicItem[discord.ui.Button], template=r"bug:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Report a bug", emoji=BUG, style=discord.ButtonStyle.success, custom_id="bug:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await open_bug_report(interaction.client, interaction)


class BugStatusView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _staff_only(self, interaction: discord.Interaction) -> bool:
        cfg = interaction.client.cfg(interaction.guild)
        if isinstance(interaction.user, discord.Member) and is_staff(interaction.user, cfg):
            return True
        await interaction.response.send_message("Only staff can do that.", ephemeral=True)
        return False

    async def _set(self, interaction: discord.Interaction, key: str):
        if not await self._staff_only(interaction):
            return
        label, color = BUG_STATUS[key]
        embed = interaction.message.embeds[0]
        embed.color = color
        _set_status(embed, f"{label} (by {interaction.user.display_name})")
        await interaction.response.edit_message(embed=embed)
        reporter = _reporter_id(embed)
        if reporter:
            user = interaction.client.get_user(reporter)
            if user:
                try:
                    await user.send(f"Your {interaction.guild.name} bug report **{embed.title.replace(f'{BUG} ', '').replace('🐞 ', '')}** was marked as **{label}**. Thanks for reporting!")
                except discord.HTTPException:
                    pass

    @discord.ui.button(label="Fixed", emoji="✅", style=discord.ButtonStyle.success, custom_id="bug:fixed")
    async def fixed(self, interaction, _):
        await self._set(interaction, "bug:fixed")

    @discord.ui.button(label="Known", emoji="🔧", style=discord.ButtonStyle.primary, custom_id="bug:known")
    async def known(self, interaction, _):
        await self._set(interaction, "bug:known")

    @discord.ui.button(label="Not a bug", emoji="❎", style=discord.ButtonStyle.secondary, custom_id="bug:notabug")
    async def notabug(self, interaction, _):
        await self._set(interaction, "bug:notabug")

    @discord.ui.button(label="Troll", emoji="🤡", style=discord.ButtonStyle.danger, custom_id="bug:troll")
    async def troll(self, interaction, _):
        if await self._staff_only(interaction):
            await interaction.response.send_modal(TrollModal(interaction.message))


class TrollModal(discord.ui.Modal, title="Troll report"):
    reason = discord.ui.TextInput(label="Reason (optional)", required=False, max_length=200, placeholder="Fake / spam report")

    def __init__(self, message: discord.Message):
        super().__init__()
        self.message = message

    async def on_submit(self, interaction: discord.Interaction):
        bot = interaction.client
        cfg = bot.cfg(interaction.guild)
        embed = self.message.embeds[0]
        reporter_id = _reporter_id(embed)
        if not reporter_id:
            return await interaction.response.send_message("Couldn't find who sent this report.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)

        blocked = list(cfg.get("bug_blocked_ids", []))
        if reporter_id not in blocked:
            blocked.append(reporter_id)
            cfg.set("bug_blocked_ids", blocked)

        result = "blocked from /bugreport"
        member = interaction.guild.get_member(reporter_id)
        mod = bot.get_cog("Moderation")
        if member and mod:
            reason = f"Troll bug report{': ' + self.reason.value if self.reason.value else ''}"
            summary = await mod.apply_warning(member, interaction.user, reason)
            result = "warned + " + result
        else:
            summary = "The reporter isn't in the server anymore, so they were only blocked."

        embed.color = discord.Color.dark_red()
        _set_status(embed, f"🤡 Troll report, {result} (by {interaction.user.display_name})")
        await self.message.edit(embed=embed, view=None)
        await interaction.followup.send(summary + "\nUse `/bugunblock` to undo the block.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


# ping roles
def _ping_roles(cfg, guild):
    return [(r, guild.get_role(r["role_id"])) for r in cfg.get("ping_roles", []) if guild.get_role(r["role_id"])]


class MyPingsView(discord.ui.View):
    # green = get it, red = remove it

    def __init__(self, member: discord.Member, cfg):
        super().__init__(timeout=600)
        self.cfg = cfg
        for r, role in _ping_roles(cfg, member.guild)[:20]:
            has = role in member.roles
            button = discord.ui.Button(
                label=f"{'Remove' if has else 'Get'} {r['label']}"[:80],
                emoji=r.get("emoji") or None,
                style=discord.ButtonStyle.danger if has else discord.ButtonStyle.success,
            )
            button.callback = self._make_callback(role.id)
            self.add_item(button)

    def _make_callback(self, role_id):
        async def callback(interaction: discord.Interaction):
            role = interaction.guild.get_role(role_id)
            member = interaction.user
            try:
                if role in member.roles:
                    await member.remove_roles(role, reason="Ping roles panel")
                else:
                    await member.add_roles(role, reason="Ping roles panel")
            except discord.Forbidden:
                return await interaction.response.send_message("I can't give that role, my role needs to be above it.", ephemeral=True)
            member = interaction.guild.get_member(member.id) or member
            await interaction.response.edit_message(embed=my_pings_embed(member, self.cfg), view=MyPingsView(member, self.cfg))
        return callback


def my_pings_embed(member: discord.Member, cfg) -> discord.Embed:
    lines = []
    for r, role in _ping_roles(cfg, member.guild):
        on = role in member.roles
        lines.append(f"{'✅' if on else '➖'} **{r['label']}**")
    embed = discord.Embed(title="Your pings", description="\n".join(lines) or "No ping roles yet.", color=brand(cfg))
    return embed


class OpenPingsButton(discord.ui.DynamicItem[discord.ui.Button], template=r"pings:open"):
    def __init__(self):
        super().__init__(discord.ui.Button(label="Choose my pings", emoji="🔔", style=discord.ButtonStyle.primary, custom_id="pings:open"))

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        cfg = interaction.client.cfg(interaction.guild)
        if not _ping_roles(cfg, interaction.guild):
            return await interaction.response.send_message("There are no ping roles right now.", ephemeral=True)
        await interaction.response.send_message(embed=my_pings_embed(interaction.user, cfg), view=MyPingsView(interaction.user, cfg), ephemeral=True)


class PingRoleButton(discord.ui.DynamicItem[discord.ui.Button], template=r"pingrole:(?P<id>[0-9]+)"):
    # buttons from the first panel version, kept so old panels keep working

    def __init__(self, role_id: int):
        super().__init__(discord.ui.Button(label="Toggle", style=discord.ButtonStyle.secondary, custom_id=f"pingrole:{role_id}"))
        self.role_id = role_id

    @classmethod
    async def from_custom_id(cls, interaction, item, match):
        return cls(int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        role = interaction.guild.get_role(self.role_id)
        if role is None:
            return await interaction.response.send_message("That role doesn't exist anymore.", ephemeral=True)
        try:
            if role in interaction.user.roles:
                await interaction.user.remove_roles(role, reason="Ping role button")
                text = f"Removed {role.mention}."
            else:
                await interaction.user.add_roles(role, reason="Ping role button")
                text = f"Added {role.mention}."
        except discord.Forbidden:
            text = "I can't give that role, my role needs to be above it."
        await interaction.response.send_message(text, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())


async def post_bug_panel(guild, channel, cfg) -> str:
    embed = discord.Embed(
        title=f"{BUG} Bug Reports",
        description=(
            "Found something broken in the game? Let the team know.\n\n"
            "**How to report**\n"
            "1. Click **Report a bug** below (or use `/bugreport` anywhere).\n"
            "2. Describe what happened and how to make it happen again.\n"
            "3. Add screenshots if you can, they help a lot.\n\n"
            "Your report opens in a private thread with you and the team, so they can ask you questions. "
            "You'll get a DM when its status changes.\n\n"
            "-# Fake or troll reports get a warning and block you from reporting."
        ),
        color=brand(cfg),
    )
    view = discord.ui.View(timeout=None)
    view.add_item(BugOpenButton())
    await channel.send(embed=embed, view=view)

    # members only talk inside their report threads
    try:
        await channel.set_permissions(guild.me, send_messages=True, embed_links=True, attach_files=True, create_public_threads=True, create_private_threads=True, send_messages_in_threads=True, reason="Bug reports channel")
        await channel.set_permissions(guild.default_role, send_messages=False, send_messages_in_threads=True, create_public_threads=False, create_private_threads=False, add_reactions=False, reason="Bug reports channel")
    except discord.Forbidden:
        return "Panel posted, but I couldn't lock the channel. Give me Manage Roles and Create Private Threads, or turn off Send Messages for @everyone in that channel yourself."
    return "Panel posted and the channel is locked. Members can only talk inside their own report threads."


class Extras(commands.Cog):
    def __init__(self, bot):
        self.bot = bot

    # bug report
    @app_commands.command(name="bugreport", description="Report a bug in the game")
    @app_commands.guild_only()
    async def bugreport(self, interaction: discord.Interaction):
        await open_bug_report(self.bot, interaction)

    @app_commands.command(name="bugpanel", description="Post the 'Report a bug' panel in the bugs channel and lock the channel")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    async def bugpanel(self, interaction: discord.Interaction):
        cfg = self.bot.cfg(interaction.guild)
        channel = interaction.guild.get_channel(cfg.get("bug_channel_id") or 0)
        if not isinstance(channel, discord.TextChannel):
            return await interaction.response.send_message("Set a text channel first with `/config channel bugs`.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        await interaction.followup.send(await post_bug_panel(interaction.guild, channel, cfg), ephemeral=True)

    @app_commands.command(name="bugunblock", description="Let someone use /bugreport again")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_messages=True)
    async def bugunblock(self, interaction: discord.Interaction, member: discord.User):
        cfg = self.bot.cfg(interaction.guild)
        blocked = cfg.get("bug_blocked_ids", [])
        if member.id not in blocked:
            return await interaction.response.send_message(f"{member.mention} isn't blocked.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
        cfg.set("bug_blocked_ids", [i for i in blocked if i != member.id])
        await interaction.response.send_message(f"{member.mention} can use /bugreport again.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    # ping roles
    pings = app_commands.Group(name="pingroles", description="Opt-in ping roles", guild_only=True, default_permissions=ADMIN)

    @pings.command(name="add", description="Add a role people can pick with a button")
    @app_commands.describe(label="Name shown on the panel", description="What people get pinged for", emoji="Optional emoji")
    async def ping_add(self, interaction: discord.Interaction, role: discord.Role, label: app_commands.Range[str, 1, 80], description: app_commands.Range[str, 0, 200] = "", emoji: str = None):
        cfg = self.bot.cfg(interaction.guild)
        if role.managed or role.is_default():
            return await interaction.response.send_message("That role can't be given out.", ephemeral=True)
        if role.permissions.manage_messages or role.permissions.administrator or role.permissions.kick_members or role.permissions.ban_members:
            return await interaction.response.send_message("That role has staff permissions, it can't be a ping role.", ephemeral=True)
        roles = [r for r in cfg.get("ping_roles", []) if r["role_id"] != role.id]
        if len(roles) >= 20:
            return await interaction.response.send_message("Max 20 ping roles.", ephemeral=True)
        roles.append({"role_id": role.id, "label": label, "description": description, "emoji": emoji})
        cfg.set("ping_roles", roles)
        await interaction.response.send_message(f"Added {role.mention}. Run `/pingroles post` to (re)post the panel.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @pings.command(name="remove", description="Remove a ping role from the panel")
    async def ping_remove(self, interaction: discord.Interaction, role: discord.Role):
        cfg = self.bot.cfg(interaction.guild)
        roles = [r for r in cfg.get("ping_roles", []) if r["role_id"] != role.id]
        cfg.set("ping_roles", roles)
        await interaction.response.send_message("Removed. Run `/pingroles post` to update the panel.", ephemeral=True)

    @pings.command(name="post", description="Post the ping roles panel")
    async def ping_post(self, interaction: discord.Interaction, channel: discord.TextChannel = None):
        cfg = self.bot.cfg(interaction.guild)
        roles = [r for r in cfg.get("ping_roles", []) if interaction.guild.get_role(r["role_id"])]
        if not roles:
            return await interaction.response.send_message("Add roles first with `/pingroles add`.", ephemeral=True)
        container = discord.ui.Container(accent_colour=color_of(cfg.get("color")))
        media, file = banner_media(cfg.get("welcome", {}).get("banner", ""))
        if media:
            container.add_item(discord.ui.MediaGallery(discord.MediaGalleryItem(media)))
        container.add_item(discord.ui.TextDisplay("# 🔔 Pick your pings\nOnly get pinged for what you care about."))
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))
        for r in roles[:20]:
            emoji = f"{r['emoji']} " if r.get("emoji") else ""
            text = f"### {emoji}{r['label']}"
            if r.get("description"):
                text += f"\n{r['description']}"
            container.add_item(discord.ui.TextDisplay(text))
        container.add_item(discord.ui.Separator(spacing=discord.SeparatorSpacing.large))
        container.add_item(discord.ui.ActionRow(OpenPingsButton()))
        view = discord.ui.LayoutView(timeout=None)
        view.add_item(container)
        channel = channel or interaction.channel
        await interaction.response.defer(ephemeral=True)
        try:
            await channel.send(view=view, files=[file] if file else [])
        except discord.Forbidden:
            return await interaction.followup.send(f"I can't send messages in {channel.mention}.", ephemeral=True)
        await interaction.followup.send(f"Panel posted in {channel.mention}.", ephemeral=True)

    # squad guard
    squads = app_commands.Group(name="squads", description="Squad / guild roles", guild_only=True, default_permissions=ADMIN)

    @squads.command(name="add", description="Mark a role as a squad role (members can only have one)")
    async def squad_add(self, interaction: discord.Interaction, role: discord.Role):
        cfg = self.bot.cfg(interaction.guild)
        ids = list(cfg.get("squad_role_ids", []))
        if role.id not in ids:
            ids.append(role.id)
        cfg.set("squad_role_ids", ids)
        await interaction.response.send_message(f"{role.mention} is now a squad role.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @squads.command(name="remove", description="Stop treating a role as a squad role")
    async def squad_remove(self, interaction: discord.Interaction, role: discord.Role):
        cfg = self.bot.cfg(interaction.guild)
        cfg.set("squad_role_ids", [i for i in cfg.get("squad_role_ids", []) if i != role.id])
        await interaction.response.send_message(f"{role.mention} isn't a squad role anymore.", ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @squads.command(name="mode", description="What to do when someone ends up in two squads")
    @app_commands.choices(mode=[
        app_commands.Choice(name="only alert staff", value="alert"),
        app_commands.Choice(name="remove the new squad role + alert", value="remove"),
    ])
    async def squad_mode(self, interaction: discord.Interaction, mode: app_commands.Choice[str]):
        self.bot.cfg(interaction.guild).set("squad_guard_action", mode.value)
        await interaction.response.send_message(f"Squad guard: {mode.name}.", ephemeral=True)

    @squads.command(name="roster", description="See who is in a squad")
    async def roster(self, interaction: discord.Interaction, role: discord.Role):
        members = role.members
        text = "\n".join(m.mention for m in members[:60]) or "Nobody yet."
        if len(members) > 60:
            text += f"\n...and {len(members) - 60} more"
        embed = discord.Embed(title=f"{role.name} ({len(members)})", description=text, color=role.color if role.color.value else brand(self.bot.cfg(interaction.guild)))
        await interaction.response.send_message(embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none())

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if not self.bot.allowed(after.guild):
            return
        cfg = self.bot.cfg(after.guild)
        squad_ids = set(cfg.get("squad_role_ids", []))
        if not squad_ids:
            return
        now = [r for r in after.roles if r.id in squad_ids]
        if len(now) < 2:
            return
        added = [r for r in now if r not in before.roles]
        if not added:
            return
        names = ", ".join(r.mention for r in now)
        if cfg.get("squad_guard_action", "alert") == "remove":
            try:
                await after.remove_roles(*added, reason="Already in another squad")
                result = f"Removed {', '.join(r.mention for r in added)}"
            except discord.Forbidden:
                result = "Couldn't remove the role (missing permissions)"
        else:
            result = "No action taken, staff should check"
        await send_log(self.bot, after.guild, "⚔️ Multiple squads", f"{after.mention} is in more than one squad: {names}", fields=[("Result", result)])

    # new account guard
    @app_commands.command(name="newaccounts", description="Flag or timeout accounts younger than X days when they join")
    @app_commands.guild_only()
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.choices(action=[
        app_commands.Choice(name="only flag in logs", value="flag"),
        app_commands.Choice(name="timeout for 1 hour + flag", value="timeout"),
        app_commands.Choice(name="off", value="off"),
    ])
    async def newaccounts(self, interaction: discord.Interaction, action: app_commands.Choice[str], days: app_commands.Range[int, 1, 60] = 7):
        cfg = self.bot.cfg(interaction.guild)
        cfg.set("new_account_action", action.value)
        cfg.set("new_account_days", days)
        await interaction.response.send_message(f"New accounts (younger than {days} days): {action.name}.", ephemeral=True)

    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if member.bot or not self.bot.allowed(member.guild):
            return
        cfg = self.bot.cfg(member.guild)
        action = cfg.get("new_account_action", "flag")
        days = cfg.get("new_account_days", 7)
        if action == "off":
            return
        age = discord.utils.utcnow() - member.created_at
        if age.days >= days:
            return
        result = "flagged"
        if action == "timeout":
            try:
                await member.timeout(dt.timedelta(hours=1), reason=f"Account younger than {days} days")
                result = "timed out for 1 hour"
            except discord.Forbidden:
                result = "couldn't timeout (missing permissions)"
        await send_log(
            self.bot,
            member.guild,
            "⚠️ New account joined",
            f"{member.mention} (`{member.id}`) was created <t:{int(member.created_at.timestamp())}:R>",
            color=discord.Color.orange(),
            fields=[("Result", result)],
        )


async def setup(bot):
    bot.add_view(BugStatusView())
    bot.add_dynamic_items(PingRoleButton, OpenPingsButton, BugOpenButton)
    await bot.add_cog(Extras(bot))
