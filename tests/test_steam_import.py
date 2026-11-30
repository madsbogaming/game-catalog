"""/steam import: adds the games in your own (verified) Steam library that fit the catalog, and can be undone."""

import asyncio
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

os.environ.setdefault("DB_PATH", ":memory:")

import achievements
import bot as B
import sources
from tests.helpers import GUILD_A, GUILD_B, add_steam, new_db

ME, OTHER = 1, 2
MY_STEAM, OTHER_STEAM = "76561197960265729", "76561197960265730"


def meta(title="Game", **fields) -> dict:
    """What fetch_steam() gives for a game that fits."""
    return {"title": title, "_type": "game", "categories": ["Online Co-op"], "genres": [], "tags": ["Co-op"],
            "coop": True, "multiplayer": True, **fields}


def item(*modes, tags=(), **fields) -> dict:
    return {"success": 1, "type": 0, "categories": {"supported_player_categoryids": list(modes)},
            "tagids": list(tags), **fields}


class ProfileParsing(unittest.TestCase):
    def test_usual_forms(self):
        for text in ("steamcommunity.com/id/some_name", "https://steamcommunity.com/id/some_name/",
                     "http://www.steamcommunity.com/id/some_name/games/?tab=all", "<https://steamcommunity.com/id/some_name>",
                     " https://STEAMCOMMUNITY.com/id/some_name#top "):
            self.assertEqual(sources.parse_steam_profile(text), ("name", "some_name"), text)
        for text in (MY_STEAM, f"steamcommunity.com/profiles/{MY_STEAM}", f"https://steamcommunity.com/profiles/{MY_STEAM}/"):
            self.assertEqual(sources.parse_steam_profile(text), ("id", MY_STEAM), text)

    def test_anything_else_is_turned_away(self):
        for text in ("", None, "some_name", "123", "12345678901234567", "99999999999999999", "٧" * 17,
                     "https://evil.com/steamcommunity.com/id/x1", "https://steamcommunity.com.evil.com/id/x1",
                     "https://evil.com@steamcommunity.com/id/x1", "https://steamcommunity.com@evil.com/id/x1",
                     "https://steamcommunity.com/id/", "https://steamcommunity.com/id/a b", "steamcommunity.com/app/10",
                     "https://steamcommunity.com/id/x1 https://evil.com", "steamcommunity.com/id/../../x"):
            self.assertIsNone(sources.parse_steam_profile(text), text)


class AskingSteam(unittest.TestCase):
    def ask(self, answer, call):
        with patch("sources._get", AsyncMock(return_value=answer)) as get:
            try:
                return asyncio.run(call)
            finally:
                for c in get.call_args_list:
                    self.assertTrue(c.args[1].startswith("https://api.steampowered.com/"))

    def test_private_empty_and_down_are_told_apart(self):
        library = lambda answer: self.ask(answer, sources.fetch_library(None, "key", MY_STEAM))
        self.assertIsNone(library({"response": {}}))
        self.assertEqual(library({"response": {"game_count": 0}}), set())
        self.assertEqual(library({"response": {"game_count": 1, "games": [{"appid": 10}]}}), {10})
        with self.assertRaises(sources.SteamDown):
            library(None)

    def test_profile_names(self):
        resolve = lambda answer: self.ask(answer, sources.resolve_profile_name(None, "key", "name"))
        self.assertEqual(resolve({"response": {"success": 1, "steamid": MY_STEAM}}), MY_STEAM)
        self.assertIsNone(resolve({"response": {"success": 42, "message": "No match"}}))
        with self.assertRaises(sources.SteamDown):
            resolve(None)

    def test_store_info_down(self):
        with self.assertRaises(sources.SteamDown):
            self.ask(None, sources.fetch_store_items(None, [1]))

    def test_quick_check_only_skips_games_that_cant_fit(self):
        self.assertTrue(sources.may_fit(item(2, 38)))
        self.assertTrue(sources.may_fit(item(2, tags=[3859])))  # no modes, but tagged Multiplayer: the full rules decide
        self.assertTrue(sources.may_fit(item(20)))
        self.assertTrue(sources.may_fit(item(24)))  # local only, but its tags can still make it fit
        self.assertTrue(sources.may_fit(None))
        self.assertFalse(sources.may_fit(item(2, tags=[19])))
        self.assertFalse(sources.may_fit(item(38, type=4)))  # DLC and such
        self.assertFalse(sources.may_fit({"success": 15}))
        self.assertTrue(sources.likely_fits(item(38)))
        self.assertFalse(sources.likely_fits(item(1, 24)))
        self.assertFalse(sources.likely_fits(None))


