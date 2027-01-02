# Path: add

**Create a new task or a new task list.** Do not use this path to mark an existing task done — that is path **complete**.

## Activation

Load `references/paths/activation.md` first. Card `path: add`.

## Inputs

- `atlas_id` / root (**required**)
- `title` (**required**)
- for a **task**: `related_node` store-relative path (**required** for colocation)
- optional body prose
- optional `task_id` — must already be a well-formed `atlas://<this-atlas_id>/tasks/<ULID>`; if missing, **mint** a ULID and build that URI (never mint a kebab slug)
- optional `assignees: []` (human handles or agent path-slugs; never singular `assignee`)
- optional `parent` (one same-Atlas `atlas://…/ULID`) — hierarchy only; does **not** make this a list
- optional `task_list` — URI of an existing **non-root** task list to join. The root is a task list, but it is not a legal value: for a **loose** task on the root index, omit `task_list` (do not set it to the root URI)
- optional dependency targets: same-Atlas or cross-Atlas task ids (`atlas://…/ULID`) or same-Atlas pointer paths → stored as `relates_to` `kind: dependency`
- optional `task_status` (default `open`; allowed: `open` | `in_progress` | `done` | `cancelled`)
- optional `labels: []` on a **task** — faceted `<facet>/<value>` or flat kebab-case tokens (pin 24; rules in `references/faceted-labels.md`). Never on a task list
- optional `kind: task-list` (or user asks for a “list” / “task list”) — create a task-list page instead of a task

## Fail closed

- Missing Atlas id/root → `incomplete: missing Atlas id`
- User said “complete / done / finish” an existing task → switch to path **complete** (do not add a duplicate)
- Singular `assignee` key requested → reject; use `assignees` list
- Request to write `depends_on` → reject; use dependency `relates_to` edges (or **migrate** first)
- Kebab `task_id` or request for `display_slug` as identity → reject; mint ULID / use `atlas://` (or **migrate**)
- Unknown parent, task_list, or dependency target → stop
- `task_list` set to the root task-list URI → reject before writing; root placement omits the field
- Parent on another Atlas → fail closed
- Dependency target that is not a `type: task` pointer / task id (body, shop, quote, task-list) → fail closed
- Hierarchy or dependency cycle → fail closed; write nothing divergent
- Request to use `members` as the list field, or to copy tasks into a pointing list → reject
- Legacy `todo/` without `tasks/` or unmigrated kebab / ULID-only stores when migrate is required → stop; route to **migrate**
- `labels` requested on a new **task list** (including `labels: []`) → reject; labels are task-only
- A label that is malformed (uppercase, spaces, `_`, extra `/`), a non-string YAML item, a duplicate, `status/*` or `task-status/*`, any `blocked` component (`blocked`, `area/blocked`, `blocked/true`), or a lifecycle value flat or under `stage/*` / `workflow/*` / `state/*` → reject before writing. Route “blocked” to a `relates_to` `kind: dependency` edge and lifecycle to `task_status`
- More labels than `max_labels_per_task` (default 5, flat and faceted count equally), two values for a `single` facet, or — when `tasks/labels.yml` exists — an undeclared facet, a disallowed value or flat token, or a missing `required` facet on an `open` / `in_progress` task → reject before writing
- A new **task** with no `labels` (omitted or `[]`) when `tasks/labels.yml` declares a `required` facet and the task's `task_status` is `open` / `in_progress` → reject before writing; ask for the required labels
- Malformed or unreadable `tasks/labels.yml` → stop; never fall back to unconfigured mode — even when the request carries no labels
- Every refusal or rejection must explain why and give a concrete next step. For example, when a `single` facet receives conflicting values, ask which one to keep and have the user resubmit.

## Steps — new task

