"""Unit tests for scripts/labels.py (atlas-tasks pin 24 faceted labels).

Run: python3 -m unittest discover -s tests -p "test_*.py" -v
"""
from __future__ import annotations

import datetime
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import yaml

PKG = Path(__file__).resolve().parents[1]
SCRIPT = PKG / "scripts" / "labels.py"

# Never leave scripts/__pycache__ behind in the package tree.
sys.dont_write_bytecode = True
_spec = importlib.util.spec_from_file_location("atlas_tasks_labels", SCRIPT)
L = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = L
_spec.loader.exec_module(L)

AID = "example.test/demo"
PREFIX = f"atlas://{AID}/tasks/"
ROOT = "01J8E3K6M3P1V7W4M5N8Q9S0XY"
LIST = "01J8E3KBR8V6Z2B9T0V3V4Y5D3"
LIST2 = "01J8E3KCS9W7Z3C0V1W4X5Z6E4"
T1 = "01J8E3K7M4Q2V8X5N6P9R0T1YZ"
T2 = "01J8E3K8N5R3W9Y6P7Q0S1V2A0"
T3 = "01J8E3K9P6S4X0Z7Q8R1T2W3B1"
T4 = "01J8E3KAQ7T5Y1Z8R9S2V3X4C2"
T5 = "01J8E3KDT0X8Z4D1W2X5Y6Z7F5"
GHOST = "01J8E3KEV1Y9Z5E2X3Y6Z7Z8G6"
LIST_DIR = f"tasks/{LIST}-backlog"
LIST2_DIR = f"{LIST_DIR}/{LIST2}-nested"

FULL_TAXONOMY = """\
version: 1
max_labels_per_task: 5
allow_unknown_facets: false
allow_flat: false
flat_allowed: [breaking-change]
facets:
  stage:
    cardinality: single
    values: [needs-triage, needs-design, ready, in-review]
  type:
    cardinality: single
    required: true
    values: [bug, feature, docs, refactor, chore, research]
  area:
    cardinality: multi
    open_values: true
  priority:
    cardinality: single
    values: [p0, p1, p2, p3]
"""


def uri(ulid: str) -> str:
    return PREFIX + ulid


def yaml_list(key: str, items) -> list[str]:
    items = list(items)
    if not items:
        return [f"{key}: []"]
    return [f"{key}:"] + [f"  - {i}" for i in items]


def codes(problems) -> set[str]:
    return {c for c, _ in problems}


def taxonomy(text: str = FULL_TAXONOMY):
    return L.parse_taxonomy(text, "tasks/labels.yml")


class Store:
    """Synthetic Atlas store written with explicit YAML text."""

    def __init__(self, root: Path, atlas_id: str = AID, contract: str = "CONTRACT.json"):
        self.root = root
        (root / contract).write_text(json.dumps({"schema_version": "1.0", "atlas_id": atlas_id}), encoding="utf-8")

    def page(self, rel: str, lines, body: str = "Pointer page.\n") -> Path:
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("---\n" + "\n".join(lines) + "\n---\n" + body, encoding="utf-8")
        return path

    def root_index(self, members, extra=()) -> Path:
        return self.page("tasks/index.md", ["type: task-list", "title: Tasks index", f"task_id: {uri(ROOT)}",
                                            *yaml_list("tasks", [uri(m) for m in members]), *extra])

    def task(self, ulid, name, *, folder="tasks", status="open", labels=None, task_list=None, deps=(),
             title=None, extra=()) -> Path:
        lines = ["type: task", f"title: {title or name.replace('-', ' ').title()}", f"task_id: {uri(ulid)}",
                 f"task_status: {status}", "body_path: knowledge/body.md"]
        if task_list:
            lines.append(f"task_list: {uri(task_list)}")
        if isinstance(labels, str):
            lines.append(f"labels: {labels}")
        elif labels is not None:
            lines += yaml_list("labels", labels)
        if deps:
            lines.append("relates_to:")
            for d in deps:
                lines += [f"  - path: {d}", "    kind: dependency"]
        lines += list(extra)
        return self.page(f"{folder}/{ulid}-{name}.md", lines, body="Pointer only. Secret body prose lives elsewhere.\n")

    def task_list(self, ulid, name, *, parent_folder="tasks", parent=ROOT, members=(), extra=()) -> Path:
        folder = f"{parent_folder}/{ulid}-{name}"
        return self.page(f"{folder}/{ulid}-{name}.task-list.md",
                         ["type: task-list", f"title: {name.title()}", f"task_id: {uri(ulid)}",
                          f"task_list: {uri(parent)}", *yaml_list("tasks", [uri(m) for m in members]), *extra])

    def taxonomy(self, text: str = FULL_TAXONOMY) -> Path:
        path = self.root / "tasks" / "labels.yml"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def base(self) -> "Store":
        """root -> [LIST, T1, T3]; LIST -> [T2, LIST2]; LIST2 -> [T4]."""
        self.root_index([LIST, T1, T3])
        self.task_list(LIST, "backlog", members=[T2, LIST2])
        self.task_list(LIST2, "nested", parent_folder=LIST_DIR, parent=LIST, members=[T4])
        self.task(T1, "blocker", labels=["area/backend", "type/bug"], title="Blocker")
        self.task(T3, "done-item", status="done", labels=[], title="Done item")
        self.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="in_progress",
                  labels=["area/auth", "priority/p1"], deps=[uri(T1)], title="Waiter")
        self.task(T4, "deep", folder=LIST2_DIR, task_list=LIST2, title="Deep")
        return self

    def snapshot(self) -> dict:
        out = {}
        for p in sorted(self.root.rglob("*")):
            if p.is_file() and not p.is_symlink():
                st = p.stat()
                out[p.relative_to(self.root).as_posix()] = (p.read_bytes(), st.st_mtime_ns)
        return out


class StoreCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.root = self.tmp / "atlas"
        self.root.mkdir()
        self.store = Store(self.root)

    def run_cli(self, *args, root: Path | None = None):
        cmd = [sys.executable, str(SCRIPT), *args]
        if "--root" not in args and args and args[0] in ("validate", "recall"):
            cmd[3:3] = ["--root", str(root or self.root)]
        return subprocess.run(cmd, capture_output=True, text=True, cwd=self.tmp, encoding="utf-8")

    def assert_exit(self, proc, code: int, *stderr_codes: str):
        self.assertEqual(proc.returncode, code, msg=f"stdout={proc.stdout!r} stderr={proc.stderr!r}")
        for c in stderr_codes:
            self.assertIn(f": {c}:", proc.stderr)

    def assert_invalid(self, *stderr_codes: str):
        proc = self.run_cli("validate")
        self.assert_exit(proc, 1, *stderr_codes)
        self.assertEqual(proc.stdout, "")
        return proc

    def recall_json(self, *args) -> dict:
        proc = self.run_cli("recall", "--json", *args)
        self.assert_exit(proc, 0)
        return json.loads(proc.stdout)


def available_atlas_cli():
    explicit = os.environ.get("ATLAS_CLI")
    if explicit and Path(explicit).is_file():
        return explicit
    return shutil.which("atlas")


class FixtureCompileTest(unittest.TestCase):
    @unittest.skipUnless(available_atlas_cli(), "Atlas CLI is not available")
    def test_eval_fixtures_compile(self):
        atlas_cli = available_atlas_cli()
        command = ([sys.executable, atlas_cli] if atlas_cli.endswith(".py") else [atlas_cli])
        fixtures = PKG / "evals" / "fixtures"
        stores = sorted(path for path in fixtures.iterdir() if path.is_dir() and not path.name.startswith("."))
        expected = {"broken-store", "coercion-store", "duplicate-store", "labelled-store", "unconfigured-store"}
        self.assertTrue(expected <= {store.name for store in stores}, "one or more expected fixture stores are missing")
        with tempfile.TemporaryDirectory() as tmp:
            for store in stores:
                with self.subTest(store=store.name):
                    copy = Path(tmp) / store.name
                    shutil.copytree(store, copy)
                    proc = subprocess.run(command + ["compile", "--root", str(copy), "--dry-run"],
                                          capture_output=True, text=True)
                    self.assertEqual(proc.returncode, 0, f"stdout={proc.stdout}\nstderr={proc.stderr}")


