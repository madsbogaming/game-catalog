r"""Build the bot's top.gg page (the "Long Description" field) from the catalog's own icons, colours and font.

    .venv\Scripts\python.exe docs\topgg\build.py     # writes description.html next to this

How top.gg shows it (read from its page code, 30 November 2026): Markdown with HTML allowed, then DOMPurify.
<style>, class, inline SVG and data: URIs stay; <script> and <meta> go. So our art and font are inside the one text,
and we host no pictures. (top.gg proxies other pictures, but their address can be read from the proxied link.)
The real games' covers come straight from Steam's image server, like in the catalog: none are kept in the repo.

- No blank lines: one would end the HTML block, and Markdown would read the rest.
- top.gg sets `white-space: break-spaces` on everything in the description, so `.gotg.gotg *` sets it back.
- The column is 896px wide in a 1440px window, 568px in 1024px and 351px on a phone: sizes follow the column.
- Every game shown is real (REAL). Their prices, reviews and tags are what Steam said on
  30 November 2026 (euro prices from its German store). Never give them made-up ratings.
- Every person in the previews, and what they want, own or played, is made up.
- Covers are <img>, never <image> in an SVG: top.gg's proxy only handles <img>, so visitors would load the others
  straight from Steam.
"""

import base64
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))

with open(os.path.join(ROOT, "templates", "catalog.html"), encoding="utf-8") as f:
    line = next(l for l in f if l.startswith("const ICONS = {"))
ICONS = json.loads(line[len("const ICONS = "):line.rindex("}") + 1])
with open(os.path.join(ROOT, "static", "fonts", "lilita-one-latin.woff2"), "rb") as f:
    FONT = base64.b64encode(f.read()).decode()


def icon(name: str) -> str:
    return f'<svg class="gotg-i" viewBox="0 0 24 24" aria-hidden="true">{ICONS[name]}</svg>'


# -- Art --

# The controller from the avatar and banner, 160 x 124
PAD = ("M11 29Q13 0 40 0H120Q147 0 148 29L160 102Q160 124 136 124Q122 124 109 103H50Q38 124 24 124Q0 124 0 100Z")


def pad(x, y, scale, turn=0, body="#5865f2", keys="#fff", opacity=1) -> str:
    dots = "".join(f'<circle cx="{cx}" cy="{cy}" r="9.5" fill="{keys}"/>' for cx, cy in
                   ((115, 35), (101, 49), (129, 49), (115, 63)))
    return (f'<g transform="translate({x} {y}) rotate({turn}) scale({scale})" opacity="{opacity}">'
            f'<path d="{PAD}" fill="{body}"/><path d="M53 35v28M39 49h28" stroke="{keys}" stroke-width="14" '
            f'stroke-linecap="round"/>{dots}</g>')


# The real games in the previews: their name and cover on Steam
STEAM = "https://shared.akamai.steamstatic.com/store_item_assets/steam/apps/"
REAL = {
    "peak": ("PEAK", "3527290/31bac6b2eccf09b368f5e95ce510bae2baf3cfcd/header.jpg?t=1792684718"),
    "drg": ("Deep Rock Galactic", "548430/37b58a6c4816ee60b0ca97cb6724d6e904c58c41/header.jpg?t=1794917410"),
    "lethal": ("Lethal Company", "1966720/header.jpg?t=1775380053"),
    "valheim": ("Valheim", "892970/df65cafab20dae97a243c7cc988e8bf959e4b906/header.jpg?t=1791544831"),
}


def cover(game: str) -> str:
    title, path = REAL[game]
    return f'<img class="gotg-cov" src="{STEAM}{path}" alt="{title} cover">'


def art_card(game, x, y, width, turn, box) -> str:
    """A small catalog card with a real cover for the drawings, placed in a `box` (width, height) like in an SVG."""
    return (f'<div class="gotg-mini" style="left:{x / box[0]:.2%};top:{y / box[1]:.2%};width:{width / box[0]:.2%};'
            f'transform:rotate({turn}deg)"><svg viewBox="0 0 120 112" aria-hidden="true"><rect x=".75" y=".75" width="118.5" '
            'height="110.5" rx="10" fill="#1f2125" stroke="#3a3d45" stroke-width="1.5"/><rect x="10" y="66" width="72" '
            'height="8" rx="4" fill="#ececef"/><rect x="10" y="80" width="46" height="6" rx="3" fill="#5d6069"/>'
            '<rect x="10" y="93" width="100" height="11" rx="5.5" fill="#5865f2"/></svg>'
            f'<img src="{STEAM}{REAL[game][1]}" alt=""></div>')


