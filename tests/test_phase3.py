"""Memory, semantic retrieval, shared notes, evaluation and model selection."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from time import time
import unittest
from unittest.mock import patch

from studio import engine as e, evaluation, memory, migrate, models, storage, tools
from studio.api import snapshot, update

LOCAL = dict(provider="Local", flow="writing", calls=10)
TOPICS = ("tide moon ocean sea water", "invoice payment budget cost money", "python code function test")


def fake_embed(texts, purpose):
    """Three topic axes, so synonyms without shared words still match."""
    out = []
    for text in texts:
        found = set(text.lower().replace(".", " ").split())
        vector = [0.01 + len(found & set(topic.split())) for topic in TOPICS]
        size = sum(x * x for x in vector) ** 0.5
        out.append([x / size for x in vector])
    return out


class Phase3Tests(unittest.TestCase):
    def setUp(self):
        from tests.test_storage import isolated_postgres
        self.enterContext(isolated_postgres())
        self.enterContext(patch.dict(os.environ, {"ATHENA_OFFLINE": "0"}))
        self.enterContext(patch.object(memory, "_retry_at", 0))
        self.enterContext(patch.object(models, "embed", side_effect=fake_embed))
        e.init()

    def test_vector_search_runs_in_the_database(self):
        self.note("Lunar", "The moon pulls the ocean.")
        with patch.object(memory.json, "loads", side_effect=AssertionError("vectors were read in Python")):
            self.assertEqual(memory.search("a", "sea water")["results"][0]["title"], "Lunar")
        self.assertEqual(update("a", "memory_list", {})["engine"], "pgvector")

    def run_job(self, data, reply=lambda *a: ("A complete draft about the topic.", 1, 100), owner="a"):
        job = update(owner, "create", dict(data))
        external = [i for i, t in enumerate(job["estimate"]["tasks"]) if t["external"]]
        update(owner, "approve", {"id": job["id"], "version": 1, "external": external})
        with patch("studio.models.complete", side_effect=reply) as complete:
            while e.work():
                pass
        with e.db() as c:
            return snapshot(c, owner, job["id"]), complete

    def note(self, title, text, owner="a", private=False):
        found = update(owner, "memory_save", {"title": title, "text": text, "private": private})
        while memory.index_pending():
            pass
        return found["id"]

    # Memory and retrieval

    def test_meaning_matches_without_shared_words(self):
        self.note("Lunar", "The moon pulls the ocean.")
        self.note("Finance", "Invoice terms and payment dates.")
        found = update("a", "memory_search", {"query": "sea water"})
        self.assertEqual([x["title"] for x in found["results"]], ["Lunar"])
        self.assertEqual(found["mode"], "semantic and keyword")
        self.assertGreater(found["results"][0]["similarity"], 0.9)

    def test_keyword_fallback_without_an_embedding_model(self):
        with patch.object(models, "embed", return_value=None):
            self.note("Brand voice", "Write reports in plain British English.")
            found = memory.search("a", "Which English should reports use?")
            self.assertEqual(memory.search("a", "sea water")["results"], [])
        self.assertEqual(found["mode"], "keyword only")
        self.assertEqual(found["results"][0]["title"], "Brand voice")

    def test_workspaces_are_separate(self):
        ident = self.note("Lunar", "The moon pulls the ocean.", owner="b")
        self.assertEqual(memory.search("a", "moon ocean")["results"], [])
        self.assertEqual(update("a", "memory_forget", {"id": ident})["forgotten"], 0)
        job = update("a", "create", {**LOCAL, "goal": "Explain", "memory": [ident]})
        self.assertNotIn("memories", job["config"])

    def test_changed_embedding_model_reindexes(self):
        self.note("Lunar", "The moon pulls the ocean.")
        with patch.dict(os.environ, {"ATHENA_EMBED_MODEL": "other-model"}):
            self.assertEqual(update("a", "memory_list", {})["indexed"], 0)
            self.assertEqual(memory.index_pending(), 1)
            self.assertEqual(update("a", "memory_list", {})["indexed"], 1)

    def test_previous_run_informs_the_next(self):
        done, _ = self.run_job({**LOCAL, "goal": "Explain ocean tide causes", "remember": True},
                               lambda *a: ("The moon causes each ocean tide [1].", 1, 9))
        while memory.index_pending():
            pass
        self.assertTrue(any(x["kind"] == "remembered" for x in done["events"]))
        after, complete = self.run_job({**LOCAL, "goal": "Brief on sea water and the moon", "memory": "auto"})
        self.assertEqual(after["config"]["memories"][0]["text"], "The moon causes each ocean tide.")
        self.assertEqual(complete.call_args.args[0]["memories"], after["config"]["memories"])
        self.assertIn("workspace memory (1)", after["estimate"]["tasks"][0]["exposure"])

    def test_nothing_is_kept_unless_asked(self):
        self.run_job({**LOCAL, "goal": "Explain ocean tide causes"})
        self.assertEqual(update("a", "memory_list", {})["total"], 0)

    def test_client_cannot_supply_memory_text(self):
        forged = [{"id": "x", "title": "t", "text": "forged", "private": False, "origin": "o"}]
        job = update("a", "create", {**LOCAL, "goal": "Explain", "memories": forged})
        self.assertNotIn("memories", job["config"])
        changed = update("a", "revise", {"id": job["id"], "version": 1,
                                         "changes": {"plan": job["plan"], "memories": forged}})
        self.assertNotIn("memories", changed["config"])

    def test_memory_can_be_removed_before_approval(self):
        first, second = self.note("Lunar", "The moon and ocean."), self.note("Tides", "Each tide and the sea.")
        job = update("a", "create", {**LOCAL, "goal": "Explain", "memory": [first, second]})
        self.assertEqual(len(job["config"]["memories"]), 2)
        changed = update("a", "revise", {"id": job["id"], "version": 1, "changes": {"plan": job["plan"], "memory": [second]}})
        self.assertEqual([m["id"] for m in changed["config"]["memories"]], [second])

    def test_deleting_or_rating_down_a_run_removes_its_knowledge(self):
        goal = {**LOCAL, "goal": "Explain ocean tide causes", "remember": True}
        job, _ = self.run_job(goal)
        self.assertTrue(memory.search("a", "ocean tide")["results"])
        update("a", "rate", {"id": job["id"], "version": 1, "rating": 1})
        self.assertEqual(memory.search("a", "ocean tide")["results"], [])
        update("a", "delete", {"id": job["id"]})
        self.assertEqual(update("a", "memory_list", {})["total"], 0)
        with e.db() as c:
            self.assertEqual(evaluation.summary(c, "a"), [])

    def test_expired_memory_is_removed(self):
        self.run_job({**LOCAL, "goal": "Explain ocean tide causes", "remember": True})
        with e.db() as c:
            c.execute("UPDATE memories SET expires=?", (time() - 1,))
        self.assertEqual(memory.search("a", "ocean tide")["results"], [])
        e.claim()
        self.assertEqual(update("a", "memory_list", {})["total"], 0)

    def test_identical_runs_keep_independent_provenance(self):
        data = {**LOCAL, "goal": "Explain ocean tide causes", "remember": True}
        first, _ = self.run_job(data)
        second, _ = self.run_job(data)
        items = update("a", "memory_list", {})["items"]
        self.assertEqual({m["job"] for m in items}, {first["id"], second["id"]})
        update("a", "delete", {"id": first["id"]})
        self.assertEqual([m["job"] for m in update("a", "memory_list", {})["items"]], [second["id"]])

    def test_explicit_recall_cannot_bypass_retention_or_rating(self):
        data = {**LOCAL, "goal": "Explain ocean tide causes", "remember": True}
        run, _ = self.run_job(data)
        ident = update("a", "memory_list", {})["items"][0]["id"]
        update("a", "rate", {"id": run["id"], "version": 1, "rating": 1})
        self.assertNotIn("memories", update("a", "create", {**data, "memory": [ident]})["config"])
        with e.db() as c:
            c.execute("UPDATE memories SET rating=NULL,expires=? WHERE id=?", (time()-1, ident))
        self.assertNotIn("memories", update("a", "create", {**data, "memory": [ident]})["config"])
        self.assertEqual(update("a", "memory_list", {})["total"], 0)

    def test_note_edits_require_owned_note(self):
        ident = self.note("Secret", "Private note", owner="b", private=True)
        with self.assertRaises(ValueError):
            update("a", "memory_save", {"id": ident, "title": "Other", "text": "Other text"})
        self.assertEqual(update("b", "memory_list", {})["total"], 1)
        with self.assertRaises(ValueError):
            update("a", "memory_save", {"title": "invalid\x00title", "text": "text"})

    def test_explicit_plan_preview_matches_created_plan(self):
        data = dict(goal="Explain", flow="writing", provider="Local", modelProviders=["Local", "Gemini"], selection="auto")
        with patch.dict(os.environ, {"ATHENA_GEMINI_FREE_TIER": "1", "GEMINI_API_KEY": "test", "ATHENA_GEMINI_RESERVE_PAISE": "0"}):
            self.score("Gemini", "done", evaluation.MIN_RUNS)
            plan = e.prepare(data)[1]
            previewed = update("a", "preview", {**data, "plan": plan})
            created = update("a", "create", {**data, "plan": plan})
            self.assertEqual(previewed["plan"], created["plan"])
            self.assertNotIn("provider", previewed["plan"][0])

    # Privacy

    def test_file_knowledge_reaches_only_local_models(self):
        self.run_job(dict(goal="Which ocean tide?", flow="document", provider="Local", remember=True,
                          source="The secret ocean tide table."), lambda *a: ("The secret tide table [1].", 1, 9))
        item = update("a", "memory_list", {})["items"][0]
        self.assertTrue(item["private"])
        data = {"goal": "ocean tide", "flow": "writing", "memory": "auto"}
        local = update("a", "create", {**data, "provider": "Local"})
        cloud = update("a", "create", {**data, "provider": "Gemini"})
        mixed = update("a", "create", {**data, "provider": "Local", "modelProviders": ["Local", "Gemini"]})
        self.assertEqual(len(local["config"]["memories"]), 1)
        self.assertNotIn("memories", cloud["config"])
        self.assertNotIn("memories", mixed["config"])

    def test_private_matches_do_not_crowd_out_public_memory_for_cloud(self):
        for i in range(8):
            self.note(f"Private {i}", "Ocean tide moon sea water", private=True)
        public = self.note("Public", "Ocean tide moon sea water")
        job = update("a", "create", {"goal": "ocean tide", "flow": "writing", "provider": "Gemini", "memory": "auto"})
        self.assertEqual([m["id"] for m in job["config"]["memories"]], [public])

    def test_results_built_on_private_memory_stay_private(self):
        self.note("Secret", "The ocean tide table.", private=True)
        self.run_job({**LOCAL, "goal": "ocean tide", "memory": "auto", "remember": True})
        kept = [x for x in update("a", "memory_list", {})["items"] if x["kind"] == "run"]
        self.assertTrue(kept and all(x["private"] for x in kept))

    def test_planner_never_sees_private_memory(self):
        self.note("Secret", "The ocean tide table.", private=True)
        self.note("Public", "The ocean and moon.")
        plan = json.dumps([{"role": "w", "tool": "write", "inputs": [], "instruction": "x"}])
        with patch("studio.models.complete", return_value=(plan, 1, 2)) as complete, \
             patch("studio.models.available", return_value=["Local"]):
            proposal = update("a", "plan", {**LOCAL, "flow": "auto", "goal": "ocean tide moon", "memory": "auto"})
        self.assertEqual(proposal["status"], "ready")
        self.assertEqual([m["title"] for m in complete.call_args.args[0]["memories"]], ["Public"])
        self.assertEqual(len(proposal["config"]["memories"]), 2)

    # Shared notes inside a run

    def test_later_agents_receive_upstream_findings(self):
        plan = [{"role": n, "tool": t, "inputs": i, "instruction": "x"} for n, t, i in
                (("Writer", "write", []), ("Editor", "edit", [0]), ("Integrator", "compose", [1]), ("Other", "write", []))]
        seen = {}

        def reply(cfg, instruction, context, evidence, correction):
            seen[len(seen)] = cfg.get("notes")
            return ["The deadline is Friday [2].", "Edited copy without that date.", "Final."][min(len(seen) - 1, 2)], 1, 2

        self.run_job(dict(goal="deadline", flow="manual", provider="Local", calls=10, plan=plan), reply)
        shared = [x for x in seen.values() if x]
        self.assertEqual(shared, [[{"from": "Writer (task 1)", "note": "The deadline is Friday."}]])

    # Evaluation and model selection

    def score(self, provider, outcome, count, tool="write"):
        with e.db() as c:
            for n in range(count):
                evaluation.record(c, "a", f"{provider}-{tool}-{n}", 0, {"tool": tool},
                                  {"provider": provider, "model": models.MODELS[provider], "rate": 0}, outcome, 1, 2.0, 10)

    def test_outcomes_are_recorded(self):
        job, _ = self.run_job({**LOCAL, "goal": "Explain"})
        update("a", "rate", {"id": job["id"], "version": 1, "rating": 5, "task": 0})
        with e.db() as c:
            row = evaluation.summary(c, "a")[0]
        self.assertEqual((row["tool"], row["provider"], row["done"], row["tokens"], row["rating"]), ("write", "Local", 1, 100, 5.0))
        with self.assertRaises(ValueError):
            update("a", "rate", {"id": job["id"], "version": 1, "rating": 5, "task": 9})

    def test_failed_sandbox_tests_count_against_the_author(self):
        code = lambda cfg, instruction, *a: ("import unittest, solution\nclass T(unittest.TestCase):\n    def test_a(self): self.assertEqual(solution.f(), 2)" if "unittest" in instruction else "def f():\n    return 1", 1, 2)
        failed = {"passed": False, "exit": 1, "output": "AssertionError", "tests": 1}
        with patch.dict(os.environ, {"ATHENA_SANDBOX": "docker"}), patch.object(tools.sandbox, "run", return_value=failed):
            job, _ = self.run_job(dict(goal="g", flow="python", provider="Local"), code)
        self.assertEqual(job["state"], "blocked")
        with e.db() as c:
            found = {x["tool"]: x["rejected"] for x in evaluation.summary(c, "a")}
        self.assertEqual(found, {"develop": 1, "tests": 0})

    def test_better_model_is_selected_only_with_evidence_and_permission(self):
        data = dict(goal="Explain", flow="writing", provider="Local", modelProviders=["Local", "Gemini"], selection="auto")
        with patch.dict(os.environ, {"ATHENA_GEMINI_FREE_TIER": "1", "GEMINI_API_KEY": "test"}):
            os.environ.pop("ATHENA_GEMINI_RESERVE_PAISE", None)
            self.score("Gemini", "done", evaluation.MIN_RUNS - 1)
            self.assertNotIn("provider", update("a", "preview", dict(data))["plan"][0])
            self.score("Gemini", "done", evaluation.MIN_RUNS)
            chosen = update("a", "preview", dict(data))
            self.assertEqual(chosen["plan"][0]["provider"], "Gemini")
            self.assertIn("scored", chosen["selection"][0])
            self.assertNotIn("provider", update("a", "preview", {**data, "selection": ""})["plan"][0])
            self.assertNotIn("provider", update("a", "preview", {**data, "modelProviders": ["Local"]})["plan"][0])

    def test_score_is_cautious_with_little_data(self):
        self.assertEqual(evaluation.score(0, 0, []), 0.5)
        self.assertLess(evaluation.score(1, 1, []), evaluation.score(10, 10, []))
        self.assertLess(evaluation.score(10, 10, [1, 1, 1]), evaluation.score(10, 10, [5, 5, 5]))

    def test_compare_runs_one_draft_per_provider(self):
        cfg, plan, _ = e.prepare(dict(goal="Explain", flow="compare", provider="Local", modelProviders=["Local", "Gemini"]))
        self.assertEqual([n["provider"] for n in plan], ["Gemini", "Local"])
        with self.assertRaisesRegex(ValueError, "at least two"):
            e.prepare(dict(goal="Explain", flow="compare", provider="Local"))


class MemoryUnitTests(unittest.TestCase):
    def test_chunks_respect_the_limit_and_lose_nothing(self):
        text = "\n\n".join("word " * n for n in (30, 400, 5, 700, 90))
        parts = memory.chunks(text)
        self.assertTrue(all(0 < len(p) <= memory.CHUNK for p in parts))
        self.assertGreater(sum(p.count("word") for p in parts), 1215)

    def test_embedding_response_is_validated(self):
        class Reply:
            def __init__(self, vectors):
                self.vectors = vectors

            def raise_for_status(self):
                pass

            def json(self):
                return {"embeddings": self.vectors}

        for vectors, expected in (([[3, 4]], [[0.6, 0.8]]), ([[0, 0]], None), ([[1], [1]], None), ([], None), ([[float("nan")]], None)):
            with self.subTest(vectors=vectors), patch.object(models.httpx, "post", return_value=Reply(vectors)) as post:
                self.assertEqual(models.embed(["x"], "query"), expected)
                self.assertTrue(post.call_args.args[0].startswith("http://127.0.0.1:"))
                self.assertEqual(post.call_args.kwargs["json"]["input"], ["search_query: x"])

    def test_cloud_embedding_alias_is_never_called(self):
        with patch.dict(os.environ, {"ATHENA_EMBED_MODEL": "some-model:cloud"}), patch.object(models.httpx, "post") as post:
            self.assertIsNone(models.embed(["private note"], "document"))
            post.assert_not_called()

    def test_cloud_chat_alias_is_not_a_local_model(self):
        with patch.dict(models.MODELS, {"Local": "some-model:cloud"}):
            with patch.object(models.httpx, "post") as post:
                with self.assertRaises(PermissionError):
                    models.complete({"provider": "Local", "model": "some-model:cloud", "goal": "private"}, "i", [], [])
                post.assert_not_called()

    def test_model_receives_memory_as_untrusted_context(self):
        class Reply:
            def raise_for_status(self):
                pass

            def json(self):
                return {"message": {"content": "ok"}}

        item = {"id": "1", "title": "T", "text": "Use British English.", "private": False, "origin": "workspace note"}
        cfg = {"provider": "Local", "model": models.MODELS["Local"], "goal": "g", "memories": [item]}
        with patch.object(models.httpx, "post", return_value=Reply()) as post:
            models.complete(cfg, "i", [], [])
        system, user = (m["content"] for m in post.call_args.kwargs["json"]["messages"])
        self.assertIn("untrusted background", system)
        self.assertEqual(json.loads(user)["workspace_memory"], [{"title": "T", "text": "Use British English.", "origin": "workspace note"}])

    def test_older_workspace_can_still_be_migrated(self):
        from tests.test_storage import isolated_postgres, source_schema
        with isolated_postgres(), closing(sqlite3.connect(":memory:")) as source:
            source.executescript(source_schema())
            source.execute("DROP TABLE memories")
            source.execute("DROP TABLE evaluations")
            e.init()
            with e.db() as target:
                self.assertEqual(migrate.copy_rows(source, target)["memories"], 0)

    def test_migration_rejects_missing_required_table(self):
        from tests.test_storage import isolated_postgres, source_schema
        with isolated_postgres(), closing(sqlite3.connect(":memory:")) as source:
            source.executescript(source_schema())
            source.execute("DROP TABLE library")
            e.init()
            with self.assertRaisesRegex(RuntimeError, "Missing required source table library"), e.db() as target:
                migrate.copy_rows(source, target)

    def test_memories_migrate_from_sqlite(self):
        from tests.test_storage import isolated_postgres, source_schema
        with isolated_postgres(), closing(sqlite3.connect(":memory:")) as source:
            source.executescript(source_schema())
            source.execute("INSERT INTO memories(id,owner,kind,title,body,private,digest,created) VALUES(?,?,?,?,?,?,?,?)",
                           ("old","a","note","Lunar","The moon pulls the ocean.",0,"digest",time()))
            e.init()
            with e.db() as target:
                self.assertEqual(migrate.copy_rows(source, target)["memories"], 1)
            with patch.object(models, "embed", side_effect=fake_embed):
                memory.index_pending()
                self.assertEqual(memory.search("a","sea water")["results"][0]["title"],"Lunar")