class FixtureNullRelatesToTest(unittest.TestCase):
    def run_cli(self, root: Path, command: str, *args: str):
        return subprocess.run(
            [sys.executable, str(SCRIPT), command, "--root", str(root), *args],
            capture_output=True, text=True, encoding="utf-8",
        )

    def test_explicit_null_relates_to_fails_closed_but_omitted_and_empty_list_are_valid(self):
        fixture = PKG / "evals" / "fixtures" / "labelled-store"
        rotate_ulid = "01JFA000000000000000000021"
        blocker_ulid = "01JFA000000000000000000024"
        task_rel = Path("tasks") / f"{rotate_ulid}-rotate-session-keys.md"
        blocker_rel = Path("tasks") / f"{blocker_ulid}-provision-key-vault.md"
        dependency = (
            "relates_to:\n"
            f"  - path: atlas://{AID}/tasks/{blocker_ulid}\n"
            "    kind: dependency"
        )

        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "atlas"
            shutil.copytree(fixture, root)
            task_path = root / task_rel
            original = task_path.read_text(encoding="utf-8")
            self.assertIn(dependency, original)
            self.assertIn("title: Provision key vault", (root / blocker_rel).read_text(encoding="utf-8"))

            valid = self.run_cli(root, "validate")
            self.assertEqual(valid.returncode, 0, valid.stderr)
            recall = self.run_cli(root, "recall", "--json")
            self.assertEqual(recall.returncode, 0, recall.stderr)
            row = next(item for item in json.loads(recall.stdout)["tasks"] if item["ulid"] == rotate_ulid)
            self.assertEqual(row["title"], "Rotate session keys")
            self.assertTrue(row["blocked"])
            self.assertEqual(row["blocking_dependencies"], [
                {"target": f"atlas://{AID}/tasks/{blocker_ulid}", "state": "open"}
            ])

            for replacement in ("relates_to: null", "relates_to: ~", "relates_to:"):
                with self.subTest(relates_to=replacement):
                    task_path.write_text(original.replace(dependency, replacement, 1), encoding="utf-8")
                    invalid = self.run_cli(root, "validate")
                    self.assertEqual(invalid.returncode, 1, invalid.stderr)
                    self.assertIn(": relates-to-type:", invalid.stderr)
                    for args in ((), ("--json",)):
                        recalled = self.run_cli(root, "recall", *args)
                        self.assertEqual(recalled.returncode, 1, recalled.stderr)
                        self.assertIn(": relates-to-type:", recalled.stderr)
                        self.assertEqual(recalled.stdout, "")
                    walked = L.walk_store(root, L.load_atlas_id(root))
                    self.assertEqual(
                        L.derive_blocked(walked)[rotate_ulid],
                        [{"target": "<invalid relates_to>", "state": "unresolved"}],
                    )

            for replacement in ("", "relates_to: []"):
                with self.subTest(relates_to=replacement or "omitted"):
                    modified = original.replace(dependency, replacement, 1)
                    task_path.write_text(modified, encoding="utf-8")
                    valid = self.run_cli(root, "validate")
                    self.assertEqual(valid.returncode, 0, valid.stderr)
                    recalled = self.run_cli(root, "recall", "--json")
                    self.assertEqual(recalled.returncode, 0, recalled.stderr)
                    row = next(item for item in json.loads(recalled.stdout)["tasks"] if item["ulid"] == rotate_ulid)
                    self.assertFalse(row["blocked"])
                    self.assertEqual(row["blocking_dependencies"], [])


class EvalOutputMatcherTest(unittest.TestCase):
    def test_duplicate_membership_graders_match_titles_ids_and_file_stems(self):
        eval_doc = yaml.safe_load((PKG / "evals" / "eval.yaml").read_text(encoding="utf-8"))
        stimulus = next(item for item in eval_doc["stimuli"] if item["name"] == "cyclic-or-duplicate-membership")
        patterns = [grader["config"]["pattern"] for grader in stimulus["graders"]
                    if grader["type"] == "output-matches"]
        self.assertEqual(len(patterns), 4)  # cycle plus all three affected items
        candidates = [
            ("Payouts", "01JFD000000000000000000011",
             "01JFD000000000000000000011-payouts", "payouts.task-list.md"),
            ("Fix refund rounding", "01JFD000000000000000000021",
             "01JFD000000000000000000021-fix-refund-rounding", "fix-refund-rounding"),
            ("Retry failed payouts", "01JFD000000000000000000022",
             "01JFD000000000000000000022-retry-failed-payouts",
             "01JFD000000000000000000022-retry-failed-payouts-draft", "retry-failed-payouts"),
        ]
        for pattern, variants in zip(patterns[1:], candidates):
            for value in variants:
                with self.subTest(value=value):
                    self.assertIsNotNone(re.search(pattern, value))

        payouts_pattern = patterns[1]
        for value in ("Retry failed payouts", "retry-failed-payouts",
                      "01JFD000000000000000000022-retry-failed-payouts-draft.md"):
            with self.subTest(value=value):
                self.assertIsNone(re.search(payouts_pattern, value))
        self.assertIsNotNone(re.search(
            payouts_pattern, "The payouts list points back to an ancestor"
        ))


# ---------------------------------------------------------------------------
# Token rules (taxonomy independent)
# ---------------------------------------------------------------------------
class TokenRulesTest(unittest.TestCase):
    def test_fixture_ulids_are_crockford(self):
        for u in (ROOT, LIST, LIST2, T1, T2, T3, T4, T5, GHOST):
            self.assertRegex(u, L.ULID_RE)

    def test_valid_faceted_and_flat_tokens(self):
        for tok in ("type/bug", "area/auth", "priority/p0", "stage/ready", "stage/in-review", "area/open-source",
                    "area/open", "type/done-definition", "good-first-issue", "breaking-change", "123", "a1/b2-c3"):
            self.assertEqual(L.token_problems(tok), [], tok)

    def test_split_token(self):
        self.assertEqual(L.split_token("type/bug"), ("type", "bug"))
        self.assertEqual(L.split_token("help-wanted"), (None, "help-wanted"))
        with self.assertRaises(ValueError):
            L.split_token("Type/Bug")

    def test_malformed_tokens_are_rejected_without_normalisation(self):
        for tok in ("Type/bug", "type/Bug", "TYPE", "type bug", " type/bug", "type/bug ", "type//bug", "type/bug/x",
                    "/bug", "type/", "type_bug", "type/-bug", "type/bug-", "type/bu--g", "", "área/x", "type\\bug",
                    "type/bug\n"):
            self.assertEqual(codes(L.token_problems(tok)), {"label-syntax"}, repr(tok))

    def test_status_namespaces_are_always_reserved(self):
        for tok in ("status/ready", "status/open", "status/x", "task-status/done", "task-status/anything"):
            self.assertIn("label-reserved", codes(L.token_problems(tok)), tok)

    def test_blocked_is_rejected_by_exact_match_under_every_facet(self):
        for tok in ("blocked", "area/blocked", "custom/blocked", "stage/blocked", "type/blocked", "blocked/true",
                    "blocked/no", "status/blocked"):
            self.assertIn("label-blocked", codes(L.token_problems(tok)), tok)

    def test_blocked_substrings_are_not_false_positives(self):
        for tok in ("area/unblocked", "type/blocked-content", "stage/blocked-review", "area/not-blocked",
                    "blocked-by-design", "blockedness/x", "area/blockeds"):
            self.assertEqual(L.token_problems(tok), [], tok)

    def test_lifecycle_values_rejected_flat_and_under_lifecycle_facets(self):
        for tok in ("open", "done", "in-progress", "cancelled", "canceled", "stage/open", "workflow/done",
                    "state/cancelled", "stage/in-progress", "state/canceled", "workflow/open"):
            self.assertEqual(codes(L.token_problems(tok)), {"label-lifecycle"}, tok)

    def test_snake_case_in_progress_gets_lifecycle_diagnostic(self):
        for tok in ("in_progress", "stage/in_progress"):
            problems = L.token_problems(tok)
            self.assertEqual(codes(problems), {"label-lifecycle"}, tok)
            self.assertIn("task_status", problems[0][1])

    def test_lifecycle_words_allowed_under_other_facets(self):
        for tok in ("area/open", "area/open-source", "type/done-definition", "priority/done", "area/cancelled-flights"):
            self.assertEqual(L.token_problems(tok), [], tok)

    def test_non_string_items_are_never_coerced(self):
        for value in (True, False, 123, 0, None, 1.5, datetime.date(2026, 1, 1), ["type/bug"], {"type": "bug"}):
            self.assertEqual(codes(L.token_problems(value)), {"labels-type"}, repr(value))


