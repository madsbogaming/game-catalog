"""Discord bot that archives Steam links and Instagram reels into a browsable game catalog."""

import asyncio
import io
import json
import logging
import os
import random
import re
import time
from datetime import date, datetime, timedelta, timezone

import aiohttp
import discord
from discord import app_commands, ui
from discord.ext import commands, tasks
from dotenv import load_dotenv

import achievements
import sources
import gotg
from catalog_html import render_catalog
from db import PLAYERS_NEEDED, STATUSES, Database
from guilds import (POSTS, Defaults, Settings, find_timezones, guess_place, parse_channel, parse_country, parse_ids,
                    parse_timezone, resolve_timezone, welcome_channel)
from web import CatalogSite

load_dotenv()
TOKEN = os.environ.get("DISCORD_TOKEN", "")
# The home server: the .env settings below are its defaults (each server can change its own with /setup)
GUILD_ID = int(os.getenv("GUILD_ID") or 0)
WATCH_CHANNELS = parse_ids(os.getenv("WATCH_CHANNEL_IDS"))
# The only channels (and threads) the bot reads at all: the watched ones plus these. Messages anywhere else are
# ignored, even when Discord lets the bot see them.
READ_CHANNELS = parse_ids(os.getenv("READ_CHANNEL_IDS"))
# The home server's country for Steam prices and its time zone for the daily and weekly posts (each server can pick
# its own with /setup country and /setup timezone)
STEAM_COUNTRY = parse_country(os.getenv("STEAM_COUNTRY")) or "us"
TIMEZONE = parse_timezone(os.getenv("TIMEZONE")) or "UTC"
DB_PATH = os.getenv("DB_PATH", "catalog.db")
INTEREST_EMOJI = os.getenv("INTEREST_EMOJI", "🎮")
# Discord user IDs allowed to use every command in the home server (others get /catalog, /random, /link and /steam).
# They also get the bot's DMs about its public address.
ADMIN_IDS = set(parse_ids(os.getenv("ADMIN_IDS") or os.getenv("REMOVE_ALLOWED_IDS")))
WEB_PORT = int(os.getenv("WEB_PORT") or 8765)
PUBLIC_TUNNEL = os.getenv("PUBLIC_TUNNEL", "true").lower() in ("1", "true", "yes")
# A fixed public address for the catalog (e.g. Tailscale Funnel). When set, no Cloudflare tunnel is started.
PUBLIC_URL = os.getenv("PUBLIC_URL", "").strip().rstrip("/")
# Steam Web API key (https://steamcommunity.com/dev/apikey): lets ratings show real Steam hours. Optional.
STEAM_API_KEY = os.getenv("STEAM_API_KEY", "").strip()
# An uptime monitor's ping address (e.g. https://hc-ping.com/<uuid> from Healthchecks.io). Optional: when set, the bot
# pings it every UPTIME_PING_MINUTES while it's connected to Discord, and the monitor emails us when the pings stop.
HEALTHCHECK_URL = os.getenv("HEALTHCHECK_URL", "").strip()
UPTIME_PING_MINUTES = 5
# Whether the bot asks Discord for presences (who's playing what, who's online). Discord reviews this privileged intent
# once a bot grows; set PRESENCE_INTENT=false to run without it.
PRESENCE_INTENT = os.getenv("PRESENCE_INTENT", "true").lower() in ("1", "true", "yes")
TRACK_MINUTES = 5  # how often the bot counts who's playing what in Discord (each look adds this much time)
PLAYING_GRACE_MINUTES = 10  # a "Playing" mark the bot set goes this long after Discord and Steam stop showing the game
REFUND_MAX_MINUTES = 120  # Steam refunds only games played less than 2 hours
# The home server's channels for the bot's own posts (each server can pick its own with /setup; 0 turns them off).
# Free-to-keep Steam games (default: the first watched channel)
FREE_GAMES_CHANNEL_ID = parse_channel(os.getenv("FREE_GAMES_CHANNEL_ID"))
# Weekly post of catalog games on deep discount: where (default: with the free games), when (day 0 = Monday, in each
# server's time zone) and how deep
DEALS_CHANNEL_ID = parse_channel(os.getenv("DEALS_CHANNEL_ID"))
DEALS_DAY = int(os.getenv("DEALS_DAY") or 3)  # Thursday: Steam's weekly deals start then
DEALS_HOUR = int(os.getenv("DEALS_HOUR") or 19)
DEALS_MIN_DISCOUNT = int(os.getenv("DEALS_MIN_DISCOUNT") or 70)
DEALS_MIN_WANT = 3  # games this many people want to play are listed first, with their cover
DEALS_MAX = 20
CATCH_UP_REACTIONS = timedelta(days=7)  # on startup, 🎮 reactions on game posts this recent are re-read
# Where new achievements are announced (default: the first watched channel)
ACHIEVEMENTS_CHANNEL_ID = parse_channel(os.getenv("ACHIEVEMENTS_CHANNEL_ID"))
ACHIEVEMENT_PING_GAP = 24 * 3600  # one achievement message per person per day at most; more wait and go in one
# Where the bot asks once for help sorting out who played the Played games (default: the achievements channel), and
# the day after which Played games still short of players simply keep their spot. A reminder goes out 3 days before.
# Only in servers that had Played games before the rule.
PLAYED_RULE_CHANNEL_ID = parse_channel(os.getenv("PLAYED_RULE_CHANNEL_ID"))
PLAYED_RULE_DEADLINE = int(datetime.strptime(os.getenv("PLAYED_RULE_DEADLINE") or "2026-11-15", "%Y-%m-%d")
                           .replace(hour=23, minute=59).timestamp())
CATCH_UP_PAGE = 5  # games per "Have you played these?" message (Discord allows 40 parts in one)
# "Get on the game" (#GOTG): the daily post of games to play together tonight (gotg.py), when (in each server's time
# zone) and where. Without GOTG_CHANNEL_ID the home server's goes in the channel named GOTG_CHANNEL_NAME; posting starts
# no later than GOTG_LATEST_HOUR (if the bot was off at GOTG_TIME), and its "I'm in" buttons last until midnight.
GOTG_CHANNEL_ID = parse_channel(os.getenv("GOTG_CHANNEL_ID"))
GOTG_CHANNEL_NAME = os.getenv("GOTG_CHANNEL_NAME", "madsbo-wacky-gamerweekend")
GOTG_TIME = datetime.strptime(os.getenv("GOTG_TIME") or "16:30", "%H:%M").time()
GOTG_LATEST_HOUR = 20
BADGES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static", "badges")
DEFAULTS = Defaults(home_guild=GUILD_ID, watch=WATCH_CHANNELS, read=READ_CHANNELS, admins=ADMIN_IDS,
                    country=STEAM_COUNTRY, timezone=TIMEZONE, posts={
    "free_games": FREE_GAMES_CHANNEL_ID, "deals": DEALS_CHANNEL_ID, "achievements": ACHIEVEMENTS_CHANNEL_ID,
    "played_rule": PLAYED_RULE_CHANNEL_ID, "gotg": GOTG_CHANNEL_ID})

REPO_URL = "https://github.com/madsbogaming/game-catalog"  # added to the bot's bio (link_repo_in_bio)
BIO_MAX = 400  # Discord's limit for an app's description

# What a server the bot was just added to sees first: what it does, and a "Set up" button that opens the setup form
WELCOME_FORM = """**Thanks for adding Get on the Game!** It turns the games you post in Discord into one catalog everyone can browse, vote on and play from.

Press **Set up** to pick the channel where you post games, your country and your time zone, all in one form (you need Manage Messages). Then post a Steam link and watch it land in `/catalog`.
-# Change anything later with `/setup form`, or one thing at a time with `/setup`. Need help? Ask at <https://github.com/madsbogaming/game-catalog/discussions>"""
# ...and in a DM to the owner when it can't post anywhere in the server (a form can't pick a server's channels from a
# DM): the setup steps as commands (the same as the README's)
WELCOME = """**Thanks for adding Get on the Game!** It turns the games you post in Discord into one catalog everyone can browse, vote on and play from.

Set it up in a minute (you need Manage Messages):
1. `/setup watch` in the channel where you post games
2. `/backfill` in that channel, to add the games already posted there
3. `/setup country` and `/setup timezone`, for prices in your currency and posts at your time
4. Optional: `/setup post` picks where the daily #GOTG, the weekly deals and free games go, and turns on Bot updates

Then post a Steam link and watch it land in `/catalog`. `/setup show` lists everything I use here.
-# Need help? Ask at <https://github.com/madsbogaming/game-catalog/discussions>"""

log = logging.getLogger("gamebot")
Choice = app_commands.Choice

ACCENT = 0x5865F2
STATUS_COLORS = {"want": ACCENT, "demo": 0x1F9E9E, "played": 0x23A55A}
STATUS_CHOICES = [Choice(name=label, value=key) for key, (_, label) in STATUSES.items()]


# -- cards ----------------------------------------------------------------------
# Built from Discord's layout components so they look like the cards in the /export page:
# cover image, title, a stats line, tag "chips" and a small footer.

def all_tags(e: dict) -> list[str]:
    return list(dict.fromkeys(e["custom_tags"] + e["genres"] + e["tags"]))


def chips(tags: list[str]) -> str:
    return " ".join(f"`{t.replace('`', '')}`" for t in tags)


def md_link(title: str, url: str) -> str:
    return f"[{title.replace('[', '(').replace(']', ')')}]({url})"


def stats(e: dict, *, full=False) -> str:
    bits = []
    if e["review_pct"] is not None:
        bits.append(f"{e['review_pct']}%" + (f" {e['review_desc']}" if full and e["review_desc"] else ""))
    if e["coop"]:
        bits.append("Co-op")
    elif e["multiplayer"]:
        bits.append("Multiplayer")
    if e["price_text"]:
        bits.append(e["price_text"])
    if e.get("demo_appid"):
        bits.append("Has a demo")
    bits.append(f"{e['interest']} want to play")
    if full or e["status"] != "want":
        bits.append(STATUSES[e["status"]][1])
    return " · ".join(bits)


def added_line(e: dict) -> str:
    who = f"<@{e['added_by']}>" if e["added_by"] else "someone"
    line = f"Added by {who} <t:{e['added_at']}:R>"
    if e["clips"]:
        line += f" · {len(e['clips'])} clip{'s' if len(e['clips']) > 1 else ''}"
    return line


def link_button(e: dict) -> ui.Button:
    label = {"steam": "Open on Steam", "battlenet": "Open on Battle.net"}.get(e["kind"], "Open reel")
    return ui.Button(style=discord.ButtonStyle.link, label=label, url=e["url"])


def detail_card(e: dict, *, heading: str | None = None, buttons: list[ui.Item] = ()) -> ui.Container:
    """A full card for one game: big banner, description, who wants to play it."""
    items: list[ui.Item] = []
    if heading:
        items.append(ui.TextDisplay(heading))
    if e["image"]:
        items.append(ui.MediaGallery(discord.MediaGalleryItem(e["image"])))
    lines = [f"## {md_link(e['title'], e['url'])}", stats(e, full=True)]
    tags = all_tags(e)[:12]
    if tags:
        lines.append(chips(tags))
    if e["kind"] == "instagram":
        lines.append("This reel isn't linked to a game yet. Use `/link` to link it.")
    items.append(ui.TextDisplay("\n".join(lines)))
    if e["description"]:
        items.append(ui.TextDisplay(e["description"][:700]))
    if e["note"]:
        items.append(ui.TextDisplay(f"> “{e['note'][:300]}”"))

    foot = [added_line(e)]
    facts = [f for f in (e["release_date"] and f"Released {e['release_date']}",
                         e["developer"] and f"By {e['developer'][:80]}") if f]
    if facts:
        foot.append(" · ".join(facts))
    interested = bot.db.interested(e["id"])
    if interested:
        foot.append("Wants to play: " + " ".join(f"<@{uid}>" for uid, _ in interested))
    if e["clips"]:
        foot.append("Clips: " + " · ".join(f"[clip {i}]({u})" for i, u in enumerate(e["clips"][:8], 1)))
    items += [ui.Separator(), ui.TextDisplay("\n".join(f"-# {line}" for line in foot))]
    items.append(ui.ActionRow(*buttons, link_button(e)))
    return ui.Container(*items, accent_colour=STATUS_COLORS[e["status"]])


class FreeGameView(ui.LayoutView):
    """The post announcing a Steam game that's free to keep for a limited time."""

    def __init__(self, appid: int, meta: dict, *, in_catalog: bool):
        super().__init__(timeout=None)
        url = f"https://store.steampowered.com/app/{appid}/"
        lines = [f"## Free on Steam: {md_link(meta['title'], url)}"]
        deal = "Free to keep" + (f" (normally {meta['price_text']})" if meta.get("price_text") else "")
        lines.append(deal + (f" — get it before **{meta['_free_until']}**" if meta.get("_free_until") else ""))
        tags = list(dict.fromkeys(meta.get("genres", []) + meta.get("tags", [])))[:6]
        if tags:
            lines.append(chips(tags))
        items: list[ui.Item] = []
        if meta.get("image"):
            items.append(ui.MediaGallery(discord.MediaGalleryItem(meta["image"])))
        items.append(ui.TextDisplay("\n".join(lines)))
        if meta.get("description"):
            items.append(ui.TextDisplay(meta["description"][:400]))
        items.append(ui.TextDisplay(
            f"-# Added to the catalog. React {INTEREST_EMOJI} if you want to play it" if in_catalog
            else "-# Not added to the catalog (it's not an online multiplayer game), but it's free to grab"))
        items.append(ui.ActionRow(ui.Button(style=discord.ButtonStyle.link, label="Get it on Steam", url=url)))
        self.add_item(ui.Container(*items, accent_colour=0x23A55A))


class ReelGameModal(ui.Modal, title="Which game is this reel?"):
    game = ui.TextInput(label="Game name or Steam link", placeholder="e.g. R.E.P.O.", max_length=200)

    def __init__(self, reel_id: int, question: discord.Message):
        super().__init__()
        self.reel_id, self.question = reel_id, question

    async def on_submit(self, interaction: discord.Interaction):
        reel = bot.db.get(self.reel_id)
        if not reel or reel["kind"] != "instagram":
            return await interaction.response.send_message("That reel is already linked to a game.", ephemeral=True)
        await interaction.response.defer(ephemeral=True)
        appid = await find_appid(self.game.value, interaction.guild_id)
        if not appid:
            return await interaction.followup.send(f"Couldn't find “{self.game.value}” on Steam. Try its Steam link.",
                                                   ephemeral=True)
        try:
            game = await bot.link_reel(reel, appid)
        except TurnedAway as exc:
            return await interaction.followup.send(f"{exc} The reel wasn't linked.", ephemeral=True)
        log.info("%s said reel %s is %s, linked", interaction.user.display_name, reel["key"], game["title"])
        await self.question.edit(content=f"This reel is **{game['title']}** (thanks {interaction.user.mention}), "
                                         "so it's now a clip of that game in the catalog.", view=None,
                                 allowed_mentions=discord.AllowedMentions.none())
        await interaction.followup.send(f"Linked to **{game['title']}**.", ephemeral=True)


class ReelGameButton(ui.DynamicItem[ui.Button], template=r"reel-game:(?P<reel>\d+):(?P<action>name|none)"):
    """The buttons under "which game is this reel about?". Only the poster (or an admin) can answer.
    Dynamic, so they still work after the bot restarts."""

    def __init__(self, reel_id: int, action: str):
        label, style = ("Tell me the game", discord.ButtonStyle.primary) if action == "name" \
            else ("Not about one game", discord.ButtonStyle.secondary)
        super().__init__(ui.Button(label=label, style=style, custom_id=f"reel-game:{reel_id}:{action}"))
        self.reel_id, self.action = reel_id, action

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls(int(match["reel"]), match["action"])

    async def callback(self, interaction: discord.Interaction):
        reel = bot.db.get(self.reel_id)
        if not reel or reel["kind"] != "instagram":
            await interaction.message.edit(view=None)
            return await interaction.response.send_message("That reel is already linked to a game.", ephemeral=True)
        is_admin = bot.settings.is_admin(interaction.guild_id, interaction.user.id, interaction.permissions.manage_messages)
        if interaction.user.id != reel["added_by"] and not is_admin:
            return await interaction.response.send_message(f"Only {reel['added_by_name']} (who posted it) can answer.",
                                                           ephemeral=True)
        if self.action == "name":
            return await interaction.response.send_modal(ReelGameModal(self.reel_id, interaction.message))
        await interaction.response.edit_message(
            content="Okay, it's not about one game, so it stays out of the catalog (only reels linked to a game show).",
            view=None)


class ReelGameView(ui.View):
    def __init__(self, reel_id: int):
        super().__init__(timeout=None)
        self.add_item(ReelGameButton(reel_id, "name"))
        self.add_item(ReelGameButton(reel_id, "none"))


def deal_line(e: dict) -> str:
    """'**[Title](store)** ~~€59.99~~ **€11.99** −80% · 4 want to play'"""
    price = (f"~~{e['price_full_text']}~~ " if e.get("price_full_text") else "") + f"**{e['price_text']}**"
    want = f" · {e['interest']} want to play" if e["interest"] else ""
    return f"**{md_link(e['title'], e['url'])}** {price} −{e['discount_pct']}%{want}"


class DealsView(ui.LayoutView):
    """The weekly post of deep Steam discounts on catalog games: the most wanted first, with their covers."""

    def __init__(self, wanted: list[dict], others: list[dict]):
        super().__init__(timeout=None)
        items: list[ui.Item] = [ui.TextDisplay(
            f"## Deep discounts this week\nCatalog games at {DEALS_MIN_DISCOUNT}% off or more on Steam.")]
        if wanted:
            items.append(ui.TextDisplay(f"### Most wanted ({DEALS_MIN_WANT}+ want to play)"))
            for e in wanted:
                line = ui.TextDisplay(deal_line(e))
                items.append(ui.Section(line, accessory=ui.Thumbnail(e["image"])) if e.get("image") else line)
        if others:
            items.append(ui.Separator())
            items.append(ui.TextDisplay(("### Also on sale\n" if wanted else "") + "\n".join(map(deal_line, others))))
        items.append(ui.TextDisplay(f"-# Prices change; check Steam before you buy. React {INTEREST_EMOJI} on a game's post, "
                                    "or use /catalog, to say you want to play it."))
        self.add_item(ui.Container(*items, accent_colour=0x4C6B22))


class CardView(ui.LayoutView):
    """A static card (no buttons besides the link)."""

    def __init__(self, e: dict, heading: str | None = None):
        super().__init__(timeout=None)
        self.add_item(detail_card(e, heading=heading))


class OwnedView(ui.LayoutView):
    """Interactive message that only the person who ran the command can control."""

    def __init__(self, owner_id: int):
        super().__init__(timeout=900)
        self.owner_id = owner_id
        self.message: discord.PartialMessage | None = None

    def render(self, controls=True):
        raise NotImplementedError

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id == self.owner_id:
            return True
        await interaction.response.send_message(
            "Only the person who ran this command can use these controls — run it yourself to get your own copy.",
            ephemeral=True)
        return False

    async def send(self, interaction: discord.Interaction):
        await interaction.response.send_message(view=self)
        sent = await interaction.original_response()
        self.message = interaction.channel.get_partial_message(sent.id)

    async def on_timeout(self):
        # Drop the controls so they don't look clickable after they stop working.
        if self.message:
            self.render(controls=False)
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                pass