class ImportCase(unittest.TestCase):
    """Runs on an empty catalog, without Discord, Steam or waiting."""

    def setUp(self):
        self.db = new_db()
        self.db.set_members(GUILD_A, [ME, OTHER])
        self.guilds = {GUILD_A, GUILD_B}
        guild = lambda gid: SimpleNamespace(id=gid, members=[]) if gid in self.guilds else None
        for p in (patch.object(B.bot, "db", self.db), patch.object(B.bot.settings, "db", self.db),
                  patch.object(B.bot, "get_guild", guild), patch.object(B, "STEAM_API_KEY", "key"),
                  patch.object(B, "IMPORT_PAUSE", 0), patch.object(B, "IMPORT_RETRY_PAUSE", 0)):
            p.start()
            self.addCleanup(p.stop)
        B.bot._titles.clear()

    def start(self, user=ME, guild=GUILD_A, total=1, known=0, when=None) -> int:
        return self.db.start_import(guild, user, f"user {user}", total, known, when or int(time.time()))

    def run_import(self, games: dict, user=ME, guild=GUILD_A, progress=None) -> dict:
        """Import `games` (app id -> what Steam says, or a function that gives it)."""
        async def fetch(_session, appid, _cc):
            answer = games[appid]
            return answer() if callable(answer) else answer

        import_id = self.start(user, guild, len(games))
        with patch("sources.fetch_steam", fetch):
            asyncio.run(B.bot.run_import(import_id, list(games), progress))
        return self.db.get_import(import_id)

    def reply(self, profile=None, user=ME):
        async def ask():  # views need a running event loop
            return await B.import_reply(GUILD_A, user, profile)
        return asyncio.run(ask())