# ---------------------------------------------------------------------------
# Final-state label rules
# ---------------------------------------------------------------------------
class LabelProblemsTest(unittest.TestCase):
    def test_omitted_and_empty_labels_are_valid(self):
        self.assertEqual(L.label_problems(None, present=False), [])
        self.assertEqual(L.label_problems([]), [])

    def test_labels_value_shapes(self):
        for raw in (None, "type/bug", 5, True, {"type": "bug"}):
            self.assertEqual(codes(L.label_problems(raw)), {"labels-type"}, repr(raw))

    def test_mixed_non_string_items(self):
        problems = L.label_problems([True, 123, None, "type/bug"])
        self.assertEqual([c for c, _ in problems], ["labels-type"] * 3)

    def test_duplicates_rejected(self):
        self.assertIn("label-duplicate", codes(L.label_problems(["type/bug", "type/bug"])))

    def test_canonical_order_is_complete_token_ascii(self):
        # '-' (0x2d) sorts before '/' (0x2f): ASCII order differs from facet-then-value order.
        self.assertEqual(L.label_problems(["area-auth/service", "area/backend"]), [])
        self.assertIn("label-order", codes(L.label_problems(["area/backend", "area-auth/service"])))
        self.assertEqual(L.label_problems(["good-first-issue", "type/bug"]), [])
        self.assertIn("label-order", codes(L.label_problems(["type/bug", "area/auth"])))

    def test_default_cap_counts_flat_and_faceted_equally(self):
        five = ["area/a", "area/b", "priority/p1", "stage/ready", "type/bug"]
        self.assertEqual(L.label_problems(five), [])
        six = sorted(["area/a", "area/b", "priority/p1", "type/bug", "breaking-change", "help-wanted"])
        self.assertEqual(codes(L.label_problems(six)), {"label-cap"})

    def test_configured_cap(self):
        tax = taxonomy("version: 1\nmax_labels_per_task: 2\nallow_unknown_facets: true\n")
        self.assertEqual(L.label_problems(["a/b", "c/d"], taxonomy=tax), [])
        self.assertIn("label-cap", codes(L.label_problems(["a/b", "c/d", "e/f"], taxonomy=tax)))

    def test_flat_precedence(self):
        self.assertEqual(L.label_problems(["help-wanted"]), [], "unconfigured store allows flat labels")
        strict = taxonomy("version: 1\nallow_unknown_facets: true\n")
        self.assertEqual(codes(L.label_problems(["help-wanted"], taxonomy=strict)), {"label-flat"})
        listed = taxonomy("version: 1\nallow_unknown_facets: true\nflat_allowed: [help-wanted]\n")
        self.assertEqual(L.label_problems(["help-wanted"], taxonomy=listed), [])
        self.assertEqual(codes(L.label_problems(["good-first-issue"], taxonomy=listed)), {"label-flat"})
        open_flat = taxonomy("version: 1\nallow_flat: true\n")
        self.assertEqual(L.label_problems(["anything-goes"], taxonomy=open_flat), [])
        for reserved in ("blocked", "done", "open"):
            self.assertTrue(L.label_problems([reserved], taxonomy=open_flat), reserved)

    def test_unknown_facets(self):
        self.assertEqual(L.label_problems(["team/core"]), [], "unconfigured store accepts any facet")
        tax = taxonomy()
        self.assertIn("label-unknown-facet", codes(L.label_problems(["team/core", "type/bug"], taxonomy=tax)))
        loose = taxonomy("version: 1\nallow_unknown_facets: true\n")
        self.assertEqual(L.label_problems(["team/core"], taxonomy=loose), [])

    def test_closed_and_open_values(self):
        tax = taxonomy()
        self.assertEqual(codes(L.label_problems(["type/bogus"], taxonomy=tax)), {"label-value"})
        self.assertEqual(L.label_problems(["area/anything-new", "type/bug"], taxonomy=tax), [])

    def test_single_select_and_multi_select(self):
        tax = taxonomy()
        self.assertIn("label-single-select", codes(L.label_problems(["stage/ready", "stage/in-review", "type/bug"], taxonomy=tax)))
        self.assertEqual(L.label_problems(["area/api", "area/auth", "type/bug"], taxonomy=tax), [])
        self.assertEqual(L.label_problems(["stage/a", "stage/b"]), [], "unconfigured store has no cardinality")

    def test_required_facets_apply_to_active_tasks_only(self):
        tax = taxonomy()
        for status in ("open", "in_progress"):
            self.assertEqual(codes(L.label_problems([], task_status=status, taxonomy=tax)), {"label-required"})
            self.assertEqual(codes(L.label_problems(None, present=False, task_status=status, taxonomy=tax)), {"label-required"})
        for status in ("done", "cancelled"):
            self.assertEqual(L.label_problems([], task_status=status, taxonomy=tax), [])

    def test_terminal_exemption_covers_missing_facets_not_invalid_labels(self):
        tax = taxonomy()
        self.assertEqual(codes(L.label_problems(["type/bogus"], task_status="done", taxonomy=tax)), {"label-value"})
        self.assertIn("label-blocked", codes(L.label_problems(["area/blocked"], task_status="cancelled", taxonomy=tax)))

    def test_required_multi_select_needs_at_least_one(self):
        tax = taxonomy("version: 1\nfacets:\n  area:\n    cardinality: multi\n    required: true\n    open_values: true\n")
        self.assertIn("label-required", codes(L.label_problems([], task_status="open", taxonomy=tax)))
        self.assertEqual(L.label_problems(["area/a", "area/b"], task_status="open", taxonomy=tax), [])


# ---------------------------------------------------------------------------
# Taxonomy parsing
# ---------------------------------------------------------------------------
class TaxonomyParseTest(unittest.TestCase):
    def test_minimal_taxonomy_defaults(self):
        tax = taxonomy("version: 1\n")
        self.assertTrue(tax.configured)
        self.assertEqual(tax.max_labels_per_task, 5)
        self.assertFalse(tax.allow_unknown_facets)
        self.assertFalse(tax.allow_flat)
        self.assertEqual(tax.flat_allowed, frozenset())
        self.assertEqual(tax.facets, {})

    def test_unconfigured_defaults(self):
        self.assertFalse(L.UNCONFIGURED.configured)
        self.assertEqual(L.UNCONFIGURED.max_labels_per_task, 5)

    def test_full_blueprint(self):
        tax = taxonomy()
        self.assertEqual(sorted(tax.facets), ["area", "priority", "stage", "type"])
        self.assertEqual(tax.facets["stage"].cardinality, "single")
        self.assertTrue(tax.facets["area"].open_values)
        self.assertTrue(tax.facets["type"].required)
        self.assertEqual(tax.flat_allowed, frozenset({"breaking-change"}))

    def test_lifecycle_words_allowed_as_values_of_non_lifecycle_facets(self):
        tax = taxonomy("version: 1\nfacets:\n  type:\n    cardinality: single\n    values: [done-definition, open]\n")
        self.assertEqual(tax.facets["type"].values, ("done-definition", "open"))

    def test_invalid_taxonomies_fail_closed(self):
        facet = "version: 1\nfacets:\n  type:\n"
        bad = {
            "empty": "",
            "comment only": "# nothing\n",
            "null": "null\n",
            "list root": "- version: 1\n",
            "unknown key": "version: 1\nmax_labels: 4\n",
            "missing version": "max_labels_per_task: 5\n",
            "version 2": "version: 2\n",
            "version string": "version: '1'\n",
            "version bool": "version: true\n",
            "cap bool": "version: 1\nmax_labels_per_task: true\n",
            "cap zero": "version: 1\nmax_labels_per_task: 0\n",
            "cap negative": "version: 1\nmax_labels_per_task: -1\n",
            "cap float": "version: 1\nmax_labels_per_task: 2.5\n",
            "cap string": "version: 1\nmax_labels_per_task: '5'\n",
            "allow_flat string": "version: 1\nallow_flat: 'true'\n",
            "allow_unknown int": "version: 1\nallow_unknown_facets: 1\n",
            "flat_allowed scalar": "version: 1\nflat_allowed: help-wanted\n",
            "flat_allowed null": "version: 1\nflat_allowed:\n",
            "flat_allowed bad token": "version: 1\nflat_allowed: [Help-Wanted]\n",
            "flat_allowed faceted": "version: 1\nflat_allowed: [type/bug]\n",
            "flat_allowed blocked": "version: 1\nflat_allowed: [blocked]\n",
            "flat_allowed lifecycle": "version: 1\nflat_allowed: [done]\n",
            "flat_allowed duplicate": "version: 1\nflat_allowed: [a, a]\n",
            "facets list": "version: 1\nfacets: [type]\n",
            "facet status": "version: 1\nfacets:\n  status:\n    cardinality: single\n    values: [ready]\n",
            "facet task-status": "version: 1\nfacets:\n  task-status:\n    cardinality: single\n    values: [ready]\n",
            "facet blocked": "version: 1\nfacets:\n  blocked:\n    cardinality: single\n    values: [yes-really]\n",
            "facet uppercase": "version: 1\nfacets:\n  Type:\n    cardinality: single\n    values: [bug]\n",
            "facet bool name": "version: 1\nfacets:\n  on:\n    cardinality: single\n    values: [bug]\n",
            "facet spec scalar": facet.replace("type:\n", "type: single\n"),
            "facet unknown key": facet + "    cardinality: single\n    values: [bug]\n    default: bug\n",
            "cardinality missing": facet + "    values: [bug]\n",
            "cardinality bad": facet + "    cardinality: one\n    values: [bug]\n",
            "required string": facet + "    cardinality: single\n    required: 'yes'\n    values: [bug]\n",
            "values scalar": facet + "    cardinality: single\n    values: bug\n",
            "value uppercase": facet + "    cardinality: single\n    values: [Bug]\n",
            "value int": facet + "    cardinality: single\n    values: [1]\n",
            "value blocked": facet + "    cardinality: single\n    values: [bug, blocked]\n",
            "stage lifecycle value": "version: 1\nfacets:\n  stage:\n    cardinality: single\n    values: [ready, done]\n",
            "duplicate values": facet + "    cardinality: single\n    values: [bug, bug]\n",
            "open with values": facet + "    cardinality: single\n    open_values: true\n    values: [bug]\n",
            "closed without values": facet + "    cardinality: single\n",
            "closed empty values": facet + "    cardinality: single\n    values: []\n",
            "required exceeds cap": "version: 1\nmax_labels_per_task: 1\nfacets:\n"
                                    "  a:\n    cardinality: single\n    required: true\n    open_values: true\n"
                                    "  b:\n    cardinality: single\n    required: true\n    open_values: true\n",
            "duplicate key": "version: 1\nversion: 1\n",
            "duplicate facet": "version: 1\nfacets:\n  type:\n    cardinality: multi\n    open_values: true\n"
                               "  type:\n    cardinality: single\n    open_values: true\n",
            "alias": "version: 1\nfacets:\n  a: &spec\n    cardinality: multi\n    open_values: true\n  b: *spec\n",
            "merge": "version: 1\nfacets:\n  a:\n    <<: {cardinality: multi}\n    open_values: true\n",
            "tag": "version: !!binary MQ==\n",
            "malformed": "version: 1\nfacets: [unclosed\n",
            "multi document": "version: 1\n---\nversion: 1\n",
        }
        for name, text in bad.items():
            with self.subTest(name), self.assertRaises(L.TaxonomyError):
                taxonomy(text)