class RandomView(OwnedView):
    def __init__(self, owner_id: int, rows: list[dict]):
        super().__init__(owner_id)
        self.rows, self.current = rows, None
        self.pick()

    def pick(self):
        # More interested friends -> more likely to come up. Never the same game twice in a row.
        pool = [r for r in self.rows if r is not self.current] or self.rows
        self.current = random.choices(pool, weights=[1 + r["interest"] for r in pool])[0]
        self.render()

    def render(self, controls=True):
        self.clear_items()
        buttons = []
        if controls and len(self.rows) > 1:
            reroll = ui.Button(label="Reroll", style=discord.ButtonStyle.primary)

            async def on_reroll(interaction: discord.Interaction):
                self.pick()
                await interaction.response.edit_message(view=self)

            reroll.callback = on_reroll
            buttons.append(reroll)
        self.add_item(detail_card(self.current, heading="### Tonight's pick", buttons=buttons))


# -- the bot ------------------------------------------------------------------

COD_FROM_STEAM = "Call of Duty games are added from Steam: post the game's Steam link instead."


def is_call_of_duty(meta: dict) -> bool:
    return sources.normalize_title(meta.get("title")).startswith("call of duty")


# /steam import: how long to wait between games (each takes two requests, and Steam allows about 200 lookups per
# 5 minutes for the whole bot), and before trying a game again when Steam doesn't answer
IMPORT_PAUSE = 2
IMPORT_RETRY_PAUSE = 60
IMPORT_MAX_MISSES = 3  # this many games in a row without an answer: stop, the person can go on later
IMPORT_SHOW_EVERY = 25  # open catalog pages reload after this many imported games (and at the end), not after each one
IMPORT_EVERY = 24 * 3600  # each person can ask for one import a day per server (going on with one doesn't count)
REQUEST_DAYS = 7  # a request no admin answered goes after this long


class TurnedAway(Exception):
    """A Steam game the catalog doesn't take. str(exc) is the reply that says why."""



def check_real_game(appid: int, meta: dict):
    """Raise TurnedAway for DLC, tools, test servers, software, games Steam no longer sells and explicit games."""
    problem = sources.not_a_game(meta)
    if problem:
        log.info("Turned away non-game %s (%s): %s", appid, meta["title"], problem)
        raise TurnedAway(f"**{meta['title']}** is {problem}, so it wasn't added. Only games go in the catalog.")
    if meta.get("_delisted") and int(appid) not in sources.DELISTED_ALLOWED_APPIDS:
        log.info("Turned away delisted game %s (%s)", appid, meta["title"])
        raise TurnedAway(f"**{meta['title']}** is no longer available on the Steam store, so it wasn't added.")
    if int(appid) not in sources.EXPLICIT_ALLOWED_APPIDS and sources.explicit_content(meta):
        log.info("Turned away explicit game %s (%s)", appid, meta["title"])
        raise TurnedAway(f"**{meta['title']}** has sexual content or nudity, so it wasn't added.")


def check_playable_online(appid: int, meta: dict):
    """Raise TurnedAway for singleplayer games and games with only same-screen multiplayer."""
    problem = sources.online_play_problem(meta)
    if problem:
        log.info("Turned away game %s (%s): %s", appid, meta["title"], problem)
        raise TurnedAway(f"**{meta['title']}** {problem}, so it wasn't added. "
                         "The catalog is only for games you can play together online.")


def stored_fields(meta: dict) -> dict:
    """Steam info minus the "_" keys that are only used for checking."""
    return {k: v for k, v in meta.items() if not k.startswith("_")}


def steam_card(entry: dict, meta: dict) -> discord.Embed:
    """A card like Discord's own preview of a Steam store link (which bot messages don't reliably get)."""
    description = meta.get("description") or entry["description"] or ""
    card = discord.Embed(title=entry["title"], url=entry["url"],
                         description=description[:347] + "..." if len(description) > 350 else description or None)
    card.set_author(name="Steam")
    if meta.get("price_text") or entry["price_text"]:
        card.add_field(name="Price", value=meta.get("price_text") or entry["price_text"])
    if meta.get("_recommendations"):
        card.add_field(name="Recommendations", value=str(meta["_recommendations"]))
    if meta.get("_metacritic"):
        card.add_field(name="Metacritic", value=str(meta["_metacritic"]))
    if meta.get("image") or entry["image"]:
        card.set_image(url=meta.get("image") or entry["image"])
    return card


def not_on_steam(appid: int) -> TurnedAway:
    return TurnedAway(f"Couldn't find Steam app {appid} on Steam, so it wasn't added. "
                      "If it's a real game, post it again in a bit.")


