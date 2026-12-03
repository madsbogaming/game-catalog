"""/steam import: adds the games in your own (verified) Steam library that fit the catalog, once an admin approves it,
and can be undone."""

import asyncio
import json
import os
import time
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

os.environ.setdefault("DB_PATH", ":memory:")

import discord

import achievements
import bot as B
import sources
from tests.helpers import GUILD_A, GUILD_B, add_steam, new_db

ME, OTHER, ADMIN = 1, 2, 3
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

    def start(self, user=ME, guild=GUILD_A, appids=(1,), status="running", when=None) -> int:
        plan = {"appids": list(appids), "likely": len(appids), "known": 0}
        return self.db.create_import(guild, user, f"user {user}", status, plan, when or int(time.time()))

    def go(self, import_id: int, games: dict, progress=None) -> dict:
        """Run a started import. `games`: app id -> what Steam says, or a function that gives it."""
        async def fetch(_session, appid, _cc):
            answer = games[appid]
            return answer() if callable(answer) else answer

        with patch("sources.fetch_steam", fetch):
            asyncio.run(B.bot.run_import(import_id, progress))
        return self.db.get_import(import_id)

    def run_import(self, games: dict, user=ME, guild=GUILD_A, progress=None) -> dict:
        return self.go(self.start(user, guild, games), games, progress)

    def in_loop(self, func, *args):
        """Views need a running event loop."""
        async def call():
            result = func(*args)
            return await result if asyncio.iscoroutine(result) else result
        return asyncio.run(call())

    def reply(self, profile=None, user=ME, admin=False):
        return self.in_loop(B.import_reply, GUILD_A, user, profile, admin)

    def state(self, user=ME, admin=False, guild=GUILD_A):
        return self.in_loop(B.import_state, guild, user, admin)

    def actions(self, view) -> list[str]:
        return [b.action for b in view.children] if view else []

    def decide(self, import_id, approve=True, admin=True, guild=GUILD_A):
        """-> (what decide_request answers, how many imports it started)"""
        with patch.object(B.bot, "run_in_background") as started:
            return B.decide_request(guild, ADMIN, "Sam", admin, import_id, approve), started.call_count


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

    def test_preview_says_nothing_about_this_channel_when_admins_picked_one(self):
        B.bot.settings.set_post_channel(GUILD_A, "steam_requests", 5)
        with patch("sources.fetch_library", AsyncMock(return_value={11})), \
                patch("sources.fetch_store_items", AsyncMock(return_value={})):
            self.assertNotIn("everyone in this channel", self.reply()[0])

    def test_preview_counts_and_adds_nothing(self):
        add_steam(self.db, GUILD_A, 10)
        add_steam(self.db, GUILD_B, 11)  # another server's games don't count as known
        items = {11: item(38), 12: item(24), 13: item(2)}
        with patch("sources.fetch_library", AsyncMock(return_value={10, 11, 12, 13})), \
                patch("sources.fetch_store_items", AsyncMock(return_value=items)):
            text, view = self.reply()
            as_admin = self.reply(admin=True)
        self.assertEqual(view.plan, {"library": 4, "known": 1, "appids": [11, 12], "likely": 1})
        self.assertIn("About 1 can be added (2 to check)", text)
        self.assertEqual(view.add.label, "Ask an admin")
        self.assertIn("everyone in this channel sees the request", text)
        self.assertEqual(as_admin[1].add.label, "Add about 1 game")
        self.assertNotIn("approve", as_admin[0])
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
        self.assertEqual(imp["appids"], list(range(1, 11)))  # the ones Steam didn't answer for stay on the list

    def test_undone_while_it_runs(self):
        def undone():
            B.undo_import(GUILD_A, ME, False, self.db.imports(GUILD_A)[0]["id"])
            return meta()
        imp = self.run_import({11: meta(), 12: undone, 13: meta()})
        self.assertEqual((imp["status"], imp["appids"]), ("undone", []))
        self.assertEqual(self.db.query(GUILD_A), [])

    def test_stops_when_the_person_or_the_bot_leaves(self):
        def left():
            self.db.forget_member(GUILD_A, ME)
            return meta()
        imp = self.run_import({11: meta(), 12: left})
        self.assertEqual((imp["status"], imp["added"], imp["user_id"], imp["user_name"]), ("stopped", 1, None, None))
        self.assertEqual(imp["appids"], [])
        self.assertIsNone(self.db.get_by_key(GUILD_A, "steam:11")["added_by"])
        self.guilds.remove(GUILD_B)
        self.assertEqual(self.run_import({11: meta()}, guild=GUILD_B)["status"], "stopped")

    def test_a_failing_progress_message_doesnt_stop_it(self):
        progress = AsyncMock(side_effect=RuntimeError("the reply expired"))
        imp = self.run_import({n: meta(f"Game {n}") for n in range(1, 13)}, progress=progress)
        self.assertEqual((imp["status"], imp["added"]), ("done", 12))
        self.assertEqual(progress.await_count, 2)  # after 10 games, and at the end

    def test_open_pages_reload_now_and_then_not_for_every_game(self):
        versions = []
        real = self.db.import_checked

        def checked(*args):
            real(*args)
            versions.append(self.db.version)
        with patch.object(self.db, "import_checked", checked):
            before = self.db.version
            imp = self.run_import({n: meta(f"Game {n}") for n in range(1, 61)})
        self.assertEqual(imp["added"], 60)
        self.assertEqual(len(set(versions)), 3)  # after 25 and 50 games: one version for each stretch
        self.assertNotEqual(self.db.version, versions[-1])  # and the last 10 at the end
        self.assertEqual(versions[0], before)  # the first 25 games don't make pages reload one by one
        self.assertEqual(versions[0], versions[24])

    def test_a_posted_game_still_reloads_pages_straight_away(self):
        before = self.db.version
        add_steam(self.db, GUILD_A, 1)
        self.assertNotEqual(self.db.version, before)

    def test_stopped_by_a_restart(self):
        import_id = self.start()
        self.assertEqual(self.db.stop_unfinished_imports(), 1)
        self.assertEqual(self.db.get_import(import_id)["status"], "stopped")