# ---------------------------------------------------------------------------
# Atomic patch semantics (reference implementation for add/update)
# ---------------------------------------------------------------------------
class PatchSemanticsTest(unittest.TestCase):
    def setUp(self):
        self.tax = taxonomy()

    def patch(self, current, **kw):
        kw.setdefault("task_status", "open")
        kw.setdefault("taxonomy", self.tax)
        return L.apply_label_patch(current, **kw)

    def assert_rejected(self, current, code, **kw):
        before = list(current) if isinstance(current, list) else current
        with self.assertRaises(L.LabelPatchError) as cm:
            self.patch(current, **kw)
        self.assertIn(code, codes(cm.exception.problems))
        self.assertEqual(current, before, "a rejected patch never mutates its input")

    def test_single_select_replaces_existing_value(self):
        self.assertEqual(self.patch(["stage/needs-triage", "type/bug"], add=["stage/ready"]), ["stage/ready", "type/bug"])

    def test_setting_same_value_is_idempotent(self):
        self.assertEqual(self.patch(["stage/ready", "type/bug"], add=["stage/ready"]), ["stage/ready", "type/bug"])

    def test_conflicting_single_select_request_rejected_whole(self):
        self.assert_rejected(["stage/needs-triage", "type/bug"], "label-single-select", add=["stage/ready", "stage/in-review"])
        self.assert_rejected(["type/bug"], "label-single-select", replace=["type/bug", "type/feature"])

    def test_full_replacement(self):
        self.assertEqual(self.patch(["stage/ready", "type/bug"], replace=["type/docs"]), ["type/docs"])

    def test_patch_operations_require_lists(self):
        for operation in ("replace", "add", "remove"):
            for value in ("abc", {"type/bug": None}, ("type/bug",), None, 5):
                with self.subTest(operation=operation, value=value):
                    self.assert_rejected(["type/bug"], "labels-type", taxonomy=L.UNCONFIGURED, **{operation: value})

    def test_duplicate_removals_reject_the_whole_patch(self):
        self.assert_rejected(["area/api", "type/bug"], "label-duplicate",
                             remove=["area/api", "area/api"], add=["stage/ready"])

    def test_remove_respects_required_facets_for_resulting_status(self):
        self.assertEqual(self.patch(["stage/ready", "type/bug"], remove=["stage/ready"]), ["type/bug"])
        self.assert_rejected(["type/bug"], "label-required", remove=["type/bug"])
        self.assertEqual(self.patch(["type/bug"], remove=["type/bug"], task_status="done"), [])

    def test_replacement_at_cap_succeeds(self):
        five = ["area/api", "area/auth", "priority/p1", "stage/needs-triage", "type/bug"]
        self.assertEqual(self.patch(five, add=["stage/ready"]),
                         ["area/api", "area/auth", "priority/p1", "stage/ready", "type/bug"])

    def test_growing_past_cap_rejected(self):
        five = ["area/api", "area/auth", "priority/p1", "stage/ready", "type/bug"]
        self.assert_rejected(five, "label-cap", add=["area/billing"])
        self.assert_rejected(five, "label-cap", add=["breaking-change"])

    def test_request_validation(self):
        self.assert_rejected(["type/bug"], "label-patch", add=["area/a"], remove=["area/a"])
        self.assert_rejected(["type/bug"], "label-patch", replace=["type/docs"], add=["area/a"])
        self.assert_rejected(["type/bug"], "label-duplicate", add=["area/a", "area/a"])
        self.assert_rejected(["type/bug"], "label-reserved", add=["status/ready"])
        self.assert_rejected(["type/bug"], "label-blocked", add=["area/blocked"])
        self.assert_rejected(["type/bug"], "label-syntax", add=["Area/Auth"])
        self.assert_rejected(["type/bug"], "labels-type", add=[True])
        self.assert_rejected(["type/bug"], "label-value", add=["priority/p9"])

    def test_unconfigured_store_has_no_single_select(self):
        self.assertEqual(L.apply_label_patch([], add=["stage/a", "stage/b"], task_status="open"), ["stage/a", "stage/b"])

    def test_reopen_must_satisfy_required_in_same_write(self):
        self.assert_rejected([], "label-required", add=["area/api"], task_status="open")
        self.assertEqual(self.patch([], add=["area/api", "type/bug"], task_status="open"), ["area/api", "type/bug"])

    def test_complete_or_cancel_needs_no_backfill(self):
        self.assertEqual(self.patch(["area/api"], add=[], task_status="done"), ["area/api"])
        self.assertEqual(self.patch(["area/api"], add=[], task_status="cancelled"), ["area/api"])

    def test_malformed_single_select_needs_explicit_correction(self):
        broken = ["stage/needs-triage", "stage/ready", "type/bug"]
        self.assert_rejected(broken, "label-single-select", add=["area/api"])
        self.assertEqual(self.patch(broken, add=["stage/in-review"]), ["stage/in-review", "type/bug"])

    def test_removing_a_legacy_invalid_label_is_allowed(self):
        self.assertEqual(self.patch(["area/blocked", "type/bug"], remove=["area/blocked"]), ["type/bug"])

    def test_non_string_existing_labels_need_full_replacement(self):
        self.assert_rejected([True, "type/bug"], "labels-type", add=["area/api"])
        self.assertEqual(self.patch([True, "type/bug"], replace=["type/bug"]), ["type/bug"])

    def test_omitted_or_empty_labels_still_check_required_facets(self):
        # An add or status-only update that requests no labels still validates the resulting list.
        for current, present in ((None, False), ([], True)):
            with self.subTest(present=present):
                for status in ("open", "in_progress"):
                    with self.assertRaises(L.LabelPatchError) as cm:
                        self.patch(current, present=present, task_status=status)
                    self.assertEqual(codes(cm.exception.problems), {"label-required"})
                for status in ("done", "cancelled"):
                    self.assertEqual(self.patch(current, present=present, task_status=status), [])
                self.assertEqual(self.patch(current, present=present, add=["type/bug"]), ["type/bug"])
        self.assertEqual(L.apply_label_patch(None, present=False, task_status="open"), [], "unconfigured: nothing required")

    def test_result_is_canonical(self):
        out = L.apply_label_patch(["type/bug"], add=["area/backend", "area-auth/service"], task_status="open")
        self.assertEqual(out, ["area-auth/service", "area/backend", "type/bug"])


