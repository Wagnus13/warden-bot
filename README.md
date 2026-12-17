# Warden

![Python](https://img.shields.io/badge/python-3.10%2B-3776AB?logo=python&logoColor=white) ![discord.py](https://img.shields.io/badge/discord.py-2.x-5865F2?logo=discord&logoColor=white) ![SQLite](https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white)

Discord moderation bot made in Python. It has a word filter with automatic warnings and punishments, a rules message, welcome DMs, verification roles, bug reports and some community extras. Most of the setup is done from Discord with slash commands.

This is a public version of a bot I made for a gaming community. The code is the same, only the server stuff (channels, roles, rules, word list) was replaced with examples.

**Stack:** Python 3.10+, discord.py 2, SQLite, GitHub REST API, Windows DPAPI (ctypes)

| Rules message | Bug report panel |
| --- | --- |
| ![rules](docs/rules.png) | ![bug report](docs/bugreport.png) |

| Word filter warning | `/help` |
| --- | --- |
| ![filter](docs/filter.png) | ![help](docs/help.png) |

## Features

- **Word filter** with 3 levels:
  - severe: 1 day timeout, then 3 days, then ban
  - mild: normal warning, 3 warnings = 1h timeout, 5 = 1 day
  - light: message deleted with a reminder
- **Warnings** with `/warn`, `/warnings`, `/delwarn`, `/clearwarns`, saved in SQLite and expiring after 30 days
- **Rules message** from `rules.json`, the punishment steps are added automatically
- **Welcome card** in DMs or in a channel, with placeholders like `{user}` and `{count}`
- **Verification role**: when a verification bot gives "Verified", the bot gives the member role
- **Bug reports** with a form and screenshots, each one in a private thread, and the reporter gets a DM when it's fixed
- **Extras**: ping roles panel, squads (one per member), new account flags, `/maintenance`, status voice channel
- Settings are saved per server in `data/guilds/<id>.json`

## Commands

| Area | Commands |
| --- | --- |
| Moderation | `/warn`, `/warnings`, `/delwarn`, `/clearwarns` |
| Word filter | `/filter` add, addmany, edit, remove, list, toggle, ignore, import, export |
| Setup | `/setup`, `/config` view, channel, role, staffrole, punishment, expiry, welcomedm |
| Rules and welcome | `/rules` post, preview, import, export, `/customize` welcome, welcomechannel, rules, rulesbanner, color, `/testwelcome` |
| Community | `/bugreport`, `/bugpanel`, `/bugunblock`, `/pingroles` add, remove, post, `/squads` add, remove, mode, roster, `/newaccounts`, `/invite`, `/links` |
| Bot | `/help`, `/update`, `/maintenance`, `/status`, `/profile` |

## How some parts work

### Word filter

`core/wordfilter.py`

Before checking, the text is normalized: lowercase, no accents, leet swapped back (`1` = i, `@` = a, `$` = s...). Single letters in a row are joined, so `i d i o t` and `i.d.i.o.t` become `idiot`.

Each blocked word turns into a regex. Extra repeated letters are fine, but each run of the same letter needs at least as many as the original word has. `idiot` becomes `i+d+i+o+t+`, so `idiooot` is caught. `ass` becomes `a+s{2,}`, so `asss` is caught but `as` isn't. Words are compared to whole tokens, so blocking a word doesn't block bigger words that have it inside. `word*` blocks everything that starts with it.

### Preventing duplicate instances

Two copies online at the same time means every warning and welcome DM happens twice. There are two checks for that:

- on the same PC, the bot binds a local port on startup, so a second instance there can't start
- across PCs, the bot keeps a "Bot status" message in the log channel and edits it every 20 seconds. A new copy reads it first and doesn't start if it was edited in the last minute. This detects a copy that's already running, but it isn't a real lock: two copies started at almost the same time can both get through. When that happens, the next status update usually catches it and the one that started last closes

The same message shows the uptime, and if the bot went down without warning it posts how long it was offline when it comes back.

### Auto update

`core/updater.py`, `cogs/update.py`

The bot ran on someone else's PC and I didn't have direct access to update it by hand, so it updates itself from GitHub.

- checks the latest commit of a GitHub repo every 15 minutes, or right away with `/update`
- if someone has a form open, the restart is pushed back up to 15 minutes to give them time to send it. Open forms are tracked with a patch on `send_modal`
- saves the current code in `data/previous.zip`, replaces the files and exits with code 4 so `start.bat` opens it again
- `data/`, `.env` and local values in `config.json` are never replaced, only new keys are added
- runs pip again if `requirements.txt` changed
- if the new version crashes 3 times in a row, the old one is restored before the next start

### Token

`core/token.py`

On the first start on Windows, the Discord token (and the GitHub one) is moved from `.env` to `data/token.bin`, encrypted with DPAPI. It only works on the same Windows account, so a copied folder doesn't take a working token with it. On Linux and Mac it just reads `.env`.

### Error reports

`cogs/devlog.py`

Unhandled errors go to a private `#bot-errors` channel in a test server (`dev_guild_id`), with the traceback and the version. A crash can't be sent while it's happening, so it's saved to a file and sent on the next start.

### Other details

- exit codes for `start.bat`: 1 crashed (restart in 10s), 3 crashing a lot (wait 5 min), 4 updated (restart now), 0 or 2 stopped on purpose
- the status channel renames itself at most 2 times every 10 minutes, and if Discord holds a rename back because of the rate limit it leaves that channel alone for a while
- command permissions are also checked in the code, since Integrations settings can open a command to everyone

## Running it

Needs Python 3.10 or newer.

1. Create an app in the [Discord Developer Portal](https://discord.com/developers/applications) and copy the bot token
2. Copy `.env.example` to `.env` and paste the token after `DISCORD_TOKEN=`
3. Run `start.bat` (Windows) or `./start.sh` (Linux/Mac). The first run installs the requirements
4. Invite the bot with the `bot` and `applications.commands` scopes and use `/help`

`autostart.bat` makes it open with Windows.

Optional, in `config.json`:

- `allowed_guild_ids`: if not empty, the bot leaves any other server
- `dev_guild_id`: server that gets the `#bot-errors` channel
- `update_repo` + `GITHUB_TOKEN` in `.env`: turns on auto update

To set channels and roles when the bot joins a server, rename `presets/example.json` to `<server id>.json`.

## Folders

```
bot.py        startup, cogs, permission checks, exit codes
core/         config, token, word filter, updater, database, cards
cogs/         one file per feature
config.json   bot settings and defaults for new servers
rules.json    starting rules
wordlists/    starting word list
presets/      first time settings per server
```