class Approval(ImportCase):
    def test_nothing_runs_before_an_admin_approves(self):
        import_id = self.start(status="waiting")
        self.assertIsNone(B.bot.active_import(import_id))
        imp = self.go(import_id, {1: meta()})
        self.assertEqual((imp["status"], imp["added"]), ("waiting", 0))
        self.assertEqual(self.db.query(GUILD_A), [])

    def test_only_this_servers_admins_decide(self):
        import_id = self.start(status="waiting")
        for approve in (True, False):
            self.assertEqual(self.decide(import_id, approve, admin=False), ((False, B.ONLY_ADMINS_DECIDE), 0))
            (shown, _), started = self.decide(import_id, approve, guild=GUILD_B)
            self.assertEqual((shown, started), (False, 0))
        self.assertEqual(self.db.get_import(import_id)["status"], "waiting")

    def test_approving_starts_it_once(self):
        import_id = self.start(status="waiting")
        (shown, text), started = self.decide(import_id)
        self.assertEqual((shown, started), (True, 1))
        self.assertIn("Approved by Sam. The import has started.", text)
        for approve in (True, False):  # pressed again, or by another admin at the same time
            (_, text), started = self.decide(import_id, approve)
            self.assertEqual(started, 0)
            self.assertIn("Approved by Sam", text)
        imp = self.go(import_id, {1: meta()})
        self.assertEqual((imp["status"], imp["added"], imp["decided_by"], imp["appids"]), ("done", 1, ADMIN, []))
        self.assertEqual(self.db.get_by_key(GUILD_A, "steam:1")["added_by"], ME)  # not the admin

    def test_declining_adds_nothing_and_drops_the_list(self):
        import_id = self.start(status="waiting")
        (_, text), started = self.decide(import_id, approve=False)
        self.assertEqual(started, 0)
        self.assertIn("Declined by Sam. Nothing was added.", text)
        self.assertEqual(self.decide(import_id)[1], 0)  # can't be approved any more
        imp = self.db.get_import(import_id)
        self.assertEqual((imp["status"], imp["appids"]), ("declined", []))
        text, view = self.state()
        self.assertIn("Declined by Sam. Nothing was added.", text)
        self.assertIn("You can ask for another import", text)
        self.assertIsNone(view)
        self.assertEqual(B.undo_import(GUILD_A, ME, False, import_id),
                         "That import never started, so there's nothing to undo.")

    def test_cancelled_cant_be_approved(self):
        import_id = self.start(status="waiting")
        self.assertTrue(self.db.set_import(import_id, "cancelled", only_from=("waiting",)))
        (_, text), started = self.decide(import_id)
        self.assertEqual(started, 0)
        self.assertIn("cancelled", text)
        self.assertEqual(self.db.get_import(import_id)["appids"], [])

    def test_approved_cant_be_cancelled(self):
        import_id = self.start()
        self.assertFalse(self.db.set_import(import_id, "cancelled", only_from=("waiting",)))
        self.assertEqual(self.db.get_import(import_id)["appids"], [1])

    def test_expires(self):
        old = int(time.time()) - B.REQUEST_DAYS * 86400 - 1
        import_id = self.start(status="waiting", when=old)
        (_, text), started = self.decide(import_id)
        self.assertEqual(started, 0)
        self.assertIn("No admin answered", text)
        self.assertEqual(self.db.get_import(import_id)["appids"], [])
        self.assertIsNone(self.state())  # and they can ask again

    def test_a_waiting_request_survives_a_restart(self):
        import_id = self.start(status="waiting", appids=(1, 2))
        self.assertEqual(self.db.stop_unfinished_imports(), 0)
        self.assertEqual(self.db.get_import(import_id)["appids"], [1, 2])

    def test_the_request_says_who_and_how_many_but_not_which(self):
        self.db.set_steam_account(ME, MY_STEAM)
        import_id = self.start(status="waiting", appids=(987651, 987652))
        text = B.request_text(self.db.get_import(import_id))
        self.assertIn("user 1 wants to add games", text)
        self.assertIn("2 to check", text)
        for secret in (MY_STEAM, "987651", "987652"):
            self.assertNotIn(secret, text)

    def test_names_cant_add_formatting(self):
        self.db.create_import(GUILD_A, ME, "**Big** _name_", "waiting", {"appids": [1], "likely": 1, "known": 0}, 1)
        self.assertIn("\\*\\*Big\\*\\*", B.request_text(self.db.imports(GUILD_A)[0]))

    def test_who_gets_which_buttons(self):
        self.start(status="waiting")
        self.assertEqual(self.actions(self.state()[1]), ["cancel"])
        self.assertEqual(self.actions(self.state(user=OTHER)[1]), [])
        self.assertEqual(self.actions(self.state(user=ADMIN, admin=True)[1]), ["approve", "decline"])
        self.assertEqual(self.actions(self.state(admin=True)[1]), ["approve", "decline", "cancel"])

    def test_leaving_cancels_a_request_and_forgets_the_admin(self):
        waiting = self.start(status="waiting")
        self.db.forget_member(GUILD_A, ME)
        imp = self.db.get_import(waiting)
        self.assertEqual((imp["status"], imp["user_id"], imp["user_name"], imp["appids"]), ("cancelled", None, None, []))
        decided = self.start(OTHER, status="waiting")
        self.decide(decided)
        self.assertIn(ADMIN, self.db.people_in(GUILD_A))
        self.db.forget_member(GUILD_A, ADMIN)
        imp = self.db.get_import(decided)
        self.assertEqual((imp["decided_by"], imp["decided_by_name"], imp["status"]), (None, None, "running"))
        self.assertNotIn(ADMIN, self.db.people_in(GUILD_A))


