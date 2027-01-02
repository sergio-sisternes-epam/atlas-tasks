#!/usr/bin/env python3
"""atlas-tasks: validate and recall faceted task labels (pin 24).

Usage:
  labels.py validate --root <atlas-root> [--taxonomy <path>]
  labels.py recall   --root <atlas-root> [--taxonomy <path>] [--label <token>]...
                     [--facet <facet>]... [--status open|in_progress|done|cancelled] [--json]

- Read-only. Never writes, renames or normalises a file.
- Discovery walks `tasks` pointers from tasks/index.md only (pins 20 and 22).
  Generated index.md files, body links, dependency edges and directory scans
  are never used to find pages. Any broken, ambiguous, symlinked, cyclic or
  duplicate pointer fails the whole run, even outside a recall filter.
- Taxonomy: --taxonomy <path>, else <root>/tasks/labels.yml when present, else
  unconfigured defaults (syntax, reserved-token guard, cap 5).
- Derived blocked (pin 9) is computed over every reachable task before any
  recall filter is applied, and is reported apart from task_status and labels.
Exit: 0 valid (including zero recall matches); 1 invalid task or graph data;
      2 usage, root, taxonomy or missing-dependency error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter, deque
from dataclasses import dataclass, field
from pathlib import Path

try:
    import yaml
except ImportError:  # fail closed: never guess labels or membership with a hand parser
    print("error: PyYAML is required (pip install pyyaml)", file=sys.stderr)
    sys.exit(2)

SEGMENT = r"[a-z0-9]+(?:-[a-z0-9]+)*"
SEGMENT_RE = re.compile(rf"^{SEGMENT}\Z")
TOKEN_RE = re.compile(rf"^({SEGMENT})(?:/({SEGMENT}))?\Z")
ULID = r"[0-9A-HJKMNP-TV-Z]{26}"
ULID_RE = re.compile(rf"^{ULID}\Z")
TASK_URI_RE = re.compile(rf"^atlas://(.+)/tasks/({ULID})\Z")
TASK_FILE_RE = re.compile(rf"^({ULID})-{SEGMENT}\.md\Z")
LIST_DIR_RE = re.compile(rf"^({ULID})-{SEGMENT}\Z")
LIST_FILE_RE = re.compile(rf"^({ULID})-{SEGMENT}\.task-list\.md\Z")
POINTER_PATH_RE = re.compile(rf"^(?:[^/]+/)*({ULID})-{SEGMENT}\.md\Z")
FRONTMATTER_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)

TASK_STATUSES = ("open", "in_progress", "done", "cancelled")
ACTIVE_STATUSES = frozenset({"open", "in_progress"})


def is_active(task_status) -> bool:
    # Malformed (non-string) statuses are reported elsewhere; never raise on them.
    return isinstance(task_status, str) and task_status in ACTIVE_STATUSES


RESERVED_FACETS = frozenset({"status", "task-status"})
BLOCKED = "blocked"
LIFECYCLE_VALUES = frozenset({"open", "done", "in-progress", "in_progress", "cancelled", "canceled"})
LIFECYCLE_FACETS = frozenset({"stage", "workflow", "state"})
DEFAULT_MAX_LABELS = 5
TAXONOMY_FILE = "labels.yml"
TAXONOMY_KEYS = frozenset({"version", "max_labels_per_task", "allow_unknown_facets", "allow_flat", "flat_allowed", "facets"})
FACET_KEYS = frozenset({"cardinality", "required", "values", "open_values"})
CARDINALITIES = ("single", "multi")

YAML_TAG = "tag:yaml.org,2002:"
ALLOWED_YAML_TAGS = frozenset(YAML_TAG + t for t in ("str", "int", "float", "bool", "null", "timestamp", "seq", "map"))
MERGE_TAG = YAML_TAG + "merge"


class FatalError(Exception):
    """CLI, root, taxonomy or dependency problem (exit 2)."""


class TaxonomyError(FatalError):
    pass


class PageError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class LabelPatchError(ValueError):
    """A label write request that must be rejected before any file mutation."""

    def __init__(self, problems: list[tuple[str, str]]):
        super().__init__("; ".join(f"{c}: {m}" for c, m in problems))
        self.problems = problems


# ---------------------------------------------------------------------------
# Strict YAML: no duplicate keys, aliases, anchors, merge keys or unsupported tags
# ---------------------------------------------------------------------------
class StrictYAMLError(yaml.YAMLError):
    pass


def _at(mark) -> str:
    return f" (line {mark.line + 1}, column {mark.column + 1})" if mark is not None else ""


class StrictLoader(yaml.SafeLoader):
    def compose_node(self, parent, index):
        event = self.peek_event()
        if isinstance(event, yaml.AliasEvent):
            raise StrictYAMLError(f"YAML aliases are not allowed{_at(event.start_mark)}")
        if getattr(event, "anchor", None) is not None:
            raise StrictYAMLError(f"YAML anchors are not allowed{_at(event.start_mark)}")
        return super().compose_node(parent, index)

    def construct_object(self, node, deep=False):
        if node.tag == MERGE_TAG:
            raise StrictYAMLError(f"YAML merge keys (<<) are not allowed{_at(node.start_mark)}")
        if node.tag not in ALLOWED_YAML_TAGS:
            raise StrictYAMLError(f"unsupported YAML tag {node.tag}{_at(node.start_mark)}")
        try:
            return super().construct_object(node, deep=deep)
        except (ValueError, TypeError, OverflowError, LookupError) as e:
            # PyYAML scalar constructors (an impossible date, `!!int invalid`, `!!bool maybe`)
            # raise plain ValueError/KeyError; report them as YAML errors so callers fail closed.
            raise StrictYAMLError(f"invalid {node.tag.rsplit(':', 1)[-1]} value {node.value!r}{_at(node.start_mark)}: "
                                  f"{_one_line(e)}") from None

    def construct_mapping(self, node, deep=False):
        if isinstance(node, yaml.MappingNode):
            seen: set = set()
            for key_node, _ in node.value:
                if key_node.tag == MERGE_TAG:
                    raise StrictYAMLError(f"YAML merge keys (<<) are not allowed{_at(key_node.start_mark)}")
                key = self.construct_object(key_node, deep=True)
                try:
                    duplicate = key in seen
                except TypeError:
                    raise StrictYAMLError(f"unhashable mapping key{_at(key_node.start_mark)}") from None
                if duplicate:
                    raise StrictYAMLError(f"duplicate mapping key {key!r}{_at(key_node.start_mark)}")
                seen.add(key)
        return super().construct_mapping(node, deep=deep)


def strict_load(text: str):
    """Parse one YAML document with StrictLoader. Raises yaml.YAMLError (never a bare ValueError)."""
    try:
        return yaml.load(text, Loader=StrictLoader)  # noqa: S506 - StrictLoader subclasses SafeLoader
    except (ValueError, TypeError, OverflowError, LookupError) as e:
        raise StrictYAMLError(f"invalid YAML scalar: {_one_line(e)}") from None


def _one_line(err: Exception) -> str:
    return " ".join(str(err).split())


# ---------------------------------------------------------------------------
# Tokens and taxonomy
# ---------------------------------------------------------------------------
def split_token(token: str) -> tuple[str | None, str]:
    """(facet, value) for `<facet>/<value>`; (None, token) for a flat token."""
    m = TOKEN_RE.match(token)
    if not m:
        raise ValueError(f"not a label token: {token!r}")
    return (m.group(1), m.group(2)) if m.group(2) is not None else (None, m.group(1))


def _yaml_type(value) -> str:
    names = {bool: "boolean", int: "integer", float: "float", type(None): "null", list: "sequence", dict: "mapping"}
    return names.get(type(value), type(value).__name__)


def token_problems(token) -> list[tuple[str, str]]:
    """Taxonomy-independent rules: type, grammar, reserved namespaces, exact `blocked`, lifecycle values."""
    if not isinstance(token, str):
        return [("labels-type", f"label {token!r} is a YAML {_yaml_type(token)}, not a string; quote it (no coercion)")]
    m = TOKEN_RE.match(token)
    if not m:
        tail = token.rsplit("/", 1)[-1]
        if tail in LIFECYCLE_VALUES:
            return [("label-lifecycle", f"{token!r} encodes the task_status value {tail!r}; set task_status instead (labels never carry lifecycle)")]
        return [("label-syntax", f"{token!r} is not a lowercase kebab-case `<facet>/<value>` or flat token (no normalisation is applied)")]
    facet, value = (m.group(1), m.group(2)) if m.group(2) is not None else (None, m.group(1))
    problems = []
    if facet in RESERVED_FACETS:
        problems.append(("label-reserved", f"{token}: the `{facet}/*` namespace is reserved; task_status is the only lifecycle field"))
    if facet == BLOCKED or value == BLOCKED:
        problems.append(("label-blocked", f"{token}: blocked is derived from relates_to kind: dependency (pin 9) and is never stored as a label"))
    elif value in LIFECYCLE_VALUES and (facet is None or facet in LIFECYCLE_FACETS):
        problems.append(("label-lifecycle", f"{token}: {value!r} is a task_status value; set task_status instead"))
    return problems


@dataclass(frozen=True)
class Facet:
    name: str
    cardinality: str
    required: bool = False
    values: tuple[str, ...] = ()
    open_values: bool = False


@dataclass(frozen=True)
class Taxonomy:
    source: str | None = None
    max_labels_per_task: int = DEFAULT_MAX_LABELS
    allow_unknown_facets: bool = True
    allow_flat: bool = True
    flat_allowed: frozenset = frozenset()
    facets: dict = field(default_factory=dict)

    @property
    def configured(self) -> bool:
        return self.source is not None


UNCONFIGURED = Taxonomy()


def _bool(raw: dict, key: str, default: bool, where: str) -> bool:
    if key not in raw:
        return default
    v = raw[key]
    if not isinstance(v, bool):
        raise TaxonomyError(f"{where}: `{key}` must be true or false, got {v!r}")
    return v


def parse_taxonomy(text: str, source: str) -> Taxonomy:
    """Parse and validate a tasks/labels.yml document. Raises TaxonomyError."""
    try:
        doc = strict_load(text)
    except yaml.YAMLError as e:
        raise TaxonomyError(f"{source}: malformed YAML: {_one_line(e)}") from None
    if doc is None:
        raise TaxonomyError(f"{source}: empty taxonomy (delete the file for unconfigured mode)")
    if not isinstance(doc, dict):
        raise TaxonomyError(f"{source}: taxonomy must be a YAML mapping")
    unknown = sorted(str(k) for k in doc if k not in TAXONOMY_KEYS)
    if unknown:
        raise TaxonomyError(f"{source}: unknown key(s) {unknown}; allowed {sorted(TAXONOMY_KEYS)}")
    version = doc.get("version")
    if type(version) is not int or version != 1:
        raise TaxonomyError(f"{source}: `version` must be 1, got {version!r}")
    cap = doc.get("max_labels_per_task", DEFAULT_MAX_LABELS)
    if type(cap) is not int or cap < 1:
        raise TaxonomyError(f"{source}: `max_labels_per_task` must be a positive integer (not a boolean), got {cap!r}")
    allow_unknown = _bool(doc, "allow_unknown_facets", False, source)
    allow_flat = _bool(doc, "allow_flat", False, source)

    flat_raw = doc.get("flat_allowed", [])
    if not isinstance(flat_raw, list):
        raise TaxonomyError(f"{source}: `flat_allowed` must be a list of flat tokens")
    for tok in flat_raw:
        if not isinstance(tok, str) or not SEGMENT_RE.match(tok):
            raise TaxonomyError(f"{source}: `flat_allowed` entry {tok!r} is not a flat kebab-case token")
        bad = token_problems(tok)
        if bad:
            raise TaxonomyError(f"{source}: `flat_allowed` entry {tok!r} is reserved: {bad[0][1]}")
    if len(set(flat_raw)) != len(flat_raw):
        raise TaxonomyError(f"{source}: `flat_allowed` has duplicate entries")

    facets_raw = doc.get("facets", {})
    if not isinstance(facets_raw, dict):
        raise TaxonomyError(f"{source}: `facets` must be a mapping of facet name to settings")
    facets: dict[str, Facet] = {}
    for name, spec in facets_raw.items():
        where = f"{source}: facet {name!r}"
        if not isinstance(name, str) or not SEGMENT_RE.match(name):
            raise TaxonomyError(f"{where}: facet names are lowercase kebab-case strings")
        if name in RESERVED_FACETS or name == BLOCKED:
            raise TaxonomyError(f"{where}: `{name}/*` is reserved and cannot be declared")
        if not isinstance(spec, dict):
            raise TaxonomyError(f"{where}: settings must be a mapping")
        unknown = sorted(str(k) for k in spec if k not in FACET_KEYS)
        if unknown:
            raise TaxonomyError(f"{where}: unknown key(s) {unknown}; allowed {sorted(FACET_KEYS)}")
        card = spec.get("cardinality")
        if card not in CARDINALITIES:
            raise TaxonomyError(f"{where}: `cardinality` must be `single` or `multi`, got {card!r}")
        required = _bool(spec, "required", False, where)
        open_values = _bool(spec, "open_values", False, where)
        values = spec.get("values", [])
        if not isinstance(values, list):
            raise TaxonomyError(f"{where}: `values` must be a list")
        for v in values:
            if not isinstance(v, str) or not SEGMENT_RE.match(v):
                raise TaxonomyError(f"{where}: value {v!r} is not a lowercase kebab-case string")
            bad = token_problems(f"{name}/{v}")
            if bad:
                raise TaxonomyError(f"{where}: value {v!r} is reserved: {bad[0][1]}")
        if len(set(values)) != len(values):
            raise TaxonomyError(f"{where}: `values` has duplicate entries")
        if open_values and values:
            raise TaxonomyError(f"{where}: `open_values: true` contradicts a non-empty `values` list")
        if not open_values and not values:
            raise TaxonomyError(f"{where}: a closed facet needs a non-empty `values` list (or set `open_values: true`)")
        facets[name] = Facet(name, card, required, tuple(values), open_values)
    required_count = sum(1 for f in facets.values() if f.required)
    if required_count > cap:
        raise TaxonomyError(f"{source}: {required_count} required facets cannot fit max_labels_per_task {cap}")
    return Taxonomy(source, cap, allow_unknown, allow_flat, frozenset(flat_raw), facets)


def load_taxonomy(root: Path, explicit: str | None) -> Taxonomy:
    """Explicit --taxonomy must exist. Only a genuinely absent default file means unconfigured."""
    if explicit is not None:
        path = Path(explicit)
        source = explicit
        current = Path(path.anchor) if path.is_absolute() else Path.cwd()
        for component in path.parts:
            if component in (path.anchor, ".", ""):
                continue
            if component == "..":
                current = current.parent
                continue
            current = current / component
            if current.is_symlink():
                raise TaxonomyError(f"--taxonomy {explicit}: symlinks are not followed")
        if not path.exists():
            raise TaxonomyError(f"--taxonomy {explicit}: file not found")
        if not path.is_file():
            raise TaxonomyError(f"--taxonomy {explicit}: not a regular file")
    else:
        path = root / "tasks" / TAXONOMY_FILE
        source = f"tasks/{TAXONOMY_FILE}"
        if not path.exists() and not path.is_symlink():
            return UNCONFIGURED
        if path.is_symlink() or (root / "tasks").is_symlink():
            raise TaxonomyError(f"{source}: symlinks are not followed")
        if not path.is_file():
            raise TaxonomyError(f"{source}: not a regular file")
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise TaxonomyError(f"{source}: unreadable: {_one_line(e)}") from None
    return parse_taxonomy(text, source)


# ---------------------------------------------------------------------------
# Label rules
# ---------------------------------------------------------------------------
_OMITTED = object()


def _duplicate_labels(tokens: list[str]) -> list[str]:
    return sorted(tok for tok, count in Counter(tokens).items() if count > 1)


def label_problems(raw, *, present: bool = True, task_status=None, taxonomy: Taxonomy = UNCONFIGURED) -> list[tuple[str, str]]:
    """Every pin 24 problem with one task's `labels` value (final state)."""
    if not present:
        labels: list = []
    elif raw is None:
        return [("labels-type", "`labels: null` is not allowed; omit the key or write `labels: []`")]
    elif not isinstance(raw, list):
        return [("labels-type", f"`labels` must be a YAML list of strings, got a {_yaml_type(raw)}")]
    else:
        labels = raw
    problems: list[tuple[str, str]] = []
    valid: list[str] = []
    for tok in labels:
        bad = token_problems(tok)
        problems.extend(bad)
        if not bad:
            valid.append(tok)
    strings = [t for t in labels if isinstance(t, str)]
    dupes = _duplicate_labels(strings)
    if dupes:
        problems.append(("label-duplicate", f"duplicate label(s) {dupes}"))
    if len(strings) == len(labels) and labels != sorted(labels):
        problems.append(("label-order", f"labels are not in canonical ascending ASCII order; expected {sorted(labels)}"))
    if len(labels) > taxonomy.max_labels_per_task:
        problems.append(("label-cap", f"{len(labels)} labels exceed max_labels_per_task {taxonomy.max_labels_per_task} (flat and faceted labels count equally)"))
    if not taxonomy.configured:
        return problems
    per_facet: dict[str, list[str]] = {}
    for tok in valid:
        facet, value = split_token(tok)
        if facet is None:
            if not taxonomy.allow_flat and tok not in taxonomy.flat_allowed:
                problems.append(("label-flat", f"{tok}: flat labels need `allow_flat: true` or a `flat_allowed` entry"))
            continue
        per_facet.setdefault(facet, []).append(tok)
        spec = taxonomy.facets.get(facet)
        if spec is None:
            if not taxonomy.allow_unknown_facets:
                problems.append(("label-unknown-facet", f"{tok}: facet `{facet}` is not declared in {taxonomy.source}"))
            continue
        if not spec.open_values and value not in spec.values:
            problems.append(("label-value", f"{tok}: `{value}` is not an allowed `{facet}` value {list(spec.values)}"))
    for name, spec in sorted(taxonomy.facets.items()):
        toks = sorted(set(per_facet.get(name, [])))
        if spec.cardinality == "single" and len(toks) > 1:
            problems.append(("label-single-select", f"single-select facet `{name}` has {len(toks)} values {toks}"))
        if spec.required and is_active(task_status) and not toks:
            problems.append(("label-required", f"required facet `{name}` is missing on an active ({task_status}) task"))
    return problems