def hero_art() -> str:
    box = (360, 260)
    svg = '<svg class="gotg-layer" viewBox="0 0 360 260" aria-hidden="true"'
    return (
        '<div class="gotg-art gotg-hero-art" role="img" aria-label="A game controller between two catalog cards">'
        + svg + ">" + pad(22, 26, .2, -14, "#8d96ff", "#1b1d2e", .3) + pad(306, 18, .22, 12, "#8d96ff", "#1b1d2e", .3)
        + pad(329, 214, .16, -10, "#8d96ff", "#1b1d2e", .3) + pad(6, 212, .16, 10, "#8d96ff", "#1b1d2e", .3) + "</svg>"
        + art_card("peak", 22, 82, 120, -10, box) + art_card("valheim", 220, 62, 120, 10, box)
        # The logo, on the cards' grey, and two pills like the catalog's
        + svg + ' font-family="system-ui,-apple-system,Segoe UI,sans-serif" font-size="13" font-weight="700">'
        '<rect x="112" y="54" width="136" height="136" rx="32" fill="#1f2125" stroke="#3a3d45" stroke-width="1.5"/>'
        + pad(140, 91, .5) +
        '<rect x="40" y="202" width="132" height="30" rx="15" fill="#292c44" stroke="#4752c4"/>'
        f'<g transform="translate(51 208) scale(.75)" fill="#8d96ff">{ICONS["heart"]}</g>'
        '<text x="76" y="222" fill="#ececef">5 want to play</text>'
        '<rect x="190" y="202" width="128" height="30" rx="15" fill="#111214" stroke="#3a3d45"/>'
        '<circle cx="206" cy="217" r="4.5" fill="#23a55a"/><text x="218" y="222" fill="#fff">3 playing now</text></svg></div>')


def face(x, y, letter, fill, status=None) -> str:
    dot = f'<circle cx="{x + 12}" cy="{y + 12}" r="6" fill="{status}" stroke="#141518" stroke-width="3"/>' if status else ""
    return (f'<circle cx="{x}" cy="{y}" r="18" fill="{fill}" stroke="#141518" stroke-width="3"/>'
            f'<text x="{x}" y="{y + 5}" text-anchor="middle" fill="#fff">{letter}</text>{dot}')


def tile_art(name: str) -> str:
    if name == "catalog":
        box = (128, 80)
        return ('<div class="gotg-art gotg-tile-art" aria-hidden="true">' + art_card("drg", 10, 17, 60, -9, box)
                + art_card("lethal", 63, 9, 60, 9, box) + art_card("peak", 34, 13, 60, 0, box) + "</div>")

    def strokes(i, x, y, s, colour, fill="none"):
        return (f'<g transform="translate({x} {y}) scale({s})" fill="{fill}" stroke="{colour}" stroke-width="2" '
                f'stroke-linecap="round" stroke-linejoin="round">{ICONS[i]}</g>')
    art = {
        "wants": ('<rect x="8" y="22" width="112" height="34" rx="17" fill="#5865f2"/>' + strokes("heart", 22, 28, .95, "#fff", "#fff")
                  + '<text x="56" y="44" fill="#fff">+1</text>' + strokes("star", 84, 29, .85, "#f0b232", "#f0b232")),
        "ping": (face(24, 40, "N", "#5865f2", "#23a55a") + face(64, 40, "P", "#b05fc4", "#23a55a")
                 + face(104, 40, "J", "#d9622b", "#f0b232")),
        "gotg": "".join(f'<rect x="22" y="{y}" width="84" height="18" rx="4" fill="#2b2d31"/><rect x="22" y="{y}" width="5" '
                        f'height="18" rx="2" fill="{c}"/><rect x="35" y="{y + 6}" width="{w}" height="6" rx="3" fill="{c}"/>'
                        for y, c, w in ((8, "#23a55a", 58), (31, "#5865f2", 42), (54, "#80848e", 30))),
        "import": "".join(
            f'<rect x="10" y="{y}" width="30" height="16" rx="3" fill="{c}"/><rect x="48" y="{y + 5}" width="{w}" height="6" '
            f'rx="3" fill="#5d6069"/>' + strokes("check", 96, y - 3, .9, "#23a55a")
            for y, c, w in ((8, "#5865f2", 38), (32, "#b05fc4", 30), (56, "#2b7a78", 42))),
        "deals": ('<rect x="12" y="23" width="104" height="34" rx="6" fill="#344654"/><path d="M62 23h48a6 6 0 0 1 6 6v22a6 6 0 0 1-6 6H62z" '
                  'fill="#4c6b22"/><text x="89" y="45" text-anchor="middle" fill="#beee11">−70%</text>'
                  '<text x="37" y="45" text-anchor="middle" fill="#beee11">4,49€</text>'),
    }[name]
    return (f'<svg class="gotg-tile-art" viewBox="0 0 128 80" aria-hidden="true" font-size="14" font-weight="700" '
            f'font-family="system-ui,-apple-system,Segoe UI,sans-serif">{art}</svg>')