class GameBot(commands.Bot):
    def __init__(self):
        self.command_ids: dict[str, int] = {}  # command name -> id, filled when the commands are synced
        self._membership: dict[tuple[int, int], tuple[float, bool]] = {}  # (server, user) -> (checked at, in it)
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        # To see "Playing <game>" and online status (switched on in the portal). Without it, playing is only seen on
        # Steam, for people who linked it, and the catalog shows no online status.
        intents.presences = PRESENCE_INTENT
        super().__init__(command_prefix=commands.when_mentioned, intents=intents,
                         allowed_mentions=discord.AllowedMentions.none())
        self.db = Database(DB_PATH)
        self.settings = Settings(self.db, DEFAULTS, self.channel_guild)  # each server's channels and admins
        self._titles: dict[int, tuple[float, dict[str, int]]] = {}  # guild -> (built at, normalized title -> entry id)
        self._imports: dict[int, asyncio.Task] = {}  # running /steam imports, by import id
        # The person's latest private reply about each import ("Ask an admin", Add or Continue), so news about it can
        # go there (only while the bot runs)
        self._request_replies: dict[int, discord.Interaction] = {}
        self._catching_up = False
        self._connected = False  # to Discord right now (the heartbeat only counts that time as "online")
        self._last_uptime_ping = 0.0
        self.web: aiohttp.ClientSession | None = None
        self.site = CatalogSite(self, WEB_PORT, GUILD_ID, os.getenv("DISCORD_CLIENT_SECRET", "").strip())
        self.site.played_deadline = PLAYED_RULE_DEADLINE

    async def setup_hook(self):
        self.web = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=15),
            headers={"User-Agent": "Mozilla/5.0 (game-catalog discord bot)"},
        )
        if not PRESENCE_INTENT:
            log.info("Running without presences: playing is only seen on Steam%s, and the catalog shows no online "
                     "status", "" if STEAM_API_KEY else " (but STEAM_API_KEY isn't set, so not at all)")
        self.add_dynamic_items(ReelGameButton)  # "which game is this reel?" buttons on older messages
        self.add_dynamic_items(OpenCatalogButton)  # "Open the catalog" on the achievements launch post
        self.add_dynamic_items(CheckPlayedButton, PlayedAnswerButton)  # "Have you played these?"
        self.add_dynamic_items(GotgFormButton)  # "I'm in…" on the #GOTG posts
        self.add_dynamic_items(GotgInButton)  # the per-game "I'm in" on posts from before the form
        self.add_dynamic_items(SetupButton)  # "Set up" on the welcome message
        self.add_dynamic_items(ImportButton)  # Approve, Decline, Continue, Undo... for /steam import
        stopped = self.db.stop_unfinished_imports()
        if stopped:
            log.info("%d /steam import(s) stopped when the bot went off; they can be continued", stopped)
        await self.site.start()
        # These run for every server; a server whose channel for them is turned off is skipped
        self.post_free_games.start()
        self.refresh_prices.start()
        self.refresh_all_playtime.start()
        self.steam_now_playing.start()
        self.track_playtime.start()
        self.post_deals.start()
        self.check_achievements.start()
        self.played_rule.start()
        self.post_gotg.start()
        self.tidy_members.start()
        self.expire_requests.start()
        if PUBLIC_URL:  # fixed address: nothing to start, and the Activity URL mapping never changes
            self.site.public_url = PUBLIC_URL
            log.info("Public catalog URL: %s", PUBLIC_URL)
        elif PUBLIC_TUNNEL:
            asyncio.create_task(self.share_tunnel())
        # Global commands, so every server the bot is in gets them. Older versions gave the home server its own copies
        # (they showed up faster); those are cleared, or the home server would list every command twice.
        await self.sync_global_commands()
        if GUILD_ID:
            self.tree.clear_commands(guild=discord.Object(GUILD_ID))
            await self.tree.sync(guild=discord.Object(GUILD_ID))
        await self.link_repo_in_bio()

    async def link_repo_in_bio(self):
        """The bot's bio (its app's description, set in the Developer Portal) ends with the GitHub repo, so people who
        aren't in a server with it can find the code, the docs and where to ask (S17). Only added when it's missing,
        so the rest of the bio stays as written there."""
        try:
            app = await self.application_info()
            bio = (app.description or "").strip()
            if REPO_URL in bio:
                return
            linked = f"{bio}\n\n{REPO_URL}" if bio else REPO_URL
            if len(linked) > BIO_MAX:
                log.warning("Bot bio has no room for the GitHub link (%d of %d characters)", len(bio), BIO_MAX)
                return
            await app.edit(description=linked)
            log.info("Added the GitHub link to the bot's bio")
        except discord.HTTPException as exc:
            log.warning("Couldn't add the GitHub link to the bot's bio: %s", exc)

    async def sync_global_commands(self):
        """What tree.sync() does for the global commands, but keeping the Activity's Entry Point command (the
        "launch" that opens the catalog). Discord refuses an update that leaves it out, and discord.py doesn't send it."""
        entry_points = [c for c in await self.http.get_global_commands(self.application_id) if c.get("type") == 4]
        payload = [command.to_dict(self.tree) for command in self.tree.get_commands()] + entry_points
        synced = await self.http.bulk_upsert_global_commands(self.application_id, payload=payload)
        self.command_ids = {c["name"]: int(c["id"]) for c in synced}

    def command_refs(self, text: str) -> str:
        """Turns `/setup watch` in a message into a command mention (</setup watch:id>), which Discord shows as
        the command itself and fills in when clicked. Commands it has no id for stay as they are."""
        def ref(match: re.Match) -> str:
            command_id = self.command_ids.get(match[1].split()[0])
            return f"</{match[1]}:{command_id}>" if command_id else match[0]
        return re.sub(r"`/([a-z_-]+(?: [a-z_-]+)?)`", ref, text)

    async def share_tunnel(self):
        """Start the public tunnel and DM the admins its address, which changes on every start
        and has to be put in the Developer Portal for /catalog to open."""
        url = await self.site.start_tunnel()
        if not url:
            return
        portal = f"https://discord.com/developers/applications/{self.application_id}/embedded/url-mappings"
        text = (f"I'm back online. For `/catalog` to work, set the Activity URL mapping (prefix `/`) to:\n"
                f"`{url.removeprefix('https://')}`\n<{portal}>")
        for uid in ADMIN_IDS:
            try:
                await (await self.fetch_user(uid)).send(text)
            except discord.HTTPException as exc:
                log.warning("Couldn't DM %s the new catalog address: %s", uid, exc)

    async def close(self):
        await self.site.close()
        if self.web:
            await self.web.close()
        await super().close()

    def channel_guild(self, channel_id: int) -> int | None:
        """The server a channel or thread is in (None: the bot can't see it)."""
        guild = getattr(self.get_channel(channel_id), "guild", None)
        return guild.id if guild else None

    def may_read(self, channel) -> bool:
        """Only the server's read channels, and threads inside its watched channels."""
        guild = getattr(channel, "guild", None)
        return bool(guild) and self.settings.may_read(guild.id, channel.id, getattr(channel, "parent_id", None))

    def watches(self, channel) -> bool:
        guild = getattr(channel, "guild", None)
        return self.may_read(channel) and self.settings.watches(guild.id, channel.id, getattr(channel, "parent_id", None))

    def post_channel(self, guild: discord.Guild, kind: str):
        """The channel in `guild` for its `kind` posts (see guilds.POSTS), or None when they're turned off."""
        channel_id = self.settings.post_channel(guild.id, kind)
        if channel_id is None:  # #GOTG without a channel set: in the home server, the one with its usual name
            home = self.settings.is_home(guild.id)
            return discord.utils.get(guild.text_channels, name=GOTG_CHANNEL_NAME) if home else None
        channel = self.get_channel(channel_id) if channel_id else None
        return channel if channel and channel.guild.id == guild.id else None

    async def still_member(self, guild: discord.Guild, user_id: int) -> bool | None:
        """Is this person in the server? Asks Discord about just them, so it works without the Server Members intent.
        None when Discord couldn't say (then nothing is deleted). Answers are remembered for 10 minutes."""
        if guild.get_member(user_id):
            return True
        known = self._membership.get((guild.id, user_id))
        if known and time.monotonic() - known[0] < 600:
            return known[1]
        try:
            await guild.fetch_member(user_id)
            answer = True
        except discord.NotFound:  # left, or deleted their account
            answer = False
        except discord.HTTPException as exc:
            log.warning("Couldn't check if %s is in %s: %s", user_id, guild.name, exc)
            return None
        self._membership[guild.id, user_id] = (time.monotonic(), answer)
        return answer

    async def check_members(self, guild: discord.Guild):
        """Everyone the server's data is about, checked one by one: who's still there counts as a member (for their
        Steam hours), and what someone who left did there is deleted (issue #7)."""
        for uid in sorted(self.db.people_in(guild.id) - {self.user.id}):
            member = await self.still_member(guild, uid)
            if member:
                self.db.add_member(guild.id, uid)
            elif member is False:
                # Steam-linked people are checked in every server, also ones they were never in: those have nothing
                changed = self.db.forget_member(guild.id, uid)
                if changed:
                    log.info("%s is no longer in %s: deleted %d things of theirs there", uid, guild.name, changed)

    @tasks.loop(hours=24)
    async def tidy_members(self):
        """At start and then daily, as without the Server Members intent Discord doesn't say when someone leaves."""
        for guild in list(self.guilds):
            try:
                await self.check_members(guild)
            except Exception:
                log.exception("Couldn't check who is still in %s", guild.name)

    @tidy_members.before_loop
    async def _members_wait(self):
        await self.wait_until_ready()

    # -- archiving --

    async def ensure_steam(self, guild_id: int, appid: int, origin: dict) -> tuple[dict, bool]:
        """Find or add a Steam game. Raises TurnedAway for games the catalog doesn't take (and says why)."""
        existing = self.db.get_by_key(guild_id, f"steam:{appid}")
        if existing:
            return existing, False
        meta = await sources.fetch_steam(self.web, appid, self.settings.country(guild_id))
        if not meta:
            log.info("Turned away unknown Steam app %s", appid)
            raise not_on_steam(appid)
        self.check_rules(guild_id, appid, meta)
        existing = self.db.get_by_key(guild_id, f"steam:{appid}")  # added during the lookup, e.g. by a /steam import
        if existing:
            return existing, False
        return self.add_steam(guild_id, appid, meta, origin), True

    def check_rules(self, guild_id: int, appid: int, meta: dict):
        """Raise TurnedAway for games the server's catalog doesn't take."""
        if appid not in self.allowed_apps(guild_id):  # games the server's admin let through with /allow skip the rules
            check_real_game(appid, meta)
            check_playable_online(appid, meta)

    def allowed_apps(self, guild_id: int) -> set[int]:
        return set(json.loads(self.db.get_guild_meta(guild_id, "allowed_apps") or "[]"))

    def allow_app(self, guild_id: int, appid: int):
        self.db.set_guild_meta(guild_id, "allowed_apps", json.dumps(sorted(self.allowed_apps(guild_id) | {appid})))

    def add_steam(self, guild_id: int, appid: int, meta: dict, origin: dict) -> dict:
        entry = self.db.insert(guild_id, key=f"steam:{appid}", kind="steam", quietly="import_id" in origin,
                               url=f"https://store.steampowered.com/app/{appid}/", **origin, **stored_fields(meta))
        log.info("Archived Steam app %s (%s)", appid, entry["title"])
        # The new game counts for "playing" straight away, also for anyone already in it right now
        self._titles.pop(guild_id, None)
        guild = self.get_guild(guild_id)
        for member in guild.members if guild else []:
            if not member.bot:
                self.mark_playing(member, self.games_playing(member))
        return entry

    # -- /steam import --

    async def plan_import(self, guild_id: int, steam_id: str) -> dict | None:
        """What an import of this library would do: "library" (how many games), "known" (already in the catalog),
        "appids" (to look up) and "likely" (of those, how many look like they fit). None when the library is private.
        Raises SteamDown."""
        library = await sources.fetch_library(self.web, STEAM_API_KEY, steam_id)
        if library is None:
            return None
        new = sorted(a for a in library if not self.db.get_by_key(guild_id, f"steam:{a}"))
        items = await sources.fetch_store_items(self.web, new, self.settings.country(guild_id))
        always = self.allowed_apps(guild_id) | sources.DELISTED_ALLOWED_APPIDS
        return {"library": len(library), "known": len(library) - len(new),
                "appids": [a for a in new if a in always or sources.may_fit(items.get(a))],
                "likely": sum(a in always or sources.likely_fits(items.get(a)) for a in new)}

    def run_in_background(self, import_id: int, progress=None):
        """Add an import's games (it must be 'running' already). `progress` is called now and then, and at the end."""
        imp = self.db.get_import(import_id)
        log.info("/steam import %d in %s: %d games to look up", import_id, imp["guild_id"], len(imp["appids"]))
        task = asyncio.create_task(self.run_import(import_id, progress))
        self._imports[import_id] = task  # kept, or Python may throw the running task away
        # Only its own: after a stop, "Continue" may already have started the next one
        task.add_done_callback(lambda t: self._imports.get(import_id) is t and self._imports.pop(import_id))

    @tasks.loop(hours=1)
    async def expire_requests(self):
        self.db.expire_requests(int(time.time()) - REQUEST_DAYS * 86400)

    def active_import(self, import_id: int) -> dict | None:
        """The import while it should go on: not undone, its person still in the server, and so is the bot."""
        imp = self.db.get_import(import_id)
        going = imp and imp["status"] == "running" and imp["user_id"] and self.get_guild(imp["guild_id"])
        return imp if going else None

    async def run_import(self, import_id: int, progress=None):
        appids = self.db.get_import(import_id)["appids"]
        status, misses, unshown = "stopped", 0, 0

        async def report():
            try:
                if progress:
                    await progress(import_id)
            except Exception as exc:  # only the message: the import goes on
                log.warning("Couldn't show how /steam import %d is going: %s", import_id, exc)

        try:
            for n, appid in enumerate(appids):
                await asyncio.sleep(IMPORT_PAUSE)
                result = await self.import_game(import_id, appid)
                if result is None:
                    break
                self.db.import_checked(import_id, appid, result)
                unshown += result == "added"
                if unshown >= IMPORT_SHOW_EVERY:
                    self.db.show_changes()
                    unshown = 0
                misses = misses + 1 if result == "failed" else 0
                if misses >= IMPORT_MAX_MISSES:
                    log.warning("/steam import %d stopped: Steam doesn't answer", import_id)
                    break
                if (n + 1) % 10 == 0 and n + 1 < len(appids):
                    await report()
            else:
                status = "done"
        except Exception:
            log.exception("/steam import %d failed", import_id)
        finally:
            # Only while it's running: one that was undone in the meantime stays undone
            self.db.set_import(import_id, status, only_from=("running",))
            if unshown:
                self.db.show_changes()
            imp = self.db.get_import(import_id)
            log.info("/steam import %d %s: %d of %d checked, %d added, %d rejected, %d failed", import_id,
                     *(imp[k] for k in ("status", "checked", "total", "added", "rejected", "failed")))
        await report()

    async def import_game(self, import_id: int, appid: int) -> str | None:
        """Look up one game and add it if it fits: "added", "known", "rejected" or "failed" (Steam didn't answer).
        None when the import was stopped."""
        key, meta = f"steam:{appid}", None
        for attempt in range(2):
            imp = self.active_import(import_id)
            if not imp:
                return None
            if self.db.get_by_key(imp["guild_id"], key):
                return "known"
            if attempt:
                await asyncio.sleep(IMPORT_RETRY_PAUSE)
            meta = await sources.fetch_steam(self.web, appid, self.settings.country(imp["guild_id"]))
            if meta and meta["tags"]:
                break
            meta = None  # no tags: its store page didn't load, and the rules need them
        imp = self.active_import(import_id)  # a lot can change during the lookup; from here on nothing can
        if not imp:
            return None
        if self.db.get_by_key(imp["guild_id"], key):
            return "known"
        if not meta:
            return "failed"
        try:
            self.check_rules(imp["guild_id"], appid, meta)
        except TurnedAway:
            return "rejected"
        self.add_steam(imp["guild_id"], appid, meta, {
            "added_by": imp["user_id"], "added_by_name": imp["user_name"], "added_at": int(time.time()),
            "import_id": import_id})
        return "added"

    # -- prices --

    @tasks.loop(hours=3)
    async def refresh_prices(self):
        """Keep prices up to date, so Steam sales show up (and disappear again) in the catalog. Each server's games are
        priced in its own country (/setup country), and each country's prices are fetched once."""
        try:
            rows = self.db.conn.execute(
                "SELECT id, guild_id, key, price_cents, price_text, discount_pct, price_full_text, discount_ends "
                "FROM entries WHERE kind = 'steam'"
            ).fetchall()
            changed = sales = 0
            for country, guild_ids in self.settings.countries({r["guild_id"] for r in rows}).items():
                ours = [r for r in rows if r["guild_id"] in guild_ids]
                appids = sorted({int(r["key"].split(":")[1]) for r in ours})
                # The store API is fresh and says when each sale ends; appdetails (cached for a while, so it can
                # still show a sale that just ended) only covers the games the store API didn't answer for
                prices = await sources.fetch_store_prices(self.web, appids, country)
                missing = [a for a in appids if a not in prices]
                if missing:
                    old = await sources.fetch_prices(self.web, missing, country)
                    prices |= {a: {**p, "discount_ends": None} for a, p in old.items()}
                for r in ours:
                    new = prices.get(int(r["key"].split(":")[1]))
                    if new is None:
                        continue
                    sales += bool(new["discount_pct"])
                    if any(new[k] != r[k] for k in new):
                        self.db.update(r["id"], **new)
                        changed += 1
            log.info("Refreshed prices: %d changed, %d games on sale", changed, sales)
        except Exception:
            log.exception("Couldn't refresh prices")

    # -- Steam playtime (for the "played" badge on ratings) --

    async def refresh_playtime(self, user_id: int, steam_id: str) -> bool:
        """Fetch `user_id`'s hours per game from Steam. False when Steam won't say (game details private)."""
        games = await sources.fetch_playtime(self.web, STEAM_API_KEY, steam_id) if STEAM_API_KEY else None
        if games is None:
            return False
        before, minutes = self.db.owned(user_id), self.db.user_playtime(user_id)
        if before and games and len(games) >= len(before) // 2:  # suddenly (half) empty is a Steam hiccup, not refunds
            for appid in before - games.keys():
                self.detect_refund(user_id, appid, minutes.get(appid, 0))
        if games:  # keep the last real snapshot through an empty answer
            self.db.set_owned(user_id, set(games))
            self.db.set_playtime(user_id, games)
        return True

    def detect_refund(self, user_id: int, appid: int, minutes: int):
        """A game left someone's Steam library. Steam refunds only games played under 2 hours, so with less than
        that it was most likely refunded (more and it was e.g. family sharing ending): mark it, they can undo."""
        if minutes >= REFUND_MAX_MINUTES:
            return
        for guild in self.guilds:
            entry = self.db.get_by_key(guild.id, f"steam:{appid}")
            if entry and user_id not in {uid for uid, _ in self.db.refunds(entry["id"])}:
                member = guild.get_member(user_id)
                self.db.set_refund(entry["id"], user_id, member.display_name if member else None, True, int(time.time()))
                log.info("%s refunded %s (gone from their Steam library after %d min), marked as refunded",
                         member.display_name if member else user_id, entry["title"], minutes)

    @tasks.loop(hours=2)
    async def refresh_all_playtime(self):
        if not STEAM_API_KEY:
            return
        accounts, ok = self.db.steam_accounts(), 0
        for uid, steam_id in accounts.items():
            try:
                ok += await self.refresh_playtime(uid, steam_id)
            except Exception:
                log.exception("Couldn't load Steam hours of %s", uid)
            await asyncio.sleep(1)
        if accounts:
            log.info("Steam hours: %d of %d linked accounts loaded (the rest have private game details)", ok, len(accounts))

    @refresh_all_playtime.before_loop
    async def _playtime_wait(self):
        await self.wait_until_ready()  # refunds are marked per server, so the servers must be loaded first

    # -- free games --

    @tasks.loop(hours=2)
    async def post_free_games(self):
        try:
            await self._post_free_games()
        except Exception:  # keep the loop running; try again next time
            log.exception("Free game check failed")

    async def _post_free_games(self):
        """Post Steam games that are 100% off (free to keep), once each, in every server's free-games channel."""
        channels = [c for c in (self.post_channel(g, "free_games") for g in self.guilds) if c]
        # Each country is looked up once: what's free and the normal price both depend on it
        for country, guild_ids in self.settings.countries({c.guild.id for c in channels}).items():
            free, metas = await sources.find_free_games(self.web, country), {}
            for channel in channels:
                if channel.guild.id in guild_ids:
                    await self._post_free_games_in(channel, free, metas, country)

    async def _post_free_games_in(self, channel, free: list[int], metas: dict, country: str):
        """The free games not posted in `channel`'s server yet. `metas`: Steam info already fetched (for any server
        in the same country)."""
        now = int(time.time())
        for appid in free:
            if self.db.free_posted_since(channel.guild.id, appid, now - 30 * 86400):
                continue
            if appid not in metas:
                metas[appid] = await sources.fetch_steam(self.web, appid, country)
            meta = metas[appid]
            if not meta or not meta["_giveaway"]:
                continue
            self.db.mark_free_posted(channel.guild.id, appid, now)
            try:
                check_real_game(appid, meta)  # no DLC, soundtracks or explicit games
            except TurnedAway:
                continue
            try:
                check_playable_online(appid, meta)
                fits = True
            except TurnedAway as exc:
                fits, why = False, str(exc)
            existing = self.db.get_by_key(channel.guild.id, f"steam:{appid}")
            message = await channel.send(view=FreeGameView(appid, meta, in_catalog=fits or bool(existing)))
            if fits and not existing:
                existing = self.add_steam(channel.guild.id, appid, meta, {
                    "added_by": self.user.id, "added_by_name": "Free on Steam", "added_at": now,
                    "channel_id": channel.id, "message_id": message.id,
                    "note": f"Free to keep on Steam until {meta['_free_until']}" if meta["_free_until"] else None})
            if existing:
                self.db.link_message(message.id, existing["id"])  # 🎮 on the post counts as interest
                await message.add_reaction(INTEREST_EMOJI)
            log.info("Posted free game %s (%s)%s", appid, meta["title"], "" if fits else f": {why}")
            await asyncio.sleep(2)

    @post_free_games.before_loop
    async def _wait_until_ready(self):
        await self.wait_until_ready()

    # -- weekly deep discounts --

    def deals(self, guild_id: int) -> tuple[list[dict], list[dict]]:
        """Catalog games nobody has played yet at DEALS_MIN_DISCOUNT% off or more: (most wanted, the rest).
        The most wanted are sorted by how many want them, the rest by discount; DEALS_MAX at most in all."""
        rows = [e for e in self.db.query(guild_id, source="steam", status=("want", "demo"))
                if (e["discount_pct"] or 0) >= DEALS_MIN_DISCOUNT and e["price_text"]
                and (e["interest"] or not e["import_id"])]  # someone already owns it: only a deal once it's wanted
        wanted = sorted((e for e in rows if e["interest"] >= DEALS_MIN_WANT),
                        key=lambda e: (-e["interest"], -e["discount_pct"]))[:6]  # each one shows its cover
        others = sorted((e for e in rows if e not in wanted), key=lambda e: (-e["discount_pct"], -e["interest"]))
        return wanted, others[:DEALS_MAX - len(wanted)]

    @tasks.loop(minutes=30)
    async def post_deals(self):
        """Once a week, on DEALS_DAY after DEALS_HOUR in each server's time zone (or as soon as the bot is back, if it
        was off then)."""
        try:
            refreshed = False
            for guild in self.guilds:
                now = self.settings.now(guild.id)
                due = (now - timedelta(days=(now.weekday() - DEALS_DAY) % 7)).replace(hour=DEALS_HOUR, minute=0,
                                                                                       second=0, microsecond=0)
                if due > now:
                    due -= timedelta(days=7)
                last = self.db.get_guild_meta(guild.id, "deals_posted")
                if last is None:  # just switched on: start with next week's, rather than posting right away
                    self.db.set_guild_meta(guild.id, "deals_posted", due.date().isoformat())
                    continue
                if last == due.date().isoformat():
                    continue
                channel = self.post_channel(guild, "deals")
                if channel is None:
                    continue
                if not refreshed:
                    await self.refresh_prices()  # fresh prices, so no sale that just ended is listed
                    refreshed = True
                self.db.set_guild_meta(guild.id, "deals_posted", due.date().isoformat())
                wanted, others = self.deals(guild.id)
                if not wanted and not others:
                    log.info("No deep discounts this week in %s", guild.name)
                    continue
                await channel.send(view=DealsView(wanted, others))
                log.info("Posted %d deep discounts (%d most wanted) in %s", len(wanted) + len(others), len(wanted),
                         guild.name)
        except Exception:
            log.exception("Weekly deals post failed")

    @post_deals.before_loop
    async def _deals_wait(self):
        await self.wait_until_ready()

    # -- achievements --

    @tasks.loop(minutes=10)
    async def check_achievements(self):
        """Record newly earned achievements and announce them. The very first run records what everyone had
        already earned without a word, then posts the launch message once. After that each person gets at
        most one message a day; anything else they earn waits and goes into that one message."""
        for guild in self.guilds:
            try:
                channel = self.post_channel(guild, "achievements")
                if channel is None:  # turned off in this server
                    continue
                await self.check_achievements_in(guild, channel)
            except Exception:
                log.exception("Couldn't check achievements in %s", guild.name)

    async def check_achievements_in(self, guild: discord.Guild, channel):
        gid = guild.id
        first = not self.db.get_guild_meta(gid, "achievements_started")
        achievements.sync(self.db, self.user.id, gid, silent=first)
        if first:
            self.db.set_guild_meta(gid, "achievements_started", int(time.time()))
            log.info("Achievements started in %s: what people had already earned was recorded without messages",
                     guild.name)
        if not self.db.get_guild_meta(gid, "achievements_launch_posted"):
            await channel.send(view=achievements_launch_view(gid), files=[badge_file("launch.png")])
            self.db.set_guild_meta(gid, "achievements_launch_posted", int(time.time()))
            log.info("Posted the achievements launch message in %s", guild.name)
        now = time.time()
        for uid, items in self.db.unannounced(gid).items():
            if now - float(self.db.get_guild_meta(gid, f"achievement_ping:{uid}") or 0) < ACHIEVEMENT_PING_GAP:
                continue
            view, files = achievement_view(gid, uid, items)
            await channel.send(view=view, files=files, allowed_mentions=discord.AllowedMentions(users=[discord.Object(uid)]))
            self.db.mark_announced(gid, uid, [key for key, _ in items])
            self.db.set_guild_meta(gid, f"achievement_ping:{uid}", int(now))
            log.info("Announced %d achievement(s) for %s in %s", len(items), uid, guild.name)

    @check_achievements.before_loop
    async def _achievements_wait(self):
        await self.wait_until_ready()
        await asyncio.sleep(60)  # let the startup catch-up and price refresh go first

    # -- Played needs PLAYERS_NEEDED players --

    def promote_played(self) -> list[dict]:
        """Mark games enough of us played as Played (Steam hours, ratings... come in all the time)."""
        promoted = self.db.promote_played()
        for game in promoted:
            log.info("%s now has %d players, so it's Played", game["title"], PLAYERS_NEEDED)
        return promoted

    @tasks.loop(minutes=10)
    async def played_rule(self):
        """Promote games that reached enough players. Once, ask everyone to help sort out who played the Played
        games (the post's progress line is kept up to date), and remind them once 3 days before the deadline."""
        try:
            self.promote_played()
        except Exception:
            log.exception("Couldn't check the Played rule")
        before = self.db.played_before_rule()
        for guild in self.guilds:
            try:
                # The posts explain a change to games that were already Played: servers that had none skip them
                channel = self.post_channel(guild, "played_rule")
                if channel is None or not any(e["id"] in before for e in self.db.query(guild.id, status="played")):
                    continue
                await self.played_rule_in(guild.id, channel)
            except Exception:
                log.exception("Couldn't post the Played rule in %s", guild.name)

    async def played_rule_in(self, gid: int, channel):
        progress, promoted = self.played_rule_state(gid)
        post = self.db.get_guild_meta(gid, "played_rule_post")
        state = f"{progress[0]}:{progress[1]}:{len(promoted)}"
        if not post:
            message = await channel.send(view=played_rule_view(progress, promoted))
            self.db.set_guild_meta(gid, "played_rule_post", message.id)
            self.db.set_guild_meta(gid, "played_rule_progress", state)
            log.info("Posted the Played rule announcement in %s (%d of %d Played games have %d players)",
                     channel.guild.name, *progress, PLAYERS_NEEDED)
        elif self.db.get_guild_meta(gid, "played_rule_progress") != state:
            await channel.get_partial_message(int(post)).edit(view=played_rule_view(progress, promoted))
            self.db.set_guild_meta(gid, "played_rule_progress", state)
        left = progress[1] - progress[0]
        if left and 0 < PLAYED_RULE_DEADLINE - time.time() < 3 * 86400 and not self.db.get_guild_meta(gid, "played_rule_reminded"):
            await channel.send(view=played_rule_reminder_view(left))
            self.db.set_guild_meta(gid, "played_rule_reminded", int(time.time()))
            log.info("Posted the Played rule reminder in %s (%d games short of players)", channel.guild.name, left)

    def played_rule_state(self, guild_id: int) -> tuple[tuple[int, int], list[str]]:
        """What the Played rule post shows: (Played games with enough players, all Played games), and the games
        that became Played by the rule (named in the post, so nobody wonders why they moved)."""
        before = self.db.played_before_rule()
        promoted = [e["title"] for e in self.db.query(guild_id, status="played", sort="oldest")
                    if e["id"] not in before and not e["import_id"]]
        return self.db.played_progress(guild_id), promoted

    @played_rule.before_loop
    async def _played_rule_wait(self):
        await self.wait_until_ready()
        await asyncio.sleep(90)  # after the startup catch-up and the first Steam hours

    # -- Get on the game (#GOTG) --

    @tasks.loop(minutes=5)
    async def post_gotg(self):
        """Every day at GOTG_TIME in each server's time zone: its #GOTG post (once a day; later the same day if the bot
        was off then)."""
        for guild in self.guilds:
            now = self.settings.now(guild.id)
            day = now.date().isoformat()
            if now.time() < GOTG_TIME or now.hour >= GOTG_LATEST_HOUR:
                continue
            try:
                if self.db.gotg_post(guild.id, day):
                    continue
                channel = self.post_channel(guild, "gotg")
                if channel is None:  # turned off, or no channel with its usual name (noted at startup)
                    continue
                picks = gotg_picks(guild.id, now.date())
                if not picks:
                    self.db.save_gotg_post(guild.id, day, [])
                    log.info("No games for #GOTG today in %s", guild.name)
                    continue
                self.db.save_gotg_post(guild.id, day, picks)  # saved first: never posted twice
                message = await channel.send(view=gotg_view(guild.id, day))
                self.db.save_gotg_post(guild.id, day, picks, channel.id, message.id)
                log.info("Posted #GOTG in %s: %s", guild.name, ", ".join(self.db.get(eid)["title"] for eid, _ in picks))
            except Exception:
                log.exception("#GOTG post failed in %s", guild.name)

    @post_gotg.before_loop
    async def _gotg_wait(self):
        await self.wait_until_ready()
        for guild in self.guilds:
            channel = self.post_channel(guild, "gotg")
            log.info("#GOTG posts at %s (%s) in %s: %s", f"{GOTG_TIME:%H:%M}", self.settings.timezone(guild.id),
                     guild.name, f"#{channel.name}" if channel else "off (pick a channel with /setup post)")
        await asyncio.sleep(120)  # after the startup catch-up and the first Steam libraries

    async def ensure_battlenet(self, guild_id: int, key: str, url: str, origin: dict) -> tuple[dict, bool]:
        """Find or add a Battle.net game. Blizzard has no store API with game modes, so the online-play check is
        skipped (Battle.net games are online games); a game already in the catalog from Steam counts as a repeat.
        Call of Duty games come from Steam only."""
        if key.startswith("bnet:call-of-duty"):
            raise TurnedAway(COD_FROM_STEAM)
        existing = self.db.get_by_key(guild_id, key)
        if existing:
            return existing, False
        meta = await sources.fetch_battlenet(self.web, url, self.settings.country(guild_id))
        if not meta:
            log.info("Turned away unknown Battle.net page %s", url)
            raise TurnedAway(f"Couldn't find a game at <{url}>. Post the game's Battle.net shop page or its own site.")
        if is_call_of_duty(meta):
            raise TurnedAway(COD_FROM_STEAM)
        same = self.catalog_titles(guild_id).get(sources.normalize_title(meta["title"]))
        if same:
            return self.db.get(same), False
        entry = self.db.insert(guild_id, key=key, kind="battlenet", url=url, **origin, **meta)
        log.info("Archived Battle.net game %s (%s)", key, entry["title"])
        self._titles.pop(guild_id, None)  # counts for "playing" straight away, like a new Steam game
        guild = self.get_guild(guild_id)
        for member in guild.members if guild else []:
            if not member.bot:
                self.mark_playing(member, self.games_playing(member))
        return entry, True

    async def ensure_reel(self, guild_id: int, code: str, url: str, origin: dict,
                          embeds: list[discord.Embed]) -> tuple[dict, bool]:
        existing = self.db.get_by_key(guild_id, f"ig:{code}") or self.db.find_by_clip(guild_id, url)
        if existing:
            return existing, False
        meta = await sources.fetch_instagram(self.web, url)
        if not meta.get("description"):
            meta = {**self.embed_meta(code, embeds), **meta}
        meta.setdefault("title", f"Instagram reel {code}")
        entry = self.db.insert(guild_id, key=f"ig:{code}", kind="instagram", url=url, **origin, **meta)
        log.info("Archived reel %s (%s)", code, entry["title"])
        return entry, True

    async def link_reel(self, reel: dict, appid: int) -> dict:
        """Make `reel` a clip of Steam game `appid` (adding the game, credited to the reel's poster, if it's new).
        Raises TurnedAway when the game doesn't fit the catalog."""
        origin = {k: reel[k] for k in ("added_by", "added_by_name", "added_at", "channel_id", "message_id", "note")}
        target, _ = await self.ensure_steam(reel["guild_id"], appid, origin)
        self.db.merge(reel["id"], target["id"])
        return self.db.get(target["id"])

    async def link_from_caption(self, message: discord.Message, reel: dict) -> dict | None:
        """Link a new reel to the game its caption names. -> that game, or None when the caption doesn't name one."""
        caption = "\n".join(filter(None, [reel.get("description"), reel.get("title"), sources.strip_links(message.content)]))
        appid = await sources.game_from_caption(self.web, caption, self.settings.country(reel["guild_id"]))
        if not appid:
            return None
        try:
            game = await self.link_reel(reel, appid)
        except TurnedAway as exc:
            log.info("Reel %s names app %s, which was turned away: %s", reel["key"], appid, exc)
            return None
        log.info("Reel %s is %s (from its caption), linked", reel["key"], game["title"])
        return game

    async def identify_reel(self, message: discord.Message, reel: dict):
        """A new reel: link it to the game its caption names, or ask the poster which game it is. Until it's
        linked, a reel isn't shown in the catalog."""
        game = await self.link_from_caption(message, reel)
        if game:
            await message.reply(f"This reel is **{game['title']}** (from its caption), so it's now a clip of that "
                                "game in the catalog. Wrong game? Use `/link`.", mention_author=False)
            return
        await message.reply(
            f"{message.author.mention} which game is this reel about? I couldn't tell from its caption. "
            "It shows in the catalog once it's linked to one.",
            view=ReelGameView(reel["id"]), allowed_mentions=discord.AllowedMentions(users=[message.author]))

    @staticmethod
    def embed_meta(code: str, embeds: list[discord.Embed]) -> dict:
        """Discord's own link preview of a reel is often richer than what we can scrape."""
        for em in embeds:
            if em.url and code in em.url:
                image = (em.thumbnail and em.thumbnail.url) or (em.image and em.image.url)
                return sources.instagram_meta(em.title, em.description, image)
        return {}

    @staticmethod
    def origin(message: discord.Message) -> dict:
        return {
            "added_by": message.author.id,
            "added_by_name": message.author.display_name,
            "added_at": int(message.created_at.timestamp()),
            "channel_id": message.channel.id,
            "message_id": message.id,
            "note": sources.strip_links(message.content)[:500] or None,
        }

    async def archive_message(self, message: discord.Message, *, announce=True) -> tuple[int, int]:
        """Archive every game link in `message`. Returns (new entries, already-known entries)."""
        appids = sources.find_steam_ids(message.content)
        bnet = sources.find_battlenet(message.content)
        reels = sources.find_reels(message.content)
        if not appids and not bnet and not reels:
            return 0, 0
        gid, origin = message.guild.id, self.origin(message)
        results: list[tuple[dict, bool]] = []
        rejected: list[str] = []
        for appid in appids:
            try:
                results.append(await self.ensure_steam(gid, appid, origin))
            except TurnedAway as exc:
                rejected.append(str(exc))
        for key, url in bnet:
            try:
                results.append(await self.ensure_battlenet(gid, key, url, origin))
            except TurnedAway as exc:
                rejected.append(str(exc))
        for code, url in reels:
            if len(appids) + len(bnet) == 1:
                # Reel posted together with its game's page: attach it as a clip of that game.
                if not results:
                    continue  # that game was turned away, so its reel is too
                game = results[0][0]
                self.db.add_clip(game["id"], url)
                old = self.db.get_by_key(gid, f"ig:{code}")
                if old:
                    self.db.merge(old["id"], game["id"])
            else:
                results.append(await self.ensure_reel(gid, code, url, origin, message.embeds))

        for entry, created in results:
            self.db.link_message(message.id, entry["id"])
            if not created and entry["added_by"] != message.author.id:
                # Posting a game doesn't count as wanting to play it (that's what the button/🎮 is for),
                # but re-posting someone else's game does.
                self.db.add_interest(entry["id"], message.author.id, message.author.display_name)
        new = sum(created for _, created in results)
        dupes = [e for e, created in results if not created]

        if announce:
            if results:
                try:
                    await message.add_reaction(INTEREST_EMOJI)
                except discord.HTTPException:
                    pass
            lines = [
                f"**{e['title']}** is already in the catalog (added by <@{e['added_by']}> <t:{e['added_at']}:R>)"
                for e in dupes
            ]
            if any(e["added_by"] != message.author.id for e in dupes):
                lines.append("Counted you as wanting to play it")
            lines += rejected
            if lines:
                await message.reply("\n".join(lines), mention_author=False)
        for entry, created in results:
            if created and entry["kind"] == "instagram":
                if announce:
                    await self.identify_reel(message, entry)
                else:  # /backfill: link the ones whose caption names a game, without replying to old posts
                    await self.link_from_caption(message, entry)
        return new, len(dupes)

    # -- events --

    async def on_ready(self):
        log.info("Logged in as %s, in %d server(s)", self.user, len(self.guilds))
        self._connected = True
        for guild in self.guilds:  # who joined or left while the bot was offline: tidy_members
            watched = self.settings.watch_channels(guild.id)
            log.info("%s: watching %s", guild.name, ", ".join(map(str, watched)) if watched else
                     "no channels yet (an admin can pick them with /setup watch)")
        # Games people started while the bot was offline (or restarting) never send a "started" update
        for guild in self.guilds:
            for member in guild.members:
                if not member.bot:
                    self.mark_playing(member, self.games_playing(member))
        asyncio.create_task(self.site.warm_up())
        if not self._catching_up:  # on_ready also fires after reconnects
            self._catching_up = True
            try:
                await self.catch_up()
            finally:
                self._catching_up = False
            if not self.heartbeat.is_running():
                self.heartbeat.start()

    async def on_guild_join(self, guild: discord.Guild):
        """Added to another server: it gets its own empty catalog, and watches nothing until its admins run /setup.
        The first time, it says hello there with the setup steps."""
        log.info("Joined %s (%s)", guild.name, guild.id)
        asyncio.create_task(self.check_members(guild))  # whose Steam hours count here
        if self.db.get_guild_meta(guild.id, "welcomed"):  # added back after being removed: they know it already
            return
        self.db.set_guild_meta(guild.id, "welcomed", int(time.time()))
        channel = welcome_channel(guild)
        try:
            if channel:
                await channel.send(self.command_refs(WELCOME_FORM), view=ui.View(timeout=None).add_item(SetupButton()))
                log.info("Welcomed %s in #%s", guild.name, channel.name)
            elif guild.owner:
                await guild.owner.send(f"Hi! I was just added to **{guild.name}**, but I can't post in any of its "
                                       f"channels, so here's how to set me up.\n\n{self.command_refs(WELCOME)}")
                log.info("Welcomed %s by DM to its owner (no channel to post in)", guild.name)
        except discord.HTTPException as exc:
            log.warning("Couldn't welcome %s: %s", guild.name, exc)

    async def on_guild_remove(self, guild: discord.Guild):
        """Its catalog is kept (in case the bot is added back), but its people no longer count as members."""
        log.info("Left %s (%s)", guild.name, guild.id)
        self.db.set_members(guild.id, [])

    async def on_member_join(self, member: discord.Member):
        if not member.bot:
            self.db.add_member(member.guild.id, member.id)

    async def on_raw_member_remove(self, payload: discord.RawMemberRemoveEvent):
        """Only sent with the Server Members intent; without it, tidy_members finds who left within a day."""
        if not payload.user.bot:
            changed = self.db.forget_member(payload.guild_id, payload.user.id)
            log.info("%s left server %s: deleted %d things of theirs there", payload.user, payload.guild_id, changed)

    async def on_disconnect(self):
        self._connected = False

    async def on_resumed(self):
        self._connected = True  # Discord sends what was posted in between, so nothing to catch up on

    @tasks.loop(minutes=1)
    async def heartbeat(self):
        """Remember when the bot was last online, so the next start knows what it missed. Only while it's really
        connected: when the internet drops, the time must stay at the moment it went, or the posts made while it
        was gone are skipped later (that's how two Steam links were missed on 2 Nov)."""
        if self._connected:
            self.db.set_meta("last_seen", int(time.time()))
            await self.ping_uptime()

    async def ping_uptime(self):
        """Tell the uptime monitor (HEALTHCHECK_URL, e.g. Healthchecks.io) that the bot is up and connected. When the
        pings stop for a few minutes, the monitor emails us. Only every UPTIME_PING_MINUTES, and never fatal."""
        if not HEALTHCHECK_URL or time.time() - self._last_uptime_ping < UPTIME_PING_MINUTES * 60:
            return
        self._last_uptime_ping = time.time()
        try:
            async with self.web.get(HEALTHCHECK_URL, timeout=aiohttp.ClientTimeout(total=10)):
                pass
        except Exception as exc:  # the monitor being down is no reason to stop the bot
            log.warning("Couldn't ping the uptime monitor: %s", exc)

    async def catch_up(self):
        """Handle what was posted and reacted to in the watched channels while the bot was offline:
        new game posts are archived (with the usual replies), and 🎮 reactions on recent game posts count."""
        last_seen = self.db.get_meta("last_seen")
        if not last_seen:
            return  # first start: nothing to catch up on
        posted_since = datetime.fromtimestamp(int(last_seen) - 60, timezone.utc)
        reacted_since = min(posted_since, discord.utils.utcnow() - CATCH_UP_REACTIONS)
        archived = reactions = 0
        for channel_id in [c for guild in self.guilds for c in self.settings.watch_channels(guild.id)]:
            channel = self.get_channel(channel_id)
            if channel is None:
                continue
            messages = [m async for m in channel.history(after=reacted_since, limit=None, oldest_first=True)]
            # Posts the bot already answered (e.g. "turned away") count as handled too, so they never get a second reply
            replied = {m.reference.message_id for m in messages if m.author.id == self.user.id and m.reference}
            for msg in messages:
                if msg.author.bot:
                    continue
                handled = bool(self.db.entries_for_message(msg.id)) or any(r.me for r in msg.reactions) or msg.id in replied
                if msg.created_at >= posted_since and not handled:
                    new, known = await self.archive_message(msg)
                    archived += new + known
                for reaction in msg.reactions:
                    if str(reaction.emoji) == INTEREST_EMOJI and reaction.count > reaction.me:
                        async for user in reaction.users():  # a reaction stays after its owner left the server
                            if not user.bot and await self.still_member(channel.guild, user.id) is not False:
                                for entry_id in self.db.entries_for_message(msg.id):
                                    self.db.add_interest(entry_id, user.id, user.display_name)
                                    reactions += 1
        log.info("Caught up since %s: %d game links archived, %d 🎮 reactions checked",
                 posted_since.astimezone().strftime("%Y-%m-%d %H:%M"), archived, reactions)

    async def on_message(self, message: discord.Message):
        if message.author.bot or not message.guild or not self.may_read(message.channel):
            return
        await self.ping_for_invite(message)
        if self.watches(message.channel):
            await self.archive_message(message)

    async def tag_to_play(self, entry: dict, sender: discord.Member, targets: list[discord.abc.Snowflake]):
        """Someone pressed "Tag" on a profile, or "Ping everyone" on a game, in the catalog:
        ping those people in the game's channel."""
        guild = self.get_guild(entry["guild_id"])
        channel = self.get_channel(entry["channel_id"] or 0) or (guild and self.post_channel(guild, "free_games"))
        if channel is None:
            raise RuntimeError(f"No channel to ping in for {entry['title']}")
        # Who's asking first, then the people asked on a line of their own, so the two can't be mixed up
        text = (f"{sender.mention} wants to play **{entry['title']}** and is asking you to join:\n"
                f"{' · '.join(f'<@{t.id}>' for t in targets)}")
        mentions = discord.AllowedMentions(users=list(targets))
        if entry["kind"] == "steam":  # a Steam card with fresh price and scores, and the link to get the game
            meta = await sources.fetch_steam(self.web, int(entry["key"].split(":")[1]),
                                             self.settings.country(entry["guild_id"])) or {}
            await channel.send(text, embed=steam_card(entry, meta), allowed_mentions=mentions)
        else:  # a reel: Discord's own preview of the link
            await channel.send(f"{text}\n{entry['url']}", allowed_mentions=mentions)
        log.info("%s tagged %d to play %s", sender.display_name, len(targets), entry["title"])

    async def ping_for_invite(self, message: discord.Message):
        """A game invite (Discord's "Invite to Join" or a steam://joinlobby link) for a catalog game:
        @mention everyone who wants to play it."""
        entry = None
        lobby = sources.STEAM_LOBBY_RE.search(message.content)
        if lobby:
            entry = self.db.get_by_key(message.guild.id, f"steam:{lobby.group(1)}")
        if entry is None and message.activity and message.application:
            entry_id = self.catalog_titles(message.guild.id).get(sources.normalize_title(message.application.name))
            entry = self.db.get(entry_id) if entry_id else None
        if entry is None:
            return
        invited = [uid for uid, _ in self.db.interested(entry["id"]) if uid != message.author.id]
        if not invited:
            return
        log.info("%s sent an invite for %s, pinging %d", message.author.display_name, entry["title"], len(invited))
        await message.reply(
            f"{' '.join(f'<@{uid}>' for uid in invited)}: {message.author.mention} is inviting you to play "
            f"**{entry['title']}**.", allowed_mentions=discord.AllowedMentions(users=True), mention_author=False)

    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if after.author.bot or not after.guild or not self.watches(after.channel):
            return
        if before.content != after.content:
            await self.archive_message(after, announce=False)
        # Discord fills in link previews by editing the message; use them for reels we couldn't scrape.
        for code, _url in sources.find_reels(after.content):
            entry = self.db.get_by_key(after.guild.id, f"ig:{code}")
            if entry and not entry["description"]:
                meta = self.embed_meta(code, after.embeds)
                if meta:
                    self.db.update(entry["id"], **meta)

    async def on_raw_reaction_add(self, payload: discord.RawReactionActionEvent):
        if payload.guild_id and str(payload.emoji) == INTEREST_EMOJI and payload.user_id != self.user.id:
            name = payload.member.display_name if payload.member else None
            for entry_id in self.db.entries_for_message(payload.message_id):
                self.db.add_interest(entry_id, payload.user_id, name)

    async def on_raw_reaction_remove(self, payload: discord.RawReactionActionEvent):
        if payload.guild_id and str(payload.emoji) == INTEREST_EMOJI:
            for entry_id in self.db.entries_for_message(payload.message_id):
                self.db.remove_interest(entry_id, payload.user_id)

    async def on_presence_update(self, before: discord.Member, after: discord.Member):
        """Someone started a game that's in the catalog: mark them as playing it (and wanting to).
        The mark goes again once they stop (see track_playtime), unless they set it themselves."""
        if not after.bot:
            self.mark_playing(after, self.games_playing(after) - self.games_playing(before))

    @staticmethod
    def games_playing(member: discord.Member) -> set[str]:
        return {a.name for a in member.activities if a.type == discord.ActivityType.playing and a.name}

    def mark_playing(self, member: discord.Member, names: set[str]):
        """Mark `member` as playing (and wanting to play) each of these games that's in the catalog."""
        titles = self.catalog_titles(member.guild.id)
        now = int(time.time())
        if names:  # Discord shares their games, so the catalog's tip about activity sharing isn't needed
            self.db.saw_playing(member.id, now)
        for name in names:
            entry_id = titles.get(sources.normalize_title(name))
            if entry_id:
                self.mark_entry_playing(member, entry_id, name, now)

    def mark_entry_playing(self, member: discord.Member, entry_id: int, name: str, now: int, via: str = "Discord"):
        self.db.saw_game(entry_id, member.id, now)  # their rating of it shows a "played" badge
        if member.id not in {uid for uid, _ in self.db.players(entry_id)}:
            self.db.set_playing(entry_id, member.id, member.display_name, True, now, by_bot=True)
            # Playing a game from someone's /steam import doesn't mean wanting to play it together: most of a library
            # is played alone. Wanting it is up to them (the hours and the "played" still count)
            if not self.db.get(entry_id)["import_id"]:
                self.db.add_interest(entry_id, member.id, member.display_name)
            log.info("%s is playing %s (seen on %s), marked as playing", member.display_name, name, via)
        else:
            self.db.still_playing(entry_id, member.id, now)

    @tasks.loop(minutes=2)
    async def steam_now_playing(self):
        """Mark people as playing from Steam too: catches those whose Discord doesn't show their games
        (activity sharing off, browser Discord, ...), as long as they linked Steam and their profile is public."""
        accounts = self.db.steam_accounts()
        if not STEAM_API_KEY or not accounts:
            return
        try:
            playing = await sources.fetch_now_playing(self.web, STEAM_API_KEY, list(set(accounts.values())))
            now = int(time.time())
            for uid, steam_id in accounts.items():
                appid = playing.get(steam_id)
                if appid is None:
                    continue
                for guild in self.guilds:
                    entry = self.db.get_by_key(guild.id, f"steam:{appid}")
                    member = guild.get_member(uid)
                    if entry and member:
                        self.mark_entry_playing(member, entry["id"], entry["title"], now, via="Steam")
        except Exception:
            log.exception("Steam now-playing check failed")

    @steam_now_playing.before_loop
    async def _steam_wait(self):
        await self.wait_until_ready()

    @tasks.loop(minutes=TRACK_MINUTES)
    async def track_playtime(self):
        """Count hours from Discord: everyone shown "Playing" a catalog game gets TRACK_MINUTES more of it.
        Steam can't tell about Battle.net games (or people without a linked Steam), so this gives them hours too."""
        now = int(time.time())
        for guild in self.guilds:
            titles = self.catalog_titles(guild.id)
            for member in guild.members:
                if member.bot:
                    continue
                for entry_id in {titles.get(sources.normalize_title(n)) for n in self.games_playing(member)} - {None}:
                    self.db.add_tracked_playtime(entry_id, member.id, TRACK_MINUTES, now)
                    self.db.still_playing(entry_id, member.id, now)
        # Playing marks the bot set go once Discord and Steam stop showing the game (not on the first run after a
        # start: the Steam check hasn't had its first look yet)
        stale = self.db.end_stale_playing(now - PLAYING_GRACE_MINUTES * 60) if self.track_playtime.current_loop else []
        for r in stale:
            log.info("%s stopped playing %s, no longer marked as playing", r["user_name"], r["title"])

    @track_playtime.before_loop
    async def _track_wait(self):
        await self.wait_until_ready()

    def catalog_titles(self, guild_id: int) -> dict[str, int]:
        built, titles = self._titles.get(guild_id, (0, {}))
        if time.monotonic() - built > 300:  # rebuilt every 5 minutes so new games are picked up
            titles = {sources.normalize_title(e["title"]): e["id"] for e in self.db.query(guild_id, source="games")}
            self._titles[guild_id] = (time.monotonic(), titles)
        return titles


