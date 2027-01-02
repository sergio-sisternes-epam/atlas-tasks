# Faceted labels (pin 24, v0.8.0)

Optional classification for `type: task` pointer pages. Labels describe a task along orthogonal **facets** — for example work type, area, priority, or a single-select workflow stage — without touching lifecycle, ownership, hierarchy, membership or dependencies.

- `task_status` stays the only lifecycle field: `open` | `in_progress` | `done` | `cancelled` (pin 10). A label never sets, mirrors or transitions it.
- Blocked stays derived from `relates_to` `kind: dependency` (pin 9). It is never stored as a field or a label, and labels have **zero** influence on it.
- Labels are opt-in. A store with no `labels` fields and no `tasks/labels.yml` behaves exactly as v0.7.
- `SCHEMA.overlay.json` is unchanged. `labels` is a skill-enforced field on core `task`, like `assignees` or `task_list`.

Load this module from paths **add**, **update**, **complete** and **list** whenever a request mentions labels, facets or a label taxonomy.

## 1. The `labels` field

| Where | Rule |
|---|---|
| `type: task` | Optional. Omit it, or write `labels: []`, when the task has no labels. |
| `type: task-list` (root `tasks/index.md` and nested lists) | **Rejected**, including `labels: []`. Lists stay structural containers: no inheritance, no effective labels. |

Value shape (strict, no coercion):

- Omitted → no labels.
- A YAML list of strings → labels.
- `labels: null`, a scalar (`labels: type/bug`), a mapping, or any non-string item (`true`, `123`, `null`, `on`, a date) → rejected. Never apply `str()` to make an item fit.
- Quote ambiguous tokens (`'on'`, `'no'`, `'123'`). Prefer a block sequence when the list is populated:

```yaml
labels:
  - area/auth
  - priority/p1
  - stage/needs-triage
  - type/bug
```

## 2. Token syntax

| Kind | Grammar | Examples |
|---|---|---|
| Faceted (preferred) | `<facet>/<value>`, each part `^[a-z0-9]+(-[a-z0-9]+)*$` | `type/bug`, `area/open-source`, `stage/in-review` |
| Flat | `^[a-z0-9]+(-[a-z0-9]+)*$` | `breaking-change`, `good-first-issue` |

Lowercase ASCII kebab-case with at most one `/`. Uppercase, whitespace, underscores, empty parts, extra slashes and trailing newlines are **rejected, never normalised** (`Type/Bug`, `type bug`, `type//bug`, `type/bug/x`, `type_bug`).

## 3. Reserved tokens (always enforced; no taxonomy can override them)

| Rule | Rejected | Still allowed |
|---|---|---|
| Status namespaces | `status/*`, `task-status/*` (every value, and as a taxonomy facet name) | — use `task_status` |
| Exact `blocked` | flat `blocked`, any `<facet>/blocked` (`area/blocked`, `custom/blocked`), any `blocked/*` facet (`blocked/true`) | `area/unblocked`, `type/blocked-content`, `stage/blocked-review`, `blocked-by-design` |
| Lifecycle values (`open`, `done`, `in-progress`, `in_progress`, `cancelled`, `canceled`) | flat, or under `stage/*`, `workflow/*`, `state/*` (`stage/open`, `workflow/done`, `state/cancelled`) | under other facets: `area/open`, `area/open-source`, `type/done-definition`; workflow values such as `stage/ready`, `stage/in-review` |

The `blocked` rule compares whole components only — never substrings. Lexical rules cannot catch every synonym, so the hard guarantee is behavioural: **labels never take part in blocked derivation**. A request to "label it blocked" is answered with a `relates_to` `kind: dependency` edge to the blocking task.

## 4. Optional store taxonomy: `tasks/labels.yml`

A store opts into strict taxonomy enforcement by placing `tasks/labels.yml` beside `tasks/index.md`. It is plain YAML (not Markdown), so Atlas compile ignores it.

```yaml
version: 1
max_labels_per_task: 5        # positive integer; default 5
allow_unknown_facets: false   # default false when the file exists
allow_flat: false             # default false when the file exists
flat_allowed: [breaking-change]
facets:
  stage:                      # single-select workflow facet (NOT task_status)
    cardinality: single
    values: [needs-triage, needs-design, ready, in-review]
  type:
    cardinality: single
    required: true            # active tasks need exactly one type/* label
    values: [bug, feature, docs, refactor, chore, research]
  area:
    cardinality: multi
    open_values: true         # any kebab-case value
  priority:
    cardinality: single
    values: [p0, p1, p2, p3]
```