# -- Parts of the page --

TILES = (("catalog", "Shared catalog", "Every link in one place"),
         ("wants", "Votes & ratings", "See what everyone wants"),
         ("ping", "Ping to play", "Call the squad in a click"),
         ("gotg", "Daily #GOTG", "Games to play tonight"),
         ("deals", "Deals & free games", "Posted automatically"),
         ("import", "Steam import", "Add your own library"))

FACES = {"N": "#5865f2", "P": "#b05fc4", "J": "#d9622b", "B": "#2b7a78", "M": "#a8762a"}


def av(letter: str) -> str:
    return f'<span class="gotg-av" style="background:{FACES[letter]}">{letter}</span>'


def game_card(game, badge, price, review, mode, tags, people, want, rate=False) -> str:
    return ('<div class="gotg-card"><div class="gotg-img">' + cover(game)
            + (f'<span class="gotg-badge">{badge}</span>' if badge else "") + '</div><div class="gotg-body">'
            f'<div class="gotg-title">{REAL[game][0]}</div><div class="gotg-meta">{price}<span class="gotg-rev">{review}</span></div>'
            f'<div class="gotg-meta"><span>{mode}</span></div>'
            f'<div class="gotg-chips">{"".join(f"<span>{t}</span>" for t in tags)}</div>'
            + (f'<div class="gotg-rate">Your rating <span>{icon("star") * 5}</span></div>' if rate else "") +
            f'<div class="gotg-people">{"".join(f"<span class=gotg-pp>{label}{faces}</span>" for label, faces in people)}</div>'
            + (f'<div class="gotg-btn gotg-on">{icon("check")}You want to play</div>' if want
               else f'<div class="gotg-btn gotg-off">{icon("plus")}I want to play</div>') + "</div></div>").replace(
        "class=gotg-pp", 'class="gotg-pp"')


def catalog_preview() -> str:
    cards = (game_card("peak", "", '<b class="gotg-price">7,49€</b>', "95% Overwhelmingly Positive",
                       icon("users") + "Co-op", ("Adventure", "Physics"),
                       (("Added", av("P")), ("Wants", av("N") + av("J") + av("M"))), True)
             + game_card("drg", "Played", '<b class="gotg-price">29,99€</b>', "97% Overwhelmingly Positive",
                         icon("users") + "Co-op", ("Dwarves", "FPS"),
                         (("Added", av("B")), ("Played", av("B") + av("P") + av("M"))), False, rate=True))
    return ('<div class="gotg-shot" role="img" aria-label="The catalog: PEAK and Deep Rock Galactic with their price, '
            'reviews, who wants or played them, and an I want to play button">'
            f'<div class="gotg-pills"><span>{icon("flame")}Most wanted</span><span>{icon("tags")}All genres &amp; tags</span></div>'
            f'<div class="gotg-cards">{cards}</div></div>')


def gotg_preview() -> str:
    def box(colour, game, small, extra=""):
        return (f'<div class="gotg-box" style="border-left-color:{colour}"><div><div class="gotg-link">{REAL[game][0]}</div>'
                f'<div class="gotg-small">{small}</div>{extra}</div>{cover(game)}</div>')

    def at(*names):
        return " ".join(f'<span class="gotg-at">@{n}</span>' for n in names)
    return ('<div class="gotg-shot gotg-chat" role="img" aria-label="The daily #GOTG post: Deep Rock Galactic is on tonight '
            'with 3 people in, Lethal Company has 1 person in and Valheim has nobody in yet">'
            '<div class="gotg-post-title">Get on the Game #GOTG</div>'
            "<div class=\"gotg-say\">Who's up for a game tonight?</div>"
            '<div class="gotg-group">Already in your libraries</div>'
            + box("#23a55a", "drg", "4 of you own it · Co-op",
                  f'<div class="gotg-in"><b>On tonight</b>, 3 in: {at("Nova", "Pixel", "Juno")} · around 20</div>')
            + box("#5865f2", "lethal", "3 of you own it · Co-op", f'<div class="gotg-in">1 in: {at("Mango")}</div>')
            + '<div class="gotg-group">Worth buying</div>'
            + box("#4e5058", "valheim", "29,99€ · Co-op · 94% on Steam · 4 want to play")
            + '<div class="gotg-row"><span class="gotg-cta gotg-green">I\'m in…</span>'
            '<span class="gotg-cta">Open the catalog</span></div></div>')


