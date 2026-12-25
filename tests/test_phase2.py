"""Documents, research, repository analysis, sandbox, integrations and multi-step plans."""
from base64 import b64encode
from contextlib import contextmanager
from importlib.util import find_spec
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from studio import documents, engine as e, extensions, repository, research, sandbox, tools

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
S = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
R = 'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"'


def office(parts):
    stream = BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, body in parts.items():
            archive.writestr(name, body)
    return stream.getvalue()


def workbook(rows, second=False):
    sheets = '<sheet name="Sales" sheetId="1" r:id="a"/>' + ('<sheet name="Other" sheetId="2" r:id="b"/>' if second else "")
    return office({
        "xl/workbook.xml": f"<workbook {S} {R}><sheets>{sheets}</sheets></workbook>",
        "xl/_rels/workbook.xml.rels": '<Relationships><Relationship Id="a" Target="worksheets/sheet1.xml"/>'
                                      '<Relationship Id="b" Target="worksheets/sheet2.xml"/></Relationships>',
        "xl/styles.xml": f'<styleSheet {S}><cellXfs><xf numFmtId="0"/><xf numFmtId="14"/></cellXfs></styleSheet>',
        "xl/sharedStrings.xml": f"<sst {S}><si><t>Region</t></si><si><r><t>We</t></r><r><t>st</t></r></si></sst>",
        "xl/worksheets/sheet1.xml": f"<worksheet {S}><sheetData>{rows}</sheetData></worksheet>",
        "xl/worksheets/sheet2.xml": f'<worksheet {S}><sheetData><row><c t="inlineStr"><is><t>Second</t></is></c></row></sheetData></worksheet>',
    })


ROWS = ('<row r="1"><c r="A1" t="s"><v>0</v></c><c r="B1" t="inlineStr"><is><t>amt</t></is></c>'
        '<c r="C1" t="inlineStr"><is><t>Date</t></is></c></row>'
        '<row r="2"><c r="A2" t="s"><v>1</v></c><c r="B2"><v>0.30000000000000004</v></c><c r="C2" s="1"><v>46381</v></c></row>'
        '<row r="3"><c r="B3"><v>5</v></c></row>')


