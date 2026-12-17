
RULES_HELP = """# Rules file
# Edit this file and upload it back with /rules import.
# Lines starting with # are ignored.
# Each rule is one line: emoji, name, colon, text. The emoji is optional.
# The warning steps are added to the guidelines automatically.
"""


def rules_to_file(data: dict) -> str:
    from core.cards import rule_parts
    out = [RULES_HELP]
    out.append(f"title: {data.get('title', '')}")
    out.append(f"intro: {data.get('intro', '')}")
    out.append(f"guidelines title: {data.get('guidelines_title', '')}")
    out.append(f"footer: {data.get('footer', '')}")
    out.append(f"banner: {data.get('banner', '')}")
    out.append("")
    out.append("[guidelines]")
    out += list(data.get("guidelines", []))
    out.append("")
    out.append("[rules]")
    for rule in data.get("rules", []):
        emoji, name, text = rule_parts(rule)
        head = f"{emoji} {name}".strip()
        out.append(f"{head}: {text}" if head else text)
    return "\n".join(out) + "\n"


def rules_from_file(text: str, current: dict) -> dict:
    from cogs.customize import text_to_rules
    data = dict(current)
    section, guidelines, rule_lines = None, [], []
    keys = {"title": "title", "intro": "intro", "guidelines title": "guidelines_title", "footer": "footer", "banner": "banner"}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        low = line.lower()
        if low in ("[guidelines]", "[rules]"):
            section = low.strip("[]")
            continue
        if section is None:
            key, sep, value = line.partition(":")
            if sep and key.strip().lower() in keys:
                data[keys[key.strip().lower()]] = value.strip()
            continue
        if section == "guidelines":
            guidelines.append(line.lstrip("-•").strip())
        else:
            rule_lines.append(line)
    if section is None:
        raise ValueError("The file has no [rules] section.")
    rules = text_to_rules("\n".join(rule_lines))
    if not rules:
        raise ValueError("No rules found under [rules].")
    if len(rules) > 24:
        raise ValueError("Max 24 rules (Discord's limit).")
    data["guidelines"] = guidelines
    data["rules"] = rules
    return data


LEVELS = ("severe", "mild", "light")

WORDS_HELP = """# Blocked words
# Upload it back with /filter import (it replaces all lists).
# One word per line. word* also blocks every word that starts with it. Lines starting with # are ignored.
# [severe] slurs, kys, sexual content: severe punishments
# [mild]   insults aimed at people: normal warning
# [light]  crude stuff: message deleted, no warning
"""


def _clean(lines) -> list:
    from core.wordfilter import normalize_word
    words = []
    for raw in lines:
        word = raw.strip().lower()
        if word and not word.startswith("#") and normalize_word(word).strip("*") and word not in words:
            words.append(word)
    return words


def words_to_file(lists: dict) -> str:
    out = WORDS_HELP
    for level in LEVELS:
        out += f"\n[{level}]\n" + "\n".join(lists.get(level, [])) + "\n"
    return out


def words_from_file(text: str) -> dict:
    # words before any [section] count as mild
    sections = {level: [] for level in LEVELS}
    current = "mild"
    for raw in text.splitlines():
        low = raw.strip().lower()
        if not low or low.startswith("#"):
            continue
        if low.strip("[]") in LEVELS and low.startswith("["):
            current = low.strip("[]")
            continue
        sections[current].extend(raw.split(","))
    return {level: _clean(words) for level, words in sections.items()}


def words_from_lines(text: str) -> list:
    lines = [l for l in text.splitlines() if not l.strip().startswith("#")]
    return _clean(",".join(lines).replace(",", "\n").splitlines())
