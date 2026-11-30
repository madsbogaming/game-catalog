r"""Build the bot's top.gg page (the "Long Description" field) from the catalog's own icons, colours and font.

    .venv\Scripts\python.exe docs\topgg\build.py     # writes description-a.html and description-b.html next to this

How top.gg shows it (read from its page code, 30 November 2026): Markdown with HTML allowed, then DOMPurify.
<style>, class, inline SVG and data: URIs stay; <script> and <meta> go. So everything is inside the one text: no
picture is hosted anywhere. (top.gg proxies other pictures, but their address can be read from the proxied link.)

- No blank lines: one would end the HTML block, and Markdown would read the rest.
- top.gg sets `white-space: break-spaces` on everything in the description, so `.gotg.gotg *` sets it back.
- The column is 896px wide in a 1440px window, 568px in 1024px and 351px on a phone: sizes follow the column.
- Every person, server, game and number in the previews is made up, and the game covers are drawn here.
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


# Covers for the made-up games, 460 x 215 like Steam's
COVERS = {
    "soup": ('<rect width="460" height="215" fill="#d9622b"/><circle cx="375" cy="50" r="90" fill="#e8843f"/>'
             '<path d="M0 148q38-22 77 0t77 0 77 0 77 0 77 0 77 0v67H0z" fill="#f2a93b"/>'
             '<path d="M232 62V34h26" fill="none" stroke="#fff3d6" stroke-width="10" stroke-linecap="round" '
             'stroke-linejoin="round"/><rect x="196" y="58" width="68" height="42" rx="12" fill="#ffd45c"/>'
             '<ellipse cx="225" cy="125" rx="112" ry="46" fill="#ffd45c"/><path d="M118 125l-34-28v56z" fill="#e0a92c"/>'
             '<g fill="#39405c" stroke="#fff3d6" stroke-width="6"><circle cx="180" cy="122" r="14"/>'
             '<circle cx="228" cy="122" r="14"/><circle cx="276" cy="122" r="14"/></g>'
             '<path d="M0 172q38-20 77 0t77 0 77 0 77 0 77 0 77 0v43H0z" fill="#c24d1e"/>'),
    "turnip": ('<rect width="460" height="215" fill="#2b7a78"/><path d="M0 160h460v55H0z" fill="#1d4f55"/>'
               '<path d="M24 60h96M4 92h92M36 124h66" stroke="#7fd1c7" stroke-width="9" stroke-linecap="round"/>'
               '<path d="M245 52q-34-44-52-30 2 26 52 34M245 52q4-50 30-46 12 24-24 50" fill="#8bd450"/>'
               '<path d="M160 104q0-54 88-54t88 54q0 60-88 66-88-6-88-66z" fill="#f7f0fa"/>'
               '<path d="M160 100q0-50 88-50t88 50q-40 22-88 22t-88-22z" fill="#b05fc4"/>'
               '<g fill="#23262e"><circle cx="262" cy="112" r="8"/><circle cx="304" cy="110" r="8"/>'
               '<circle cx="196" cy="170" r="25"/><circle cx="300" cy="170" r="25"/></g>'
               '<g fill="#c9ccd6"><circle cx="196" cy="170" r="9"/><circle cx="300" cy="170" r="9"/></g>'),
    "goblin": ('<rect width="460" height="215" fill="#4c3f91"/><circle cx="230" cy="120" r="128" fill="#5d4fae"/>'
               '<path d="M182 92l-40-34 4 56zM278 92l40-34-4 56z" fill="#e08a3c"/>'
               '<rect x="172" y="38" width="116" height="112" rx="40" fill="#f2a04e"/>'
               '<path d="M172 70q0-44 58-44t58 44z" fill="#2f9fd0"/><path d="M160 66h140v12H160z" fill="#1f7fae"/>'
               '<g fill="#23262e"><circle cx="208" cy="95" r="7"/><circle cx="252" cy="95" r="7"/></g>'
               '<path d="M206 112h48" stroke="#8a4a1c" stroke-width="6" stroke-linecap="round"/>'
               '<path d="M211 112l6-14 6 14zM237 112l6-14 6 14z" fill="#fff"/>'
               '<rect x="142" y="130" width="176" height="85" fill="#c98f52"/>'
               '<path d="M142 130h176v16H142z" fill="#b27a40"/><path d="M216 130h28v38h-28z" fill="#ecd2a6"/>'
               '<g fill="#f2a04e"><circle cx="150" cy="162" r="15"/><circle cx="310" cy="162" r="15"/></g>'),
    "light": ('<rect width="460" height="215" fill="#172246"/><circle cx="70" cy="48" r="20" fill="#f4ecc8"/>'
              '<path d="M240 58L460 8v104z" fill="#ffe08a" opacity=".75"/>'
              '<path d="M0 176q58-22 115 0t115 0 115 0 115 0v39H0z" fill="#31508f"/>'
              '<path d="M168 190q14-38 62-38t62 38z" fill="#0f1730"/><path d="M212 72h36l12 92h-60z" fill="#f3f3f7"/>'
              '<path d="M208.500 99h43l3.500 27h-50z" fill="#e0483e"/><path d="M204 46h52v28h-52z" fill="#ffe08a"/>'
              '<path d="M200 46l30-24 30 24z" fill="#e0483e"/>'),
}


def cover(name: str) -> str:
    return f'<svg class="gotg-cov" viewBox="0 0 460 215" preserveAspectRatio="xMidYMid slice" aria-hidden="true">{COVERS[name]}</svg>'


def art_card(x, y, turn, name) -> str:
    """A small catalog card for the drawings: a cover with lines of text under it, 120 x 112."""
    return (f'<g transform="translate({x} {y}) rotate({turn})"><rect width="120" height="112" rx="10" fill="#1f2125" '
            f'stroke="#3a3d45" stroke-width="1.500"/><svg x="5" y="5" width="110" height="51" viewBox="0 0 460 215">{COVERS[name]}</svg>'
            '<rect x="10" y="66" width="72" height="8" rx="4" fill="#ececef"/><rect x="10" y="80" width="46" height="6" rx="3" '
            'fill="#5d6069"/><rect x="10" y="93" width="100" height="11" rx="5.500" fill="#5865f2"/></g>')


def hero_art() -> str:
    star = "M12 17.75l-6.172 3.245l1.179-6.873l-5-4.867l6.900-1l3.086-6.253l3.086 6.253l6.900 1l-5 4.867l1.179 6.873z"
    return (
        '<svg class="gotg-hero-art" viewBox="0 0 360 260" role="img" aria-label="A game controller between catalog cards">'
        + pad(22, 26, .2, -14, "#8d96ff", "#1b1d2e", .3) + pad(306, 18, .22, 12, "#8d96ff", "#1b1d2e", .3)
        + pad(312, 206, .18, -10, "#8d96ff", "#1b1d2e", .3) + pad(10, 206, .16, 10, "#8d96ff", "#1b1d2e", .3)
        + art_card(22, 82, -10, "soup") + art_card(220, 62, 10, "light")
        + '<rect x="112" y="54" width="136" height="136" rx="32" fill="#fff"/>' + pad(140, 91, .5)
        # "5 want to play" and a rating, like the pills on the cards
        + '<g font-family="system-ui,-apple-system,Segoe UI,sans-serif" font-size="13" font-weight="700">'
        '<rect x="40" y="200" width="132" height="30" rx="15" fill="#292c44" stroke="#4752c4"/>'
        f'<g transform="translate(51 206) scale(.75)" fill="#8d96ff">{ICONS["heart"]}</g>'
        '<text x="76" y="220" fill="#ececef">5 want to play</text>'
        '<rect x="226" y="192" width="78" height="30" rx="15" fill="#111214" stroke="#3a3d45"/>'
        f'<path transform="translate(236 198) scale(.75)" d="{star}" fill="#f0b232"/>'
        '<text x="261" y="212" fill="#fff">4.7 · 3</text></g></svg>')


def face(x, y, letter, fill, status=None) -> str:
    dot = f'<circle cx="{x + 12}" cy="{y + 12}" r="6" fill="{status}" stroke="#141518" stroke-width="3"/>' if status else ""
    return (f'<circle cx="{x}" cy="{y}" r="18" fill="{fill}" stroke="#141518" stroke-width="3"/>'
            f'<text x="{x}" y="{y + 5}" text-anchor="middle" fill="#fff">{letter}</text>{dot}')


def tile_art(name: str) -> str:
    def strokes(i, x, y, s, colour, fill="none"):
        return (f'<g transform="translate({x} {y}) scale({s})" fill="{fill}" stroke="{colour}" stroke-width="2" '
                f'stroke-linecap="round" stroke-linejoin="round">{ICONS[i]}</g>')
    art = {
        "catalog": ('<g transform="translate(4 8) scale(.5)">' + art_card(12, 18, -9, "goblin") + art_card(118, 2, 9, "turnip")
                    + art_card(60, 12, 0, "soup") + "</g>"),
        "wants": ('<rect x="8" y="22" width="112" height="34" rx="17" fill="#5865f2"/>' + strokes("heart", 22, 28, .95, "#fff", "#fff")
                  + '<text x="56" y="44" fill="#fff">+1</text>' + strokes("star", 84, 29, .85, "#f0b232", "#f0b232")),
        "ping": (face(24, 40, "N", "#5865f2", "#23a55a") + face(64, 40, "P", "#b05fc4", "#23a55a")
                 + face(104, 40, "J", "#d9622b", "#f0b232")),
        "gotg": "".join(f'<rect x="22" y="{y}" width="84" height="18" rx="4" fill="#2b2d31"/><rect x="22" y="{y}" width="5" '
                        f'height="18" rx="2" fill="{c}"/><rect x="35" y="{y + 6}" width="{w}" height="6" rx="3" fill="{c}"/>'
                        for y, c, w in ((8, "#23a55a", 58), (31, "#5865f2", 42), (54, "#80848e", 30))),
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
         ("deals", "Deals & free games", "Posted automatically"))

FACES = {"N": "#5865f2", "P": "#b05fc4", "J": "#d9622b", "B": "#2b7a78", "M": "#a8762a"}


def av(letter: str, status: str = "") -> str:
    dot = f'<span class="gotg-dot" style="background:{status}"></span>' if status else ""
    return f'<span class="gotg-av" style="background:{FACES[letter]}">{letter}{dot}</span>'


def game_card(art, title, badge, rating, price, review, mode, tags, people, want) -> str:
    return ('<div class="gotg-card"><div class="gotg-img">' + cover(art)
            + (f'<span class="gotg-badge">{badge}</span>' if badge else "")
            + (f'<span class="gotg-rating">{icon("star")}{rating}</span>' if rating else "") + '</div><div class="gotg-body">'
            f'<div class="gotg-title">{title}</div><div class="gotg-meta">{price}<span class="gotg-rev">{review}</span></div>'
            f'<div class="gotg-meta"><span>{mode}</span></div>'
            f'<div class="gotg-chips">{"".join(f"<span>{t}</span>" for t in tags)}</div>'
            f'<div class="gotg-people">{"".join(f"<span class=gotg-pp>{label}{faces}</span>" for label, faces in people)}</div>'
            + (f'<div class="gotg-btn gotg-on">{icon("check")}You want to play</div>' if want
               else f'<div class="gotg-btn gotg-off">{icon("plus")}I want to play</div>') + "</div></div>").replace(
        "class=gotg-pp", 'class="gotg-pp"')


def catalog_preview() -> str:
    cards = (game_card("soup", "Soup Submarine", "", "", '<b class="gotg-price">9,99€</b>', "94% Very Positive",
                       icon("users") + "Co-op", ("Cooking", "Funny"),
                       (("Added", av("P")), ("Wants", av("N") + av("J") + av("M"))), True)
             + game_card("turnip", "Turbo Turnips", "Played", "4.3 · 3", '<b class="gotg-price">Free</b>',
                         "82% Very Positive", icon("users-group") + "Multiplayer", ("Racing", "Party"),
                         (("Added", av("B")), ("Played", av("B") + av("P") + av("M"))), False))
    return ('<div class="gotg-shot" role="img" aria-label="The catalog: two example games with their price, reviews, '
            'who wants or played them, and an I want to play button">'
            f'<div class="gotg-pills"><span>{icon("flame")}Most wanted</span><span>{icon("tags")}All genres &amp; tags</span></div>'
            f'<div class="gotg-cards">{cards}</div></div>')


def gotg_preview() -> str:
    def box(colour, art, title, small, extra=""):
        return (f'<div class="gotg-box" style="border-left-color:{colour}"><div><div class="gotg-link">{title}</div>'
                f'<div class="gotg-small">{small}</div>{extra}</div>{cover(art)}</div>')

    def at(*names):
        return " ".join(f'<span class="gotg-at">@{n}</span>' for n in names)
    return ('<div class="gotg-shot gotg-chat" role="img" aria-label="The daily #GOTG post: one example game is on tonight '
            'with 3 people in, one has 1 person in and one has nobody in yet">'
            '<div class="gotg-post-title">Get on the Game #GOTG</div>'
            "<div class=\"gotg-say\">Who's up for a game tonight?</div>"
            '<div class="gotg-group">Already in your libraries</div>'
            + box("#23a55a", "turnip", "Turbo Turnips", "4 of you own it · Multiplayer · our rating 4.3",
                  f'<div class="gotg-in"><b>On tonight</b>, 3 in: {at("Nova", "Pixel", "Juno")} · around 20</div>')
            + box("#5865f2", "light", "Lighthouse Panic", "3 of you own it · Co-op", f'<div class="gotg-in">1 in: {at("Mango")}</div>')
            + '<div class="gotg-group">Worth buying</div>'
            + box("#4e5058", "goblin", "Goblin Moving Day", "4,49€ (−70%) · Co-op · 4 want to play")
            + '<div class="gotg-row"><span class="gotg-cta gotg-green">I\'m in…</span>'
            '<span class="gotg-cta">Open the catalog</span></div></div>')


def ping_preview() -> str:
    rows = "".join(f'<div class="gotg-pick"><span class="gotg-tick">{icon("check")}</span>{av(name[0], colour)}{name}</div>'
                   for name, colour in (("Nova", "#23a55a"), ("Juno", "#f0b232"), ("Mango", "#23a55a")))
    return ('<div class="gotg-shot" role="img" aria-label="Ping to play: three example people ticked, each with their '
            'Discord status, and a Ping 3 people button"><div class="gotg-say">Ping to play <b>Soup Submarine</b></div>'
            f'<div class="gotg-list">{rows}</div><div class="gotg-row gotg-end"><span class="gotg-cta">{icon("speakerphone")}'
            'Ping 3 people</span></div></div>')


def badges_preview() -> str:
    badges = "".join(f'<div class="gotg-ach"><span class="gotg-medal" style="color:{c}">{icon(i)}</span>{name}</div>'
                     for i, name, c in (("playlist-add", "Explorer", "#f0b232"), ("users-group", "Friendslopper", "#b8c0cc"),
                                        ("hourglass", "Gamer", "#c47f3a"), ("coin", "Big spender", "#b8c0cc"),
                                        ("receipt-refund", "First refund", "#c47f3a"), ("help-circle", "Secret", "#80848e")))
    return ('<div class="gotg-shot" role="img" aria-label="Six achievement badges: Explorer, Friendslopper, Gamer, '
            f'Big spender, First refund and a secret one"><div class="gotg-badges">{badges}</div></div>')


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
.gotg .gotg-i{width:1.15em;height:1.15em;flex:none;fill:none;stroke:currentColor;stroke-width:2;stroke-linecap:round;stroke-linejoin:round;color:#8d96ff}
.gotg .gotg-hero{display:grid;grid-template-columns:minmax(0,1.1fr) minmax(0,1fr);align-items:center;gap:20px;padding:24px 28px;background:#17181c radial-gradient(ellipse at 78% 50%,rgba(88,101,242,.38),transparent 62%)}
.gotg .gotg-hero-h{font-size:40px;line-height:1.1}
.gotg .gotg-hero-h span{display:block;color:#8d96ff}
.gotg .gotg-hero .gotg-sub{margin-top:14px;font-size:16px}
.gotg .gotg-hero-art{display:block;width:100%;height:auto}
.gotg .gotg-tiles{display:grid;grid-template-columns:repeat(5,minmax(0,1fr));gap:10px;margin-top:18px}
.gotg .gotg-tile{min-width:0;padding:14px 8px;border:1px solid #2d2f35;border-radius:12px;background:#101114;text-align:center}
.gotg .gotg-tile-art{display:block;width:100%;max-width:128px;height:auto;margin:0 auto 10px}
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
.gotg .gotg-cov{display:block;width:100%;height:auto;aspect-ratio:460/215}
.gotg .gotg-badge{position:absolute;top:6px;right:6px;padding:2px 7px;border-radius:999px;background:#1a7f45;color:#fff;font-size:10px;font-weight:700;letter-spacing:.04em;text-transform:uppercase}
.gotg .gotg-rating{position:absolute;left:6px;bottom:6px;display:inline-flex;align-items:center;gap:4px;padding:2px 7px;border-radius:999px;background:#111214;color:#fff;font-size:10px;font-weight:700}
.gotg .gotg-rating .gotg-i{color:#f0b232;fill:#f0b232}
.gotg .gotg-body{display:flex;flex:1;flex-direction:column;gap:6px;padding:9px 10px 10px}
.gotg .gotg-title{color:#fff;font-size:14px;font-weight:650;line-height:1.25}
.gotg .gotg-meta{display:flex;flex-wrap:wrap;align-items:center;gap:2px 8px;color:#a5a7b0;font-size:12px}
.gotg .gotg-meta>span{display:inline-flex;align-items:center;gap:5px}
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
.gotg .gotg-end{justify-content:flex-end;margin-top:auto;padding-top:10px}
.gotg .gotg-cta{display:inline-flex;align-items:center;gap:6px;padding:6px 12px;border-radius:6px;background:#5865f2;color:#fff;font-size:13px;font-weight:600}
.gotg .gotg-green{background:#1f8048}
.gotg .gotg-list{display:grid;gap:4px;margin-top:10px;padding:8px;border-radius:8px;background:#292c44}
.gotg .gotg-pick{display:flex;align-items:center;gap:9px;padding:5px 4px;font-size:13px}
.gotg .gotg-pick .gotg-av{width:24px;height:24px}
.gotg .gotg-dot{position:absolute;right:-2px;bottom:-2px;width:9px;height:9px;border-radius:50%;box-shadow:0 0 0 2px #292c44}
.gotg .gotg-tick{display:inline-grid;place-items:center;width:16px;height:16px;border:1px solid #ececef;border-radius:4px}
.gotg .gotg-tick .gotg-i{width:12px;height:12px;color:#ececef}
.gotg .gotg-badges{display:grid;flex:1;grid-template-columns:repeat(3,minmax(0,1fr));align-content:center;gap:14px 6px}
.gotg .gotg-ach{display:grid;justify-items:center;gap:6px;font-size:12px;text-align:center}
.gotg .gotg-medal{display:grid;place-items:center;width:48px;height:48px;border:3px solid;border-radius:50%;background:#2b2d31}
.gotg .gotg-medal .gotg-i{width:24px;height:24px;color:inherit}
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
.gotg .gotg-tile{display:grid;grid-template-columns:96px minmax(0,1fr);align-items:center;gap:0 14px;padding:8px 12px;text-align:left}
.gotg .gotg-tile-art{width:96px;margin:0}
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


def page(full: bool) -> str:
    tiles = "".join(f'<div class="gotg-tile">{tile_art(art)}<div><div class="gotg-name">{name.replace("&", "&amp;")}</div>'
                    f'<div class="gotg-cap">{cap}</div></div></div>' for art, name, cap in TILES)
    steps = "".join(f'<li class="gotg-step"><span class="gotg-num" aria-hidden="true">{n}</span><div><div class="gotg-name">{name}</div>'
                    f'<div class="gotg-cap">{text}</div></div></li>' for n, (name, text) in enumerate(STEPS, 1))
    more = ('<div class="gotg-duo">'
            + panel(ping_preview(), "Get the squad together", "See who's online and ping everyone who wants a game.")
            + panel(badges_preview(), "Earn achievements", "For adding games, playing together and more. Some are secret.")
            + "</div>\n") if full else ""
    body = (
        '<div class="gotg">\n<style>' + CSS.replace("%FONT%", FONT).strip() + "</style>\n"
        '<div class="gotg-in-all">\n'
        '<section class="gotg-panel gotg-hero"><div><h2 class="gotg-hero-h">What are we playing <span>next?</span></h2>'
        '<p class="gotg-sub">Your friends post game links in Discord. Get on the Game turns them into one catalog your '
        f'whole server can browse, vote on and play from.</p></div>{hero_art()}</section>\n'
        '<section class="gotg-panel"><h3 class="gotg-h">From a link to game night</h3>'
        '<p class="gotg-sub">Post a Steam or Battle.net link. The bot fills in the price, reviews and tags.</p>'
        f'<div class="gotg-tiles">{tiles}</div></section>\n'
        '<div class="gotg-duo">'
        + panel(catalog_preview(), "Your server's catalog", "Search, vote and rate with <b>/catalog</b>, right inside "
                "Discord. Can't decide? <b>/random</b> picks one.")
        + panel(gotg_preview(), "Tonight's game, sorted", "Say when you're in. Once 3 of you are in on the same game, it's "
                "on, and the bot pings the others who have it or want it.")
        + "</div>\n" + more +
        '<section class="gotg-panel"><h3 class="gotg-h">Set up in a minute</h3><p class="gotg-sub">Free, and you can '
        'change it later with <b>/setup form</b>.</p>'
        f'<ol class="gotg-steps">{steps}</ol>'
        '<p class="gotg-privacy">The bot reads messages only in the channels your admins pick. From those, it keeps game '
        "links and message IDs, never your text.</p></section>\n</div>\n</div>\n")
    assert "\n\n" not in body, "a blank line would end the HTML block"
    return body


if __name__ == "__main__":
    for name, full in (("description-a.html", False), ("description-b.html", True)):
        with open(os.path.join(HERE, name), "w", encoding="utf-8", newline="\n") as f:
            f.write(page(full))
        print(name, f"{len(page(full)):,} characters")
