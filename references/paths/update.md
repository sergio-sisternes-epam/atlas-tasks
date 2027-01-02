# Path: update

Load `references/paths/activation.md` first. Card `path: update`.

Change an existing task or task list without the complete ritual. Completing → path **complete**. New task/list → path **add**.

## Inputs

- `atlas_id` / root (**required**)
- `task_id` (`atlas://…/ULID`), ULID, or path under a folder already reached by a pointer (**required**)
- optional patches: title, `task_status`, `body_path`, body prose, `assignees`, `parent`, `sub_tasks`, `task_list` / list `tasks`, dependency targets (`relates_to` kind dependency/blocks), other `relates_to`
- optional label patch on a **task** (pin 24): a full replacement `labels: [...]`, **or** tokens to add and/or remove — never both in one request

## Fail closed

- Missing Atlas id/root → `incomplete: missing Atlas id`
- Unknown id after pointer walk from root (and ULID-prefix match only inside the reached folder) → stop
- Kebab id (post-v0.5 migrate) → fail closed; route to **migrate** if store still kebab
- Singular `assignee` key → reject; use `assignees` list
- Request to write `depends_on`, `display_slug` as identity, or `members` → reject
- `task_status` outside `open` | `in_progress` | `done` | `cancelled` (including `blocked` / `duplicate`) → reject
- Target is `type: task-list` and the patch includes task-only fields (`task_status`, `body_path`, `related_node`, `assignees`, `parent`, `sub_tasks`, `labels`, or dependency/`blocks` `relates_to`) → reject based on target type (lists have no status lifecycle and never carry labels, not even `labels: []`)
- Label request that sets two values for one `single` facet (e.g. `stage/ready` **and** `stage/in-review`), repeats a token, adds and removes the same token, or mixes a full replacement with add/remove → reject the **whole** request before any write, including any title rename, folder move, membership or relationship change in the same request
- Label token that is malformed, non-string, `status/*` / `task-status/*`, any `blocked` component, or a lifecycle value flat or under `stage/*` / `workflow/*` / `state/*` → reject (route “blocked” to a `kind: dependency` edge, lifecycle to `task_status`). Removing an existing invalid label is allowed
- Final labels exceed `max_labels_per_task`, or break `tasks/labels.yml` (undeclared facet, disallowed value or flat token, required facet missing for a resulting `open` / `in_progress` status — including a reopen, and including a task whose `labels` are omitted or `[]` when the request carries no label patch) → reject before any write
- Malformed or unreadable `tasks/labels.yml` → stop before any write to a **task**, whether or not the request touches labels; never fall back to unconfigured mode
- Hierarchy cycle; cross-Atlas parent; unknown parent; non-task dependency target → fail closed; do not leave divergent dual-write
- List self-link or list-membership cycle (reparenting a list under itself or one of its descendants) → fail closed before any folder move or dual-write
- Divergent `task_list` vs list `tasks` pair that cannot be repaired in one write → fail closed
- Setting a **task**'s `task_list` to the root URI → reject before any move or dual-write. Loose root tasks omit the field. Root placement uses the clear-membership branch, not a write of the root URI
- Copying a target list's task URIs into a pointing list → reject
- Moving a nested task list by relocating only its `.task-list.md` file (folder and descendants left behind) → reject
- Clearing `task_list` on a task list so that it becomes a loose task → reject; reparent the whole list folder to the root
- Renaming the root index away from `tasks/index.md` → reject; title edits leave that path unchanged
- Store-wide scan to find a file → forbidden; walk from root only
- Every refusal or rejection must explain why and give a concrete next step. For example, when a `single` facet receives conflicting values, ask which one to keep and have the user resubmit.

## Steps