def apply_label_patch(current, *, present: bool = True, add=_OMITTED, remove=_OMITTED, replace=_OMITTED,
                      task_status=None, taxonomy: Taxonomy = UNCONFIGURED) -> list[str]:
    """Reference semantics for add/update label writes (pin 24).

    1. Validate the request on its own (no partial merge): lists, tokens, duplicates,
       add/remove overlap, and more than one value for a single-select facet.
    2. Merge: `replace` sets the whole list; otherwise drop `remove`, then each
       added single-select token replaces any existing value of its facet.
    3. Validate the final state (cap, taxonomy, required facets for the
       resulting task_status) and return it in canonical order. This step runs
       even for an empty request: a new task with no labels, a status-only change
       or a reopen must still satisfy required facets. Pass `present=False` when
       the task omits `labels` (it is treated as `[]`).
    Raises LabelPatchError and returns nothing when any step fails.
    """
    if not present:
        current = []
    for name, value in (("add", add), ("remove", remove), ("replace", replace)):
        if value is not _OMITTED and not isinstance(value, list):
            raise LabelPatchError([("labels-type", f"`{name}` must be a list of strings, got {_yaml_type(value)}")])
    if add is _OMITTED:
        add = []
    if remove is _OMITTED:
        remove = []
    if replace is not _OMITTED and (add or remove):
        raise LabelPatchError([("label-patch", "use either a full replacement or add/remove, not both")])
    incoming = replace if replace is not _OMITTED else add
    problems: list[tuple[str, str]] = []
    for tok in incoming:
        problems.extend(token_problems(tok))
    # Removing an existing invalid label is a corrective write, so only the type is checked.
    for tok in remove:
        if not isinstance(tok, str):
            problems.append(("labels-type", f"cannot remove non-string label {tok!r}"))
    if problems:
        raise LabelPatchError(problems)
    for tokens in (incoming, remove):
        dupes = _duplicate_labels(tokens)
        if dupes:
            problems.append(("label-duplicate", f"request repeats a label: {dupes}"))
    overlap = sorted(set(add) & set(remove))
    if overlap:
        problems.append(("label-patch", f"request both adds and removes {overlap}"))
    single = {n for n, f in taxonomy.facets.items() if f.cardinality == "single"} if taxonomy.configured else set()
    by_facet: dict[str, set[str]] = {}
    for tok in incoming:
        facet, _ = split_token(tok)
        if facet in single:
            by_facet.setdefault(facet, set()).add(tok)
    for facet, toks in sorted(by_facet.items()):
        if len(toks) > 1:
            problems.append(("label-single-select", f"request sets {len(toks)} values for single-select facet `{facet}`: {sorted(toks)}"))
    if problems:
        raise LabelPatchError(problems)
    if replace is not _OMITTED:
        result = incoming
    else:
        if current is None or not isinstance(current, list) or not all(isinstance(t, str) for t in current):
            raise LabelPatchError([("labels-type", "existing labels are malformed; send a full replacement")])
        result = [t for t in current if t not in remove]
        for tok in add:
            facet, _ = split_token(tok)
            if facet in single:
                result = [t for t in result if not t.startswith(f"{facet}/")]
            if tok not in result:
                result.append(tok)
    result = sorted(result)
    final = label_problems(result, present=True, task_status=task_status, taxonomy=taxonomy)
    if final:
        raise LabelPatchError(final)
    return result