| Key | Type | Default | Meaning |
|---|---|---|---|
| `version` | integer | required | Must be `1`. |
| `max_labels_per_task` | integer ≥ 1 | `5` | Hard cap on `len(labels)`; flat and faceted tokens count equally. Booleans are rejected (`true` is not `1`). |
| `allow_unknown_facets` | boolean | `false` | When `false`, a `<facet>/<value>` whose facet is not declared is rejected. |
| `allow_flat` | boolean | `false` | When `true`, any valid, non-reserved flat token is allowed. |
| `flat_allowed` | list of flat tokens | `[]` | Flat tokens allowed when `allow_flat` is `false`. |
| `facets` | mapping | `{}` | Facet name → settings below. |
| `facets.<f>.cardinality` | `single` \| `multi` | required | `single`: at most one `<f>/*` label. `multi`: any number of distinct `<f>/*` labels. |
| `facets.<f>.required` | boolean | `false` | Active tasks must carry the facet: exactly one value for `single`, at least one for `multi` (section 5.3). |
| `facets.<f>.values` | list of kebab-case values | `[]` | Allowed values of a closed facet. Must be non-empty when `open_values` is `false`. |
| `facets.<f>.open_values` | boolean | `false` | `true` allows any valid value. Contradicts a non-empty `values` list. |

The taxonomy fails closed (helper exit `2`; write paths stop) when it is empty, unreadable, a symlink, not a mapping, has an unknown key at either level, has `version` other than integer `1`, a non-positive, float, string or boolean cap, a missing or unknown `cardinality`, duplicate or malformed values, a closed facet without values, `open_values: true` with values, a reserved facet name (`status`, `task-status`, `blocked`), a lifecycle value in `stage`/`workflow`/`state`, a reserved `flat_allowed` entry, more `required` facets than the cap, or any strict-YAML violation (duplicate keys, anchors/aliases, `<<` merge keys, tags other than plain YAML scalars, sequences and mappings, or a scalar that cannot be constructed such as `2026-02-30` or `!!int invalid`). Only a genuinely **absent** file means unconfigured mode.

### Unconfigured store (no `tasks/labels.yml`)

| Rule | Applies? |
|---|---|
| Value shape, token syntax, reserved tokens, no duplicates, canonical order | yes |
| Cap | yes, default `5` |
| Flat labels | allowed |
| Facets | any facet, any value, no cardinality, nothing required |

## 5. Rules for a task's final labels

Every write path and the validator check the complete final list:

1. Value shape and string items (section 1).
2. Token syntax (section 2) and reserved tokens (section 3).
3. No duplicate tokens.
4. Canonical order (5.1).
5. Cap: `len(labels) <= max_labels_per_task`. No automatic eviction or truncation.
6. Flat precedence (5.2).
7. Facet declared, unless `allow_unknown_facets: true`.
8. Value allowed for closed facets.
9. At most one value per `single` facet.
10. Required facets for active tasks (5.3).

### 5.1 Canonical order

Ascending, case-sensitive ASCII order of the **complete** tokens, flat and faceted alike — Python `sorted(labels)`. Because `-` sorts before `/`, `area-auth/service` comes before `area/backend`; this is not the same as sorting by facet name first. Writers emit canonical order. The validator reports non-canonical storage (`label-order`); recall never rewrites files.

### 5.2 Flat-label precedence

| Store | Flat token allowed when |
|---|---|
| No `tasks/labels.yml` | always (if valid and not reserved) |
| `allow_flat: false` (default) | listed in `flat_allowed` |
| `allow_flat: true` | always (if valid and not reserved) |

### 5.3 Required facets and lifecycle

`required` is evaluated against the task's **resulting** `task_status`:

| Resulting `task_status` | Missing required facet |
|---|---|
| `open` | rejected |
| `in_progress` | rejected |
| `done` | allowed |
| `cancelled` | allowed |