def panel(preview: str, heading: str, text: str) -> str:
    return (f'<section class="gotg-panel gotg-feature">{preview}<h3 class="gotg-h">{heading}</h3>'
            f'<p class="gotg-sub">{text}</p></section>')


STEPS = (("Add the bot", "It says hello with a <b>Set up</b> button."),
         ("Fill in one form", "Your games channel, country, time zone, and where posts go."),
         ("Post a Steam link", "Then open <code>/catalog</code> and pick what to play."))

CSS = """
@font-face{font-family:"GOTG Lilita";font-display:swap;src:url("data:font/woff2;base64,%FONT%") format("woff2")}
.gotg{container:gotg/inline-size;color:#ececef;font:400 14px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;text-align:left}
.gotg.gotg *{box-sizing:border-box;margin:0;white-space:normal;overflow-wrap:normal}
.gotg .gotg-in-all{display:grid;gap:16px}
.gotg .gotg-panel{min-width:0;padding:20px;border:1px solid #2d2f35;border-radius:14px;background:#17181c}
.gotg .gotg-h,.gotg .gotg-hero-h{padding:0;border:0;color:#fff;font-family:"GOTG Lilita",system-ui,sans-serif;font-weight:400;letter-spacing:.01em}
.gotg .gotg-h{font-size:20px;line-height:1.2}
.gotg .gotg-sub{margin:6px 0 0;color:#b5bac1;font-size:14px;line-height:1.5}
.gotg .gotg-sub b{white-space:nowrap}
.gotg .gotg-i{width:1.15em;height:1.15em;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;color:#8d96ff}
.gotg .gotg-hero{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);align-items:center;gap:20px;padding:24px 28px;background:#17181c radial-gradient(ellipse at 78% 50%,rgba(88,101,242,.38),transparent 62%)}
.gotg .gotg-hero-h{font-size:40px;line-height:1.1}
.gotg .gotg-hero-h span{display:block;color:#8d96ff}
.gotg .gotg-hero .gotg-sub{margin-top:14px;font-size:16px}
.gotg .gotg-art{position:relative}
.gotg .gotg-hero-art{width:100%;aspect-ratio:360/260}
.gotg .gotg-layer{position:absolute;inset:0;display:block;width:100%;height:100%}
.gotg .gotg-mini{position:absolute;transform-origin:0 0}
.gotg .gotg-mini svg{display:block;width:100%;height:auto}
.gotg .gotg-mini img{position:absolute;left:4.2%;top:4.5%;display:block;width:91.6%;height:46%;border-radius:4px;object-fit:cover;background:#2b2d31}
.gotg .gotg-tiles{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:10px;margin-top:18px}
.gotg .gotg-tile{display:grid;grid-template-columns:96px minmax(0,1fr);align-items:center;gap:0 14px;min-width:0;padding:10px 12px;border:1px solid #2d2f35;border-radius:12px;background:#101114;text-align:left}
.gotg .gotg-tile-art{display:block;width:96px;height:auto;aspect-ratio:128/80;margin:0}
.gotg .gotg-name{color:#fff;font-size:14px;font-weight:700;line-height:1.3}
.gotg .gotg-cap{margin-top:2px;color:#a5a7b0;font-size:12px;line-height:1.35}
.gotg .gotg-duo{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:16px}
.gotg .gotg-feature{display:flex;flex-direction:column;padding:14px 14px 20px}
.gotg .gotg-feature .gotg-h,.gotg .gotg-feature .gotg-sub{padding:0 6px}
.gotg .gotg-shot{display:flex;flex:1;flex-direction:column;margin-bottom:16px;padding:12px;border:1px solid #2d2f35;border-radius:10px;background:#101114;font-size:13px}
.gotg .gotg-pills{display:flex;flex-wrap:wrap;gap:6px;margin-bottom:10px}
.gotg .gotg-pills span{display:inline-flex;align-items:center;gap:5px;padding:4px 10px;border:1px solid #2d2f35;border-radius:999px;background:#1f2125;font-size:12px}
.gotg .gotg-cards{display:grid;flex:1;grid-template-columns:repeat(2,minmax(0,1fr));gap:10px}
.gotg .gotg-card{display:flex;flex-direction:column;min-width:0;overflow:hidden;border:1px solid #2d2f35;border-radius:12px;background:#1f2125}
.gotg .gotg-img{position:relative}
.gotg .gotg-cov{display:block;width:100%;height:auto;aspect-ratio:460/215;object-fit:cover;background:#2b2d31}
.gotg .gotg-badge{position:absolute;top:6px;right:6px;padding:2px 7px;border-radius:999px;background:#1a7f45;color:#fff;font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase}
.gotg .gotg-body{display:flex;flex:1;flex-direction:column;gap:6px;padding:9px 10px 10px}
.gotg .gotg-title{color:#fff;font-size:14px;font-weight:650;line-height:1.25}
.gotg .gotg-meta{display:flex;flex-wrap:wrap;align-items:center;gap:2px 8px;color:#a5a7b0;font-size:12px}
.gotg .gotg-meta>span{display:inline-flex;align-items:center;gap:5px}
.gotg .gotg-rate{display:flex;flex-wrap:wrap;align-items:center;gap:2px 6px;color:#a5a7b0;font-size:12px}
.gotg .gotg-rate span{display:inline-flex;gap:2px}
.gotg .gotg-rate .gotg-i{width:15px;height:15px;color:#858993}
.gotg .gotg-price{color:#fff;font-size:14px;text-decoration:underline 2px #8d96ff;text-underline-offset:3px}
.gotg .gotg-meta>.gotg-rev{color:#66c0f4;font-weight:600}
.gotg .gotg-chips,.gotg .gotg-people{display:flex;flex-wrap:wrap;gap:4px}
.gotg .gotg-chips span{padding:1px 7px;border-radius:999px;background:#292c44;font-size:11px}
.gotg .gotg-people{margin-top:auto;padding-top:8px;border-top:1px solid #2d2f35}
.gotg .gotg-pp{display:inline-flex;align-items:center;gap:5px;padding:2px 3px 2px 8px;border-radius:13px;background:#25273a;color:#b5bac1;font-size:11px}
.gotg .gotg-av{position:relative;display:inline-grid;place-items:center;flex:none;width:20px;height:20px;border-radius:50%;color:#fff;font-size:10px;font-weight:700;line-height:1}
.gotg .gotg-pp .gotg-av+.gotg-av{margin-left:-6px;box-shadow:0 0 0 2px #25273a}
.gotg .gotg-btn{display:flex;align-items:center;justify-content:center;gap:5px;padding:6px 4px;border:1px solid #3a3d45;border-radius:8px;color:#ececef;font-size:12px;white-space:nowrap}
.gotg .gotg-on{border-color:#5865f2;background:#5865f2;color:#fff}
.gotg .gotg-on .gotg-i,.gotg .gotg-cta .gotg-i{color:inherit}
.gotg .gotg-chat{background:#313338;color:#dbdee1}
.gotg .gotg-post-title{color:#fff;font-size:17px;font-weight:700}
.gotg .gotg-say{font-size:13px}
.gotg .gotg-group{margin:10px 0 6px;color:#fff;font-size:13px;font-weight:700}
.gotg .gotg-box{display:grid;grid-template-columns:minmax(0,1fr) 76px;align-items:start;gap:10px;margin-top:6px;padding:9px 10px;border-left:4px solid;border-radius:4px;background:#2b2d31}
.gotg .gotg-box .gotg-cov{border-radius:4px}
.gotg .gotg-link{color:#4db5ff;font-weight:700}
.gotg .gotg-small{color:#a9afb8;font-size:11px}
.gotg .gotg-in{margin-top:3px;font-size:12px}
.gotg .gotg-at{padding:0 3px;border-radius:3px;background:#3c4270;color:#dfe2ff;white-space:nowrap}
.gotg .gotg-row{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
.gotg .gotg-cta{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border-radius:6px;background:#5865f2;color:#fff;font-size:13px;font-weight:600}
.gotg .gotg-green{background:#1f8048}
.gotg .gotg-steps{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:20px;margin:18px 0 0;padding:0;list-style:none}
.gotg .gotg-step{display:grid;grid-template-columns:34px minmax(0,1fr);align-items:start;gap:12px;margin:0}
.gotg .gotg-num{display:grid;place-items:center;width:34px;height:34px;border-radius:10px;background:#5865f2;color:#fff;font-family:"GOTG Lilita",system-ui,sans-serif;font-size:18px;line-height:1}
.gotg .gotg-step code{padding:1px 5px;border-radius:4px;background:#292c44;color:#ececef;font-size:12px}
.gotg .gotg-step b{color:#fff}
.gotg .gotg-privacy{margin:18px 0 0;padding:14px 0 0;border-top:1px solid #2d2f35;color:#a5a7b0;font-size:13px;line-height:1.5}
@container gotg (max-width:700px){
.gotg .gotg-hero-h{font-size:26px}
.gotg .gotg-hero{padding:20px}
.gotg .gotg-hero .gotg-sub{font-size:14px}
.gotg .gotg-duo,.gotg .gotg-steps{grid-template-columns:minmax(0,1fr)}
.gotg .gotg-steps{gap:14px}
.gotg .gotg-tiles{grid-template-columns:minmax(0,1fr);gap:8px}
.gotg .gotg-tile{padding:8px 12px}
}
@container gotg (max-width:480px){
.gotg .gotg-hero{grid-template-columns:minmax(0,1fr)}
.gotg .gotg-hero-h{font-size:30px}
.gotg .gotg-hero-art{max-width:300px;margin:0 auto}
.gotg .gotg-panel{padding:16px}
.gotg .gotg-feature{padding:10px 10px 16px}
.gotg .gotg-shot{padding:10px}
.gotg .gotg-rev,.gotg .gotg-btn{font-size:11px}
}
"""