# ---------------------------------------------------------------------------
# Pointer walk (pin 22)
# ---------------------------------------------------------------------------
@dataclass
class Issue:
    where: str
    code: str
    message: str

    def render(self) -> str:
        return f"error: {self.where}: {self.code}: {self.message}"


@dataclass
class TaskRecord:
    ulid: str
    task_id: str
    title: object
    task_status: object
    labels_present: bool
    labels: object
    dependencies: list[str]
    task_list: str | None
    path: str


@dataclass
class Walk:
    atlas_id: str
    tasks: dict[str, TaskRecord] = field(default_factory=dict)
    list_count: int = 0
    issues: list[Issue] = field(default_factory=list)


def canonical_atlas_id(aid) -> bool:
    if not isinstance(aid, str) or not aid or aid != aid.strip() or "://" in aid:
        return False
    if any(c in aid for c in "?#\\") or any(c.isspace() for c in aid):
        return False
    if aid.endswith(".git"):
        return False
    return all(seg and seg not in (".", "..") for seg in aid.split("/"))


def load_atlas_id(root: Path) -> str:
    """Canonical atlas_id from CONTRACT.json (Atlas 0.13+) or, when absent, SCHEMA.json."""
    for name in ("CONTRACT.json", "SCHEMA.json"):
        p = root / name
        if p.is_symlink():
            raise FatalError(f"{name}: symlinks are not followed")
        if not p.exists():
            continue
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise FatalError(f"{name}: unreadable: {_one_line(e)}") from None
        aid = data.get("atlas_id") if isinstance(data, dict) else None
        if not canonical_atlas_id(aid):
            raise FatalError(f"{name}: atlas_id {aid!r} is not a canonical scheme-free Atlas id")
        return aid
    raise FatalError("--root has neither CONTRACT.json nor SCHEMA.json (not an Atlas root)")