bot = GameBot()


# -- autocomplete & lookups ---------------------------------------------------

def entry_choices(rows: list[dict]) -> list[Choice]:
    return [Choice(name=f"{r['title'][:90]} (#{r['id']})", value=str(r["id"])) for r in rows]


async def entry_autocomplete(interaction: discord.Interaction, current: str) -> list[Choice]:
    return entry_choices(bot.db.search(interaction.guild_id, current))


async def reel_autocomplete(interaction: discord.Interaction, current: str) -> list[Choice]:
    return entry_choices(bot.db.search(interaction.guild_id, current, kind="instagram"))


async def steam_autocomplete(interaction: discord.Interaction, current: str) -> list[Choice]:
    if len(current) < 2 or sources.STEAM_RE.search(current):
        return []
    try:
        hits = await asyncio.wait_for(sources.search_steam(bot.web, current, bot.settings.country(interaction.guild_id)), timeout=2.5)
    except asyncio.TimeoutError:
        return []
    return [Choice(name=name[:100], value=str(appid)) for appid, name in hits[:25]]


async def genre_autocomplete(interaction: discord.Interaction, current: str) -> list[Choice]:
    genres, tags = bot.db.genre_counts(interaction.guild_id)
    names = [g for g, _ in (genres + tags).most_common() if current.lower() in g.lower()]
    return [Choice(name=g, value=g) for g in names[:25]]