class OnlyYourOwnAccount(ImportCase):
    def own(self, profile=None, user=ME):
        return asyncio.run(B.own_steam_id(user, profile))

    def setUp(self):
        super().setUp()
        self.db.set_steam_account(ME, MY_STEAM)
        self.db.set_steam_account(OTHER, OTHER_STEAM)

    def test_empty_or_matching_profile_is_the_verified_account(self):
        self.assertEqual(self.own(), (MY_STEAM, None))
        self.assertEqual(self.own(MY_STEAM), (MY_STEAM, None))
        with patch("sources.resolve_profile_name", AsyncMock(return_value=MY_STEAM)):
            self.assertEqual(self.own("steamcommunity.com/id/me"), (MY_STEAM, None))

    def test_any_other_profile_is_turned_away_the_same_way(self):
        # Someone's linked account and a stranger's get the same reply, so it doesn't tell whose is linked
        before = self.db.steam_accounts()
        for profile in (OTHER_STEAM, "76561197960265999"):
            self.assertEqual(self.own(profile), (None, B.NOT_YOUR_PROFILE))
        with patch("sources.resolve_profile_name", AsyncMock(return_value=OTHER_STEAM)):
            self.assertEqual(self.own("steamcommunity.com/id/other"), (None, B.NOT_YOUR_PROFILE))
        self.assertEqual(self.db.steam_accounts(), before)

    def test_a_typed_profile_never_links_anyone(self):
        self.assertEqual(self.own("76561197960265999", user=3), (None, B.NOT_LINKED))
        self.assertNotIn(3, self.db.steam_accounts())
        self.assertEqual(self.db.owned(3), set())

    def test_clear_replies(self):
        self.assertEqual(self.reply("https://evil.com/id/x")[0], B.NOT_A_PROFILE)
        self.assertEqual(self.reply(user=3)[0], B.NOT_LINKED)
        with patch("sources.resolve_profile_name", AsyncMock(return_value=None)):
            self.assertEqual(self.reply("steamcommunity.com/id/nobody")[0], B.NO_SUCH_PROFILE)
        with patch("sources.fetch_library", AsyncMock(return_value=None)):
            self.assertEqual(self.reply()[0], B.PRIVATE_LIBRARY)
        with patch("sources.fetch_library", AsyncMock(side_effect=sources.SteamDown)):
            self.assertEqual(self.reply()[0], B.STEAM_IS_DOWN)
        with patch.object(B, "STEAM_API_KEY", ""):
            self.assertEqual(self.reply()[0], B.NO_STEAM_KEY)
        self.assertEqual(self.db.imports(GUILD_A), [])

    def test_preview_counts_and_adds_nothing(self):
        add_steam(self.db, GUILD_A, 10)
        add_steam(self.db, GUILD_B, 11)  # another server's games don't count as known
        items = {11: item(38), 12: item(24), 13: item(2)}
        with patch("sources.fetch_library", AsyncMock(return_value={10, 11, 12, 13})), \
                patch("sources.fetch_store_items", AsyncMock(return_value=items)):
            text, view = self.reply()
        self.assertEqual(view.plan, {"library": 4, "known": 1, "appids": [11, 12], "likely": 1})
        self.assertIn("About 1 can be added (2 to check)", text)
        self.assertEqual(view.add.label, "Add about 1 game")
        self.assertEqual(len(self.db.query(GUILD_A)), 1)
        self.assertEqual(self.db.imports(GUILD_A), [])


class Importing(ImportCase):
    def test_adds_only_what_fits_and_only_to_that_server(self):
        add_steam(self.db, GUILD_A, 10)
        imp = self.run_import({10: meta(), 11: meta("Fits"), 12: meta("DLC", _type="dlc"),
                               13: meta("Alone", categories=["Single-player"], tags=["Story Rich"])})
        self.assertEqual({k: imp[k] for k in ("status", "checked", "added", "known", "rejected", "failed")},
                         {"status": "done", "checked": 4, "added": 1, "known": 1, "rejected": 2, "failed": 0})
        game = self.db.get_by_key(GUILD_A, "steam:11")
        self.assertEqual((game["added_by"], game["import_id"]), (ME, imp["id"]))
        self.assertEqual(self.db.interested(game["id"]), [])  # not wanted
        self.assertEqual(self.db.owners(GUILD_A), {})         # not owned
        self.assertEqual(self.db.query(GUILD_B), [])

    def test_twice_makes_no_duplicates(self):
        self.run_import({11: meta()})
        again = self.run_import({11: meta()})
        self.assertEqual((again["added"], again["known"]), (0, 1))
        self.assertEqual(len(self.db.query(GUILD_A)), 1)

    def test_a_game_posted_during_its_lookup_stays_the_posters(self):
        def posted_meanwhile():
            add_steam(self.db, GUILD_A, 11, added_by=OTHER)
            return meta()
        self.assertEqual(self.run_import({11: posted_meanwhile})["known"], 1)
        self.assertEqual(self.db.get_by_key(GUILD_A, "steam:11")["added_by"], OTHER)

    def test_posting_a_game_imported_during_its_lookup_works(self):
        async def fetch(*_):
            add_steam(self.db, GUILD_A, 11, added_by=ME)
            return meta()
        with patch("sources.fetch_steam", fetch):
            entry, created = asyncio.run(B.bot.ensure_steam(GUILD_A, 11, {"added_by": OTHER, "added_at": 1}))
        self.assertEqual((entry["added_by"], created), (ME, False))

    def test_allowed_games_skip_the_rules(self):
        B.bot.allow_app(GUILD_A, 13)
        self.assertEqual(self.run_import({13: meta("Alone", categories=[], tags=["Story Rich"])})["added"], 1)

    def test_a_game_without_its_tags_is_tried_again_then_left(self):
        answers = [meta(tags=[]), meta()]
        imp = self.run_import({11: lambda: answers.pop(0), 12: meta(tags=[])})
        self.assertEqual((imp["status"], imp["added"], imp["failed"]), ("done", 1, 1))

    def test_stops_when_steam_stops_answering(self):
        imp = self.run_import({n: None for n in range(1, 10)} | {10: meta()})
        self.assertEqual((imp["status"], imp["checked"], imp["failed"]), ("stopped", B.IMPORT_MAX_MISSES, B.IMPORT_MAX_MISSES))

    def test_undone_while_it_runs(self):
        def undone():
            B.undo_import(GUILD_A, ME, False, self.db.imports(GUILD_A)[0]["id"])
            return meta()
        imp = self.run_import({11: meta(), 12: undone, 13: meta()})
        self.assertEqual(imp["status"], "undone")
        self.assertEqual(self.db.query(GUILD_A), [])

    def test_stops_when_the_person_or_the_bot_leaves(self):
        def left():
            self.db.forget_member(GUILD_A, ME)
            return meta()
        imp = self.run_import({11: meta(), 12: left})
        self.assertEqual((imp["status"], imp["added"], imp["user_id"], imp["user_name"]), ("stopped", 1, None, None))
        self.assertIsNone(self.db.get_by_key(GUILD_A, "steam:11")["added_by"])
        self.guilds.remove(GUILD_B)
        self.assertEqual(self.run_import({11: meta()}, guild=GUILD_B)["status"], "stopped")

    def test_a_failing_progress_message_doesnt_stop_it(self):
        progress = AsyncMock(side_effect=RuntimeError("the reply expired"))
        imp = self.run_import({n: meta(f"Game {n}") for n in range(1, 13)}, progress=progress)
        self.assertEqual((imp["status"], imp["added"]), ("done", 12))
        self.assertEqual(progress.await_count, 2)  # after 10 games, and at the end

    def test_stopped_by_a_restart(self):
        import_id = self.start()
        self.assertEqual(self.db.stop_unfinished_imports(), 1)
        self.assertEqual(self.db.get_import(import_id)["status"], "stopped")