1. Require named Atlas with `tasks/` surface and URI-shaped ids (else **migrate**). Resolve the page by walking pointers from `tasks/index.md`; inside the reached folder, a stale filename may match by ULID prefix only.
2. Resolve the target's `type`. If it is `task-list`, reject any task-only patches (`task_status`, `body_path`, `related_node`, `assignees`, `parent`, `sub_tasks`, `labels`, dependency/`blocks` `relates_to`) before applying anything — do not validate those enums and then apply them to a list. Apply remaining requested field patches. Never write `blocked_by`, `depends_on`, `members`, or `display_slug` as identity; never invent `task_status: blocked`. Do not change the ULID segment of `task_id`.
3. **Labels (pin 24, `references/faceted-labels.md` section 6):** for every write to a **task**, load `tasks/labels.yml` (when present) and validate the resulting labels even when the request has no label patch — an omitted `labels` key counts as `[]`. Validate the label request on its own; merge it (a full replacement becomes the list; otherwise remove, then add — an added `single` facet value **replaces** that facet's existing value atomically, e.g. `stage/needs-triage` → `stage/ready`; re-adding a present token is a no-op); then validate the **final** list for the **resulting** `task_status` (cap, taxonomy, required facets). All of this happens before any file mutation in this request. A replacement at the cap succeeds when the final count stays within it. If the task already holds two values of a `single` facet, require an explicit value for that facet — never pick a winner. Write canonical ascending ASCII order. A `task_status` change alone still re-checks required facets (reopening must add them in the same write; `done` / `cancelled` need no backfill). Labels never change `task_status` or derived blocked.
4. **Title / rename:** if title changes, recompute file-safe name. **Root task list:** keep path `tasks/index.md` unchanged — never rename the discovery entry point on a root title edit. **Tasks and non-root lists:** rename the file (and, for a non-root list, rename its folder and the `.task-list.md` basename) and rewrite body mentions that pointed at the old path/slug **in the same skill write**. Pointers in frontmatter stay ULID URIs (unchanged).
5. **Dual-write hierarchy sync** (tasks only): same as v0.5 — parent/`sub_tasks` both ends; same-Atlas; no cycles.
6. **Dual-write membership sync.** Task-file moves and whole-list-folder moves are different. A nested task list is never relocated by moving only its list file, and clearing its `task_list` does not make it loose.
   - **Task — set or change `task_list`:** the new value must be a **non-root** list. If the value is the root URI, **reject it before any move or dual-write** — do not write the root URI into the task. Root placement is only the clear-membership branch (omit `task_list`). Otherwise remove the task URI from the previous list's `tasks` and body mention; append it to the new list's `tasks` and body mention; **move that task file** into the new list folder; clear any loose root row for that URI.
   - **Task — clear `task_list` (become loose):** remove the URI from the child list; **move the task file** beside `tasks/index.md`; append the URI to the root `tasks` and body mention; omit `task_list`. Only a task may be loose.
   - **Nested task list — reparent:** Fail closed first if the new parent is this list or any descendant of this list (self-link / membership cycle) — do not move folders or dual-write when that would cycle. Then move the **whole list folder** (the list file, its folder, and every descendant) into the new parent list's folder. Do not move the `.task-list.md` alone — that leaves the folder and descendants behind. Remove the list URI from the previous parent's `tasks` and body mention; append it to the new parent's `tasks` and body mention; set this list's `task_list` to the new parent URI. Do not copy descendant task URIs onto the new parent.
   - **Nested task list — clear `task_list`:** do **not** omit `task_list` and do **not** treat the list as a loose task. Reparent it to the **root** task list in one write: remove the list URI from the former parent's `tasks` and body mention; move the whole list folder under `tasks/`; set `task_list` to the root list URI; append the list URI to the root `tasks` and body mention.
   - Editing a list's `tasks`: for each added or removed URI, update that member in the same write. A **task** member added to a **non-root** list gets its `task_list` set to that list and its **file** moved as above. A **task** member placed on the **root** (added to the root `tasks`, or given the root URI) does **not** store the root URI: reject a root-URI `task_list` value before any mutation, and use the clear-membership branch so the task omits `task_list`, moves beside `tasks/index.md`, and is listed on the root. A **task-list** member gets its `task_list` set to this list (append here; remove from its former parent's `tasks` and body mention), or — when it is removed from a non-root list — reparented to the root: remove its URI from this list's `tasks` and body mention, set `task_list` to the root, append to the root `tasks` and body mention, and move its **whole folder** — but only after the same list-cycle check (adding this list under itself or a descendant fails closed before any move). List-to-list adds are a pointer only — do not copy nested members.
7. **Dual-write dependency sync:** unchanged from v0.5 (task targets only).
8. Recompute derived blocked on next **list** / index refresh.
9. **Duplicate:** prefer `task_status: cancelled` plus `relates_to` the surviving task — not a fifth status.
10. Refresh the generated `index.md` of every non-root list folder touched by this write (membership, title, rename or folder move; pin 23): `python3 <skill>/scripts/list-folder-index.py --root <root>`. A **label-only** edit rewrites only the task pointer's frontmatter — no rename, no move, no list or root change, and **no** folder `index.md` refresh. Compile green (`index_md_present` must not fire on a list folder). After any write to a task (label patch, `task_status` change or other field), `python3 <skill>/scripts/labels.py validate --root <root>` must exit 0. After any label write, re-read the saved task file and compare stored labels with every requested token; report each requested label as added, already present, replaced, removed or missing. Never claim success for an absent token; fix it or report the failure.