def find_entry(interaction: discord.Interaction, value: str) -> dict | None:
    if value.isdigit():
        entry = bot.db.get(int(value))
        if entry and entry["guild_id"] == interaction.guild_id:
            return entry
    hits = bot.db.search(interaction.guild_id, value, limit=1)
    return hits[0] if hits else None


async def find_appid(value: str, guild_id: int | None) -> int | None:
    ids = sources.find_steam_ids(value)
    if ids:
        return ids[0]
    if value.isdigit():
        return int(value)
    hits = await sources.search_steam(bot.web, value, bot.settings.country(guild_id))
    return hits[0][0] if hits else None


async def not_found(interaction: discord.Interaction, what="that game"):
    await interaction.response.send_message(f"Couldn't find {what} in the catalog.", ephemeral=True)


# -- commands -----------------------------------------------------------------

class NotAdmin(app_commands.CheckFailure):
    pass


async def is_admin(interaction: discord.Interaction) -> bool:
    """The server's admins (set with /setup admin, or ADMIN_IDS in .env for the home server; mods if there are none)."""
    if not bot.settings.is_admin(interaction.guild_id, interaction.user.id, interaction.permissions.manage_messages):
        raise NotAdmin()
    return True


def admin_only(func):
    """Only the server's admins can use this; regular members don't see it."""
    return app_commands.default_permissions(manage_messages=True)(app_commands.check(is_admin)(func))


@bot.tree.error
async def on_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError):
    if isinstance(error, NotAdmin):
        text = "Only the bot's admin can use this command. Everyone can use /catalog, /random, /link and /steam."
    else:
        log.error("Command /%s failed", interaction.command and interaction.command.name, exc_info=error)
        text = "Something went wrong — try again."
    send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
    await send(text, ephemeral=True)


def badge_file(name: str) -> discord.File:
    return discord.File(os.path.join(BADGES_DIR, name), filename=name)


def achievement_view(guild_id: int, uid: int, items: list[tuple[str, int]]) -> tuple[ui.LayoutView, list[discord.File]]:
    """One message for everything `uid` earned in the server since their last one, each with its badge on the right."""
    parts = []  # (what happened, its name, the detail line, badge picture, colour)
    for key, tier in items:
        if key == achievements.TITLE.key:
            count = next((n for u, n, _ in achievements.refund_counts(bot.db.conn, guild_id) if u == uid), 0)
            prev, _, held = (bot.db.get_guild_meta(guild_id, "refund_title_from") or ":0").partition(":")
            detail = f"{count} refunds" + (f", more than <@{prev}>'s {held}, who held it until now"
                                           if prev and int(prev) != uid else "")
            parts.append(("is now the", "**Biggest refunder**", detail, "biggest_refunder.png", achievements.TITLE_COLOR))
        elif achievements.BY_KEY[key].secret:  # the channel only learns that it was a secret one
            parts.append(("unlocked a", "**Secret achievement**", "Unlock it yourself to see what it is",
                          "secret.png", achievements.SECRET_COLOR))
        else:
            a = achievements.BY_KEY[key]
            parts.append(("unlocked", f"**{a.label(tier)}**", a.desc.format(n=a.thresholds[tier - 1]), a.badge(tier), a.color(tier)))
    many = len(parts) > 1
    shown: list[ui.Item] = [ui.TextDisplay(f"<@{uid}> earned {len(parts)} achievements")] if many else []
    for verb, name, detail, badge, _ in parts:
        head = (f"Now the {name}" if verb == "is now the" else name) if many else f"<@{uid}> {verb} {name}"
        shown.append(ui.Section(ui.TextDisplay(f"{head}\n-# {detail}"), accessory=ui.Thumbnail(f"attachment://{badge}")))
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(*shown, accent_colour=int(parts[0][4][1:], 16)))
    return view, [badge_file(badge) for *_, badge, _ in parts]


def achievements_launch_view(guild_id: int) -> ui.LayoutView:
    """The one-time post when achievements go live in a server. Pings nobody (the bot's default)."""
    lines = ["Earn them by adding games, playing catalog games together, and more. Some are secret. "
             "You've already earned some."]
    holder = bot.db.get_guild_meta(guild_id, "refund_title")
    if holder:
        count = next((n for u, n, _ in achievements.refund_counts(bot.db.conn, guild_id) if u == int(holder)), 0)
        lines.append(f"<@{holder}> holds the **Biggest refunder** title with {count} refunds. Refund more than that to take it.")
    lines.append("Hover anyone's avatar in the catalog to see their achievements and the scores they've given. "
                 "New ones are announced here.")
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## Achievements are here"),
        ui.MediaGallery(discord.MediaGalleryItem("attachment://launch.png")),
        ui.TextDisplay("\n\n".join(lines)),
        ui.ActionRow(OpenCatalogButton()),
        ui.TextDisplay("-# One message a day at most per person, so nobody gets spammed"),
        accent_colour=0xF0B232))
    return view


def progress_bar(done: int, total: int, width: int = 12) -> str:
    filled = round(done / total * width) if total else width
    return "🟩" * filled + "⬛" * (width - filled)


def played_rule_view(progress: tuple[int, int], promoted: list[str] = ()) -> ui.LayoutView:
    """The one-time post asking everyone to help sort out who played the Played games. Pings nobody.
    `progress`: (Played games with enough players, all Played games), kept up to date by editing the post."""
    full, total = progress
    lines = [f"From now on a game moves to **Played** once {PLAYERS_NEEDED} of you have played it. You count when you "
             "rate it, refund it, have Steam hours in it, the bot sees you play it, or you say so yourself. "
             "Your ratings are kept, and nothing is taken out of Played."]
    if promoted:
        shown = ", ".join(f"**{t}**" for t in promoted[:10]) + (f" and {len(promoted) - 10} more" if len(promoted) > 10 else "")
        lines.append(f"Now Played because {PLAYERS_NEEDED} or more of you have played them: {shown}.")
    lines.append(f"**{full} of {total}** Played games have {PLAYERS_NEEDED} players. " + (
        f"The other {total - full} need a hand: press the button to see the ones the bot can't tell about for you. "
        "It takes a few minutes." if full < total else "All of them, thanks everyone!"))
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay(f"## Played now needs {PLAYERS_NEEDED} players"),
        ui.TextDisplay("\n\n".join(lines)),
        ui.TextDisplay(progress_bar(full, total)),
        ui.ActionRow(CheckPlayedButton(), OpenCatalogButton()),
        ui.TextDisplay(f"-# Played games still under {PLAYERS_NEEDED} players after <t:{PLAYED_RULE_DEADLINE}:D> keep their "
                       f"spot, marked “Played before the {PLAYERS_NEEDED}-player rule”"),
        accent_colour=STATUS_COLORS["played"]))
    return view


def played_rule_reminder_view(left: int) -> ui.LayoutView:
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay(f"## {left} Played game{'s' if left != 1 else ''} still need{'' if left != 1 else 's'} players\n"
                       f"Have you played any of them? Answer before <t:{PLAYED_RULE_DEADLINE}:R>. After that they keep "
                       f"their spot, marked “Played before the {PLAYERS_NEEDED}-player rule”."),
        ui.ActionRow(CheckPlayedButton()),
        accent_colour=STATUS_COLORS["played"]))
    return view


def catch_up_view(guild_id: int, user_id: int, note: str | None = None) -> ui.LayoutView:
    """"Have you played these?", only for `user_id`: the first few Played games short of players that the bot
    doesn't know they played and they haven't answered for. Answered games drop off and the next ones come up."""
    games = bot.db.catch_up_games(guild_id, user_id)
    items: list[ui.Item] = [ui.TextDisplay(note)] if note else []
    if not games:
        items.append(ui.TextDisplay("## All done\nYou've answered for every Played game that's short of players. Thanks!"))
    else:
        items.append(ui.TextDisplay(f"## Have you played these?\n-# {len(games)} left for you: Played games with fewer "
                                    f"than {PLAYERS_NEEDED} players that the bot can't tell about for you"))
        for e in games[:CATCH_UP_PAGE]:
            n = len(e["played_by"])
            text = ui.TextDisplay(f"**{md_link(e['title'], e['url'])}**\n-# {n} of {PLAYERS_NEEDED} players")
            items.append(ui.Section(text, accessory=ui.Thumbnail(e["image"])) if e["image"] else text)
            items.append(ui.ActionRow(PlayedAnswerButton(e["id"], "y"), PlayedAnswerButton(e["id"], "n")))
        if len(games) > CATCH_UP_PAGE:
            items.append(ui.TextDisplay(f"-# {len(games) - CATCH_UP_PAGE} more come up as you answer these"))
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(*items, accent_colour=STATUS_COLORS["played"]))
    return view


class CheckPlayedButton(ui.DynamicItem[ui.Button], template=r"played-check"):
    """"Check my games" on the Played rule posts: opens "Have you played these?" just for the person who pressed it."""

    def __init__(self):
        super().__init__(ui.Button(label="Check my games", style=discord.ButtonStyle.success, custom_id="played-check"))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await interaction.response.send_message(view=catch_up_view(interaction.guild_id or GUILD_ID, interaction.user.id),
                                                ephemeral=True)


class PlayedAnswerButton(ui.DynamicItem[ui.Button], template=r"played:(?P<entry>\d+):(?P<answer>[yn])"):
    """"Played it" / "Didn't play" in "Have you played these?". Dynamic, so it still works after the bot restarts."""

    def __init__(self, entry_id: int, answer: str):
        label, style = ("Played it", discord.ButtonStyle.success) if answer == "y" else ("Didn't play", discord.ButtonStyle.secondary)
        super().__init__(ui.Button(label=label, style=style, custom_id=f"played:{entry_id}:{answer}"))
        self.entry_id, self.answer = entry_id, answer

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls(int(match["entry"]), match["answer"])

    async def callback(self, interaction: discord.Interaction):
        guild_id = interaction.guild_id or GUILD_ID
        note = answer_played(guild_id, interaction.user, self.entry_id, self.answer == "y")
        await interaction.response.edit_message(view=catch_up_view(guild_id, interaction.user.id, note))


def answer_played(guild_id: int, user, entry_id: int, played: bool) -> str | None:
    """Save `user`'s answer from "Have you played these?" -> the line saying what was saved (None: no such game)."""
    entry = bot.db.get(entry_id)
    if not entry or entry["guild_id"] != guild_id:
        return None
    bot.db.set_played_answer(entry["id"], user.id, played, int(time.time()))
    bot.promote_played()
    log.info("%s %s %s (from Discord)", user.display_name, "played" if played else "didn't play", entry["title"])
    if not played:
        return f"-# Saved: you didn't play **{entry['title']}**"
    n = len(bot.db.played_by(entry["id"]))
    return (f"-# Saved: you played **{entry['title']}** ({n} of {PLAYERS_NEEDED} players"
            f"{', so it counts as played now' if n >= PLAYERS_NEEDED else ''}). Change it in the catalog's status menu")


class OpenCatalogButton(ui.DynamicItem[ui.Button], template=r"open-catalog"):
    """Opens the catalog Activity, like /catalog. Dynamic, so it still works after the bot restarts."""

    def __init__(self):
        super().__init__(ui.Button(label="Open the catalog", style=discord.ButtonStyle.primary, custom_id="open-catalog"))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        await open_catalog(interaction)


def gotg_picks(guild_id: int, today: date) -> list[list]:
    """Today's #GOTG games as stored: [[entry id, "owned" | "buy"]]. Games posted in the last REST_DAYS days rest."""
    rest_from = (today - timedelta(days=gotg.REST_DAYS - 1)).isoformat()
    return [[e["id"], group] for e, group in gotg.pick(bot.db, guild_id, today.isoformat(), rest_from)]


# When people would play, picked in the "I'm in…" form: slot -> what the form and the post call it
GOTG_SLOTS = {"18": "Around 18", "20": "Around 20", "late": "Later tonight", "any": "Any time"}
# Each game's box in the post: grey with nobody in, blurple while some are, green once it's on (as many as get pinged)
GOTG_COLOURS = (0x4E5058, ACCENT, 0x23A55A)


def gotg_colour(n: int) -> int:
    return GOTG_COLOURS[0 if not n else 2 if n >= gotg.PLAYERS_TO_PING else 1]


def gotg_when(slots) -> str | None:
    """When a game is on, from the slots of those in (first in first): the time most picked, on a tie the one picked
    first ("any time" only if nobody picked a time)."""
    picked = [s for s in slots if s in ("18", "20", "late")]
    if picked:
        return GOTG_SLOTS[max(picked, key=lambda s: (picked.count(s), -picked.index(s)))].lower()
    return "any time" if "any" in slots else None


def gotg_line(e: dict, group: str, ins: list[int], slots: dict[int, str | None], owners: dict[int, set[int]]) -> str:
    """One game in the #GOTG post: what it is, who has it or wants it, and who's in tonight (and when)."""
    kind = "Co-op" if e["coop"] else "Multiplayer"
    if group == "owned":
        stars = [s for _, s in bot.db.ratings(e["id"])]
        last = bot.db.last_played().get(e["id"])
        bits = [f"{len(owners.get(gotg.appid(e), ()))} of you own it", kind,
                stars and f"our rating {sum(stars) / len(stars):.1f}", last and f"last played <t:{last}:R>"]
    else:
        price = "Free" if e["price_cents"] == 0 else e["price_text"] and (
            f"{e['price_text']} (−{e['discount_pct']}%)" if e["discount_pct"] else e["price_text"])
        wants = [uid for uid, _ in bot.db.interested(e["id"])]
        bits = [price, kind, e["review_pct"] is not None and f"{e['review_pct']}% on Steam",
                f"{len(wants)} want to play"]
    line = f"**{md_link(e['title'], e['url'])}**\n-# " + " · ".join(b for b in bits if b)
    if ins:
        when = gotg_when([slots.get(uid) for uid in ins])
        line += (f"\n{'**On tonight**, ' if len(ins) >= gotg.PLAYERS_TO_PING else ''}{len(ins)} in: "
                 + " ".join(f"<@{uid}>" for uid in ins) + (f" · {when}" if when else ""))
    return line


def gotg_games(guild_id: int, day: str) -> list[tuple[dict, str]]:
    """The games of the server's #GOTG post of `day`: [(entry, "owned" | "buy")], as posted."""
    post = bot.db.gotg_post(guild_id, day)
    return [(e, group) for eid, group in (post["picks"] if post else []) if (e := bot.db.get(eid))]


def gotg_view(guild_id: int, day: str) -> ui.LayoutView:
    """The server's #GOTG post of `day`, with who's in so far (redrawn on every answer). Pings nobody.
    Each game is a box of its own, so its side bar can show how close it is to being on (gotg_colour)."""
    owners, games = bot.db.owners(guild_id), gotg_games(guild_id, day)
    over = day != bot.settings.now(guild_id).date().isoformat()
    items: list[ui.Item] = [ui.TextDisplay(
        "## Get on the Game #GOTG\nWho's up for a game tonight? Press **I'm in…** and tick the ones you'd play. Once "
        f"{gotg.PLAYERS_TO_PING} of you are in on the same game, it's on, and the bot pings the others who have it or "
        "want it.")]
    for group, heading in (("owned", "### Already in your libraries"), ("buy", "### Worth buying")):
        in_group = [e for e, g in games if g == group]
        if in_group:
            items.append(ui.TextDisplay(heading))
        for e in in_group:
            ins = bot.db.gotg_in(day, e["id"])
            text = ui.TextDisplay(gotg_line(e, group, ins, bot.db.gotg_slots(day, e["id"]), owners))
            body = ui.Section(text, accessory=ui.Thumbnail(e["image"])) if e["image"] else text
            items.append(ui.Container(body, accent_colour=gotg_colour(len(ins))))
    items.append(ui.ActionRow(GotgFormButton(day, over), OpenCatalogButton()))
    items.append(ui.TextDisplay(f"-# A new one every day at {GOTG_TIME:%H:%M} · “Own it” goes by the Steam libraries "
                                f"linked to Discord ({len({u for us in owners.values() for u in us})} people)"))
    view = ui.LayoutView(timeout=None)
    for item in items:
        view.add_item(item)
    return view


def gotg_set(guild_id: int, day: str, entry_id: int, user, joining: bool,
             slot: str | None = None) -> tuple[str | None, list[int]]:
    """`user` is in for a game on the server's #GOTG (or out). When that makes PLAYERS_TO_PING, the first time for
    this game today: (the message pinging the others who own it or want it, who to ping). Otherwise (None, [])."""
    was_in = user.id in bot.db.gotg_in(day, entry_id)
    bot.db.set_gotg_in(day, entry_id, user.id, joining, int(time.time()), slot)
    entry = bot.db.get(entry_id)
    if joining != was_in:
        log.info("%s is %s for %s (#GOTG)", user.display_name, "in" if joining else "out", entry["title"])
    ins = bot.db.gotg_in(day, entry_id)
    pinged = f"gotg_pinged:{day}:{entry_id}"
    if not joining or len(ins) < gotg.PLAYERS_TO_PING or bot.db.get_meta(pinged):
        return None, []
    bot.db.set_meta(pinged, int(time.time()))
    group = dict(bot.db.gotg_post(guild_id, day)["picks"]).get(entry_id)
    others = {uid for uid, _ in bot.db.interested(entry_id)}
    if group == "owned":
        others |= bot.db.owners(guild_id).get(gotg.appid(entry), set())
    others = sorted(others - set(ins))
    slots = bot.db.gotg_slots(day, entry_id)
    when = gotg_when([slots.get(uid) for uid in ins])
    text = (f"**{len(ins)} of you are in for {entry['title']} tonight{f', {when}' if when else ''}:** "
            + " · ".join(f"<@{uid}>" for uid in ins)
            + ("\nJoin them: " + " · ".join(f"<@{uid}>" for uid in others) if others else ""))
    return text, others


