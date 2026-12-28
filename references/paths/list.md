# Path: list

Load `references/paths/activation.md` first. Card `path: list`.

1. Require at least one named Atlas for local list (or explicit “list local mount X”).
2. Open `tasks/index.md` (must be `type: task-list`). Present its `tasks` pointers — other lists and **loose** tasks only. Prefer **title + ULID**. Walk child lists by following those pointers (and ULID-prefix match inside each reached folder). **No store-wide scan.** If only legacy `todo/index.md` exists, or pointers still carry kebab `task_id` / `depends_on` / ULID-only filenames when migrate is required → fail closed / migrate debt.
3. For each task row, **derive blocked** from `relates_to` `kind: dependency` (same fail-closed remote rule as v0.5). Do not invent `task_status: blocked`. Optional columns: assignees, parent, dependency, blocks, `task_list`, derived blocked.
4. Optional remotes: only Atlases the user named; mount/read their root task list the same way. No silent foreign mounts.
5. Never dump body prose; never show a kebab slug as identity; never list a child-list member as a loose root row.
6. **Label filters (pin 24):** for “tasks labelled X”, “by facet”, or status filters, run `python3 <skill>/scripts/labels.py recall --root <root> [--label <token>]... [--facet <facet>]... [--status open|in_progress|done|cancelled] [--json]`. `--label` is an exact token match (repeat for AND: `area/auth` never matches `area/authentication`); `--facet` matches the exact facet component; filter kinds combine with AND. It walks pointers from the root only and derives blocked over **every** reachable task **before** filtering, so a matching task stays blocked by a filtered-out open task or an unresolved remote target. Report title + ULID, `task_status`, derived blocked and labels — blocked is never a label or a status filter.
7. Exit `0` is a valid result, including zero matches (“no tasks match”). Exit `1` means invalid task or graph data — for example a broken nested pointer even outside the filter: report the diagnostics and **no** partial task list. Exit `2` is a usage, root or `tasks/labels.yml` error. Recall is read-only and never rewrites labels. Details: `references/faceted-labels.md`.