class Limits(ImportCase):
    def test_one_at_a_time_in_each_server(self):
        self.start(OTHER)
        self.assertIn("Someone else's", B.import_block(GUILD_A, ME)[0])
        self.assertIsNone(B.import_block(GUILD_B, ME))

    def test_your_running_import_shows_how_far_it_is(self):
        import_id = self.start(total=30)
        self.db.count_import(import_id, checked=1, added=1)
        self.assertIn("1 of 30 checked", self.reply()[0])

    def test_one_a_day_but_going_on_is_always_allowed(self):
        import_id = self.start()
        self.db.end_import(import_id, "done")
        self.assertIsNotNone(B.import_block(GUILD_A, ME))
        self.assertIsNone(B.import_block(GUILD_A, OTHER))
        self.db.count_import(import_id, failed=1)
        self.assertIsNone(B.import_block(GUILD_A, ME))
        self.db.undo_import(import_id)  # undoing doesn't give another one
        self.assertIsNotNone(B.import_block(GUILD_A, ME))

    def test_again_after_a_day(self):
        self.db.end_import(self.start(when=int(time.time()) - B.IMPORT_EVERY - 1), "done")
        self.assertIsNone(B.import_block(GUILD_A, ME))

    def test_stopped_import_can_go_on(self):
        self.db.end_import(self.start(), "stopped")
        self.assertIsNone(B.import_block(GUILD_A, ME))