def gotg_press(guild_id: int, day: str, entry_id: int, user) -> tuple[str | None, list[int]]:
    """The per-game "I'm in" of posts from before the form: in, or out when pressed again."""
    return gotg_set(guild_id, day, entry_id, user, user.id not in bot.db.gotg_in(day, entry_id))


def gotg_answer(guild_id: int, day: str, user, picked: set[int], slot: str | None) -> tuple[str, list[tuple[str, list[int]]]]:
    """`user` sent the "I'm in…" form: in for the `picked` games (when: `slot`), out of the others.
    -> (their private confirmation, [(ping message, who to ping)] for each game that just got enough people)."""
    pings, titles = [], []
    for e, _ in gotg_games(guild_id, day):
        joining = e["id"] in picked
        if joining or user.id in bot.db.gotg_in(day, e["id"]):
            text, who = gotg_set(guild_id, day, e["id"], user, joining, slot)
            if text:
                pings.append((text, who))
        if joining:
            titles.append(f"**{e['title']}**")
    if not titles:
        return "You're not in for any game tonight. Press **I'm in…** again if you change your mind.", pings
    names = titles[0] if len(titles) == 1 else ", ".join(titles[:-1]) + " and " + titles[-1]
    when = f", {GOTG_SLOTS[slot].lower()}" if slot else ""
    return f"You're in for {names} tonight{when}. Press **I'm in…** again to change it.", pings


def gotg_today(interaction: discord.Interaction, day: str) -> bool:
    gid = interaction.guild_id or 0
    return day == bot.settings.now(gid).date().isoformat() and bot.db.gotg_post(gid, day) is not None


class GotgForm(ui.Modal):
    """What "I'm in…" opens: tonight's games to tick (ticked where you're in already) and when you'd play."""

    def __init__(self, guild_id: int, day: str, user_id: int):
        super().__init__(title="Tonight's #GOTG", timeout=3600)
        self.day = day
        games, mine = gotg_games(guild_id, day), set()
        options = []
        for e, _ in games:
            ins = bot.db.gotg_in(day, e["id"])
            if user_id in ins:
                mine.add(e["id"])
            options.append(discord.CheckboxGroupOption(
                label=e["title"][:100], value=str(e["id"]), default=user_id in ins,
                description=(f"{len(ins)} in" + (", it's on" if len(ins) >= gotg.PLAYERS_TO_PING else ""))
                if ins else None))
        slot = next((bot.db.gotg_slots(day, eid).get(user_id) for eid in mine), None)
        self.games = ui.CheckboxGroup(options=options, required=False, min_values=0, max_values=len(options))
        self.when = ui.RadioGroup(required=False, options=[
            discord.RadioGroupOption(label=label, value=key, default=key == slot) for key, label in GOTG_SLOTS.items()])
        self.add_item(ui.Label(text="Which games are you in for?", component=self.games,
                               description="Untick one to leave it"))
        self.add_item(ui.Label(text="When?", component=self.when, description="Optional"))

    async def on_submit(self, interaction: discord.Interaction):
        gid = interaction.guild_id or 0
        if not gotg_today(interaction, self.day):
            return await interaction.response.send_message(
                f"This #GOTG is over. A new one comes at {GOTG_TIME:%H:%M}.", ephemeral=True)
        picked = {int(v) for v in self.games.values}
        slot = self.when.value if self.when.value in GOTG_SLOTS else None
        text, pings = gotg_answer(gid, self.day, interaction.user, picked, slot)
        await interaction.response.edit_message(view=gotg_view(gid, self.day))
        await interaction.followup.send(text, ephemeral=True)
        for ping, who in pings:
            await interaction.message.reply(ping, allowed_mentions=discord.AllowedMentions(
                users=[discord.Object(uid) for uid in who]), mention_author=False)
            log.info("#GOTG: %d in, pinged %d", gotg.PLAYERS_TO_PING, len(who))


class GotgFormButton(ui.DynamicItem[ui.Button], template=r"gotg-form:(?P<day>\d{4}-\d{2}-\d{2})"):
    """"I'm in…" on a #GOTG post: opens the form. Works the day of the post; dynamic, so it survives restarts."""

    def __init__(self, day: str, over: bool = False):
        super().__init__(ui.Button(label="Over" if over else "I'm in…", style=discord.ButtonStyle.success,
                                   disabled=over, custom_id=f"gotg-form:{day}"))
        self.day = day

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls(match["day"])

    async def callback(self, interaction: discord.Interaction):
        if not gotg_today(interaction, self.day):
            return await interaction.response.send_message(
                f"This #GOTG is over. A new one comes at {GOTG_TIME:%H:%M}.", ephemeral=True)
        await interaction.response.send_modal(GotgForm(interaction.guild_id or 0, self.day, interaction.user.id))


class GotgInButton(ui.DynamicItem[ui.Button], template=r"gotg:(?P<day>\d{4}-\d{2}-\d{2}):(?P<entry>\d+)"):
    """The per-game "I'm in" on #GOTG posts from before the form, so today's still works after the update.
    Pressing it redraws the post the new way."""

    def __init__(self, day: str, entry_id: int):
        super().__init__(ui.Button(label="I'm in", style=discord.ButtonStyle.success, custom_id=f"gotg:{day}:{entry_id}"))
        self.day, self.entry_id = day, entry_id

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls(match["day"], int(match["entry"]))

    async def callback(self, interaction: discord.Interaction):
        gid = interaction.guild_id or 0
        if not gotg_today(interaction, self.day) or self.entry_id not in dict(bot.db.gotg_post(gid, self.day)["picks"]):
            await interaction.response.send_message(
                f"This #GOTG is over. A new one comes at {GOTG_TIME:%H:%M}.", ephemeral=True)
            return
        text, ping = gotg_press(gid, self.day, self.entry_id, interaction.user)
        await interaction.response.edit_message(view=gotg_view(gid, self.day))
        if text:
            await interaction.message.reply(text, allowed_mentions=discord.AllowedMentions(
                users=[discord.Object(uid) for uid in ping]), mention_author=False)
            log.info("#GOTG: %d in, pinged %d", gotg.PLAYERS_TO_PING, len(ping))


@bot.tree.command(description="Open the interactive game catalog")
@app_commands.guild_only()
async def catalog(interaction: discord.Interaction):
    await open_catalog(interaction)


async def open_catalog(interaction: discord.Interaction):
    try:
        await interaction.response.launch_activity()  # opens web.py's page inside Discord
        return
    except discord.HTTPException as exc:
        log.warning("Couldn't launch the catalog Activity (%s), sending a link instead", exc)
    if not bot.site.public_url:
        return await interaction.response.send_message("The catalog page isn't online right now.", ephemeral=True)
    view = discord.ui.View()
    view.add_item(ui.Button(style=discord.ButtonStyle.link, label="Open game catalog", url=bot.site.public_url))
    try:
        await interaction.response.send_message("**Game catalog**: search, sort and filter every game", view=view)
    except discord.HTTPException as exc:  # the interaction may have expired while the launch was attempted
        log.warning("Couldn't send the catalog link either (%s)", exc)


@bot.tree.command(description="Show everything about one game")
@admin_only
@app_commands.guild_only()
@app_commands.autocomplete(game=entry_autocomplete)
async def game(interaction: discord.Interaction, game: str):
    entry = find_entry(interaction, game)
    if not entry:
        return await not_found(interaction)
    await interaction.response.send_message(view=CardView(entry))


@bot.tree.command(name="random", description="Can't decide? Pick a random game to play together")
@app_commands.guild_only()
@app_commands.describe(genre="Only pick from this genre/tag", coop_only="Only co-op games",
                       include_played="Also pick games you've already played")
@app_commands.autocomplete(genre=genre_autocomplete)
async def random_game(interaction: discord.Interaction, genre: str | None = None, coop_only: bool = False,
                      include_played: bool = False):
    rows = bot.db.query(interaction.guild_id, genre=genre, coop=coop_only, source="games",
                        status=None if include_played else ("want", "demo"))
    rows = [r for r in rows if r["interest"] or not r["import_id"]]  # not a /steam import's games nobody wants
    if not rows:
        return await interaction.response.send_message("No games match that.", ephemeral=True)
    await RandomView(interaction.user.id, rows).send(interaction)


@bot.tree.command(description="Add a Steam game without posting a link")
@admin_only
@app_commands.guild_only()
@app_commands.describe(game="Steam link, app id or name", note="Why you want to play it")
@app_commands.autocomplete(game=steam_autocomplete)
async def add(interaction: discord.Interaction, game: str, note: str | None = None):
    await interaction.response.defer()
    appid = await find_appid(game, interaction.guild_id)
    if not appid:
        return await interaction.followup.send(f"Couldn't find “{game}” on Steam.")
    user = interaction.user
    origin = {"added_by": user.id, "added_by_name": user.display_name, "added_at": int(time.time()),
              "channel_id": interaction.channel_id, "note": note}
    try:
        entry, created = await bot.ensure_steam(interaction.guild_id, appid, origin)
    except TurnedAway as exc:
        return await interaction.followup.send(str(exc))
    if created:
        heading = "-# Added to the catalog. Press \"I want to play\" in /catalog if you want to play it"
    elif entry["added_by"] == user.id:
        heading = "-# You already added this one"
    else:
        bot.db.add_interest(entry["id"], user.id, user.display_name)
        heading = "-# Already in the catalog — counted you as interested"
    await interaction.followup.send(view=CardView(bot.db.get(entry["id"]), heading))


@bot.tree.command(description="Let a game into the catalog even though its Steam page breaks the rules")
@admin_only
@app_commands.guild_only()
@app_commands.describe(game="Steam link, app id or name")
@app_commands.autocomplete(game=steam_autocomplete)
async def allow(interaction: discord.Interaction, game: str):
    """For games Steam describes wrongly, e.g. playable online though Steam only lists split screen."""
    await interaction.response.defer()
    appid = await find_appid(game, interaction.guild_id)
    if not appid:
        return await interaction.followup.send(f"Couldn't find “{game}” on Steam.")
    bot.allow_app(interaction.guild_id, appid)
    # Credit whoever posted it first in the server's watched channels; nobody did -> the admin
    first = None
    for channel_id in bot.settings.watch_channels(interaction.guild_id):
        channel = bot.get_channel(channel_id)
        if channel:
            async for msg in channel.history(limit=None, oldest_first=True):
                if not msg.author.bot and appid in sources.find_steam_ids(msg.content):
                    first = msg
                    break
        if first:
            break
    if first:
        origin = bot.origin(first)
    else:
        user = interaction.user
        origin = {"added_by": user.id, "added_by_name": user.display_name, "added_at": int(time.time()),
                  "channel_id": interaction.channel_id}
    try:
        entry, created = await bot.ensure_steam(interaction.guild_id, appid, origin)
    except TurnedAway as exc:  # only "not on Steam" is left
        return await interaction.followup.send(str(exc))
    if first:
        bot.db.link_message(first.id, entry["id"])
    heading = "-# Allowed and added to the catalog" if created else "-# Allowed (it was already in the catalog)"
    await interaction.followup.send(view=CardView(bot.db.get(entry["id"]), heading))


@bot.tree.command(description="Tell the bot which Steam game an Instagram reel is about")
@app_commands.guild_only()
@app_commands.describe(reel="The unidentified reel", game="Steam link, app id or name")
@app_commands.autocomplete(reel=reel_autocomplete, game=steam_autocomplete)
async def link(interaction: discord.Interaction, reel: str, game: str):
    entry = find_entry(interaction, reel)
    if not entry or entry["kind"] != "instagram":
        return await not_found(interaction, "that reel")
    await interaction.response.defer()
    appid = await find_appid(game, interaction.guild_id)
    if not appid:
        return await interaction.followup.send(f"Couldn't find “{game}” on Steam.")
    try:
        target = await bot.link_reel(entry, appid)
    except TurnedAway as exc:
        return await interaction.followup.send(f"{exc} The reel wasn't linked.")
    await interaction.followup.send(view=CardView(target, "-# Linked. The reel is now a clip of this game"))


@bot.tree.command(description="Mark a game as not played yet, demo played or played")
@admin_only
@app_commands.guild_only()
@app_commands.autocomplete(game=entry_autocomplete)
@app_commands.choices(status=STATUS_CHOICES)
async def status(interaction: discord.Interaction, game: str, status: str):
    entry = find_entry(interaction, game)
    if not entry:
        return await not_found(interaction)
    players = len(bot.db.played_by(entry["id"]))
    if status != "played" and players >= PLAYERS_NEEDED:  # it would only go back to Played on the next check
        return await interaction.response.send_message(
            f"**{entry['title']}** stays Played: {players} of you have played it.", ephemeral=True)
    bot.db.update(entry["id"], status=status)
    await interaction.response.send_message(f"**{entry['title']}** is now marked {STATUSES[status][1]}")


@bot.tree.command(description="Add or remove your own tags/genres on a game (comma separated)")
@admin_only
@app_commands.guild_only()
@app_commands.autocomplete(game=entry_autocomplete)
@app_commands.describe(add="Tags to add, e.g. horror, party, 4 players", remove="Tags to remove")
async def tag(interaction: discord.Interaction, game: str, add: str | None = None, remove: str | None = None):
    entry = find_entry(interaction, game)
    if not entry:
        return await not_found(interaction)
    split = lambda s: [t.strip() for t in (s or "").split(",") if t.strip()]
    drop = {t.lower() for t in split(remove)}
    tags = [t for t in dict.fromkeys(entry["custom_tags"] + split(add)) if t.lower() not in drop]
    bot.db.update(entry["id"], custom_tags=tags)
    await interaction.response.send_message(
        f"**{entry['title']}** tags: {chips(tags) if tags else 'no custom tags'}")


@bot.tree.command(description="Re-fetch a game's Steam info (price, reviews, tags)")
@admin_only
@app_commands.guild_only()
@app_commands.autocomplete(game=entry_autocomplete)
async def refresh(interaction: discord.Interaction, game: str):
    entry = find_entry(interaction, game)
    if not entry or entry["kind"] != "steam":
        return await not_found(interaction, "that Steam game")
    await interaction.response.defer()
    meta = await sources.fetch_steam(bot.web, int(entry["key"].split(":")[1]), bot.settings.country(entry["guild_id"]))
    if not meta:
        return await interaction.followup.send("Steam didn't answer — try again later.")
    bot.db.update(entry["id"], **stored_fields(meta))
    await interaction.followup.send(view=CardView(bot.db.get(entry["id"]), "-# Refreshed from Steam"))


@bot.tree.command(description="Remove a game from the catalog")
@admin_only
@app_commands.guild_only()
@app_commands.autocomplete(game=entry_autocomplete)
async def remove(interaction: discord.Interaction, game: str):
    entry = find_entry(interaction, game)
    if not entry:
        return await not_found(interaction)
    bot.db.delete(entry["id"])
    bot._titles.pop(interaction.guild_id, None)
    await interaction.response.send_message(f"Removed **{entry['title']}** from the catalog.")


@bot.tree.command(description="List the genres and tags in the catalog")
@admin_only
@app_commands.guild_only()
async def genres(interaction: discord.Interaction):
    genre_counts, tag_counts = bot.db.genre_counts(interaction.guild_id)
    fmt = lambda c: " ".join(f"`{name} · {n}`" for name, n in c.most_common(25)) or "—"
    view = ui.LayoutView(timeout=None)
    view.add_item(ui.Container(
        ui.TextDisplay("## Genres and tags"),
        ui.TextDisplay(f"**Genres**\n{fmt(genre_counts)}"),
        ui.TextDisplay(f"**Popular Steam tags**\n{fmt(tag_counts)}"),
        ui.Separator(),
        ui.TextDisplay("-# Use `/catalog genre:<name>` or the genre menu in /catalog to filter"),
        accent_colour=ACCENT,
    ))
    await interaction.response.send_message(view=view)


@bot.tree.command(description="Download the whole catalog as a sortable web page")
@admin_only
@app_commands.guild_only()
async def export(interaction: discord.Interaction):
    await interaction.response.defer()
    rows, users = await bot.site.catalog(interaction.guild)
    page = render_catalog(rows, interaction.guild.name, users=users,
                          guild_icon=interaction.guild.icon.with_size(64).url if interaction.guild.icon else None)
    await interaction.followup.send(
        f"{len(rows)} games. Open the file in your browser to sort and filter.",
        file=discord.File(io.BytesIO(page.encode("utf-8")), filename="game-catalog.html"))


@bot.tree.command(description="Archive links that were posted before the bot joined")
@admin_only
@app_commands.guild_only()
@app_commands.describe(channel="Channel to scan (default: this one)",
                       limit="How many recent messages to scan (default: the whole channel)")
async def backfill(interaction: discord.Interaction, channel: discord.TextChannel | None = None,
                   limit: app_commands.Range[int, 1, 100000] | None = None):
    channel = channel or interaction.channel
    if not bot.may_read(channel):
        return await interaction.response.send_message(
            "I only read the channels picked with `/setup watch` and `/setup read`. See them with `/setup show`.",
            ephemeral=True)
    await interaction.response.defer(thinking=True)
    scanned, new, known = await backfill_channel(channel, limit)
    summary = (f"Scanned {scanned} messages in {channel.mention}: {new} new games/reels archived, "
               f"{known} links were already known.")
    try:
        await interaction.followup.send(summary)
    except discord.HTTPException:  # the reply window closes after 15 minutes; long scans post in the channel
        await interaction.channel.send(summary)


async def backfill_channel(channel: discord.TextChannel, limit: int | None = None) -> tuple[int, int, int]:
    """Adds the game links already posted in a channel: (messages scanned, new games/reels, links already known)."""
    messages = [m async for m in channel.history(limit=limit)]
    messages.reverse()  # oldest first, so "added by" goes to whoever posted it first
    new = known = 0
    for msg in messages:
        if msg.author.bot:
            continue
        n, d = await bot.archive_message(msg, announce=False)
        if not d and (sources.find_steam_ids(msg.content) or sources.find_reels(msg.content)):
            await asyncio.sleep(1)  # it was looked up on Steam/Instagram: go easy on their rate limits
        new, known = new + n, known + d
        if n or d:
            for reaction in msg.reactions:
                if str(reaction.emoji) == INTEREST_EMOJI:
                    async for user in reaction.users():  # a reaction stays after its owner left the server
                        if not user.bot and await bot.still_member(channel.guild, user.id) is not False:
                            for entry_id in bot.db.entries_for_message(msg.id):
                                bot.db.add_interest(entry_id, user.id, user.display_name)
    return len(messages), new, known