def read_frontmatter(path: Path) -> dict:
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise PageError("page-unreadable", _one_line(e)) from None
    m = FRONTMATTER_RE.match(text.lstrip("\ufeff"))
    if not m:
        raise PageError("frontmatter-missing", "no YAML frontmatter block")
    try:
        meta = strict_load(m.group(1))
    except yaml.YAMLError as e:
        raise PageError("frontmatter-yaml", _one_line(e)) from None
    if not isinstance(meta, dict):
        raise PageError("frontmatter-not-mapping", "frontmatter is not a YAML mapping")
    return meta


def _inside(root: Path, p: Path) -> bool:
    try:
        p.resolve().relative_to(root)
    except (OSError, ValueError):
        return False
    return True


def _prefix_index(folder: Path) -> dict[str, list[Path]]:
    """One pass over an already-reached folder: 26-char ULID prefix -> candidate entries (pin 20 prefix match).

    Only entries a pointer could own are kept (symlinks, folders, `.md` files). Lookups still
    happen only for ULIDs named by a pointer; the index never discovers pages on its own.
    """
    out: dict[str, list[Path]] = {}
    for p in sorted(folder.iterdir(), key=lambda x: x.name):
        n = p.name
        if len(n) < 26:
            continue
        if p.is_symlink() or p.is_dir() or n.endswith(".md"):
            out.setdefault(n[:26], []).append(p)
    return out