- Reopening a `done` or `cancelled` task must add the required labels **in the same write**.
- Completing or cancelling a task never requires retrospective classification.
- The terminal exemption only covers **missing** required facets. Invalid labels on terminal tasks (reserved tokens, unknown values, two values for a single-select facet) still fail.
- No grandfathering by creation date or inferred adoption time.

## 6. Writes: add, update, complete

### 6.1 Patch semantics

A label request is either a **full replacement** (`labels: [...]`) or a set of **add** / **remove** operations — never both in one request.

1. **Validate the request on its own**, before looking at the existing labels: every incoming token passes sections 2–3, no token is repeated, no token is both added and removed, and no `single` facet receives more than one value. A conflict rejects the **whole** request.
2. **Merge.** A replacement becomes the new list. Otherwise drop the removed tokens, then add each new token; an added `single` facet value **replaces** any existing value of that facet atomically. Re-adding a present token is a no-op.
3. **Validate the final state** against section 5 for the resulting `task_status`. This happens **before any file mutation**: body creation, pointer write, rename, folder move, list membership or relationship dual-writes. A rejected request leaves every file unchanged.
4. Write canonical order as a block sequence (or `labels: []` / omit when empty).

| Existing labels | Request | Result |
|---|---|---|
| `[stage/needs-triage, type/bug]` | add `stage/ready` | `[stage/ready, type/bug]` |
| `[stage/ready]` | add `stage/ready` | unchanged (no-op) |
| `[stage/needs-triage]` | add `stage/ready` and `stage/in-review` | whole request rejected |
| `[stage/ready, type/bug]` | replace with `[type/docs]` | `[type/docs]`, subject to required facets |
| `[stage/ready]` | remove `stage/ready` | `[]`, unless `stage` is required for an active task |
| 5 labels incl. `stage/needs-triage`, cap 5 | add `stage/ready` | succeeds: still 5 labels |
| 5 labels, cap 5 | add a sixth token (flat or faceted) | rejected (`label-cap`) |

Existing malformed data is never resolved by picking a winner: if a task already holds two values of a `single` facet, the write must set that facet explicitly (or replace the list). Removing a legacy invalid label is always allowed. `apply_label_patch()` in `scripts/labels.py` is the executable reference for these semantics.

### 6.2 Path specifics

- **add:** validate the resulting labels with every other input before writing anything — also when no labels were requested: an omitted list counts as `[]`, so a new `open` task in a store with a `required` facet is rejected until the request supplies it. Never write `labels` on a new task list.
- **update:** label patches follow 6.1. Every write to a task validates its resulting labels (omitted counts as `[]`), so a `task_status` change — including a reopen with no label patch — re-checks required facets for the new status in the same write. Reject `labels` on a `type: task-list` target.
- **complete:** keep `labels` unchanged. No backfill is needed: `done` / `cancelled` are exempt from missing required facets (omitted or empty `labels` included); invalid tokens still fail.
- Every task write path loads `tasks/labels.yml` before its first mutation, whether or not the request carries labels. A malformed or unreadable taxonomy stops the write.
- **Label-only edits** rewrite only the task pointer's frontmatter: no rename, no folder move, no list or root change, and no refresh of a list folder's generated `index.md` (pin 23 refreshes only on membership, title or folder changes).
- After any task write (labelled or not), run `python3 <skill>/scripts/labels.py validate --root <root>`; a non-zero exit means the write is not done. The validator applies required facets to omitted and empty `labels` as well.
- After any label write, re-read the saved task file and compare its stored labels with every requested token. Report each requested label's actual outcome as **added**, **already present**, **replaced**, **removed**, or **missing**. For a replacement, also identify the old label that was replaced or removed. Never claim a label was added or kept unless it is present in the saved file; if a requested label is missing, fix the write or report the failure.
- Every refusal or rejection (including a label patch, malformed taxonomy, invalid `task_status`, or labels on a task list) must state why and give a concrete next step. Do not invent a value to resolve a conflict; for example, ask the user to choose one value for a `single` facet and resubmit.

## 7. Recall

Path **list** / recall may filter by labels. Use the helper rather than ad-hoc reads:

```bash
python3 <skill>/scripts/labels.py recall --root <root> --label area/auth --label priority/p1 --status open
```