def page() -> str:
    tiles = "".join(f'<div class="gotg-tile">{tile_art(art)}<div><div class="gotg-name">{name.replace("&", "&amp;")}</div>'
                    f'<div class="gotg-cap">{cap}</div></div></div>' for art, name, cap in TILES)
    steps = "".join(f'<li class="gotg-step"><span class="gotg-num" aria-hidden="true">{n}</span><div><div class="gotg-name">{name}</div>'
                    f'<div class="gotg-cap">{text}</div></div></li>' for n, (name, text) in enumerate(STEPS, 1))
    body = (
        '<div class="gotg">\n<style>' + CSS.replace("%FONT%", FONT).strip() + "</style>\n"
        '<div class="gotg-in-all">\n'
        '<section class="gotg-panel gotg-hero"><div><h2 class="gotg-hero-h">What are we playing <span>next?</span></h2>'
        '<p class="gotg-sub">Your friends post game links in Discord. Get on the Game turns them into one catalog your '
        f'whole server can browse, vote on and play from.</p></div>{hero_art()}</section>\n'
        '<section class="gotg-panel"><h3 class="gotg-h">From a link to game night</h3>'
        '<p class="gotg-sub">Post a Steam or Battle.net link. The bot fills in the price, reviews and tags. Or add the '
        'games from your own Steam library with <b>/steam import</b>.</p>'
        f'<div class="gotg-tiles">{tiles}</div></section>\n'
        '<div class="gotg-duo">'
        + panel(catalog_preview(), "Your server's catalog", "Search, vote and rate with <b>/catalog</b>, right inside "
                "Discord. Can't decide? <b>/random</b> picks one.")
        + panel(gotg_preview(), "Tonight's game, sorted", "Say when you're in. Once 3 of you are in on the same game, it's "
                "on, and the bot pings the others who have it or want it.")
        + "</div>\n"
        '<section class="gotg-panel"><h3 class="gotg-h">Set up in a minute</h3><p class="gotg-sub">Free, and you can '
        'change it later with <b>/setup form</b>.</p>'
        f'<ol class="gotg-steps">{steps}</ol>'
        '<p class="gotg-privacy">The bot reads messages only in the channels your admins pick. From those, it keeps game '
        "links and message IDs, never your text. Game names and covers belong to their owners.</p></section>\n</div>\n</div>\n")
    assert "\n\n" not in body, "a blank line would end the HTML block"
    return body


if __name__ == "__main__":
    text = page()
    with open(os.path.join(HERE, "description.html"), "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print("description.html", f"{len(text):,} characters")