def resolve_member(root: Path, folder: Path, ulid: str, cache: dict | None = None) -> tuple[Path, str]:
    """The single physical owner of ULID inside folder: (task file, 'task') or (list file, 'list').

    `cache` (folder -> prefix index) lets one walk enumerate each reached folder once.
    """
    rel_folder = folder.relative_to(root).as_posix() + "/"
    try:
        if cache is None:
            index = _prefix_index(folder)
        else:
            index = cache.get(folder)
            if index is None:
                index = cache[folder] = _prefix_index(folder)
    except OSError as e:
        raise PageError("pointer-unreadable", f"cannot read {rel_folder}: {_one_line(e)}") from None
    cands = index.get(ulid, [])
    if not cands:
        raise PageError("pointer-broken", f"no physical owner for {ulid} in {rel_folder}")
    if len(cands) > 1:
        raise PageError("pointer-ambiguous", f"{ulid} matches {len(cands)} entries in {rel_folder}: {[c.name for c in cands]}")
    p = cands[0]
    if p.is_symlink() or not _inside(root, p):
        raise PageError("pointer-symlink", f"{p.relative_to(root).as_posix()} is a symlink or escapes --root")
    if p.is_dir():
        if not LIST_DIR_RE.match(p.name):
            raise PageError("filename-shape", f"list folder {p.name!r} is not <ULID>-<file-safe-name>")
        try:
            index = _prefix_index(p) if cache is None else cache.get(p)
            if index is None:
                index = cache[p] = _prefix_index(p)
            candidates = index.get(ulid, [])
        except OSError as e:
            raise PageError("pointer-unreadable", f"cannot read {p.name}/: {_one_line(e)}") from None
        if not candidates:
            raise PageError("pointer-broken", f"list folder {p.name}/ has no {ulid}-<name>.task-list.md")
        if len(candidates) > 1:
            raise PageError("pointer-ambiguous", f"list folder {p.name}/ has {len(candidates)} ULID-prefixed entries: {[f.name for f in candidates]}")
        f = candidates[0]
        if not f.name.endswith(".task-list.md"):
            raise PageError("pointer-broken", f"list folder {p.name}/ has no {ulid}-<name>.task-list.md")
        if f.is_symlink() or not _inside(root, f):
            raise PageError("pointer-symlink", f"{f.relative_to(root).as_posix()} is a symlink or escapes --root")
        if not LIST_FILE_RE.match(f.name) or not f.is_file():
            raise PageError("filename-shape", f"list file {f.name!r} is not <ULID>-<file-safe-name>.task-list.md")
        if f.name[:-len(".task-list.md")] != p.name:
            raise PageError("filename-shape", f"list file {f.name!r} does not match folder {p.name!r}")
        return f, "list"
    if p.name.endswith(".task-list.md"):
        raise PageError("filename-shape", f"{p.name}: a task list lives in its own <ULID>-<name>/ folder")
    if not TASK_FILE_RE.match(p.name) or not p.is_file():
        raise PageError("filename-shape", f"{p.name!r} is not <ULID>-<file-safe-name>.md (ULID-only names are retired; run migrate)")
    return p, "task"