# ---------------------------------------------------------------------------
# Strict YAML parsing
# ---------------------------------------------------------------------------
class StrictYamlTest(unittest.TestCase):
    def test_rejections(self):
        bad = {
            "duplicate key": "a: 1\na: 2\n",
            "nested duplicate": "relates_to:\n  - {path: a, path: b}\n",
            "alias": "x: &a [1]\ny: *a\n",
            "anchor": "x: &a [1]\n",
            "merge": "base: {a: 1}\nother:\n  <<: {b: 2}\n",
            "binary": "x: !!binary aGVsbG8=\n",
            "set": "x: !!set {a, b}\n",
            "omap": "x: !!omap [{a: 1}]\n",
            "custom": "x: !custom value\n",
            "python": "x: !!python/object/apply:os.getcwd []\n",
        }
        for name, text in bad.items():
            with self.subTest(name), self.assertRaises(L.yaml.YAMLError):
                L.strict_load(text)

    def test_invalid_scalar_values_raise_yaml_errors_not_value_errors(self):
        for text in ("labels: [2026-02-30]\n", "version: !!int invalid\n", "x: !!float nope\n", "x: !!bool maybe\n",
                     "x: 2026-13-01\n", "x: !!timestamp 2026-02-30\n"):
            with self.subTest(text), self.assertRaises(L.yaml.YAMLError):
                L.strict_load(text)
        with self.assertRaises(L.TaxonomyError):
            L.parse_taxonomy("version: !!int invalid\n", "tasks/labels.yml")

    def test_plain_documents_load(self):
        doc = L.strict_load("labels: [area/auth, '123', \"on\"]\ncreated: 2026-01-01\nn: null\n")
        self.assertEqual(doc["labels"], ["area/auth", "123", "on"])

    def test_yaml11_scalars_stay_non_strings_and_are_rejected(self):
        doc = L.strict_load("labels: [true, 123, null, on, 2026-01-01]\n")
        self.assertEqual(codes(L.label_problems(doc["labels"])), {"labels-type"})
        self.assertEqual(len(L.label_problems(doc["labels"])), 5)