class GoingOn(ImportCase):
    def stopped(self, **kwargs) -> int:
        """Approved, and stopped by a restart after the first of three games."""
        import_id = self.start(appids=(1, 2, 3), status="waiting", **kwargs)
        self.decide(import_id)
        add_steam(self.db, GUILD_A, 1, import_id=import_id, added_by=ME)
        self.db.import_checked(import_id, 1, "added")
        self.db.stop_unfinished_imports()
        return import_id

    def test_only_the_approved_games_and_only_those_left(self):
        import_id = self.stopped()
        self.assertEqual(self.actions(self.state()[1]), ["continue", "undo"])
        self.db.set_steam_account(ME, OTHER_STEAM)  # another account changes nothing: the list was approved
        self.db.set_owned(ME, {1, 2, 3, 4, 5})
        self.assertTrue(self.db.resume_import(import_id))
        self.assertFalse(self.db.resume_import(import_id))  # pressed twice: only one starts
        imp = self.go(import_id, {2: meta("Two"), 3: meta("Three")})  # any other game would be a KeyError
        self.assertEqual((imp["status"], imp["checked"], imp["total"], imp["added"], imp["appids"]), ("done", 3, 3, 3, []))
        self.assertEqual({e["key"] for e in self.db.query(GUILD_A)}, {"steam:1", "steam:2", "steam:3"})
        self.assertEqual(self.db.undo_import(import_id), (3, 0))  # one undo takes out both parts

    def test_games_steam_didnt_answer_for_can_be_retried(self):
        import_id = self.start(appids=(1, 2))
        imp = self.go(import_id, {1: None, 2: meta()})
        self.assertEqual((imp["status"], imp["failed"], imp["appids"]), ("done", 1, [1]))
        self.assertTrue(self.db.resume_import(import_id))
        imp = self.go(import_id, {1: meta("One")})
        self.assertEqual((imp["checked"], imp["added"], imp["failed"], imp["appids"]), (2, 2, 0, []))
        self.assertFalse(self.db.resume_import(import_id))

    def test_undone_or_unapproved_imports_cant_go_on(self):
        import_id = self.stopped()
        self.db.undo_import(import_id)
        self.assertFalse(self.db.resume_import(import_id))
        for status in ("waiting", "declined", "cancelled", "expired"):
            self.assertFalse(self.db.resume_import(self.start(status=status)), status)

    def test_after_a_day_the_rest_can_be_dropped(self):
        import_id = self.stopped(when=int(time.time()) - B.IMPORT_EVERY - 1)
        self.assertEqual(self.actions(self.state()[1]), ["continue", "drop", "undo"])
        self.db.drop_import_list(import_id)
        self.assertEqual(self.db.get_import(import_id)["appids"], [])
        self.assertIsNone(self.state())

    def test_dropping_never_touches_a_waiting_or_running_one(self):
        for status in ("waiting", "running"):
            import_id = self.start(status=status)
            self.db.drop_import_list(import_id)
            self.assertEqual(self.db.get_import(import_id)["appids"], [1])