def walk_store(root: Path, atlas_id: str) -> Walk:
    """Read-only compliance walk from tasks/index.md. Never discovers by scanning."""
    w = Walk(atlas_id)
    prefix = f"atlas://{atlas_id}/tasks/"

    def issue(where: str, code: str, message: str) -> None:
        w.issues.append(Issue(where, code, message))

    tasks_dir = root / "tasks"
    index = tasks_dir / "index.md"
    if not index.exists() and not index.is_symlink():
        raise FatalError("tasks/index.md not found under --root (mount the overlay first)")
    if tasks_dir.is_symlink() or index.is_symlink() or not _inside(root, index):
        issue("tasks/index.md", "pointer-symlink", "the root task list must not be or sit under a symlink")
        return w
    try:
        meta = read_frontmatter(index)
    except PageError as e:
        issue("tasks/index.md", e.code, str(e))
        return w
    if meta.get("type") != "task-list":
        issue("tasks/index.md", "root-type", f"root must be `type: task-list`, got {meta.get('type')!r}")
    root_uri = meta.get("task_id")
    m = TASK_URI_RE.match(root_uri) if isinstance(root_uri, str) else None
    if not m or m.group(1) != atlas_id:
        issue("tasks/index.md", "root-task-id", f"task_id {root_uri!r} is not atlas://{atlas_id}/tasks/<ULID>")
        return w
    if meta.get("task_list") is not None:
        issue("tasks/index.md", "root-task-list", "the root task list always omits task_list")
    if "labels" in meta:
        issue("tasks/index.md", "labels-on-task-list", "labels are task-only; remove `labels` from task lists (including `labels: []`)")
    w.list_count = 1
    reached = {m.group(2): "tasks/index.md"}
    folders: dict[Path, dict[str, list[Path]]] = {}
    queue: deque = deque([(index, meta, root_uri, ())])
    while queue:
        list_file, list_meta, list_uri, ancestors = queue.popleft()
        lrel = list_file.relative_to(root).as_posix()
        members = list_meta["tasks"] if "tasks" in list_meta else []
        if not isinstance(members, list):
            issue(lrel, "list-tasks-type", "`tasks` must be a list of atlas:// URIs")
            continue
        for uri in members:
            um = TASK_URI_RE.match(uri) if isinstance(uri, str) else None
            if not um:
                issue(lrel, "pointer-uri", f"{uri!r} is not a full atlas://<atlas_id>/tasks/<ULID> URI")
                continue
            if um.group(1) != atlas_id:
                issue(lrel, "pointer-foreign", f"{uri} is not on this Atlas ({atlas_id}); membership is same-Atlas only")
                continue
            ulid = um.group(2)
            if uri == list_uri:
                issue(lrel, "pointer-self-link", f"{uri} lists itself")
                continue
            if uri in ancestors:
                issue(lrel, "pointer-cycle", f"{uri} is an ancestor of this list")
                continue
            if ulid in reached:
                issue(lrel, "pointer-duplicate", f"{uri} is already reachable via {reached[ulid]}")
                continue
            reached[ulid] = lrel
            try:
                path, kind = resolve_member(root, list_file.parent, ulid, folders)
            except PageError as e:
                issue(lrel, e.code, f"{uri}: {e}")
                continue
            mrel = path.relative_to(root).as_posix()
            try:
                mmeta = read_frontmatter(path)
            except PageError as e:
                issue(mrel, e.code, str(e))
                continue
            mtype = mmeta.get("type")
            if mtype not in ("task", "task-list"):
                issue(mrel, "member-type", f"`tasks` targets must be type task or task-list, got {mtype!r}")
                continue
            if (kind == "list") != (mtype == "task-list"):
                issue(mrel, "member-kind", f"frontmatter type {mtype!r} disagrees with the physical {'list folder' if kind == 'list' else 'task file'} shape")
                continue
            if mmeta.get("task_id") != uri:
                issue(mrel, "member-task-id", f"task_id {mmeta.get('task_id')!r} does not match the pointer {uri}")
                continue
            back = mmeta.get("task_list")
            if mtype == "task-list":
                if back != list_uri:
                    issue(mrel, "membership-disagree", f"task_list {back!r} but listed by {list_uri}")
                if "labels" in mmeta:
                    issue(mrel, "labels-on-task-list", "labels are task-only; remove `labels` from task lists (including `labels: []`)")
                w.list_count += 1
                queue.append((path, mmeta, uri, ancestors + (list_uri,)))
                continue
            if not ancestors:
                if back == root_uri:
                    issue(mrel, "membership-root-uri", "a loose task omits task_list (never the root URI)")
                elif back is not None:
                    issue(mrel, "membership-disagree", f"task_list {back!r} but listed loose on tasks/index.md")
            elif back != list_uri:
                issue(mrel, "membership-disagree", f"task_list {back!r} but listed by {list_uri}")
            w.tasks[ulid] = _task_record(mrel, ulid, uri, mmeta, back, issue)
    return w