class DocumentTests(unittest.TestCase):
    def test_excel_to_csv(self):
        result = documents.extract("sales.xlsx", workbook(ROWS, second=True))
        self.assertEqual(result["text"], "Region,amt,Date\nWest,0.3,2026-12-25\n,5,\n")
        self.assertEqual(result["sheets"], ["Sales", "Other"])
        self.assertEqual(documents.extract("sales.xlsx", workbook(ROWS, True), "Other")["text"], "Second\n")

    def test_formula_without_value_is_refused(self):
        data = workbook('<row r="1"><c r="A1"><f>1+1</f></c></row>')
        with self.assertRaisesRegex(ValueError, "formula"):
            documents.extract("sales.xlsx", data)

    def test_word_paragraphs_and_tables(self):
        body = (f"<w:document {W}><w:body><w:p><w:r><w:t>TODO: Report</w:t></w:r></w:p>"
                "<w:tbl><w:tr><w:tc><w:p><w:r><w:t>Owner</w:t></w:r></w:p></w:tc>"
                "<w:tc><w:p><w:r><w:t>Mira</w:t></w:r></w:p></w:tc></w:tr></w:tbl></w:body></w:document>")
        self.assertEqual(documents.extract("a.docx", office({"word/document.xml": body}))["text"],
                         "TODO: Report\nOwner | Mira")

    def test_hostile_and_unsupported_files(self):
        bomb = office({"word/document.xml": '<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'})
        for name, data in (("a.docx", bomb), ("a.docx", b"not a zip"), ("a.exe", b"MZ"),
                           ("a.txt", b"\xff\xfe\xfa"), ("a.txt", b"  "), ("a.pdf", b"%PDF-broken")):
            with self.subTest(name=name, data=data[:12]), self.assertRaises(ValueError):
                documents.extract(name, data)

    @unittest.skipUnless(find_spec("pypdf"), "pypdf needed")
    def test_pdf_pages(self):
        from pypdf import PdfWriter
        from pypdf.generic import (DecodedStreamObject, DictionaryObject, NameObject)
        writer = PdfWriter()
        page = writer.add_blank_page(width=612, height=792)
        font = DictionaryObject({NameObject("/Type"): NameObject("/Font"),
                                 NameObject("/Subtype"): NameObject("/Type1"),
                                 NameObject("/BaseFont"): NameObject("/Helvetica")})
        page[NameObject("/Resources")] = DictionaryObject({
            NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
        content = DecodedStreamObject()
        content.set_data(b"BT /F1 12 Tf 72 720 Td (Revenue grew in March.) Tj ET")
        page[NameObject("/Contents")] = writer._add_object(content)
        stream = BytesIO()
        writer.write(stream)
        text = documents.extract("a.pdf", stream.getvalue())["text"]
        self.assertIn("--- page 1 ---\nRevenue grew in March.", text)


class ResearchTests(unittest.TestCase):
    def test_queries_are_interleaved_and_limited_per_site(self):
        links = {"one": ["https://a.example/1", "https://a.example/2", "https://a.example/3"],
                 "two": ["https://b.example/1", "https://a.example/1"]}
        with patch("core.web_sources.search_links", side_effect=lambda q: links[q]):
            found, failed = research.candidates(["one", "two"])
        self.assertEqual(found, ["https://a.example/1", "https://b.example/1", "https://a.example/2"])
        self.assertEqual(failed, 0)

    def test_unreadable_pages_are_reported(self):
        def read(url, **kwargs):
            if "bad" in url:
                raise ValueError("HTTP 500")
            return url, "Ocean tides follow the moon closely.", "text/plain"

        with patch("core.web_sources.read", side_effect=read):
            result = research.gather(["https://bad.example/", "https://ok.example/"], "tides", 2)
        self.assertEqual(result["sources"], ["https://ok.example/"])
        self.assertIn("1 page(s) could not be read", result["warnings"])

    def test_trimmed_evidence_keeps_every_source(self):
        items = [{"quote": str(i), "link": f"https://a.example/{i // 10}#L{i}"} for i in range(40)]
        kept = tools.spread(items, 8)
        self.assertEqual({x["link"].split("#")[0][-1] for x in kept}, set("0123"))
        self.assertEqual(len(kept), 8)

    def test_private_and_excess_urls(self):
        for value in ("http://a.example/", "https://localhost/", "\n".join(f"https://a.example/{i}" for i in range(9))):
            with self.subTest(value=value[:30]), self.assertRaises(ValueError):
                research.urls(value)


class RepositoryTests(unittest.TestCase):
    def test_analysis_is_pinned_and_skips_vendored_code(self):
        sha = "a" * 40
        tree = [{"type": "blob", "path": p, "size": 100} for p in
                ("README.md", "requirements.txt", "app/main.py", "tests/test_main.py", "node_modules/x/index.js")]

        def api(path, accept=None):
            if path.endswith("HEAD"):
                return sha.encode()
            if "/git/trees/" in path:
                return json.dumps({"tree": tree}).encode()
            if "/commits?" in path:
                raise ValueError("rate limited")
            return json.dumps({"private": False, "stargazers_count": 3}).encode()

        files = {"README.md": "# Demo\nA small service.", "requirements.txt": "fastapi>=0.1\n",
                 "app/main.py": "def main():\n    return 1\n", "tests/test_main.py": "def test_main():\n    pass\n"}
        with patch.object(repository, "_api", side_effect=api), \
             patch.object(repository, "_raw", side_effect=lambda r, s, p: files[p]):
            found = repository.analyse("https://github.com/o/r", "how does it start")
        self.assertEqual(found["files_read"], 4)
        self.assertIn("fastapi>=0.1", found["report"])
        self.assertEqual(found["warnings"], ["commit history unavailable"])
        self.assertTrue(all(sha[:12] in x["link"] or sha in x["link"] for x in found["evidence"]))
        self.assertFalse(any("node_modules/x" in x["quote"] for x in found["evidence"] if ": " in x["quote"][:30]))

    def test_private_repository_is_refused(self):
        with patch.object(repository, "_api", return_value=b'{"private": true}'), self.assertRaises(ValueError):
            repository.analyse("https://github.com/o/r", "review")


class FakeResponse:
    def __init__(self, body, content_type="application/json"):
        self.body, self.headers = body, {"content-type": content_type}

    def raise_for_status(self):
        pass

    def iter_bytes(self, size):
        yield from (self.body[i:i + 7] for i in range(0, len(self.body), 7))


class FakeClient:
    def __init__(self, response):
        self.response, self.headers = response, {}

    @contextmanager
    def stream(self, method, url, **kwargs):
        yield self.response


class IntegrationTests(unittest.TestCase):
    SPEC = {"url": "https://api.example/x", "readonly": True, "kind": "get", "description": "Weather.",
            "params": {"city": {"type": "string", "required": True}, "days": {"type": "integer"}}}

    def test_typed_arguments(self):
        self.assertEqual(extensions.arguments(self.SPEC, '{"city":"Pune","days":2}'), {"city": "Pune", "days": 2})
        for bad in ("Pune", "{}", '{"city":1}', '{"city":"x","days":true}', '{"city":"x","other":1}'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                extensions.arguments(self.SPEC, bad)

    def test_event_stream_reply(self):
        body = (b'event: message\r\ndata: {"jsonrpc":"2.0","method":"notifications/progress"}\r\n\r\n'
                b'data: {"jsonrpc":"2.0","id":2,"result":{"ok":1}}\r\n\r\n')
        client = FakeClient(FakeResponse(body, "text/event-stream"))
        reply = extensions.request(client, "POST", self.SPEC, json={"id": 2})
        self.assertEqual(reply["result"], {"ok": 1})

    def test_definitions_must_be_read_only(self):
        for change in ({"readonly": False}, {"url": "http://api.example"}, {"input": "q"}, {"kind": "delete"}):
            entry = json.dumps({"ext_w": {**self.SPEC, **change}})
            with self.subTest(change=change), patch.dict(os.environ, {"ATHENA_READ_TOOLS": entry}), \
                 self.assertRaises(ValueError):
                extensions.registry()

    def test_discovery_offers_only_read_only_tools(self):
        schema = {"properties": {"q": {"type": "string"}}, "required": ["q"]}
        found, skipped = extensions.suggest("https://mcp.example/", [
            {"name": "search-docs", "inputSchema": schema, "annotations": {"readOnlyHint": True}},
            {"name": "delete", "inputSchema": schema}])
        self.assertEqual(list(found), ["ext_search_docs"])
        self.assertEqual([name for name, _ in skipped], ["delete"])


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        env = patch.dict(os.environ, {"ATHENA_DATABASE_URL": "", "ATHENA_OFFLINE": "0"})
        env.start()
        self.addCleanup(env.stop)
        database = patch.object(e, "DB", Path(temporary.name) / "s.sqlite3")
        database.start()
        self.addCleanup(database.stop)
        e.init()

    def run_job(self, data, reply):
        cfg, plan, text = e.prepare(data)
        with e.db() as c:
            job = e.create(c, "a", cfg, plan, text)
            external = [i for i, t in enumerate(e.preview(cfg, plan)["tasks"]) if t["external"]]
            e.control(c, "a", job, "approve", {"version": 1, "external": external})
        with patch("studio.models.complete", side_effect=reply):
            while e.work():
                pass
        with e.db() as c:
            row = e.get(c, "a", job)
            tasks = [dict(t) for t in c.execute("SELECT * FROM tasks WHERE job=? ORDER BY idx", (job,))]
        return row, tasks

    def test_authenticated_extract_endpoint_does_not_create_run(self):
        from fastapi.testclient import TestClient
        from studio.local import app
        payload = {"name": "sales.xlsx", "content": b64encode(workbook(ROWS, True)).decode(), "sheet": "Other"}
        with TestClient(app, headers={"X-Athena-Request": "1"}) as client:
            self.assertEqual(client.post("/studio-api/extract", json=payload).status_code, 401)
            client.post("/studio-api/auth/register", json={"email": "phase2@example.org",
                        "password": "phase two test password"}).raise_for_status()
            response = client.post("/studio-api/extract", json=payload)
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["text"], "Second\n")
            self.assertEqual(client.post("/studio-api/extract", json={**payload, "content": "!!!"}).status_code, 422)
            self.assertEqual(client.get("/studio-api/home").json()["runs"], [])

    def test_settings_change_preserves_actionable_task_error(self):
        from studio.api import snapshot

        name = "ext_q"
        original = IntegrationTests.SPEC
        changed = {**original, "url": "https://other.example/x"}
        plan = [{"role": "Researcher", "tool": name, "inputs": [],
                 "instruction": '{"city":"Pune"}'}]
        for reload_catalog, message in (
            (False, "Integration settings changed after approval. Create a new plan."),
            (True, "Integration settings changed or were not locked. Create a new plan."),
        ):
            with self.subTest(reload_catalog=reload_catalog), \
                 patch.dict(tools.PLUGINS, {name: original}), \
                 patch.dict(tools.TOOLS, {name: (name, [], "evidence", "Read weather.")}), \
                 patch.object(tools, "NETWORK", tools.NETWORK | {name}):
                cfg, nodes, source = e.prepare(dict(goal="Weather", flow="manual",
                                                   provider="Local", plan=plan))
                with e.db() as c:
                    job = e.create(c, "a", cfg, nodes, source)
                    e.control(c, "a", job, "approve", {"version": 1, "external": [0]})
                if reload_catalog:
                    tools.PLUGINS[name] = changed
                with patch.object(extensions, "registry", return_value={name: changed}), \
                     patch.object(extensions, "_client") as client:
                    self.assertTrue(e.work())
                    self.assertFalse(e.work())
                    client.assert_not_called()
                with e.db() as c:
                    saved = snapshot(c, "a", job)
                self.assertEqual(saved["state"], "blocked")
                self.assertEqual(saved["tasks"][0]["state"], "failed")
                self.assertEqual(saved["tasks"][0]["attempt"], 1)
                self.assertEqual(saved["tasks"][0]["error"], message)
                self.assertTrue(any(event["kind"] == "failed" and event["info"] == message
                                    for event in saved["events"]))

    def test_document_questions_stay_local(self):
        def reply(cfg, instruction, context, evidence, correction):
            self.assertEqual(cfg["provider"], "Local")
            self.assertTrue(evidence)
            return "Revenue grew [1].", 1, 2

        row, tasks = self.run_job(dict(goal="What grew?", flow="document", provider="Gemini",
                                       source="Revenue grew in March by ten percent."), reply)
        self.assertEqual(row["state"], "finished")
        self.assertIn("Whole document", json.loads(tasks[0]["result"])["check"])

    def test_document_cannot_reach_network_tools(self):
        plan = [{"role": "a", "tool": "digest", "inputs": [], "instruction": "x"},
                {"role": "b", "tool": "compose", "inputs": [0], "instruction": "x", "provider": "Gemini"}]
        with self.assertRaisesRegex(ValueError, "Local model"):
            e.prepare(dict(goal="g", flow="manual", plan=plan, source="private", modelProviders=["Gemini", "Local"]))

    def test_sandbox_tools_need_opt_in(self):
        with patch.dict(os.environ, {"ATHENA_SANDBOX": ""}):
            self.assertNotIn("run", e.allowed())
            self.assertEqual(tools.build("python", "g", False)[-1]["tool"], "package")
            with self.assertRaises(sandbox.SandboxUnavailable):
                sandbox.run({"solution.py": ""}, "script")
        with patch.dict(os.environ, {"ATHENA_SANDBOX": "docker"}):
            self.assertIn("run", e.allowed())
            self.assertEqual(tools.build("python", "g", False)[-1]["tool"], "run")

    def test_failing_tests_block_the_run_without_retry(self):
        def reply(cfg, instruction, context, evidence, correction):
            if "unittest" in instruction:
                return "def test_a():\n    pass", 1, 2
            return "def f():\n    return 1", 1, 2

        failed = {"passed": False, "exit": 1, "output": "AssertionError: 1 != 2", "tests": 1}
        with patch.dict(os.environ, {"ATHENA_SANDBOX": "docker"}), patch.object(sandbox, "run", return_value=failed):
            row, tasks = self.run_job(dict(goal="g", flow="python", provider="Local"), reply)
        self.assertEqual(row["state"], "blocked")
        self.assertEqual((tasks[-1]["attempt"], tasks[-1]["state"]), (1, "failed"))
        self.assertIn("AssertionError", tasks[-1]["error"])

    def test_multi_step_research_plan(self):
        plan = [{"role": "r", "tool": "search", "inputs": [], "instruction": "tides\nmoon"},
                {"role": "p", "tool": "page", "inputs": [], "instruction": "https://a.example/"},
                {"role": "s", "tool": "synthesize", "inputs": [0], "instruction": "x"},
                {"role": "t", "tool": "synthesize", "inputs": [1], "instruction": "x"},
                {"role": "c", "tool": "compose", "inputs": [2, 3], "instruction": "x"}]
        found = {"evidence": [{"quote": "Tides follow the moon.", "link": "https://a.example/"}],
                 "sources": ["https://a.example/"], "warnings": []}
        with patch.object(research, "search", return_value=found), patch.object(research, "read_pages", return_value=found):
            row, tasks = self.run_job(dict(goal="Explain tides", flow="manual", plan=plan, provider="Local"),
                                      lambda *args: ("Tides follow the moon [1].", 1, 2))
        self.assertEqual(row["state"], "finished")
        self.assertEqual({t["state"] for t in tasks}, {"done"})


@unittest.skipUnless(os.getenv("ATHENA_SANDBOX_TEST_IMAGE") and shutil.which("docker"), "set ATHENA_SANDBOX_TEST_IMAGE")
class LiveSandboxTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"ATHENA_SANDBOX": "docker", "ATHENA_SANDBOX_SECONDS": "10",
                                      "ATHENA_SANDBOX_IMAGE": os.getenv("ATHENA_SANDBOX_TEST_IMAGE")})
        env.start()
        self.addCleanup(env.stop)

    def test_isolation_and_limits(self):
        test = "import unittest,solution\nclass T(unittest.TestCase):\n def test_a(self): self.assertEqual(solution.f(),2)\n"
        self.assertTrue(sandbox.run({"solution.py": "def f(): return 2", "test_solution.py": test}, "tests")["passed"])
        self.assertFalse(sandbox.run({"solution.py": "def f(): return 3", "test_solution.py": test}, "tests")["passed"])
        for code in ("import socket; socket.create_connection(('1.1.1.1', 443), 3)", "open('/etc/x', 'w')",
                     "while True: pass", "while True: print('x' * 1000)", "bytearray(10 ** 9)"):
            with self.subTest(code=code):
                self.assertFalse(sandbox.run({"solution.py": code}, "script")["passed"])