# -- /steam: add the games in your own Steam library ---------------------------

steam = app_commands.Group(name="steam", description="Add the games in your Steam library to the catalog",
                           guild_only=True)
bot.tree.add_command(steam)

NOT_A_PROFILE = ("That doesn't look like a Steam profile. Use a steamcommunity.com/id/ or /profiles/ link, "
                 "or a 17-digit SteamID.")
NO_SUCH_PROFILE = "Couldn't find that Steam profile. Check the link, or leave `profile` empty to use your own."
NOT_YOUR_PROFILE = ("You can only add your own Steam library, and that isn't the Steam account your Discord sign-in "
                    "shows. Leave `profile` empty to use yours. Changed accounts? Connect the new one in Discord "
                    "(User Settings → Connections), then sign in to `/catalog` again.")
NOT_LINKED = ("You can only add your own Steam library, so I need to know which account is yours. Connect Steam in "
              "Discord (User Settings → Connections), sign in to `/catalog`, then run `/steam import` again.")
PRIVATE_LIBRARY = ("Steam isn't sharing this library. In Steam's privacy settings, set **Game details** to Public, "
                   "then try again.")
NO_STEAM_KEY = "Steam import isn't set up on this bot yet. The bot's owner needs to add a Steam API key."
STEAM_IS_DOWN = "Steam isn't answering right now. Nothing was added. Try again later."


def games_text(n: int) -> str:
    return f"{n} game" if n == 1 else f"{n} games"


async def own_steam_id(user_id: int, profile: str | None) -> tuple[str | None, str | None]:
    """-> (the person's verified SteamID64, None), or (None, why not). A typed profile proves nothing by itself: it
    only counts when it's the account their Discord sign-in shows (web.link_steam), and it's never stored.
    Raises SteamDown."""
    parsed = sources.parse_steam_profile(profile) if profile else None
    if profile and not parsed:
        return None, NOT_A_PROFILE
    if not STEAM_API_KEY:
        return None, NO_STEAM_KEY
    mine = bot.db.steam_accounts().get(user_id)
    if not mine:
        return None, NOT_LINKED
    if parsed:
        kind, value = parsed
        typed = value if kind == "id" else await sources.resolve_profile_name(bot.web, STEAM_API_KEY, value)
        if not typed:
            return None, NO_SUCH_PROFILE
        if typed != mine:
            return None, NOT_YOUR_PROFILE
    return mine, None


def can_go_on(imp: dict) -> bool:
    """It was approved (or started by an admin), and some of its games are still to be looked up."""
    return imp["status"] in ("stopped", "done") and bool(imp["appids"])


def import_buttons(*buttons: tuple[str, int]) -> ui.View | None:
    if not buttons:
        return None
    view = ui.View(timeout=None)
    for action, import_id in buttons:
        view.add_item(ImportButton(action, import_id))
    return view


def import_state(guild_id: int, user_id: int, admin: bool) -> tuple[str, ui.View | None] | None:
    """What /steam import shows instead of a new preview: the server's open request or import, or how this person's
    last one went. None when they can ask for a new one. Admins can answer a waiting request from here too, in case
    its message was deleted."""
    bot.db.expire_requests(int(time.time()) - REQUEST_DAYS * 86400)
    imp = bot.db.open_import(guild_id)
    if imp:
        mine = imp["user_id"] == user_id
        if imp["status"] == "waiting":
            buttons = [("approve", imp["id"]), ("decline", imp["id"])] if admin else []
            if mine:
                return import_text(imp), import_buttons(*buttons, ("cancel", imp["id"]))
            if admin:
                return request_text(imp), import_buttons(*buttons)
            return "Someone else's Steam import is waiting for an admin. Try again later.", None
        if mine:
            return import_text(imp), None
        return ("Someone else's Steam import is running here: "
                f"{imp['checked']} of {imp['total']} checked. Try again when it's done."), None
    last = next(iter(bot.db.imports(guild_id, user_id)), None)
    if not last:
        return None
    again = last["started_at"] + IMPORT_EVERY
    if can_go_on(last):
        # A list that never gets done mustn't block them for good: after a day they can drop it and ask for a new one
        drop = [("drop", last["id"])] if time.time() >= again else []
        undo = [("undo", last["id"])] if last["added"] else []
        return import_text(last), import_buttons(("continue", last["id"]), *drop, *undo)
    if time.time() < again:
        return f"{import_text(last)}\n-# You can ask for another import <t:{again}:R>.", import_view(last)
    return None


def by_admin(imp: dict, what: str = "Approved") -> str:
    return f"{what} by {discord.utils.escape_markdown(imp['decided_by_name'])}. " if imp["decided_by_name"] else ""


def request_text(imp: dict) -> str:
    """The request as the admins see it, before and after one of them answers it. It never says which games or which
    Steam account."""
    name = discord.utils.escape_markdown(imp["user_name"] or "Someone who left")
    if imp["status"] == "waiting":
        games = len(bot.db.query(imp["guild_id"], source="games"))
        return (f"**{name} wants to add games from their Steam library**\n"
                f"About {games_text(imp['likely'])} would be added ({imp['total']} to check). "
                f"The catalog has {games} now.\n"
                "-# Every game still has to fit the catalog's rules. Admins can undo it with `/steam undo`.")
    answer = {"declined": (by_admin(imp, "Declined") or "Declined. ") + "Nothing was added.",
              "cancelled": "The request was cancelled. Nothing was added.",
              "expired": f"No admin answered within {REQUEST_DAYS} days. Nothing was added.",
              "undone": "The import was undone."}
    return f"**{name}'s Steam import**\n" + (
        answer.get(imp["status"]) or (by_admin(imp) or "Approved. ") + "The import has started.")


def import_text(imp: dict) -> str:
    """How a person's own request or import is going, or how it went."""
    if imp["status"] == "waiting":
        return ("Sent to the admins. Nothing is added until one of them approves it.\n"
                "-# Run `/steam import` to see the answer, or to cancel the request. "
                f"It expires after {REQUEST_DAYS} days.")
    if imp["status"] == "running":
        return (f"{by_admin(imp)}Adding games: {imp['checked']} of {imp['total']} checked, {imp['added']} added. "
                "This can take several minutes, and you can close Discord.\n"
                "-# Run `/steam import` again to see how far it is, or the result if this message stops updating.")
    ended = {"declined": (by_admin(imp, "Declined") or "Your request was declined. ") + "Nothing was added.",
             "cancelled": "Your request was cancelled. Nothing was added.",
             "expired": f"No admin answered your request within {REQUEST_DAYS} days. Nothing was added.",
             "undone": "Your last Steam import was undone."}
    if imp["status"] in ended:
        return ended[imp["status"]]
    lines = [f"**Added {games_text(imp['added'])} from your Steam library**"]
    if imp["status"] == "stopped":
        left = imp["total"] - imp["checked"]
        lines.append(f"It stopped early, with {games_text(left)} left to check.")
    bits = [imp["known"] and f"{imp['known']} already in the catalog",
            imp["rejected"] and f"{imp['rejected']} didn't fit the rules"]
    if any(bits):
        lines.append(", ".join(filter(None, bits)) + ".")
    if imp["failed"]:
        lines.append(f"Steam didn't answer for {games_text(imp['failed'])}.")
    if can_go_on(imp):
        lines.append("Press Continue to go on. It doesn't need a new approval.\n"
                     "-# If you don't see the button, run `/steam import`.")
    return "\n".join(lines)


def import_view(imp: dict) -> ui.View | None:
    """The buttons under an import's result."""
    return import_buttons(*([("continue", imp["id"])] if can_go_on(imp) else []),
                          *([("undo", imp["id"])] if imp["status"] in ("done", "stopped") and imp["added"] else []))


def import_progress(interaction: discord.Interaction):
    """Keeps the reply to `interaction` up to date while its import runs."""
    async def progress(import_id: int):
        imp = bot.db.get_import(import_id)
        # After 15 minutes the reply can't be changed any more: /steam import shows how it's going
        if not interaction.is_expired():
            await interaction.edit_original_response(content=bot.command_refs(import_text(imp)), view=import_view(imp))
    return progress


ONLY_ADMINS_DECIDE = "Only the server's admins can approve or decline Steam imports."
NOT_YOUR_IMPORT = "Only the person whose import it is can do that."


def decide_request(guild_id: int, admin_id: int, admin_name: str, admin: bool, import_id: int,
                   approve: bool) -> tuple[bool, str]:
    """An admin's answer to a request. -> (whether the request's message should now show it, the text). An approved
    import still has to be started (GameBot.run_in_background)."""
    if not admin:
        return False, ONLY_ADMINS_DECIDE
    imp = bot.db.get_import(import_id)
    if not imp or imp["guild_id"] != guild_id:
        return False, "That request is no longer there."
    bot.db.expire_requests(int(time.time()) - REQUEST_DAYS * 86400)
    if bot.db.decide_import(import_id, approve, admin_id, admin_name):
        log.info("%s %s /steam import %d in %s", admin_name, "approved" if approve else "declined", import_id, guild_id)
        if approve:
            reply = live_reply(import_id)  # the person's reply shows the progress, while it still can
            bot.run_in_background(import_id, import_progress(reply) if reply else None)
    return True, request_text(bot.db.get_import(import_id))


def live_reply(import_id: int) -> discord.Interaction | None:
    """The person's latest private reply about this import, while Discord still lets it be changed."""
    reply = bot._request_replies.get(import_id)
    return reply if reply and not reply.is_expired() else None


def answer_text(imp: dict, guild_name: str) -> str:
    """The DM telling the person an admin's answer to their request."""
    where = discord.utils.escape_markdown(guild_name)
    if imp["status"] == "declined":
        return f"Your Steam import in **{where}** was {by_admin(imp, 'declined').strip() or 'declined.'} Nothing was added."
    return (f"Your Steam import in **{where}** was {by_admin(imp, 'approved').strip() or 'approved.'} Adding games now. "
            f"Run `/steam import` in **{where}** to see how far it is.")


async def tell_requester(import_id: int, dm: str | None = "answer"):
    """News about someone's import: show it in their private reply if that can still be changed, or else DM them
    `dm` ("answer": an admin's answer to their request; None: no DM). Nobody else sees either. With DMs closed they
    can still find out with /steam import."""
    imp = bot.db.get_import(import_id)
    reply = live_reply(import_id)
    if not imp or imp["status"] not in ("running", "stopped", "done"):  # nothing more can happen to it
        bot._request_replies.pop(import_id, None)
    if not imp or not imp["user_id"]:
        return
    if reply:
        try:
            return await reply.edit_original_response(content=bot.command_refs(import_text(imp)), view=import_view(imp))
        except discord.HTTPException:
            pass  # dismissed or gone: a DM it is
    if dm is None:
        return
    guild = bot.get_guild(imp["guild_id"])
    where = guild.name if guild else "the server"
    try:
        user = bot.get_user(imp["user_id"]) or await bot.fetch_user(imp["user_id"])
        await user.send(bot.command_refs(answer_text(imp, where) if dm == "answer"
                                       else dm.format(where=discord.utils.escape_markdown(where))))
    except discord.HTTPException as exc:
        log.info("Couldn't DM %s about /steam import %d (%s): /steam import shows it", imp["user_id"], import_id, exc)


async def tell_undone(import_id: int, undoer_id: int, undoer_name: str):
    """Their reply shows it was undone; when someone else (an admin) undid it, a DM says so if the reply can't."""
    imp = bot.db.get_import(import_id)
    if not imp or imp["status"] != "undone" or imp["user_id"] == undoer_id:
        return await tell_requester(import_id, dm=None)
    who = discord.utils.escape_markdown(undoer_name).replace("{", "{{").replace("}", "}}")
    await tell_requester(import_id, dm=f"Your Steam import in **{{where}}** was undone by {who}. The games it added were "
                                      "removed, except ones people have since wanted, rated, played, posted or changed.")


async def update_request(imp: dict, skip_message: int | None = None):
    """Show the answer on the request's message, when it was given somewhere else."""
    if not imp["message_id"] or imp["message_id"] == skip_message:
        return
    channel = bot.get_channel(imp["channel_id"])
    try:
        if channel:
            await channel.get_partial_message(imp["message_id"]).edit(
                content=bot.command_refs(request_text(imp)), view=None)
    except discord.HTTPException:
        pass  # it was deleted, or can't be reached: its buttons say how it went when they're pressed


class NoRequestChannel(Exception):
    """The admins' channel for requests is gone, or the bot can't post in it."""


async def post_request(interaction: discord.Interaction, import_id: int):
    """In the channel from /setup post, or else where the command was used. When that channel was picked but doesn't
    work, it's never posted somewhere else instead: the admins may have picked it to keep requests private."""
    text = bot.command_refs(request_text(bot.db.get_import(import_id)))
    view = import_buttons(("approve", import_id), ("decline", import_id))
    if bot.settings.post_channel(interaction.guild_id, "steam_requests"):
        channel = bot.post_channel(interaction.guild, "steam_requests")
        if channel is None:
            raise NoRequestChannel
        try:
            message = await channel.send(text, view=view)
        except discord.Forbidden as exc:
            raise NoRequestChannel from exc
    else:
        message = await interaction.followup.send(text, view=view, ephemeral=False, wait=True)
    bot.db.set_import_message(import_id, message.channel.id, message.id)


def undo_import(guild_id: int, user_id: int, admin: bool, import_id: int) -> str:
    """Undo an import of this server: your own, or any if you're an admin. -> the reply."""
    imp = bot.db.get_import(import_id)
    if not imp or imp["guild_id"] != guild_id or not (admin or imp["user_id"] == user_id):
        return "You can only undo your own imports."
    if imp["status"] == "undone":
        return "That import was already undone."
    if imp["status"] not in ("running", "stopped", "done"):
        return "That import never started, so there's nothing to undo."
    removed, kept = bot.db.undo_import(import_id, bot.allowed_apps(guild_id))
    bot._titles.pop(guild_id, None)
    log.info("%s undid /steam import %d in %s: %d removed, %d kept", user_id, import_id, guild_id, removed, kept)
    return f"Removed {games_text(removed)}." + (
        f" Kept {kept} that people have since wanted, rated, played, posted or changed." if kept else "")


def is_server_admin(interaction: discord.Interaction) -> bool:
    return bot.settings.is_admin(interaction.guild_id, interaction.user.id, interaction.permissions.manage_messages)


class ImportButton(ui.DynamicItem[ui.Button], template=r"steam-import:(?P<action>[a-z]+):(?P<id>\d+)"):
    """Every button about one import. Dynamic, so they still work after the bot restarts. Who may press what is
    checked on every press, as a request can be in a channel everyone sees."""

    LABELS = {"approve": "Approve", "decline": "Decline", "cancel": "Cancel request", "continue": "Continue",
              "drop": "Drop the rest", "undo": "Undo this import"}

    def __init__(self, action: str, import_id: int):
        self.action, self.import_id = action, import_id
        style = discord.ButtonStyle.primary if action in ("approve", "continue") else discord.ButtonStyle.secondary
        super().__init__(ui.Button(label=self.LABELS.get(action, action), style=style,
                                   custom_id=f"steam-import:{action}:{import_id}"))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls(match["action"], int(match["id"]))

    async def callback(self, interaction: discord.Interaction):
        gid, user, admin = interaction.guild_id, interaction.user, is_server_admin(interaction)

        async def show(text: str, view: ui.View | None = None):
            await interaction.response.edit_message(content=bot.command_refs(text), view=view)

        if self.action in ("approve", "decline"):
            before = bot.db.get_import(self.import_id)
            changed, text = decide_request(gid, user.id, user.display_name, admin, self.import_id,
                                           self.action == "approve")
            if not changed:
                return await interaction.response.send_message(text, ephemeral=True)
            await show(text)
            await update_request(bot.db.get_import(self.import_id), interaction.message.id)
            if before["status"] == "waiting" and bot.db.get_import(self.import_id)["decided_by"] == user.id:
                await tell_requester(self.import_id)  # answered just now, not before
            return
        if self.action == "undo":
            await show(undo_import(gid, user.id, admin, self.import_id))
            return await tell_undone(self.import_id, user.id, user.display_name)
        imp = bot.db.get_import(self.import_id)
        if not imp or imp["guild_id"] != gid or imp["user_id"] != user.id:
            return await interaction.response.send_message(NOT_YOUR_IMPORT, ephemeral=True)
        if self.action == "cancel":
            bot.db.set_import(imp["id"], "cancelled", only_from=("waiting",))
            imp = bot.db.get_import(imp["id"])
            await show(import_text(imp), import_view(imp))
            await update_request(imp)
        elif self.action == "drop":
            bot.db.drop_import_list(imp["id"])
            await show("Dropped the rest of the list. The games already added stay. "
                       "Run `/steam import` to ask for a new import.")
        elif self.action == "continue":
            if bot.db.open_import(gid) or not bot.db.resume_import(imp["id"]):
                text, view = import_state(gid, user.id, admin) or ("There's nothing left to go on with. "
                                                                   "Run `/steam import` again.", None)
                return await show(text, view)
            bot.run_in_background(imp["id"], import_progress(interaction))
            bot._request_replies[imp["id"]] = interaction
            await show(import_text(bot.db.get_import(imp["id"])))


def plan_text(plan: dict, admin: bool, private_requests: bool) -> str:
    rest = plan["library"] - plan["known"] - len(plan["appids"])
    return "\n".join([
        "**Add games from your Steam library?**",
        f"{games_text(plan['library'])} in your library",
        f"About {plan['likely']} can be added ({len(plan['appids'])} to check)",
        f"{plan['known']} already in the catalog",
        f"{rest} don't look playable together online, or aren't on the store",
        "-# Each game still gets the full catalog check, so the final number can differ. Anyone who can open "
        "the catalog sees the games and that you added them. Adding a game doesn't mark it as wanted or owned.",
        "-# You're an admin, so it starts right away." if admin else
        "-# An admin has to approve this first. They'll see your name and these numbers, but not your Steam profile "
        "or the list of games." + ("" if private_requests else
                                   " No admin channel is set up here, so everyone in this channel sees the request.")])


