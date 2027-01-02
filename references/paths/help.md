# Path: help

Explain atlas-tasks modules without mounting or writing. Emit activation card with `path: help`, `atlas_target: none`.

## Modules

| Path | Purpose |
|---|---|
| activation | Mandatory card before every human reply |
| getting-started | First consumer steps: install → mount → add |
| migrate | Hard-cut upgrade from atlas-todo / `todo/`, `depends_on` → edges, kebab → `atlas://…/ULID`, ULID-only → ULID-plus-name + root task-list |
| mount-overlay | Install contribution onto a user-named Atlas |
| add | **New** task or task list (`tasks/<ULID>-<name>.md` or `.task-list.md` + folder + root/list membership). Not complete. |
| update | Change status/title/body/relations/membership/rename without the complete ritual |
| complete | Mark an **existing** task done. Not add. |
| list | Recall (read) root task list and walk child lists by pointer; `query` is a deprecated alias; title + ULID; derived blocked; optional label filters via `scripts/labels.py recall` |
| faceted labels | `references/faceted-labels.md` — optional `labels` on tasks, `tasks/labels.yml` taxonomy, `scripts/labels.py validate` / `recall` (pin 24) |

## Field reminder (v0.6)

- `task_id` = `atlas://<atlas_id>/tasks/<ULID>` — never kebab, never `todo_id`; no slug in the URI
- Task path = `…/<ULID>-<file-safe-name>.md`; non-root list = `…/<ULID>-<name>/<ULID>-<name>.task-list.md`
- Root `tasks/index.md` is `type: task-list` (sole reserved-name suffix exception)
- Humans see **title + ULID** — file-safe slug is not identity; no `display_slug` identity
- `task_list` on tasks (omit when loose); list field `tasks` (not `members`); list-to-list pointer only
- Navigation = frontmatter pointer **and** body mention; membership dual-write in one skill write
- Discovery = pointer walk from root; ULID-prefix match only inside a reached folder
- `assignees: []` — never singular `assignee`
- `parent` + `sub_tasks` — dual-write; cycles forbidden; **same-Atlas**; parent ≠ list
- **No `depends_on`** — waiter `kind: dependency` + same-Atlas blocker `kind: blocks`; cross-Atlas fail-closed
- derived blocked when any `kind: dependency` target is `open` or `in_progress` (or remote unresolved)
- `task_status`: `open` | `in_progress` | `done` | `cancelled` (no `blocked`)
- Overlay claims `tasks/`; may declare type `task-list`

## Labels reminder (v0.8)

- Optional `labels: []` on `type: task` only — never on task lists (not even `labels: []`)
- Tokens: `<facet>/<value>` or flat, lowercase kebab-case; unique; ascending ASCII order; default cap 5 (flat counts)
- Never `status/*`, `task-status/*`, any `blocked` component, or lifecycle values flat or under `stage/*` / `workflow/*` / `state/*`
- Optional `tasks/labels.yml`: `single` / `multi` facets, `values` / `open_values`, `required` (active tasks only), `allow_flat` / `flat_allowed`
- A `single` facet value replaces the old one atomically; conflicting values in one request are rejected
- Labels never change `task_status` or derived blocked; label-only edits never move files or regenerate list folder `index.md`

## Authority reminder

Writes need an explicit Atlas id. Help does not mount.