def _task_record(mrel: str, ulid: str, uri: str, meta: dict, back, issue) -> TaskRecord:
    title = meta.get("title")
    if not isinstance(title, str) or not title.strip():
        issue(mrel, "task-title", "title must be a non-empty string")
    status = meta.get("task_status")
    if status not in TASK_STATUSES:
        issue(mrel, "task-status", f"task_status {status!r} must be one of {'|'.join(TASK_STATUSES)} (no fifth status)")
    if "blocked" in meta:
        issue(mrel, "task-blocked-field", "blocked is derived from relates_to kind: dependency; never store it")
    deps: list[str] = []
    rel = meta.get("relates_to")
    if "relates_to" not in meta:
        rel = []
    elif rel is None:
        issue(mrel, "relates-to-type", "relates_to must be a list of {path, kind} edges, not null")
        deps.append("<invalid relates_to>")
        rel = []
    elif not isinstance(rel, list):
        issue(mrel, "relates-to-type", "relates_to must be a list of {path, kind} edges")
        rel = []
    for edge in rel:
        if not isinstance(edge, dict):
            issue(mrel, "relates-to-type", f"relates_to entry {edge!r} is not a {{path, kind}} mapping")
            continue
        kind = edge.get("kind")
        if not isinstance(kind, str) or not kind.strip():
            issue(mrel, "relates-to-kind", f"relates_to entry {edge!r} needs a non-empty string `kind`")
            continue
        if kind != "dependency" and kind.strip().lower() == "dependency":
            issue(mrel, "relates-to-kind", f"relates_to kind {kind!r} is not exactly `dependency`; fix it rather than ignore the edge")
            continue
        if kind == "dependency":
            target = edge.get("path")
            if not isinstance(target, str) or not target.strip():
                issue(mrel, "dependency-path", f"dependency edge has no string path: {edge!r}")
                continue
            deps.append(target)
    return TaskRecord(ulid, uri, title, status, "labels" in meta, meta.get("labels"), deps, back if isinstance(back, str) else None, mrel)


def check_labels(w: Walk, taxonomy: Taxonomy) -> None:
    for rec in w.tasks.values():
        for code, msg in label_problems(rec.labels, present=rec.labels_present, task_status=rec.task_status, taxonomy=taxonomy):
            w.issues.append(Issue(rec.path, code, msg))


# ---------------------------------------------------------------------------
# Derived blocked (pin 9) and recall
# ---------------------------------------------------------------------------
def dependency_ulid(ref: str, atlas_id: str) -> str | None:
    """Same-Atlas target ULID named by a dependency reference; None for remote or malformed targets.

    This only extracts the ULID. A store-relative pointer path must still match the
    reached physical owner's folder (see resolve_dependency) before it counts.
    """
    ref = ref.strip()
    m = TASK_URI_RE.match(ref)
    if m:
        return m.group(2) if m.group(1) == atlas_id else None
    if ULID_RE.match(ref):
        return ref
    m = POINTER_PATH_RE.match(ref)
    if m and "://" not in ref and not ref.endswith(".task-list.md"):
        return m.group(1)
    return None


def _pointer_folder(ref: str) -> str | None:
    """Store-relative folder of a pointer path, or None when the path is not canonical.

    Rejects absolute paths, backslashes and `.`/`..`/empty segments so a reference can
    never escape --root or name a folder by an alias.
    """
    if "\\" in ref or ref.startswith("/"):
        return None
    parts = ref.split("/")
    if any(seg in ("", ".", "..") for seg in parts):
        return None
    return "/".join(parts[:-1])


def resolve_dependency(ref: str, w: Walk) -> TaskRecord | None:
    """The reachable task a dependency reference names, or None (unresolved, blocks).

    `atlas://` ids and bare ULIDs resolve by identity. A pointer path resolves only when its
    folder is the folder that physically owns the reached task; within that folder the
    basename may be stale (pin 20 ULID-prefix match). A path outside --root, in another or a
    missing folder, or that merely shares the ULID in its basename stays unresolved.
    """
    target = dependency_ulid(ref, w.atlas_id)
    other = w.tasks.get(target) if target else None
    if other is None:
        return None
    ref = ref.strip()
    if TASK_URI_RE.match(ref) or ULID_RE.match(ref):
        return other
    folder = _pointer_folder(ref)
    if folder is None or folder != other.path.rsplit("/", 1)[0]:
        return None
    return other