- Discovery is the pointer walk from `tasks/index.md` (pin 20). Never a store-wide scan, generated indexes, body links or dependency edges.
- `blocked` is derived over the **complete** reachable task registry **before** filters apply: a matching task stays blocked by a non-matching open task. Remote, unmounted, unreachable, task-list or malformed dependency targets are unresolved and block (pin 9 fail-closed). No implicit foreign mount.
- Dependency targets resolve by identity (`atlas://<atlas_id>/tasks/<ULID>` or a bare ULID) or by a store-relative pointer path such as `tasks/<ULID>-<name>.md`. A pointer path counts only when its folder is the folder that physically owns the reached task; inside that folder a stale `<name>` still matches by ULID prefix (pin 20). Absolute paths, `.` / `..` / empty segments, backslashes, another folder, or a missing folder stay unresolved and block, even when the basename carries a reachable ULID.
- Show title + ULID, `task_status`, derived blocked and labels. For each blocked task, name every blocking dependency: resolve a local blocker ULID to its title and report that title, full ULID and `task_status`; for a remote or unresolved target, show its target URI and mark it **unresolved**. Use `task_status` and `blocking_dependencies` from `recall --json`; do not infer dependencies from labels. Never body prose or a file-safe name as identity.

## 8. `scripts/labels.py` contract

Python 3 standard library plus PyYAML. Read-only: it never writes, renames or normalises files.

```text
labels.py validate --root <atlas-root> [--taxonomy <path>]
labels.py recall   --root <atlas-root> [--taxonomy <path>] [--label <token>]...
                   [--facet <facet>]... [--status open|in_progress|done|cancelled] [--json]
```

| Option | Meaning |
|---|---|
| `--root` | Atlas root holding `CONTRACT.json` (or, when absent, `SCHEMA.json`) and `tasks/index.md`. |
| `--taxonomy` | Use this taxonomy file instead of `<root>/tasks/labels.yml`. A missing or non-regular explicit file, or a symlinked file or parent directory, exits `2`; it is never treated as unconfigured. A normal explicit path outside `--root` is allowed, including for a read-only dry run. Useful for dry-running a proposed taxonomy (section 9). |
| `--label` | Exact token match; repeat for AND. Must itself be a valid, non-reserved token. |
| `--facet` | Exact facet component (`area` matches `area/x`, not `area-auth/x` or flat `areas`); repeat for AND. |
| `--status` | One of the four `task_status` values. Anything else (`blocked`, `duplicate`) exits `2`. |
| `--json` | Deterministic JSON on stdout (sorted keys, tasks ordered by ULID). Diagnostics always go to stderr. |

Different filter kinds combine with AND.

| Exit | Meaning |
|---|---|
| `0` | Valid. For recall this includes zero matches. |
| `1` | Invalid task or graph data: any label violation or any pointer-walk failure. Recall prints **no** result set. |
| `2` | Usage error, missing PyYAML, invalid root (`--root` not a directory, no contract file, non-canonical `atlas_id`, no `tasks/index.md`) or taxonomy error. |

Recall JSON:

```json
{
  "atlas_id": "example.test/demo",
  "count": 1,
  "filters": {"facets": [], "labels": ["area/auth"], "status": null},
  "reachable_tasks": 4,
  "taxonomy": "tasks/labels.yml",
  "tasks": [
    {
      "blocked": true,
      "blocking_dependencies": [{"state": "open", "target": "atlas://example.test/demo/tasks/01J8E3K7M4Q2V8X5N6P9R0T1YZ"}],
      "labels": ["area/auth", "priority/p1"],
      "task_id": "atlas://example.test/demo/tasks/01J8E3K8N5R3W9Y6P7Q0S1V2A0",
      "task_list": null,
      "task_status": "in_progress",
      "title": "Rotate session keys",
      "ulid": "01J8E3K8N5R3W9Y6P7Q0S1V2A0"
    }
  ]
}
```

`blocked` and `blocking_dependencies` (`state`: `open`, `in_progress` or `unresolved`) are derived output, never frontmatter. `taxonomy` is `null` in unconfigured mode.

### 8.1 Compliance walk (pin 22)

The walk starts at `tasks/index.md` and follows only `tasks` URIs. It fails (exit `1`) when:

- the root is not `type: task-list`, its `task_id` is not `atlas://<atlas_id>/tasks/<ULID>` for the canonical `atlas_id`, or it sets `task_list`;
- a member is not a full same-Atlas `atlas://<atlas_id>/tasks/<ULID>` URI;
- a list lists itself, an ancestor (cycle), or a ULID already reachable anywhere in the graph (duplicate membership);
- the reached folder holds zero or several entries with that ULID prefix, or the match is a symlink or escapes the root;
- the filename is not `<ULID>-<file-safe-name>.md` (task) or `<ULID>-<name>/<ULID>-<name>.task-list.md` (list);
- frontmatter is missing, not strict YAML, or not a mapping; `type` is not `task`/`task-list` or disagrees with the physical shape; `task_id` differs from the pointer;
- `task_list` is not reciprocal (a loose task stores the root URI or another list; a listed task or nested list names a different parent);
- a task list carries `labels`; a task has an invalid `task_status`, a stored `blocked` key, or malformed `relates_to` (explicit `null` is invalid; omit the field or use `[]` for no dependencies; otherwise not a list of mappings, a relationship whose `kind` is missing, not a string, empty, or a near-miss of `dependency` such as `Dependency`, or a dependency without a string `path`).

A broken branch fails the run even when it would not match the recall filter: a partial result looks complete and is never printed.

### 8.2 Diagnostics

Each problem is one stderr line `error: <store-relative path>: <code>: <message>`, followed by `summary: <n> problem(s)`.

When reporting a validation or recall failure, identify every affected task or list by its title as stored on the page; the full ULID is optional. A ULID, file name or path alone is not enough unless the title cannot be read. Include every offending value exactly as `labels.py` printed it. Never abbreviate ULIDs, omit affected items, or paraphrase away the invalid value. If the title cannot be read, name the affected path; for a root-level problem, name the affected root/list path.

| Codes | Meaning |
|---|---|
| `labels-type`, `label-syntax`, `label-reserved`, `label-blocked`, `label-lifecycle` | Shape, grammar and reserved-token rules |
| `label-duplicate`, `label-order`, `label-cap`, `label-flat` | Final-list rules |
| `label-unknown-facet`, `label-value`, `label-single-select`, `label-required` | Taxonomy rules |
| `labels-on-task-list` | `labels` on a task list |
| `root-type`, `root-task-id`, `root-task-list`, `list-tasks-type` | Root and list shape |
| `pointer-uri`, `pointer-foreign`, `pointer-self-link`, `pointer-cycle`, `pointer-duplicate`, `pointer-broken`, `pointer-ambiguous`, `pointer-symlink`, `pointer-unreadable`, `filename-shape` | Pointer resolution |
| `page-unreadable`, `frontmatter-missing`, `frontmatter-yaml`, `frontmatter-not-mapping` | Page parsing |
| `member-type`, `member-kind`, `member-task-id`, `membership-disagree`, `membership-root-uri` | Member identity and reciprocity |
| `task-title`, `task-status`, `task-blocked-field`, `relates-to-type`, `relates-to-kind`, `dependency-path` | Task fields the helper relies on |

## 9. Staged adoption for an existing store

Adding a taxonomy with `required` facets to a populated store can make active tasks invalid. Adopt in stages, and never rewrite historical tasks silently:

1. Start with labels in unconfigured mode, or a taxonomy whose facets are all `required: false`.
2. Dry-run the proposed taxonomy without installing it: `python3 <skill>/scripts/labels.py validate --root <root> --taxonomy <proposed.yml>`. It is read-only and lists every reachable active task that would fail.
3. Backfill those active tasks with path **update** (label-only edits). `done` and `cancelled` tasks need no backfill.
4. Install the file as `tasks/labels.yml` and validate green.
5. Only then switch facets to `required: true`, and validate again.

### 9.1 Reporting an adoption check

When asked which tasks would violate a proposed taxonomy, run the read-only validation and name **each** violating task by its title as stored on the page; the full ULID is optional. Include **each** reported violation and its offending value exactly as printed. Also state which checked tasks are compliant and which are exempt; `done` and `cancelled` tasks are exempt from missing required facets. Recommend the staged adoption steps above: dry-run, backfill active tasks, install the taxonomy, then enable `required: true`. Never omit affected items or imply that an exempt task violates a required facet.

## 10. Non-goals

Labels on task lists; label inheritance or effective labels; label-driven `task_status` transitions or a fifth status; storing `blocked` in any form; external tracker sync; store-wide discovery scans.