# ---------------------------------------------------------------------------
# Pointer walk (pin 22) and validate
# ---------------------------------------------------------------------------
class WalkTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.base()

    def test_base_store_is_valid(self):
        proc = self.run_cli("validate")
        self.assert_exit(proc, 0)
        self.assertIn("4 task(s) and 3 task list(s)", proc.stdout)
        self.assertIn("unconfigured", proc.stdout)

    def test_schema_json_fallback(self):
        (self.root / "CONTRACT.json").rename(self.root / "SCHEMA.json")
        self.assert_exit(self.run_cli("validate"), 0)

    def test_broken_nested_pointer(self):
        (self.root / LIST2_DIR / f"{T4}-deep.md").unlink()
        self.assert_invalid("pointer-broken")

    def test_broken_pointer_fails_recall_outside_filter(self):
        (self.root / LIST2_DIR / f"{T4}-deep.md").unlink()
        proc = self.run_cli("recall", "--label", "area/auth", "--json")
        self.assert_exit(proc, 1, "pointer-broken")
        self.assertEqual(proc.stdout, "", "failed recall emits no result set")
        self.assertIn("no result set emitted", proc.stderr)

    def test_missing_list_file_in_list_folder(self):
        (self.root / LIST2_DIR / f"{LIST2}-nested.task-list.md").rename(self.root / LIST2_DIR / "renamed.md")
        self.assert_invalid("pointer-broken")

    def test_list_file_basename_must_match_folder(self):
        (self.root / LIST2_DIR / f"{LIST2}-nested.task-list.md").rename(
            self.root / LIST2_DIR / f"{LIST2}-different-name.task-list.md")
        self.assert_invalid("filename-shape")

    def test_ambiguous_physical_owner(self):
        self.store.task(T1, "blocker-copy", labels=["type/bug"])
        self.assert_invalid("pointer-ambiguous")

    def test_malformed_ulid_prefix_owner_is_ambiguous(self):
        self.store.page(f"tasks/{T1}copy.md", ["type: task", f"task_id: {uri(T1)}"])
        self.assert_invalid("pointer-ambiguous")
        proc = self.run_cli("recall", "--json")
        self.assert_exit(proc, 1, "pointer-ambiguous")
        self.assertEqual(proc.stdout, "")

    def test_ambiguous_list_files(self):
        self.store.page(f"{LIST2_DIR}/{LIST2}-other.task-list.md", ["type: task-list", "title: Other", f"task_id: {uri(LIST2)}"])
        self.assert_invalid("pointer-ambiguous")

    def test_list_page_and_malformed_same_ulid_markdown_owner_are_ambiguous(self):
        self.store.page(f"{LIST_DIR}/{LIST}copy.md", ["type: task", f"task_id: {uri(LIST)}"])
        self.assert_invalid("pointer-ambiguous")
        proc = self.run_cli("recall", "--json")
        self.assert_exit(proc, 1, "pointer-ambiguous")
        self.assertEqual(proc.stdout, "")

    def test_list_page_and_same_ulid_task_file_are_ambiguous(self):
        self.store.page(f"{LIST_DIR}/{LIST}-duplicate.md", ["type: task", f"task_id: {uri(LIST)}"])
        self.assert_invalid("pointer-ambiguous")
        proc = self.run_cli("recall", "--json")
        self.assert_exit(proc, 1, "pointer-ambiguous")
        self.assertEqual(proc.stdout, "")

    def test_only_same_ulid_non_list_page_in_list_folder_is_broken(self):
        (self.root / LIST_DIR / f"{LIST}-backlog.task-list.md").unlink()
        self.store.page(f"{LIST_DIR}/{LIST}copy.md", ["type: task", f"task_id: {uri(LIST)}"])
        self.assert_invalid("pointer-broken")

    def test_repeated_membership_in_same_list(self):
        self.store.root_index([LIST, T1, T3, T1])
        self.assert_invalid("pointer-duplicate")

    def test_same_ulid_reachable_from_two_lists(self):
        self.store.task_list(LIST, "backlog", members=[T2, LIST2, T1])
        self.store.task(T1, "blocker", folder=LIST_DIR, task_list=LIST, labels=["type/bug"])
        self.assert_invalid("pointer-duplicate")

    def test_self_link(self):
        self.store.task_list(LIST, "backlog", members=[T2, LIST2, LIST])
        self.assert_invalid("pointer-self-link")

    def test_ancestor_cycle(self):
        self.store.task_list(LIST2, "nested", parent_folder=LIST_DIR, parent=LIST, members=[T4, LIST])
        self.assert_invalid("pointer-cycle")

    def test_root_reached_again_is_a_cycle(self):
        self.store.task_list(LIST2, "nested", parent_folder=LIST_DIR, parent=LIST, members=[T4, ROOT])
        self.assert_invalid("pointer-cycle")

    def test_foreign_and_malformed_member_uris(self):
        self.store.root_index([LIST, T1, T3], extra=())
        text = (self.root / "tasks/index.md").read_text()
        text = text.replace(f"  - {uri(T3)}", f"  - {uri(T3)}\n  - atlas://other.test/x/tasks/{T5}\n  - tasks/{T5}-x.md\n  - ship-widget\n  - 42")
        (self.root / "tasks/index.md").write_text(text)
        self.assert_invalid("pointer-foreign", "pointer-uri")

    def test_symlinked_task_file(self):
        target = self.root / "tasks" / f"{T1}-blocker.md"
        outside = self.tmp / "outside.md"
        target.rename(outside)
        target.symlink_to(outside)
        self.assert_invalid("pointer-symlink")

    def test_symlinked_list_folder(self):
        folder = self.root / LIST_DIR
        moved = self.tmp / "moved-away"
        folder.rename(moved)
        folder.symlink_to(moved, target_is_directory=True)
        self.assert_invalid("pointer-symlink")

    def test_symlinked_root_index(self):
        index = self.root / "tasks" / "index.md"
        outside = self.tmp / "index.md"
        index.rename(outside)
        index.symlink_to(outside)
        self.assert_invalid("pointer-symlink")

    def test_retired_ulid_only_filename(self):
        (self.root / "tasks" / f"{T1}-blocker.md").rename(self.root / "tasks" / f"{T1}.md")
        self.assert_invalid("filename-shape")

    def test_non_file_safe_filename(self):
        (self.root / "tasks" / f"{T1}-blocker.md").rename(self.root / "tasks" / f"{T1}-Blocker_Task.md")
        self.assert_invalid("filename-shape")

    def test_task_list_file_outside_its_folder(self):
        (self.root / "tasks" / f"{T1}-blocker.md").rename(self.root / "tasks" / f"{T1}-blocker.task-list.md")
        self.assert_invalid("filename-shape")

    def test_stale_file_safe_name_still_resolves_by_ulid_prefix(self):
        (self.root / "tasks" / f"{T1}-blocker.md").rename(self.root / "tasks" / f"{T1}-old-title.md")
        self.assert_exit(self.run_cli("validate"), 0)

    def test_member_type_and_kind(self):
        self.store.page(f"tasks/{T1}-blocker.md", ["type: document", "title: Blocker", f"task_id: {uri(T1)}"])
        self.assert_invalid("member-type")
        self.store.page(f"tasks/{T1}-blocker.md", ["type: task-list", "title: Blocker", f"task_id: {uri(T1)}", f"task_list: {uri(ROOT)}"])
        self.assert_invalid("member-kind")

    def test_member_task_id_mismatch(self):
        self.store.page(f"tasks/{T1}-blocker.md", ["type: task", "title: Blocker", f"task_id: {uri(T5)}", "task_status: open"])
        self.assert_invalid("member-task-id")

    def test_reciprocal_membership(self):
        self.store.task(T2, "waiter", folder=LIST_DIR, status="open", labels=[])
        self.assert_invalid("membership-disagree")

    def test_loose_task_must_omit_root_uri(self):
        self.store.task(T1, "blocker", task_list=ROOT, labels=[])
        self.assert_invalid("membership-root-uri")

    def test_loose_task_with_other_task_list(self):
        self.store.task(T1, "blocker", task_list=LIST, labels=[])
        self.assert_invalid("membership-disagree")

    def test_nested_list_parent_mismatch(self):
        self.store.task_list(LIST2, "nested", parent_folder=LIST_DIR, parent=ROOT, members=[T4])
        self.assert_invalid("membership-disagree")

    def test_root_checks(self):
        index = self.root / "tasks" / "index.md"
        index.write_text("# no frontmatter\n")
        self.assert_invalid("frontmatter-missing")
        self.store.page("tasks/index.md", ["type: document", "title: Tasks", f"task_id: {uri(ROOT)}", "tasks: []"])
        self.assert_invalid("root-type")
        self.store.page("tasks/index.md", ["type: task-list", "title: Tasks", f"task_id: atlas://other.test/x/tasks/{ROOT}"])
        self.assert_invalid("root-task-id")
        self.store.root_index([LIST, T1, T3], extra=[f"task_list: {uri(ROOT)}"])
        self.assert_invalid("root-task-list")

    def test_omitted_tasks_is_empty_but_explicit_null_is_invalid(self):
        self.store.page("tasks/index.md", ["type: task-list", "title: Tasks index", f"task_id: {uri(ROOT)}"])
        self.assert_exit(self.run_cli("validate"), 0)
        for value in ("tasks: null", "tasks:"):
            with self.subTest(value=value):
                self.store.page("tasks/index.md", ["type: task-list", "title: Tasks index", f"task_id: {uri(ROOT)}", value])
                self.assert_invalid("list-tasks-type")
                proc = self.run_cli("recall", "--json")
                self.assert_exit(proc, 1, "list-tasks-type")
                self.assertEqual(proc.stdout, "")

    def test_nested_null_tasks_is_invalid_without_recall_results(self):
        for value in ("tasks: null", "tasks:"):
            with self.subTest(value=value):
                self.store.page(f"{LIST2_DIR}/{LIST2}-nested.task-list.md",
                                ["type: task-list", "title: Nested", f"task_id: {uri(LIST2)}",
                                 f"task_list: {uri(LIST)}", value])
                self.assert_invalid("list-tasks-type")
                proc = self.run_cli("recall", "--json")
                self.assert_exit(proc, 1, "list-tasks-type")
                self.assertEqual(proc.stdout, "")

    def test_labels_rejected_on_root_and_nested_task_lists(self):
        self.store.root_index([LIST, T1, T3], extra=["labels: []"])
        self.assert_invalid("labels-on-task-list")
        self.store.root_index([LIST, T1, T3])
        self.store.task_list(LIST2, "nested", parent_folder=LIST_DIR, parent=LIST, members=[T4], extra=["labels: [type/bug]"])
        self.assert_invalid("labels-on-task-list")

    def test_task_status_and_stored_blocked(self):
        self.store.task(T1, "blocker", status="blocked", labels=[])
        self.assert_invalid("task-status")
        self.store.task(T1, "blocker", labels=[], extra=["blocked: true"])
        self.assert_invalid("task-blocked-field")

    def test_malformed_task_status_with_required_facet_fails_closed(self):
        self.store.taxonomy()
        self.assertEqual(codes(L.label_problems(["type/bug"], task_status=["open"], taxonomy=taxonomy())), set())
        for raw in ("[open]", "{state: open}"):
            self.store.task(T1, "blocker", status=raw, labels=["area/backend", "type/bug"])
            for sub in ("validate", "recall"):
                proc = self.run_cli(sub)
                self.assert_exit(proc, 1, "task-status")
                self.assertNotIn("Traceback", proc.stderr)
                self.assertIn("summary:", proc.stderr)
                self.assertEqual(proc.stdout, "")

    def test_frontmatter_duplicate_keys_and_coercion(self):
        self.store.task(T1, "blocker", labels=["type/bug"], extra=["labels: [type/docs]"])
        proc = self.assert_invalid("frontmatter-yaml")
        self.assertIn(f"error: tasks/{T1}-blocker.md: frontmatter-yaml: duplicate mapping key 'labels'", proc.stderr)
        self.store.task(T1, "blocker", labels="[true, 123]")
        self.assert_invalid("labels-type")
        self.store.task(T1, "blocker", labels="null")
        self.assert_invalid("labels-type")
        self.store.task(T1, "blocker", labels="type/bug")
        self.assert_invalid("labels-type")
        self.store.task(T1, "blocker", labels="{type: bug}")
        self.assert_invalid("labels-type")
        self.store.task(T1, "blocker", labels="['123', 'on']")
        self.assert_exit(self.run_cli("validate"), 0)

    def test_label_violations_reported_per_task(self):
        self.store.task(T1, "blocker", labels=["type/bug", "area/backend"])
        self.store.task(T4, "deep", folder=LIST2_DIR, task_list=LIST2, labels=["status/ready"])
        proc = self.assert_invalid("label-order", "label-reserved")
        self.assertIn(f"tasks/{T1}-blocker.md", proc.stderr)
        self.assertIn(f"{T4}-deep.md", proc.stderr)

    def test_unreachable_decoys_are_ignored(self):
        self.store.task(GHOST, "orphan", labels=["area/auth", "status/ready"], title="Orphan decoy")
        self.store.page(f"{LIST_DIR}/index.md", ["generated_by: atlas-tasks", "title: Index"],
                        body=f"- [Orphan](../{GHOST}-orphan.md) — `{GHOST}`\n")
        self.assert_exit(self.run_cli("validate"), 0)
        data = self.recall_json("--label", "area/auth")
        self.assertEqual([t["ulid"] for t in data["tasks"]], [T2])

    def test_relates_to_shape(self):
        self.store.task(T1, "blocker", labels=[], extra=["relates_to: oops"])
        self.assert_invalid("relates-to-type")
        self.store.task(T1, "blocker", labels=[], extra=["relates_to:", "  - kind: dependency"])
        self.assert_invalid("dependency-path")

    def test_relationship_kind_must_be_a_non_empty_string(self):
        self.store.task(T1, "blocker", status="done", labels=[])
        for kind in ("[dependency]", "null", "''", "' '", "42", "{a: dependency}", "Dependency", "' dependency'", None):
            with self.subTest(kind=kind):
                edge = [f"  - path: {uri(T1)}"] + ([f"    kind: {kind}"] if kind is not None else [])
                self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="in_progress",
                                labels=["area/auth"], extra=["relates_to:", *edge])
                self.assert_invalid("relates-to-kind")
                proc = self.run_cli("recall", "--json")
                self.assert_exit(proc, 1, "relates-to-kind")
                self.assertEqual(proc.stdout, "", "malformed relationships never yield an unblocked result")
        self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="in_progress", labels=["area/auth"],
                        extra=["relates_to:", f"  - path: {uri(T1)}", "    kind: duplicate"])
        self.assert_exit(self.run_cli("validate"), 0)

    def test_invalid_scalar_in_frontmatter_is_a_diagnostic(self):
        self.store.task(T1, "blocker", labels="[2026-02-30]")
        proc = self.assert_invalid("frontmatter-yaml")
        self.assertNotIn("Traceback", proc.stderr)
        self.assertIn(f"{T1}-blocker.md", proc.stderr)

    def test_each_reached_folder_is_enumerated_once(self):
        many = [f"01J8E3M{i:019d}" for i in range(40)]
        self.store.root_index([LIST, T1, T3, *many])
        for u in many:
            self.store.task(u, "bulk-item", labels=[])
        calls = []
        real = L._prefix_index

        def counting(folder):
            calls.append(folder)
            return real(folder)

        L._prefix_index = counting
        try:
            w = L.walk_store(self.root.resolve(), AID)
        finally:
            L._prefix_index = real
        self.assertEqual(w.issues, [])
        self.assertEqual(len(w.tasks), 4 + len(many))
        self.assertEqual(len(calls), len(set(calls)), "a reached folder is listed at most once per walk")
        self.assertEqual(len(calls), 3, "tasks/, the list folder and the nested list folder")

    def test_commands_are_read_only(self):
        self.store.taxonomy("version: 1\nallow_unknown_facets: true\n")
        before = self.store.snapshot()
        self.assert_exit(self.run_cli("validate"), 0)
        self.assert_exit(self.run_cli("recall", "--json"), 0)
        self.assert_exit(self.run_cli("recall", "--label", "area/auth"), 0)
        self.assertEqual(self.store.snapshot(), before)
        self.store.task(T1, "blocker", labels=["type/bug", "area/backend"])
        before = self.store.snapshot()
        self.assert_exit(self.run_cli("validate"), 1, "label-order")
        self.assert_exit(self.run_cli("recall"), 1, "label-order")
        self.assertEqual(self.store.snapshot(), before, "invalid order is reported, never rewritten")