class Limits(ImportCase):
    def test_one_request_or_import_at_a_time_in_each_server(self):
        self.start(OTHER, status="waiting")
        self.assertIn("waiting for an admin", self.state()[0])
        self.db.set_import(1, "running", only_from=("waiting",))
        self.assertIn("Someone else's", self.state()[0])
        self.assertIsNone(self.state(guild=GUILD_B))

    def test_your_running_import_shows_how_far_it_is(self):
        import_id = self.start(appids=range(1, 31))
        self.db.import_checked(import_id, 1, "added")
        self.assertIn("1 of 30 checked, 1 added", self.reply()[0])

    def test_one_a_day_whatever_the_answer_was(self):
        for status in ("declined", "cancelled", "done", "undone"):
            import_id = self.start(appids=(), status=status)
            self.assertIn("You can ask for another import", self.state()[0], status)
            self.assertIsNone(self.state(user=OTHER))
            self.db.conn.execute("DELETE FROM steam_imports WHERE id = ?", (import_id,))

    def test_again_after_a_day(self):
        self.start(appids=(), status="done", when=int(time.time()) - B.IMPORT_EVERY - 1)
        self.assertIsNone(self.state())


class PressingButtons(ImportCase):
    """The real buttons, with a made-up Discord."""

    def setUp(self):
        super().setUp()
        self.db.set_steam_account(ME, MY_STEAM)
        self.plan = {"library": 2, "known": 0, "appids": [1, 2], "likely": 1}
        # Never a real DM: get_user gives this made-up person, whose DMs are open unless a test closes them
        self.dm = SimpleNamespace(send=AsyncMock())
        for p in (patch.object(B.bot, "get_user", return_value=self.dm),
                  patch.object(B.bot, "get_guild", lambda gid: SimpleNamespace(id=gid, name="Test *server*", members=[])),
                  patch.dict(B.bot._request_replies, clear=True)):
            p.start()
            self.addCleanup(p.stop)

    def interaction(self, user=ME, admin=False, message_id=50):
        i = MagicMock(guild_id=GUILD_A, guild=SimpleNamespace(id=GUILD_A))
        i.user = SimpleNamespace(id=user, display_name=f"user {user}")
        i.permissions.manage_messages = admin
        i.message.id = message_id
        i.response.edit_message, i.response.send_message = AsyncMock(), AsyncMock()
        i.edit_original_response = AsyncMock()
        i.is_expired = MagicMock(return_value=False)
        i.followup.send = AsyncMock(return_value=SimpleNamespace(id=70, channel=SimpleNamespace(id=60)))
        return i

    def press_add(self, i, admin_preview=False):
        async def press():
            view = B.ImportPreview(self.plan, MY_STEAM, admin_preview)
            with patch.object(B.bot, "run_in_background") as started:
                await view.add.callback(i)
            return started.call_count
        return asyncio.run(press())

    def press(self, action, import_id, i):
        async def press():
            with patch.object(B.bot, "run_in_background") as started:
                await B.ImportButton(action, import_id).callback(i)
            self.started_with = started.call_args
            return started.call_count
        return asyncio.run(press())

    def test_a_members_request_waits_where_the_command_was_used(self):
        i = self.interaction()
        self.assertEqual(self.press_add(i), 0)
        imp = self.db.imports(GUILD_A)[0]
        self.assertEqual((imp["status"], imp["channel_id"], imp["message_id"]), ("waiting", 60, 70))
        sent = i.followup.send.call_args
        self.assertFalse(sent.kwargs["ephemeral"])
        self.assertEqual(self.actions(sent.kwargs["view"]), ["approve", "decline"])

    def test_an_admins_own_import_starts_right_away(self):
        i = self.interaction(ADMIN, admin=True)
        self.db.set_steam_account(ADMIN, MY_STEAM)
        self.assertEqual(self.press_add(i, admin_preview=True), 1)
        self.assertEqual(self.db.imports(GUILD_A)[0]["status"], "running")
        i.followup.send.assert_not_awaited()

    def test_someone_who_stopped_being_an_admin_starts_nothing(self):
        self.assertEqual(self.press_add(self.interaction(), admin_preview=True), 0)
        self.assertEqual(self.db.imports(GUILD_A), [])

    def test_the_admins_channel_is_used_when_its_picked(self):
        B.bot.settings.set_post_channel(GUILD_A, "steam_requests", 5)
        channel = SimpleNamespace(id=5, send=AsyncMock(return_value=SimpleNamespace(id=71, channel=SimpleNamespace(id=5))))
        i = self.interaction()
        with patch.object(B.bot, "post_channel", return_value=channel):
            self.press_add(i)
        channel.send.assert_awaited_once()
        i.followup.send.assert_not_awaited()  # never in the channel everyone sees
        self.assertEqual(self.db.imports(GUILD_A)[0]["message_id"], 71)

    def test_a_broken_admins_channel_sends_nothing_and_costs_nothing(self):
        B.bot.settings.set_post_channel(GUILD_A, "steam_requests", 5)
        no = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Missing Access")
        for channel in (None, SimpleNamespace(send=AsyncMock(side_effect=no))):
            i = self.interaction()
            with patch.object(B.bot, "post_channel", return_value=channel):
                self.press_add(i)
            i.followup.send.assert_not_awaited()
            self.assertIn("wasn't sent", i.edit_original_response.call_args.kwargs["content"])
            self.assertEqual(self.db.imports(GUILD_A), [])
            self.assertIsNone(self.state())

    def ask(self) -> tuple[int, MagicMock]:
        """A member presses "Ask an admin": -> (the request, their interaction)."""
        i = self.interaction()
        self.press_add(i)
        i.edit_original_response.reset_mock()
        return self.db.imports(GUILD_A)[0]["id"], i

    def test_the_answer_goes_to_the_private_reply_while_it_can(self):
        import_id, asked = self.ask()
        self.assertEqual(self.press("approve", import_id, self.interaction(ADMIN, admin=True)), 1)
        text = asked.edit_original_response.call_args.kwargs["content"]
        self.assertIn("Approved by user 3. Adding games: 0 of 2 checked", text)
        self.assertIsNotNone(self.started_with.args[1])  # the same reply keeps showing the progress
        self.dm.send.assert_not_awaited()

    def test_otherwise_one_dm(self):
        import_id, asked = self.ask()
        asked.is_expired.return_value = True  # 15 minutes later
        self.press("decline", import_id, self.interaction(ADMIN, admin=True))
        asked.edit_original_response.assert_not_awaited()
        self.dm.send.assert_awaited_once()
        self.assertEqual(self.dm.send.call_args.args[0],
                         "Your Steam import in **Test \\*server\\*** was declined by user 3. Nothing was added.")
        self.press("decline", import_id, self.interaction(ADMIN, admin=True))  # pressed again: no second DM
        self.dm.send.assert_awaited_once()

    def test_after_a_restart_an_approval_is_a_dm_too(self):
        import_id, _ = self.ask()
        B.bot._request_replies.clear()
        self.press("approve", import_id, self.interaction(ADMIN, admin=True))
        self.assertIsNone(self.started_with.args[1])
        self.assertIn("was approved by user 3. Adding games now.", self.dm.send.call_args.args[0])

    def test_a_dismissed_reply_means_a_dm(self):
        import_id, asked = self.ask()
        asked.edit_original_response.side_effect = discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                                                                    "Unknown Message")
        self.press("decline", import_id, self.interaction(ADMIN, admin=True))
        self.dm.send.assert_awaited_once()

    def test_closed_dms_change_nothing(self):
        import_id, asked = self.ask()
        asked.is_expired.return_value = True
        self.dm.send.side_effect = discord.Forbidden(SimpleNamespace(status=403, reason="Forbidden"), "Cannot send")
        i = self.interaction(ADMIN, admin=True)
        self.press("decline", import_id, i)
        self.assertIn("Declined by user 3", i.response.edit_message.call_args.kwargs["content"])
        self.assertIn("Declined by user 3", self.reply()[0])  # /steam import still says so

    def test_nobody_is_told_after_they_left_or_cancelled(self):
        import_id, asked = self.ask()
        self.db.forget_member(GUILD_A, ME)
        self.press("approve", import_id, self.interaction(ADMIN, admin=True))
        self.dm.send.assert_not_awaited()
        asked.edit_original_response.assert_not_awaited()
        self.assertEqual(self.db.get_import(import_id)["status"], "cancelled")

    def test_undo_shows_in_the_reply_and_tells_them_when_someone_else_did_it(self):
        import_id, asked = self.ask()
        self.press("approve", import_id, self.interaction(ADMIN, admin=True))
        asked.edit_original_response.reset_mock()
        self.press("undo", import_id, self.interaction(ADMIN, admin=True))
        self.assertEqual(asked.edit_original_response.call_args.kwargs["content"], "Your last Steam import was undone.")
        self.dm.send.assert_not_awaited()  # their reply could still show it

        import_id, asked = self.second_import()
        asked.is_expired.return_value = True
        self.press("undo", import_id, self.interaction(ADMIN, admin=True))
        self.assertIn("was undone by user 3", self.dm.send.call_args.args[0])
        self.assertIn("**Test \\*server\\***", self.dm.send.call_args.args[0])

    def test_undoing_your_own_never_sends_a_dm(self):
        import_id, asked = self.ask()
        self.press("approve", import_id, self.interaction(ADMIN, admin=True))
        asked.is_expired.return_value = True
        self.dm.send.reset_mock()
        self.press("undo", import_id, self.interaction())
        self.dm.send.assert_not_awaited()

    def test_the_progress_reply_says_when_its_undone(self):
        i = self.interaction()
        import_id = self.start()
        self.db.undo_import(import_id)
        asyncio.run(B.import_progress(i)(import_id))
        self.assertEqual(i.edit_original_response.call_args.kwargs["content"], "Your last Steam import was undone.")

    def second_import(self):
        """Another approved request from the same person, the day after."""
        self.db.conn.execute("UPDATE steam_imports SET started_at = started_at - 200000")
        import_id, asked = self.ask()
        self.press("approve", import_id, self.interaction(ADMIN, admin=True))
        asked.edit_original_response.reset_mock()
        self.dm.send.reset_mock()
        return import_id, asked

    def test_approve_and_decline_buttons(self):
        import_id = self.start(status="waiting")
        i = self.interaction(OTHER)
        self.assertEqual(self.press("approve", import_id, i), 0)
        i.response.send_message.assert_awaited_once_with(B.ONLY_ADMINS_DECIDE, ephemeral=True)
        i.response.edit_message.assert_not_awaited()  # the request stays as it was, for the admins
        i = self.interaction(ADMIN, admin=True)
        self.assertEqual(self.press("approve", import_id, i), 1)
        self.assertIn("Approved by user 3", i.response.edit_message.call_args.kwargs["content"])
        self.assertIsNone(i.response.edit_message.call_args.kwargs["view"])

    def test_answered_from_the_private_reply_updates_the_request(self):
        import_id = self.start(status="waiting")
        self.db.set_import_message(import_id, 60, 70)
        message = MagicMock(edit=AsyncMock())
        channel = MagicMock(get_partial_message=MagicMock(return_value=message))
        with patch.object(B.bot, "get_channel", return_value=channel):
            self.press("decline", import_id, self.interaction(ADMIN, admin=True, message_id=51))
        channel.get_partial_message.assert_called_once_with(70)
        self.assertIn("Declined by user 3", message.edit.call_args.kwargs["content"])

    def test_only_the_person_can_cancel_continue_or_drop(self):
        import_id = self.start(status="waiting")
        for action in ("cancel", "continue", "drop"):
            for i in (self.interaction(OTHER), self.interaction(ADMIN, admin=True)):
                self.assertEqual(self.press(action, import_id, i), 0)
                i.response.send_message.assert_awaited_once_with(B.NOT_YOUR_IMPORT, ephemeral=True)
        self.assertEqual(self.press("continue", import_id, self.interaction()), 0)  # not approved yet
        self.assertEqual(self.db.get_import(import_id)["status"], "waiting")
        self.press("cancel", import_id, self.interaction())
        self.assertEqual(self.db.get_import(import_id)["status"], "cancelled")

    def test_continue_waits_for_the_servers_open_one(self):
        import_id = self.start(appids=(1, 2))
        self.db.stop_unfinished_imports()
        other = self.start(OTHER, status="waiting")
        self.assertEqual(self.press("continue", import_id, self.interaction()), 0)
        self.assertEqual(self.db.get_import(import_id)["status"], "stopped")
        self.db.set_import(other, "declined", only_from=("waiting",))
        self.assertEqual(self.press("continue", import_id, self.interaction()), 1)
        self.assertEqual(self.db.get_import(import_id)["status"], "running")

    def test_every_button_is_found_again_after_a_restart(self):
        template = B.ImportButton.__discord_ui_compiled_template__
        for action in B.ImportButton.LABELS:
            self.assertIsNotNone(template.fullmatch(f"steam-import:{action}:12"), action)