class ImportPreview(ui.View):
    """Nothing is added from here by itself: an admin's "Add" starts their own import, anyone else's "Ask an admin"
    sends a request. Only the person who ran the command sees it (it's ephemeral)."""

    def __init__(self, plan: dict, steam_id: str, admin: bool):
        super().__init__(timeout=600)
        self.plan, self.steam_id, self.admin = plan, steam_id, admin
        self.message: discord.Message | None = None
        likely = plan["likely"]
        self.add.label = ("Ask an admin" if not admin else
                          f"Add about {games_text(likely)}" if likely else f"Check {games_text(len(plan['appids']))}")

    async def on_timeout(self):
        if self.message:
            try:
                await self.message.edit(content=bot.command_refs(
                    "This preview has expired. Nothing was added. Run `/steam import` again."), view=None)
            except discord.HTTPException:
                pass

    @ui.button(style=discord.ButtonStyle.primary)
    async def add(self, interaction: discord.Interaction, _button: ui.Button):
        # Checked again: another request may have come in, they may have linked another account, or they may have
        # stopped being an admin since the preview
        self.stop()
        gid, user = interaction.guild_id, interaction.user
        admin = is_server_admin(interaction)

        async def show(text: str, view: ui.View | None = None):
            await interaction.response.edit_message(content=bot.command_refs(text), view=view)

        state = import_state(gid, user.id, admin)
        if state:
            return await show(*state)
        if bot.db.steam_accounts().get(user.id) != self.steam_id:
            return await show(NOT_LINKED)
        if self.admin and not admin:
            return await show("You're no longer an admin here, so this needs an admin's approval. "
                              "Run `/steam import` again to ask for it.")
        import_id = bot.db.create_import(gid, user.id, user.display_name, "running" if self.admin else "waiting",
                                         self.plan, int(time.time()))
        imp = bot.db.get_import(import_id)
        if self.admin:
            bot.run_in_background(import_id, import_progress(interaction))
            bot._request_replies[import_id] = interaction
            return await show(import_text(imp))
        log.info("%s asked for /steam import %d in %s", user.display_name, import_id, gid)
        try:
            await show(import_text(imp), import_buttons(("cancel", import_id)))
            await post_request(interaction, import_id)
            bot._request_replies[import_id] = interaction
        except Exception as exc:
            bot.db.delete_request(import_id)  # no admin can see it, so it mustn't block anyone or use up their day
            log.warning("Couldn't post the request for /steam import %d in %s: %r", import_id, gid, exc)
            await interaction.edit_original_response(view=None, content=bot.command_refs(
                "I can't post in the admins' channel for Steam imports, so your request wasn't sent. Ask an admin to "
                "check it with `/setup post`." if isinstance(exc, NoRequestChannel) else
                "Something went wrong, so your request wasn't sent. Run `/steam import` to try again."))

    @ui.button(label="Cancel")
    async def cancel(self, interaction: discord.Interaction, _button: ui.Button):
        self.stop()
        await interaction.response.edit_message(content="Cancelled. Nothing was added.", view=None)


@steam.command(name="import", description="Add the games in your own Steam library that fit the catalog")
@app_commands.describe(profile="Your Steam profile link or SteamID (empty: the account you signed in with)")
async def steam_import(interaction: discord.Interaction, profile: str | None = None):
    await interaction.response.defer(ephemeral=True)
    text, view = await import_reply(interaction.guild_id, interaction.user.id, profile, is_server_admin(interaction))
    message = await interaction.followup.send(bot.command_refs(text), view=view or discord.utils.MISSING,
                                              ephemeral=True, wait=True)
    if isinstance(view, ImportPreview):
        view.message = message


async def import_reply(guild_id: int, user_id: int, profile: str | None, admin: bool) -> tuple[str, ui.View | None]:
    """What /steam import answers. It only looks: nothing is asked for or added before a button is pressed."""
    try:
        steam_id, problem = await own_steam_id(user_id, profile)
        state = import_state(guild_id, user_id, admin)
        # How their import is going or went is shown even when they couldn't ask for a new one
        if state and (not problem or not profile):
            return state
        if problem:
            return problem, None
        plan = await bot.plan_import(guild_id, steam_id)
    except sources.SteamDown:
        return STEAM_IS_DOWN, None
    if plan is None:
        return PRIVATE_LIBRARY, None
    if not plan["appids"]:
        return (f"Nothing new to add: {plan['known']} of the {games_text(plan['library'])} in your library "
                "are already in the catalog, and the rest don't fit it."), None
    private_requests = bool(bot.settings.post_channel(guild_id, "steam_requests"))
    return plan_text(plan, admin, private_requests), ImportPreview(plan, steam_id, admin)


async def import_autocomplete(interaction: discord.Interaction, current: str) -> list[Choice]:
    mine = None if is_server_admin(interaction) else interaction.user.id
    names = [(f"{i['user_name'] or 'Someone who left'}, {datetime.fromtimestamp(i['started_at']):%d %b %Y}: "
              f"{games_text(i['added'])} (#{i['id']})", i["id"])
             for i in bot.db.imports(interaction.guild_id, mine)
             if i["status"] == "running" or (i["status"] in ("stopped", "done") and i["added"])]
    return [Choice(name=name[:100], value=str(i)) for name, i in names if current.lower() in name.lower()][:25]


@steam.command(name="undo", description="Remove the games a Steam import added (your own; admins can undo any)")
@app_commands.describe(which="The import to undo (empty: your latest one)")
@app_commands.autocomplete(which=import_autocomplete)
async def steam_undo(interaction: discord.Interaction, which: str | None = None):
    if which:
        import_id = int(which) if which.isdecimal() and len(which) < 10 else None
    else:
        import_id = next((i["id"] for i in bot.db.imports(interaction.guild_id, interaction.user.id)
                          if i["status"] in ("running", "stopped", "done")), None)
    if import_id is None:
        text = "Pick the import from the list." if which else "You have no Steam import to undo here."
        return await interaction.response.send_message(text, ephemeral=True)
    text = undo_import(interaction.guild_id, interaction.user.id, is_server_admin(interaction), import_id)
    await interaction.response.send_message(text, ephemeral=True)
    await tell_undone(import_id, interaction.user.id, interaction.user.display_name)


# -- /setup: each server's own channels and admins (guilds.py) -----------------

setup = app_commands.Group(name="setup", description="Pick the channels the bot reads and posts in, and its admins",
                           guild_only=True, default_permissions=discord.Permissions(manage_messages=True))
bot.tree.add_command(setup)
POST_CHOICES = [Choice(name=label, value=key) for key, label in POSTS.items()]


def mention_channel(channel_id: int | None) -> str:
    return f"<#{channel_id}>" if channel_id else "off"


def post_place(guild: discord.Guild, kind: str) -> str:
    channel = bot.post_channel(guild, kind)
    if channel:
        return channel.mention
    if kind != "steam_requests":
        return "off"
    if bot.settings.post_channel(guild.id, kind):
        return "its channel is gone, so requests can't be sent: pick another one"
    return "where `/steam import` is used"


def setup_summary(guild: discord.Guild) -> str:
    s, gid = bot.settings, guild.id
    watched = s.watch_channels(gid)
    extra = s.read_channels(gid) - set(watched)
    lines = ["## Bot setup for this server",
             "**Game links from:** " + (" ".join(map(mention_channel, watched)) or "no channels yet: use `/setup watch`"),
             "**Also reads:** " + (" ".join(map(mention_channel, sorted(extra))) or "nothing else")]
    for key, label in POSTS.items():
        lines.append(f"**{label}:** {post_place(guild, key)}")
    admins = s.admins(gid)
    lines.append("**Admins:** " + (" ".join(f"<@{u}>" for u in sorted(admins)) if admins
                                   else "everyone with Manage Messages"))
    lines.append(f"**Prices from:** Steam's {s.country(gid).upper()} store")
    lines.append(f"**Time zone:** {s.timezone(gid)} (it's {s.now(gid):%H:%M} there now)")
    return "\n".join(lines)


@setup.command(name="show", description="Show which channels the bot uses here, and who its admins are")
@app_commands.check(is_admin)
async def setup_show(interaction: discord.Interaction):
    await interaction.response.send_message(setup_summary(interaction.guild), ephemeral=True)


@setup.command(name="watch", description="Put game links posted in a channel into the catalog (or stop)")
@app_commands.check(is_admin)
@app_commands.describe(channel="The channel", on="Watch it (default), or stop watching it")
async def setup_watch(interaction: discord.Interaction, channel: discord.TextChannel, on: bool = True):
    bot.settings.set_watched(interaction.guild_id, channel.id, on)
    log.info("%s %s %s for game links", interaction.user.display_name, "watches" if on else "stopped watching",
             channel.name)
    text = (f"Game links in {channel.mention} now go into the catalog. Run `/backfill` there to add the older ones."
            if on else f"Game links in {channel.mention} no longer go into the catalog.")
    await interaction.response.send_message(text, ephemeral=True)


@setup.command(name="read", description="Let the bot read a channel or thread without adding its links (or stop)")
@app_commands.check(is_admin)
@app_commands.describe(channel="The channel or thread", on="Read it (default), or stop reading it")
async def setup_read(interaction: discord.Interaction, channel: discord.TextChannel | discord.Thread, on: bool = True):
    bot.settings.set_read(interaction.guild_id, channel.id, on)
    await interaction.response.send_message(f"I {'now read' if on else 'no longer read'} {channel.mention}.",
                                            ephemeral=True)


@setup.command(name="post", description="Pick the channel for one kind of the bot's posts, or turn them off")
@app_commands.check(is_admin)
@app_commands.describe(kind="Which posts", channel="Where they go (leave empty to turn them off)",
                       default="Go back to the default channel instead")
@app_commands.choices(kind=POST_CHOICES)
async def setup_post(interaction: discord.Interaction, kind: str, channel: discord.TextChannel | None = None,
                     default: bool = False):
    bot.settings.set_post_channel(interaction.guild_id, kind, None if default else channel.id if channel else 0)
    now = bot.post_channel(interaction.guild, kind)
    note = ("\n-# Only big updates are posted there, now and then." if kind == "updates" and now else "")
    await interaction.response.send_message(f"**{POSTS[kind]}:** " + post_place(interaction.guild, kind) + note,
                                            ephemeral=True)


@setup.command(name="admin", description="Let someone use every command here (or not)")
@app_commands.check(is_admin)
@app_commands.describe(user="Who", on="Make them an admin (default), or take it away")
async def setup_admin(interaction: discord.Interaction, user: discord.Member, on: bool = True):
    gid = interaction.guild_id
    if not on and user.id == interaction.user.id:
        return await interaction.response.send_message("Ask another admin to take it away, so nobody locks themselves "
                                                       "out by mistake.", ephemeral=True)
    if on and not bot.settings.admins(gid):  # the first admin: the mod setting it up stays one too
        bot.settings.set_admin(gid, interaction.user.id, True)
    admins = bot.settings.set_admin(gid, user.id, on)
    who = " ".join(f"<@{u}>" for u in sorted(admins)) if admins else "everyone with Manage Messages"
    await interaction.response.send_message(f"Admins here: {who}", ephemeral=True)


@setup.command(name="country", description="Show Steam prices in your country's currency")
@app_commands.check(is_admin)
@app_commands.describe(country="Two-letter country code, e.g. dk, us, de or gb (leave empty for the default)")
async def setup_country(interaction: discord.Interaction, country: str | None = None):
    gid, code = interaction.guild_id, parse_country(country)
    if country and not code:
        return await interaction.response.send_message(
            f"“{country}” isn't a two-letter country code. Try e.g. `dk`, `us`, `de` or `gb`.", ephemeral=True)
    bot.settings.set_country(gid, code)
    log.info("%s set the country to %s in %s", interaction.user.display_name, bot.settings.country(gid),
             interaction.guild.name)
    await interaction.response.send_message(
        f"Prices now come from Steam's **{bot.settings.country(gid).upper()}** store. The catalog shows them within a "
        "minute.", ephemeral=True)
    asyncio.create_task(bot.refresh_prices())  # so the catalog doesn't show the old currency until the next refresh


async def timezone_autocomplete(_interaction: discord.Interaction, current: str) -> list[Choice]:
    return [Choice(name=z, value=z) for z in find_timezones(current or "europe")]


@setup.command(name="timezone", description="When #GOTG and the weekly deals post, in your time zone")
@app_commands.check(is_admin)
@app_commands.describe(timezone="Your time zone, e.g. Europe/Copenhagen (leave empty for the default)")
@app_commands.autocomplete(timezone=timezone_autocomplete)
async def setup_timezone(interaction: discord.Interaction, timezone: str | None = None):
    gid, zone = interaction.guild_id, parse_timezone(timezone)
    if timezone and not zone:
        return await interaction.response.send_message(
            f"“{timezone}” isn't a time zone I know. Start typing a city, e.g. `Copenhagen`, and pick one from the list.",
            ephemeral=True)
    bot.settings.set_timezone(gid, zone)
    log.info("%s set the time zone to %s in %s", interaction.user.display_name, bot.settings.timezone(gid),
             interaction.guild.name)
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    await interaction.response.send_message(
        f"Time zone: **{bot.settings.timezone(gid)}** (it's {bot.settings.now(gid):%H:%M} there now). #GOTG posts at "
        f"{GOTG_TIME:%H:%M} and the weekly deals on {days[DEALS_DAY]}s at {DEALS_HOUR}:00, both in that time.",
        ephemeral=True)


# -- The setup form: the welcome message's "Set up" button and /setup form open it -----------------

GAME_CHANNELS = [discord.ChannelType.text, discord.ChannelType.news]
FORM_POSTS = ("gotg", "deals", "free_games")  # the posts the form's last question picks one channel for


class SetupForm(ui.Modal):
    """Everything a server needs, in one form: where games are posted, prices, time zone and where the bot posts.
    It opens filled in with what the server has now (country and time zone guessed from its language until it picks
    them), and only what was changed is saved, so sending it unchanged changes nothing."""

    def __init__(self, guild: discord.Guild):
        super().__init__(title="Set up Get on the Game", timeout=3600)
        s, gid = bot.settings, guild.id
        self.guild = guild
        self.watched = [c for c in s.watch_channels(gid) if guild.get_channel(c)]
        country, zone = guess_place(guild.preferred_locale)
        self.country_was, self.zone_was = s.country(gid), str(s.timezone(gid))
        if s.is_home(gid) or s.is_set(gid, "country"):
            country = self.country_was
        if s.is_home(gid) or s.is_set(gid, "timezone"):
            zone = self.zone_was
        self.posts_was = next((c for c in (bot.post_channel(guild, k) for k in FORM_POSTS) if c), None)

        self.watch = ui.ChannelSelect(channel_types=GAME_CHANNELS, min_values=1, max_values=10, required=True,
                                      placeholder="Pick channels",
                                      default_values=[guild.get_channel(c) for c in self.watched])
        self.backfill = ui.Checkbox(default=not self.watched)
        self.country = ui.TextInput(default=country.upper(), min_length=2, max_length=2, placeholder="e.g. DK")
        self.zone = ui.TextInput(default=zone, max_length=64, placeholder="e.g. Europe/Copenhagen or Copenhagen")
        self.posts = ui.ChannelSelect(channel_types=GAME_CHANNELS, min_values=0, max_values=1, required=False,
                                      placeholder="Don't post them",
                                      default_values=[self.posts_was] if self.posts_was else [])
        self.add_item(ui.Label(text="Where you post games", component=self.watch,
                               description="Steam links posted here go into the catalog"))
        self.add_item(ui.Label(text="Add the games already posted there", component=self.backfill,
                               description="Scans those channels for older links. A big channel takes a few minutes"))
        self.add_item(ui.Label(text="Country", component=self.country,
                               description="Two letters. Steam prices are shown in its currency"))
        self.add_item(ui.Label(text="Time zone", component=self.zone,
                               description="When #GOTG and the weekly deals are posted"))
        self.add_item(ui.Label(text="Where #GOTG, deals and free games go", component=self.posts,
                               description="Leave it empty and I won't post them"))

    async def on_submit(self, interaction: discord.Interaction):
        if not may_set_up(interaction):
            return await interaction.response.send_message(NOT_SETUP_ADMIN, ephemeral=True)
        await interaction.response.defer(ephemeral=True, thinking=True)
        s, gid, guild, notes = bot.settings, self.guild.id, self.guild, []
        chosen = [c.id for c in self.watch.values]
        for c in self.watched:
            if c not in chosen:
                s.set_watched(gid, c, False)
        for c in chosen:
            if c not in self.watched:
                s.set_watched(gid, c, True)

        typed = self.country.value.strip()
        if not (country := parse_country(typed)):
            notes.append(f"“{typed}” isn't a two-letter country code, so prices stay in {self.country_was.upper()}.")
        elif country != self.country_was:
            s.set_country(gid, country)
            asyncio.create_task(bot.refresh_prices())  # so the catalog doesn't show the old currency until then
        typed = self.zone.value.strip()
        if not (zone := resolve_timezone(typed)):
            notes.append(f"“{typed}” isn't a time zone I know, so I kept {self.zone_was}. Try a city, e.g. Copenhagen.")
        elif zone != self.zone_was:
            s.set_timezone(gid, zone)

        posts = self.posts.values[0].id if self.posts.values else 0
        if posts != (self.posts_was.id if self.posts_was else 0):
            for kind in FORM_POSTS:
                s.set_post_channel(gid, kind, posts)
        elif not posts:  # all off when the form opened: keep them off, now that free games could fall back to a
            for kind in FORM_POSTS:  # watched channel
                if bot.post_channel(guild, kind):
                    s.set_post_channel(gid, kind, 0)
        log.info("%s used the setup form in %s", interaction.user.display_name, guild.name)

        text = "\n".join(notes + [""] if notes else []) + setup_summary(guild)
        view = ui.View(timeout=None).add_item(SetupButton("Change something"))
        await interaction.followup.send(bot.command_refs(text), view=view, ephemeral=True)
        if self.backfill.value:
            await self.add_old_games(interaction, [guild.get_channel(c) for c in chosen])

    async def add_old_games(self, interaction: discord.Interaction, channels: list):
        lines = []
        for channel in filter(None, channels):
            try:
                scanned, new, known = await backfill_channel(channel)
                lines.append(f"{channel.mention}: {new} games added from {scanned} messages"
                             + (f" ({known} were in already)" if known else ""))
            except discord.Forbidden:
                lines.append(f"{channel.mention}: I can't read its history. Let me read it, then run `/backfill` there.")
        log.info("The setup form added the older games in %s: %s", self.guild.name, "; ".join(lines))
        try:  # after 15 minutes the reply can't be sent any more; the games are in the catalog either way
            await interaction.followup.send(bot.command_refs("**Older games:**\n" + "\n".join(lines)), ephemeral=True)
        except discord.HTTPException:
            pass


NOT_SETUP_ADMIN = "Only the server's admins can set me up (people with Manage Messages). Ask one of them to press it."


def may_set_up(interaction: discord.Interaction) -> bool:
    return interaction.guild is not None and bot.settings.is_admin(interaction.guild_id, interaction.user.id,
                                                                    interaction.permissions.manage_messages)


class SetupButton(ui.DynamicItem[ui.Button], template=r"setup-form"):
    """Opens the setup form. Dynamic, so the welcome message's button still works after the bot restarts."""

    def __init__(self, label: str = "Set up"):
        super().__init__(ui.Button(label=label, style=discord.ButtonStyle.primary, custom_id="setup-form"))

    @classmethod
    async def from_custom_id(cls, interaction: discord.Interaction, item: ui.Button, match):
        return cls()

    async def callback(self, interaction: discord.Interaction):
        if not may_set_up(interaction):
            return await interaction.response.send_message(NOT_SETUP_ADMIN, ephemeral=True)
        await interaction.response.send_modal(SetupForm(interaction.guild))


@setup.command(name="form", description="Set up everything at once in a form: channels, country, time zone, posts")
@app_commands.check(is_admin)
async def setup_form(interaction: discord.Interaction):
    await interaction.response.send_modal(SetupForm(interaction.guild))


if __name__ == "__main__":
    if not TOKEN:
        raise SystemExit("Set DISCORD_TOKEN in .env first (see README.md).")
    bot.run(TOKEN, root_logger=True)
