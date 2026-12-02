# Changelog

Big updates to Get on the Game, newest first. Only big updates go here (new features, changes people will notice), not every fix. Write them for the people using the bot: what changed for them, in a few short lines.

Nothing here is posted by itself. Servers that turned on **Bot updates** with `/setup post` get the newest entry only when Mads runs `tools/announce_update.py --post` (see that file).

Each entry starts with `## <date>: <title>`. That heading is how a server remembers it already got an entry, so don't change it once it's been posted.

## 2026-12-02: Add your Steam library to the catalog

- **New: `/steam import`.** It adds the games from your own Steam library that you can play together online. You see a preview first, and only you see the replies. Imported games aren't marked as wanted, and other people's game posts stay as they are.
- **Your own account only.** Connect Steam to Discord (User Settings > Connections) and sign in to `/catalog` once, so the bot knows the account is yours.
- **Admins decide.** A member's import is a request that only this server's admins can approve or decline. Admins are people picked with `/setup admin`, or anyone with Manage Messages if none are picked. Admins' own imports start right away.
- **Admins: pick where requests go** with `/setup post` > Steam import requests, for example a mod channel. Until you do, requests are posted where the command is used.
- **Changed your mind?** `/steam undo` takes the games out again.

## 2026-11-04: Game Catalog is open to every server

- **New name.** The bot is now called Game Catalog, with a new look.
- **Add it anywhere.** Any server can add the bot now, and gets a short hello with the setup steps.
- **Your prices and your time.** `/setup country` shows Steam prices in your currency, and `/setup timezone` makes #GOTG and the weekly deals post at your local time.
- **Bot updates.** Pick a channel with `/setup post` → Bot updates to get posts like this one when something new arrives. It's off unless you turn it on.
