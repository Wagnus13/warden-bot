import re
from datetime import timedelta

MAX_TIMEOUT = timedelta(days=28)  # Discord limit
_DURATION = re.compile(r"^(\d+)\s*([smhd])$")
_UNITS = {"s": "seconds", "m": "minutes", "h": "hours", "d": "days"}


def parse_duration(text: str) -> timedelta:
    match = _DURATION.match(text.strip().lower())
    if not match:
        raise ValueError(f"Bad duration: {text!r} (use something like 10m, 1h, 2d)")
    value, unit = int(match.group(1)), match.group(2)
    return min(timedelta(**{_UNITS[unit]: value}), MAX_TIMEOUT)


def action_for(count: int, punishments: dict):
    """
    punishments looks like {3: "timeout:1h", 5: "ban"}.
    Past the last step it keeps using the last one.
    Returns (kind, duration), kind being none / timeout / kick / ban.
    """
    if not punishments:
        return "none", None
    top = max(punishments)
    if count in punishments:
        chosen = punishments[count]
    elif count > top:
        chosen = punishments[top]
    else:
        return "none", None
    chosen = chosen.strip().lower()
    if chosen.startswith("timeout"):
        _, _, dur = chosen.partition(":")
        return "timeout", parse_duration(dur or "10m")
    if chosen in ("kick", "ban"):
        return chosen, None
    return "none", None


def describe(action: str) -> str:
    action = action.strip().lower()
    if action.startswith("timeout"):
        _, _, dur = action.partition(":")
        return f"{dur or '10m'} timeout"
    return action