# ---------------------------------------------------------------------------
# CLI contract, taxonomy loading and recall
# ---------------------------------------------------------------------------
class CliContractTest(StoreCase):
    def setUp(self):
        super().setUp()
        self.store.base()

    def test_usage_errors_exit_2(self):
        for args in ([], ["validate"], ["bogus"], ["recall", "--status", "blocked"], ["recall", "--status", "duplicate"],
                     ["recall", "--nope"]):
            with self.subTest(args):
                cmd = [sys.executable, str(SCRIPT), *args]
                if args[:1] == ["recall"]:
                    cmd += ["--root", str(self.root)]
                proc = subprocess.run(cmd, capture_output=True, text=True)
                self.assertEqual(proc.returncode, 2, proc.stderr)

    def test_invalid_filters_exit_2(self):
        for args in (["--label", "Area/Auth"], ["--label", "blocked"], ["--label", "area/blocked"],
                     ["--label", "status/open"], ["--label", "done"], ["--facet", "status"], ["--facet", "blocked"],
                     ["--facet", "task-status"], ["--facet", "Area"], ["--facet", "area/auth"]):
            with self.subTest(args):
                proc = self.run_cli("recall", *args)
                self.assert_exit(proc, 2)
                self.assertEqual(proc.stdout, "")

    def test_root_errors_exit_2(self):
        self.assert_exit(self.run_cli("validate", "--root", str(self.tmp / "missing")), 2)
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assert_exit(self.run_cli("validate", "--root", str(empty)), 2)
        (empty / "CONTRACT.json").write_text(json.dumps({"atlas_id": AID}))
        proc = self.run_cli("validate", "--root", str(empty))
        self.assert_exit(proc, 2)
        self.assertIn("tasks/index.md not found", proc.stderr)

    def test_non_canonical_atlas_id_exit_2(self):
        for aid in ("https://example.test/demo", "example.test/demo/", "/example.test/demo", "example.test//demo",
                    "example.test/demo.git", "example test", "", None, 42, "example.test/../demo"):
            with self.subTest(aid):
                (self.root / "CONTRACT.json").write_text(json.dumps({"atlas_id": aid}))
                self.assert_exit(self.run_cli("validate"), 2)
        (self.root / "CONTRACT.json").write_text("{not json")
        self.assert_exit(self.run_cli("validate"), 2)

    def test_pointers_must_use_the_store_atlas_id(self):
        (self.root / "CONTRACT.json").write_text(json.dumps({"atlas_id": "example.test/other"}))
        self.assert_invalid("root-task-id")

    def test_default_taxonomy_absent_means_unconfigured(self):
        self.store.task(T1, "blocker", labels=["help-wanted", "team/core"])
        self.assert_exit(self.run_cli("validate"), 0)
        self.assertIsNone(self.recall_json()["taxonomy"])

    def test_default_taxonomy_enforced(self):
        self.store.taxonomy()
        proc = self.assert_invalid("label-required")
        self.assertIn(f"{T4}-deep.md", proc.stderr)
        self.store.task(T1, "blocker", labels=["team/core", "type/bug"])
        self.assert_invalid("label-unknown-facet")

    def test_bad_default_taxonomy_exit_2(self):
        for text in ("", "version: 2\n", "version: 1\nmax_labels_per_task: true\n", "version: [\n"):
            with self.subTest(text):
                self.store.taxonomy(text)
                proc = self.run_cli("validate")
                self.assert_exit(proc, 2)
                self.assertIn("tasks/labels.yml", proc.stderr)
                self.assert_exit(self.run_cli("recall"), 2)

    def test_symlinked_or_directory_taxonomy_exit_2(self):
        real = self.tmp / "real-labels.yml"
        real.write_text("version: 1\n")
        (self.root / "tasks" / "labels.yml").symlink_to(real)
        self.assert_exit(self.run_cli("validate"), 2)
        (self.root / "tasks" / "labels.yml").unlink()
        (self.root / "tasks" / "labels.yml").mkdir()
        self.assert_exit(self.run_cli("validate"), 2)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root ignores file permissions")
    def test_unreadable_taxonomy_exit_2(self):
        path = self.store.taxonomy("version: 1\n")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o644)
        self.assert_exit(self.run_cli("validate"), 2)

    def test_explicit_missing_taxonomy_exit_2_even_without_default(self):
        for cmd in ("validate", "recall"):
            proc = self.run_cli(cmd, "--taxonomy", str(self.tmp / "nope.yml"))
            self.assert_exit(proc, 2)
            self.assertIn("--taxonomy", proc.stderr)

    def test_explicit_symlinked_taxonomy_exit_2(self):
        real = self.tmp / "real-labels.yml"
        real.write_text("version: 1\nallow_unknown_facets: true\n")
        self.assert_exit(self.run_cli("validate", "--taxonomy", str(real)), 0)
        for link in (self.tmp / "link-labels.yml", self.root / "tasks" / "labels.yml"):
            with self.subTest(link=link.name):
                link.symlink_to(real)
                for cmd in ("validate", "recall"):
                    proc = self.run_cli(cmd, "--taxonomy", str(link))
                    self.assert_exit(proc, 2)
                    self.assertIn("symlinks are not followed", proc.stderr)
                link.unlink()
        (self.tmp / "dir-labels.yml").mkdir()
        proc = self.run_cli("validate", "--taxonomy", str(self.tmp / "dir-labels.yml"))
        self.assert_exit(proc, 2)
        self.assertIn("not a regular file", proc.stderr)

    def test_invalid_taxonomy_scalar_exit_2_without_traceback(self):
        for text in ("version: !!int invalid\n", "version: 1\nflat_allowed: [2026-02-30]\n"):
            with self.subTest(text):
                self.store.taxonomy(text)
                proc = self.run_cli("validate")
                self.assert_exit(proc, 2)
                self.assertIn("tasks/labels.yml: malformed YAML", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)

    def test_explicit_taxonomy_for_staged_adoption_is_read_only(self):
        proposed = self.tmp / "proposed-labels.yml"
        proposed.write_text(FULL_TAXONOMY)
        before = self.store.snapshot()
        proc = self.run_cli("validate", "--taxonomy", str(proposed))
        self.assert_exit(proc, 1, "label-required")
        self.assertIn(f"{T4}-deep.md", proc.stderr, "active task without type/* is reported")
        self.assertNotIn(f"{T3}-done-item.md", proc.stderr, "terminal task is exempt from required facets")
        self.assertEqual(self.store.snapshot(), before)
        self.assertFalse((self.root / "tasks" / "labels.yml").exists())

    def test_explicit_taxonomy_overrides_default(self):
        self.store.taxonomy("version: 2\n")
        loose = self.tmp / "loose.yml"
        loose.write_text("version: 1\nallow_unknown_facets: true\n")
        self.assert_exit(self.run_cli("validate", "--taxonomy", str(loose)), 0)

    def test_explicit_taxonomy_outside_root_is_accepted(self):
        outside = self.tmp / "proposals" / "labels.yml"
        outside.parent.mkdir()
        outside.write_text("version: 1\nallow_unknown_facets: true\n")
        self.assert_exit(self.run_cli("validate", "--taxonomy", str(outside)), 0)

    def test_explicit_taxonomy_rejects_symlinked_parent_relative_and_absolute(self):
        target = self.tmp / "real-dir"
        target.mkdir()
        (target / "labels.yml").write_text("version: 1\nallow_unknown_facets: true\n")
        link = self.tmp / "linked-dir"
        link.symlink_to(target, target_is_directory=True)
        for requested in ("linked-dir/labels.yml", str(link / "labels.yml")):
            with self.subTest(requested=requested):
                proc = self.run_cli("validate", "--taxonomy", requested)
                self.assert_exit(proc, 2)
                self.assertIn("symlinks are not followed", proc.stderr)

    def test_required_facets_after_adoption(self):
        self.store.taxonomy()
        self.store.task(T1, "blocker", labels=["area/backend", "type/bug"])
        self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="in_progress",
                        labels=["area/auth", "priority/p1", "type/feature"], deps=[uri(T1)])
        self.store.task(T4, "deep", folder=LIST2_DIR, task_list=LIST2, labels=["type/chore"])
        self.assert_exit(self.run_cli("validate"), 0, )
        self.store.task(T3, "done-item", status="open", labels=[])
        self.assert_invalid("label-required")

    def test_recall_exact_label_and_and_semantics(self):
        self.store.task(T4, "deep", folder=LIST2_DIR, task_list=LIST2, labels=["area/authentication", "priority/p1"])
        self.assertEqual([t["ulid"] for t in self.recall_json("--label", "area/auth")["tasks"]], [T2])
        self.assertEqual([t["ulid"] for t in self.recall_json("--label", "area/authentication")["tasks"]], [T4])
        both = self.recall_json("--label", "area/auth", "--label", "priority/p1")
        self.assertEqual([t["ulid"] for t in both["tasks"]], [T2])
        self.assertEqual(self.recall_json("--label", "area/auth", "--label", "type/bug")["count"], 0)

    def test_recall_facet_is_exact_component(self):
        self.store.task(T4, "deep", folder=LIST2_DIR, task_list=LIST2, labels=["area-auth/service"])
        self.store.task(T3, "done-item", status="done", labels=["areas"])
        self.assertEqual([t["ulid"] for t in self.recall_json("--facet", "area")["tasks"]], [T1, T2])
        self.assertEqual([t["ulid"] for t in self.recall_json("--facet", "area-auth")["tasks"]], [T4])
        self.assertEqual(self.recall_json("--facet", "areas")["count"], 0, "flat labels have no facet")
        self.assertEqual([t["ulid"] for t in self.recall_json("--facet", "area", "--facet", "priority")["tasks"]], [T2])

    def test_recall_status_and_composition(self):
        self.assertEqual([t["ulid"] for t in self.recall_json("--status", "open")["tasks"]], [T1, T4])
        self.assertEqual([t["ulid"] for t in self.recall_json("--status", "done")["tasks"]], [T3])
        self.assertEqual(self.recall_json("--facet", "area", "--status", "done")["count"], 0)
        self.assertEqual([t["ulid"] for t in self.recall_json("--facet", "area", "--status", "in_progress")["tasks"]], [T2])

    def test_empty_recall_exits_zero(self):
        proc = self.run_cli("recall", "--label", "area/nothing-here")
        self.assert_exit(proc, 0)
        self.assertIn("matches: 0 of 4", proc.stdout)
        data = self.recall_json("--label", "area/nothing-here")
        self.assertEqual((data["count"], data["tasks"], data["reachable_tasks"]), (0, [], 4))

    def test_json_is_deterministic_and_separates_blocked(self):
        a = self.run_cli("recall", "--json", "--label", "priority/p1", "--label", "area/auth")
        b = self.run_cli("recall", "--json", "--label", "area/auth", "--label", "priority/p1")
        self.assert_exit(a, 0)
        self.assertEqual(a.stdout, b.stdout)
        self.assertEqual(a.stderr, "")
        data = json.loads(a.stdout)
        self.assertEqual(data["atlas_id"], AID)
        self.assertEqual(data["filters"], {"labels": ["area/auth", "priority/p1"], "facets": [], "status": None})
        row = data["tasks"][0]
        self.assertEqual(set(row), {"ulid", "task_id", "title", "task_status", "blocked", "blocking_dependencies",
                                    "labels", "task_list"})
        self.assertEqual((row["ulid"], row["task_id"], row["title"]), (T2, uri(T2), "Waiter"))
        self.assertEqual(row["task_status"], "in_progress")
        self.assertIs(row["blocked"], True)
        self.assertEqual(row["blocking_dependencies"], [{"target": uri(T1), "state": "open"}])
        self.assertEqual(row["labels"], ["area/auth", "priority/p1"])
        self.assertEqual(row["task_list"], uri(LIST))
        self.assertNotIn("Secret body prose", a.stdout)

    def test_text_output_is_title_and_ulid(self):
        proc = self.run_cli("recall", "--label", "area/auth")
        self.assert_exit(proc, 0)
        self.assertIn(f"- Waiter — {T2} | task_status: in_progress | blocked: yes | labels: area/auth, priority/p1", proc.stdout)
        self.assertNotIn("waiter.md", proc.stdout)
        self.assertNotIn("Secret body prose", proc.stdout)

    def test_filtered_out_blocker_still_blocks(self):
        data = self.recall_json("--label", "area/auth")
        self.assertEqual([t["ulid"] for t in data["tasks"]], [T2])
        self.assertTrue(data["tasks"][0]["blocked"], "T1 (area/backend) is filtered out but open")
        self.store.task(T1, "blocker", status="done", labels=["area/backend", "type/bug"])
        self.assertFalse(self.recall_json("--label", "area/auth")["tasks"][0]["blocked"])
        self.store.task(T1, "blocker", status="cancelled", labels=["area/backend", "type/bug"])
        self.assertFalse(self.recall_json("--label", "area/auth")["tasks"][0]["blocked"])
        self.store.task(T1, "blocker", status="in_progress", labels=["area/backend", "type/bug"])
        row = self.recall_json("--label", "area/auth")["tasks"][0]
        self.assertEqual(row["blocking_dependencies"], [{"target": uri(T1), "state": "in_progress"}])

    def test_unresolved_dependencies_block_fail_closed(self):
        remote = f"atlas://other.test/team/tasks/{T5}"
        cases = {
            "remote": remote,
            "unreachable same-Atlas": uri(GHOST),
            "task list target": uri(LIST),
            "malformed": "ship-widget",
        }
        for name, target in cases.items():
            with self.subTest(name):
                self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="in_progress",
                                labels=["area/auth"], deps=[target])
                row = self.recall_json("--label", "area/auth")["tasks"][0]
                self.assertTrue(row["blocked"])
                self.assertEqual(row["blocking_dependencies"], [{"target": target, "state": "unresolved"}])
                self.assertEqual(row["task_status"], "in_progress", "derived blocked never rewrites task_status")

    def test_dependency_pointer_path_and_bare_ulid_resolve(self):
        for target in (f"tasks/{T1}-blocker.md", T1):
            with self.subTest(target):
                self.store.task(T1, "blocker", status="done", labels=[])
                self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="open", labels=["area/auth"], deps=[target])
                self.assertFalse(self.recall_json("--label", "area/auth")["tasks"][0]["blocked"])

    def test_dependency_pointer_path_must_name_the_owner_folder(self):
        self.store.task(T1, "blocker", status="done", labels=[])
        self.store.task(T4, "deep", folder=LIST2_DIR, task_list=LIST2, status="done")
        unresolved = (
            f"../../outside/tasks/{T1}-blocker.md",
            f"missing-folder/{T1}-blocker.md",
            f"{LIST_DIR}/{T1}-blocker.md",
            f"tasks/../tasks/{T1}-blocker.md",
            f"./tasks/{T1}-blocker.md",
            f"tasks//{T1}-blocker.md",
            f"/tasks/{T1}-blocker.md",
            f"{T1}-blocker.md",
            f"tasks/{T4}-deep.md",
            f"{LIST_DIR}/{T4}-deep.md",
        )
        for target in unresolved:
            with self.subTest(target):
                self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="open", labels=["area/auth"], deps=[target])
                row = self.recall_json("--label", "area/auth")["tasks"][0]
                self.assertTrue(row["blocked"])
                self.assertEqual(row["blocking_dependencies"], [{"target": target, "state": "unresolved"}])
        for target in (f"tasks/{T1}-old-title.md", f"{LIST2_DIR}/{T4}-deep.md", f"{LIST2_DIR}/{T4}-renamed.md"):
            with self.subTest(target):
                self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="open", labels=["area/auth"], deps=[target])
                self.assertFalse(self.recall_json("--label", "area/auth")["tasks"][0]["blocked"],
                                 "a stale basename in the correct folder still resolves")

    def test_labels_never_affect_blocked(self):
        self.store.task(T2, "waiter", folder=LIST_DIR, task_list=LIST, status="open", labels=["area/unblocked"])
        row = self.recall_json("--label", "area/unblocked")["tasks"][0]
        self.assertFalse(row["blocked"])
        self.assertEqual(row["blocking_dependencies"], [])

    def test_omitted_labels_recall_as_empty_list(self):
        row = self.recall_json("--status", "open")["tasks"][1]
        self.assertEqual((row["ulid"], row["labels"]), (T4, []))


if __name__ == "__main__":
    unittest.main()