class HardeningTests(unittest.TestCase):
    def test_text_nul_rejected_not_silently_removed(self):
        with self.assertRaisesRegex(ValueError, "NUL"):
            documents.extract("report.csv", b"City,Amount\nPune,1\x002\n")

    def test_utf16_xml_document_type_rejected(self):
        xml = ('<?xml version="1.0" encoding="UTF-16"?>'
               '<!DOCTYPE w:document [<!ENTITY a "expanded">]>'
               f'<w:document {W}><w:body><w:p><w:r><w:t>&a;</w:t></w:r></w:p></w:body></w:document>')
        with self.assertRaisesRegex(ValueError, "document type"):
            documents.extract("a.docx", office({"word/document.xml": xml.encode("utf-16")}))

    def test_shared_strings_cannot_expand_past_text_limit(self):
        rows = '<row><c r="A1" t="s"><v>1</v></c><c r="B1" t="s"><v>1</v></c></row>'
        with patch.object(documents, "MAX_TEXT", 6), self.assertRaisesRegex(ValueError, "exceeds"):
            documents.extract("a.xlsx", workbook(rows))

    def test_nonfinite_integration_number_rejected(self):
        spec = {"params": {"value": {"type": "number", "required": True}}}
        for value in ("NaN", "Infinity", "1e999"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                extensions.arguments(spec, '{"value":'+value+'}')

    def test_sandbox_refuses_arbitrary_filenames_and_modes(self):
        with patch.dict(os.environ, {"ATHENA_SANDBOX": "docker"}):
            for files, mode in (({"../solution.py": ""}, "script"),
                                ({"solution.py": ""}, "unknown"),
                                ({"solution.py": ""}, "tests")):
                with self.subTest(mode=mode, files=files), self.assertRaises(ValueError):
                    sandbox.run(files, mode)

    def test_integration_destination_change_blocks_before_network(self):
        spec = IntegrationTests.SPEC
        changed = {**spec, "url": "https://other.example/x"}
        with patch.object(extensions, "registry", return_value={"ext_q": changed}), \
             patch.object(extensions, "_client") as client:
            with self.assertRaisesRegex(extensions.SettingsChanged, "changed after approval"):
                extensions.invoke("ext_q", '{"city":"Pune"}', extensions.fingerprint(spec))
            client.assert_not_called()

    def test_post_requires_explicit_operator_opt_in(self):
        spec = {**IntegrationTests.SPEC, "kind": "post"}
        with patch.dict(os.environ, {"ATHENA_READ_TOOLS": json.dumps({"ext_q": spec}),
                                    "ATHENA_ALLOW_READ_POST": ""}):
            with self.assertRaisesRegex(ValueError, "ATHENA_ALLOW_READ_POST"):
                extensions.registry()
        with patch.dict(os.environ, {"ATHENA_READ_TOOLS": json.dumps({"ext_q": spec}),
                                    "ATHENA_ALLOW_READ_POST": "1"}):
            self.assertIn("ext_q", extensions.registry())


if os.getenv("ATHENA_TEST_DATABASE_URL"):
    from tests.test_storage import isolated_postgres

    class PostgresPhase2WorkflowTests(WorkflowTests):
        def setUp(self):
            self.enterContext(patch.dict(os.environ, {"ATHENA_OFFLINE": "0"}))
            self.enterContext(isolated_postgres(os.environ["ATHENA_TEST_DATABASE_URL"]))
            e.init()