1. Ensure overlay `atlas-tasks` is installed and `tasks/index.md` exists as `type: task-list` (else **mount-overlay** / **migrate** first or stop).
2. Resolve `atlas_id` from the named store SCHEMA. If `task_id` is supplied, validate it is a well-formed same-Atlas `atlas://<atlas_id>/tasks/<ULID>` and preserve it; otherwise mint a ULID and set `task_id = atlas://<atlas_id>/tasks/<ULID>`. Derive `file-safe-name` from title. Before accepting the ULID, walk the reachable graph from the root and compare IDs — a collision is Atlas-wide, not limited to the target folder. If a **caller-supplied** `task_id` is already reachable, fail closed as an attempted duplicate (do **not** remint or replace the requested identity). If an **internally minted** ULID is already reachable, remint once, then fail closed.
3. **Labels (pin 24):** for every new **task** — whether or not `labels` were requested — load `tasks/labels.yml` (when present; a malformed one stops the add) and validate the resulting label list now, before the body, pointer, membership or relationship writes, against `references/faceted-labels.md` (token syntax, reserved tokens, uniqueness, cap, taxonomy, and required facets for the new task's `task_status`). An omitted list counts as `[]`, so an unlabelled `open` task in a store with a `required` facet is rejected (`apply_label_patch(None, present=False, task_status="open", taxonomy=…)`). Two values for one `single` facet reject the whole request. Store the result in canonical ascending ASCII order as a block sequence; omit `labels` or write `labels: []` when there are none.
4. Write colocated **body** beside `related_node` (e.g. `task-<short>.md` in the same folder — body filename is not the task id). Full prose lives only here. Prose may say “blocked by …” but do **not** store a `blocked_by` field.
5. Choose placement:
   - **Loose (root):** file at `tasks/<ULID>-<file-safe-name>.md`; omit `task_list` (never write the root URI); append URI to root index `tasks` and mention in root body.
   - **In a non-root list:** resolve list L by walking pointers from the root (no store-wide scan). L must be an existing task list and must **not** be the root. File at `<L-folder>/<ULID>-<file-safe-name>.md`; set `task_list: <L URI>`; append URI to L's `tasks` and mention in L's body; do **not** also add a loose root row. If the caller passed the root URI, reject it and do not write.
6. Write **task pointer**:

```yaml
type: task
title: "<title>"
created: "<YYYY-MM-DD>"
task_id: "atlas://<atlas_id>/tasks/<ULID>"
task_status: open
body_path: "<store-relative body path>"
related_node: "<related_node>"
assignees: []
parent: null
sub_tasks: []
# task_list: "atlas://<atlas_id>/tasks/<LIST_ULID>"   # omit when loose
relates_to: []
labels: []          # optional (pin 24); populated lists use a block sequence in ascending ASCII order
```

Never write `todo_id`, `todo_status`, `depends_on`, `display_slug`, or `members`, and never write `blocked` as a field or a label.

7. **Dual-write hierarchy:** if `parent` is set, validate same-Atlas `atlas://`; append this `task_id` to the parent’s `sub_tasks`. Reject cycles and cross-Atlas parents before writing.
8. **Dual-write membership:** if `task_list` is set, it must name a **non-root** list — reject the root URI before any write (root placement omits the field). Update that list's `tasks` and body mention in the **same write**. If clearing membership to loose, remove from the list and add to the root (and vice versa) — never leave both a child-list row and a loose root row for the same URI, and never store the root URI in `task_list`.
9. **Dual-write dependency:** for each dependency target, resolve to a task id / pointer; validate `type: task`. On this waiter append `{ path: <blocker>, kind: dependency }`. For **same-Atlas** blockers append `{ path: <this>, kind: blocks }`. For **cross-Atlas** blockers: write the local waiter edge only. Reject cycles and non-task targets before writing.
10. If the task joined a non-root list, refresh that folder's `index.md` (pin 23; `scripts/list-folder-index.py --root <root> --list <LIST_ULID>`). `atlas compile --root <root>`. Also run `python3 <skill>/scripts/labels.py validate --root <root>` (exit 0 required) for every new task, labelled or not — it checks required facets on omitted and empty `labels` too. Fix red before claiming success.
11. Re-read the saved task file and compare stored labels with every requested token. Report each requested label's actual outcome (added, already present, replaced, removed or missing); never claim success for a token that is absent. Fix a missing label if possible, otherwise report the failure. Then report `task_id` (full URI), ULID, title, body path, task path (`…/<ULID>-<name>.md`), list membership, stored labels, and derived blocked (yes/no).

## Steps — new task list

1. If `task_id` is supplied, validate it is a well-formed same-Atlas `atlas://<atlas_id>/tasks/<ULID>` and preserve it; otherwise mint a ULID and set `task_id = atlas://<atlas_id>/tasks/<ULID>`. Before accepting the ULID, walk the reachable graph from the root and compare IDs (Atlas-wide; another list folder counts). If a **caller-supplied** `task_id` is already reachable, fail closed as an attempted duplicate (do **not** remint or replace the requested identity). If an **internally minted** ULID is already reachable, remint once, then fail closed. Derive file-safe name from title.
2. Resolve parent list P (default: root). Walk pointers from root to find P's folder (root folder is `tasks/`).
3. Create folder `<P-folder>/<ULID>-<file-safe-name>/` and list file `<ULID>-<file-safe-name>.task-list.md` inside it:

```yaml
type: task-list
title: "<title>"
created: "<YYYY-MM-DD>"
task_id: "atlas://<atlas_id>/tasks/<ULID>"
task_list: "atlas://<atlas_id>/tasks/<PARENT_LIST_ULID>"
tasks: []
```

   Never write `labels` on a task list — not even `labels: []`.

4. Body section listing members (empty at create). When members are added later, each `tasks` URI must appear as a body mention.
5. Dual-write: append this list URI to P's `tasks` and mention it in P's body. Do **not** copy any of this list's future members into P.
6. **After** the dual-write (the helper only reaches lists linked from the root), refresh folder indexes with an **unfiltered** run so both the new list's folder and a non-root parent P's folder are written (pin 23): `python3 <skill>/scripts/list-folder-index.py --root <root>`. Shape if written by hand: no `type`, `generated_by: atlas-tasks`, link to the list page, members section. A nonzero exit means an unresolved pointer — fix it before reporting success.
7. Compile green. Report list URI, folder path, and parent list.

## Root index contract (`tasks/index.md`)

```yaml
type: task-list
title: Tasks index
created: "<YYYY-MM-DD>"
task_id: "atlas://<atlas_id>/tasks/<ROOT_ULID>"
# task_list: omitted — the root never sets task_list (no self-reference, no parent)
tasks:
  - atlas://<atlas_id>/tasks/<LIST_OR_LOOSE_ULID>
```

Body mentions each `tasks` entry. Columns/tables in the body are optional display; frontmatter `tasks` is authoritative with the body mentions. A URI listed inside a child list must not also appear as a loose root `tasks` entry. The root index **always omits** `task_list` — never a self-reference to its own `task_id`.

## Non-goals

- Completing or cancelling an existing task
- Writing a foreign Atlas (including remote `blocks`)
- Storing `blocked_by`, `depends_on`, `display_slug`, `members`, or `task_status: blocked`
- Storing `blocked`, `status/*` or lifecycle values as labels; labelling task lists
- Accepting `todo_id` / `todo_status` or kebab `task_id` keys
- Treating parent/`sub_tasks` as list membership