class Undo(ImportCase):
    def test_keeps_games_people_used(self):
        imp = self.run_import({n: meta(f"Game {n}") for n in range(1, 11)})
        own = add_steam(self.db, GUILD_A, 50, added_by=ME)
        ids = {n: self.db.get_by_key(GUILD_A, f"steam:{n}")["id"] for n in range(1, 11)}
        self.db.add_interest(ids[1], OTHER)
        self.db.set_rating(ids[2], OTHER, None, 4)
        self.db.saw_game(ids[3], OTHER, 1)
        self.db.link_message(77, ids[4])
        self.db.update(ids[5], custom_tags=["horror"])
        self.db.set_gotg_in("2026-11-30", ids[6], OTHER, True, 1)
        self.db.update(ids[7], status="played")  # by hand: nobody has played it
        B.bot.allow_app(GUILD_A, 8)
        self.assertEqual(B.undo_import(GUILD_A, ME, False, imp["id"]),
                         "Removed 2 games. Kept 8 that people have since wanted, rated, played, posted or changed.")
        self.assertIsNotNone(self.db.get(own["id"]))
        self.assertEqual(B.undo_import(GUILD_A, ME, False, imp["id"]), "That import was already undone.")

    def test_played_by_itself_doesnt_keep_a_game(self):
        imp = self.run_import({1: meta()})
        self.db.set_members(GUILD_A, [1, 2, 3])
        for uid in (1, 2, 3):
            self.db.set_playtime(uid, {1: (120, 1)})
        self.db.promote_played()
        self.assertEqual(self.db.get_by_key(GUILD_A, "steam:1")["status"], "played")
        self.assertEqual(self.db.undo_import(imp["id"]), (1, 0))

    def test_your_own_or_any_as_admin_but_never_another_servers(self):
        imp = self.run_import({1: meta()})
        for guild, user, admin in ((GUILD_A, OTHER, False), (GUILD_B, ME, False), (GUILD_B, OTHER, True)):
            self.assertEqual(B.undo_import(guild, user, admin, imp["id"]), "You can only undo your own imports.")
        self.assertEqual(B.undo_import(GUILD_A, OTHER, True, imp["id"]), "Removed 1 game.")

    def test_admins_can_undo_it_after_the_person_left(self):
        imp = self.run_import({1: meta()})
        self.assertIn(ME, self.db.people_in(GUILD_A))
        self.db.forget_member(GUILD_A, ME)
        self.assertNotIn(ME, self.db.people_in(GUILD_A))
        self.assertEqual(B.undo_import(GUILD_A, OTHER, True, imp["id"]), "Removed 1 game.")

    def test_a_reels_game_is_no_longer_part_of_the_import(self):
        imp = self.run_import({1: meta()})
        game = self.db.get_by_key(GUILD_A, "steam:1")
        reel = self.db.insert(GUILD_A, key="ig:x", kind="instagram", url="https://www.instagram.com/reel/x/",
                              title="Reel", added_by=OTHER, added_at=1)
        self.db.merge(reel["id"], game["id"])
        self.assertIsNone(self.db.get(game["id"])["import_id"])
        self.assertEqual(self.db.undo_import(imp["id"]), (0, 0))


class ImportedGamesStayInTheBackground(ImportCase):
    def setUp(self):
        super().setUp()
        soon = int(time.time()) + 10 ** 7
        self.run_import({n: meta(f"Game {n}", release_ts=soon, discount_pct=90, price_text="1 €") for n in range(1, 13)})

    def test_no_explorer_or_early_bird(self):
        mine = achievements.values(self.db.conn, 99, GUILD_A).get(ME, {})
        self.assertNotIn("explorer", mine)
        self.assertNotIn("early_bird", mine)

    def test_only_a_deal_once_someone_wants_it(self):
        self.assertEqual(B.bot.deals(GUILD_A), ([], []))
        game = self.db.get_by_key(GUILD_A, "steam:1")
        self.db.add_interest(game["id"], OTHER)
        self.assertEqual([e["id"] for e in B.bot.deals(GUILD_A)[1]], [game["id"]])

    def test_not_in_the_played_rule_post(self):
        self.db.update(self.db.get_by_key(GUILD_A, "steam:1")["id"], status="played")
        self.assertEqual(B.bot.played_rule_state(GUILD_A), ((0, 0), []))


if __name__ == "__main__":
    unittest.main()
