import datetime as dt

import discord

BRAND = discord.Color.from_str("#9B59FF")


def recent_crashes(add=False, minutes=10) -> int:
    """
    Crash times are kept in data/crashes.json so the count survives the restart.
    Returns how many happened in the last few minutes.
    """
    import json
    import time
    from core.config import ROOT
    path = ROOT / "data" / "crashes.json"
    try:
        times = json.loads(path.read_text())
    except (OSError, ValueError):
        times = []
    now = time.time()
    times = [t for t in times if now - t < minutes * 60]
    if add:
        times.append(now)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(times))
    return len(times)


class AlreadyRunning(Exception):
    # lives here and not in cogs/ because extensions get loaded as separate modules
    pass


def is_staff(member: discord.Member, cfg) -> bool:
    perms = member.guild_permissions
    if perms.administrator or perms.manage_messages or perms.moderate_members:
        return True
    staff_ids = set(cfg.get("staff_role_ids", []))
    return any(r.id in staff_ids for r in member.roles)


def channel_mention(channel_id: int, fallback: str = "the server") -> str:
    return f"<#{channel_id}>" if channel_id else fallback


def brand(cfg) -> discord.Colour:
    try:
        return discord.Colour.from_str(cfg.get("color") or "#9B59FF")
    except ValueError:
        return BRAND


async def send_log(bot, guild: discord.Guild, title: str, description: str, color=None, fields=None):
    cfg = bot.cfg(guild)
    channel_id = cfg.get("log_channel_id")
    if not channel_id:
        return
    channel = guild.get_channel(int(channel_id))
    if channel is None:
        return
    embed = discord.Embed(title=title, description=description, color=color or brand(cfg), timestamp=dt.datetime.now(dt.timezone.utc))
    for name, value in fields or []:
        embed.add_field(name=name, value=str(value)[:1024], inline=False)
    try:
        await channel.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        pass


async def is_bot_owner(bot, user) -> bool:
    # whoever owns the app in the Developer Portal (the team's admins and developers),
    # plus any extra IDs in config.json "profile_editors"
    if user.id in (bot.settings.get("profile_editors") or []):
        return True
    app = await bot.application_info()
    if app.team is None:
        return app.owner.id == user.id
    if user.id == app.team.owner_id:
        return True
    return any(
        m.id == user.id
        and m.membership_state == discord.TeamMembershipState.accepted
        and m.role in (discord.TeamMemberRole.admin, discord.TeamMemberRole.developer)
        for m in app.team.members
    )


# people with a form (modal) open right now, so an update can wait for them
OPEN_FORMS = {}


def form_opened(user_id: int):
    import time
    OPEN_FORMS[user_id] = time.time()


def form_closed(user_id: int):
    OPEN_FORMS.pop(user_id, None)


def forms_open(max_age=900) -> int:
    # Discord doesn't say when someone closes a form without sending it, so old ones expire
    import time
    now = time.time()
    for user_id, opened in list(OPEN_FORMS.items()):
        if now - opened > max_age:
            OPEN_FORMS.pop(user_id, None)
    return len(OPEN_FORMS)