def derive_blocked(w: Walk) -> dict[str, list[dict]]:
    """ULID -> blocking dependencies over the complete reachable registry.

    A dependency blocks while its target task is open or in_progress. A target
    that is remote (never mounted implicitly), unreachable, a task list,
    malformed, or a pointer path that does not resolve to the reached owner's
    folder is unresolved and blocks (fail closed).
    """
    out: dict[str, list[dict]] = {}
    for ulid, rec in w.tasks.items():
        blockers = []
        for ref in rec.dependencies:
            other = resolve_dependency(ref, w)
            if other is None:
                blockers.append({"target": ref, "state": "unresolved"})
            elif is_active(other.task_status):
                blockers.append({"target": ref, "state": other.task_status})
        out[ulid] = blockers
    return out


def task_facets(labels: list[str]) -> set[str]:
    return {split_token(t)[0] for t in labels if TOKEN_RE.match(t) and "/" in t}


def recall(w: Walk, labels=(), facets=(), status=None) -> list[dict]:
    blocking = derive_blocked(w)
    rows = []
    for ulid in sorted(w.tasks):
        rec = w.tasks[ulid]
        have = list(rec.labels) if rec.labels_present else []
        if any(tok not in have for tok in labels):
            continue
        if facets and not set(facets) <= task_facets(have):
            continue
        if status is not None and rec.task_status != status:
            continue
        rows.append({
            "ulid": ulid,
            "task_id": rec.task_id,
            "title": rec.title,
            "task_status": rec.task_status,
            "blocked": bool(blocking[ulid]),
            "blocking_dependencies": blocking[ulid],
            "labels": have,
            "task_list": rec.task_list,
        })
    return rows


def check_filters(labels: list[str], facets: list[str]) -> None:
    for tok in labels:
        bad = token_problems(tok)
        if bad:
            hint = "; read the derived `blocked` field instead" if bad[0][0] == "label-blocked" else ""
            raise FatalError(f"--label {tok!r}: {bad[0][1]}{hint}")
    for facet in facets:
        if not SEGMENT_RE.match(facet):
            raise FatalError(f"--facet {facet!r} is not a lowercase kebab-case facet name")
        if facet in RESERVED_FACETS or facet == BLOCKED:
            raise FatalError(f"--facet {facet!r} is reserved and never stored; use --status or the derived `blocked` field")


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="labels.py", description="Validate and recall atlas-tasks faceted labels (pin 24). Read-only.")
    sub = ap.add_subparsers(dest="command", required=True)
    for name, help_text in (("validate", "validate every reachable task's labels and the pointer graph"),
                            ("recall", "list reachable tasks filtered by labels, facets and status")):
        p = sub.add_parser(name, help=help_text)
        p.add_argument("--root", required=True, help="Atlas root (holds CONTRACT.json or SCHEMA.json and tasks/index.md)")
        p.add_argument("--taxonomy", default=None, help="taxonomy file (default: <root>/tasks/labels.yml when present)")
        if name == "recall":
            p.add_argument("--label", action="append", default=[], help="exact label token; repeat for AND")
            p.add_argument("--facet", action="append", default=[], help="exact facet name; repeat for AND")
            p.add_argument("--status", choices=TASK_STATUSES, default=None)
            p.add_argument("--json", action="store_true", help="deterministic JSON on stdout")
    return ap


def _yes(flag: bool) -> str:
    return "yes" if flag else "no"


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    args = build_parser().parse_args(argv)
    try:
        root = Path(args.root)
        if not root.is_dir():
            raise FatalError(f"--root {args.root}: not a directory")
        root = root.resolve()
        atlas_id = load_atlas_id(root)
        taxonomy = load_taxonomy(root, args.taxonomy)
        if args.command == "recall":
            check_filters(args.label, args.facet)
        walk = walk_store(root, atlas_id)
    except FatalError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    check_labels(walk, taxonomy)
    if walk.issues:
        for item in walk.issues:
            print(item.render(), file=sys.stderr)
        tail = "; no result set emitted" if args.command == "recall" else ""
        print(f"summary: {len(walk.issues)} problem(s){tail}", file=sys.stderr)
        return 1
    tax_name = taxonomy.source or "none (unconfigured defaults)"
    if args.command == "validate":
        print(f"ok: {len(walk.tasks)} task(s) and {walk.list_count} task list(s) reachable from tasks/index.md; "
              f"labels valid (taxonomy: {tax_name}; max_labels_per_task {taxonomy.max_labels_per_task})")
        return 0
    rows = recall(walk, args.label, args.facet, args.status)
    if args.json:
        payload = {
            "atlas_id": atlas_id,
            "taxonomy": taxonomy.source,
            "filters": {"labels": sorted(set(args.label)), "facets": sorted(set(args.facet)), "status": args.status},
            "reachable_tasks": len(walk.tasks),
            "count": len(rows),
            "tasks": rows,
        }
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=False))
        return 0
    for r in rows:
        shown = ", ".join(r["labels"]) or "(none)"
        print(f"- {r['title']} — {r['ulid']} | task_status: {r['task_status']} | blocked: {_yes(r['blocked'])} | labels: {shown}")
    print(f"matches: {len(rows)} of {len(walk.tasks)} reachable task(s) (taxonomy: {tax_name})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