class TheSavedList(ImportCase):
    def test_each_game_leaves_the_list_once_its_checked(self):
        import_id = self.start(appids=(1, 2, 3))
        saved = lambda: self.db.conn.execute("SELECT appids FROM steam_imports WHERE id = ?", (import_id,)).fetchone()[0]
        self.db.import_checked(import_id, 1, "rejected")
        self.db.import_checked(import_id, 2, "failed")
        self.assertEqual(json.loads(saved()), [2, 3])
        self.db.import_checked(import_id, 2, "known")
        self.db.import_checked(import_id, 3, "added")
        self.assertIsNone(saved())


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

    def test_no_achievements_at_all(self):
        # Everything that could earn one, all on imported games: a want, ratings, a refund, hours, ownership, play
        games = [self.db.get_by_key(GUILD_A, f"steam:{n}") for n in range(1, 13)]
        for uid in (ME, OTHER):
            self.db.set_owned(uid, set(range(1, 13)))
            self.db.set_playtime(uid, {n: (6000, 1) for n in range(1, 13)})
        for e in games:
            self.db.update(e["id"], price_cents=99_999)
            for uid in (ME, OTHER):
                self.db.add_interest(e["id"], uid)
                self.db.set_rating(e["id"], uid, None, 1)
                self.db.set_refund(e["id"], uid, None, True, 1)
                self.db.saw_game(e["id"], uid, 1)
                self.db.add_tracked_playtime(e["id"], uid, 6000, 1)
        self.assertEqual(achievements.values(self.db.conn, 99, GUILD_A), {})
        self.assertEqual(achievements.refund_counts(self.db.conn, GUILD_A), [])

    def test_a_posted_game_still_counts(self):
        posted = add_steam(self.db, GUILD_A, 500, added_by=ME, release_ts=int(time.time()) + 10 ** 7)
        self.db.add_interest(posted["id"], OTHER)
        mine = achievements.values(self.db.conn, 99, GUILD_A)[ME]
        self.assertEqual((mine["explorer"], mine["early_bird"], mine["trendsetter"]), (1, 1, 1))

    def test_only_a_deal_once_someone_wants_it(self):
        self.assertEqual(B.bot.deals(GUILD_A), ([], []))
        game = self.db.get_by_key(GUILD_A, "steam:1")
        self.db.add_interest(game["id"], OTHER)
        self.assertEqual([e["id"] for e in B.bot.deals(GUILD_A)[1]], [game["id"]])

    def test_playing_one_is_playing_not_wanting(self):
        imported, posted = self.db.get_by_key(GUILD_A, "steam:1"), add_steam(self.db, GUILD_A, 500, "Posted")
        member = SimpleNamespace(id=OTHER, display_name="user 2")
        for e in (imported, posted):
            B.bot.mark_entry_playing(member, e["id"], e["title"], 1)
        self.assertEqual(self.db.players(imported["id"]), [(OTHER, "user 2")])
        self.assertEqual(self.db.interested(imported["id"]), [])
        self.assertEqual(self.db.interested(posted["id"]), [(OTHER, "user 2")])  # as before

    def test_random_skips_them_until_someone_wants_one(self):
        add_steam(self.db, GUILD_A, 500, "Posted")
        shown = []

        class Picked:
            def __init__(self, owner, rows):
                shown.append(sorted(r["title"] for r in rows))

            async def send(self, interaction):
                pass
        interaction = SimpleNamespace(guild_id=GUILD_A, user=SimpleNamespace(id=ME))
        with patch.object(B, "RandomView", Picked):
            asyncio.run(B.random_game.callback(interaction))
            self.db.add_interest(self.db.get_by_key(GUILD_A, "steam:3")["id"], OTHER)
            asyncio.run(B.random_game.callback(interaction))
        self.assertEqual(shown, [["Posted"], ["Game 3", "Posted"]])

    def test_not_in_the_played_rule_post(self):
        self.db.update(self.db.get_by_key(GUILD_A, "steam:1")["id"], status="played")
        self.assertEqual(B.bot.played_rule_state(GUILD_A), ((0, 0), []))


if __name__ == "__main__":
    unittest.main()
