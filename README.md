# hq-orchestrator: HQ (headquarters) mode

**English** | [简体中文](README.zh-CN.md)

Brings a Projects-like way of working to regular sessions (Claude Code, Codex and others, local or cloud): **the main session coordinates, and sub-sessions do the execution**. The main session records data for every run, and `/hq-retro` reviews that data so the plugin gets more accurate with use.

> **Optimization goal**: first pass the quality gate (no drift + adequate verification + few issues), then minimize total wall time, then minimize cost.

**Contents**

| Getting started | Using it | Configuration | Reference |
|---|---|---|---|
| [What it solves](#what-it-solves)<br>[Quick start](#quick-start)<br>[Command cheat sheet](#command-cheat-sheet) | [Basic use](#basic-use)<br>[Standing mode](#standing-mode-keep-one-session-as-the-coordinator)<br>[Stage skills](#stage-skills-from-idea-to-launch)<br>[Autonomy and stop conditions](#autonomous-execution-and-stop-conditions) | [Authorization settings](#authorization-settings)<br>[Assist workers](#assist-workers-the-main-model-takes-the-hard-tasks-codex--kimi-take-the-easier-ones)<br>[W channel and cross-vendor workers](#w-channel-and-cross-vendor-workers) | [Installation](#installation)<br>[Upgrading and uninstalling](#upgrading-and-uninstalling)<br>[Retros and data](#retros-and-data)<br>[Supported hosts](#supported-hosts)<br>[Design highlights](#design-highlights)<br>[Repository layout](#repository-layout)<br>[Self-test](#self-test)<br>[Open items](#open-items-and-on-machine-verification-checklist)<br>[Known limitations](#known-limitations) |

---

## What it solves

Handing a big goal to a single session tends to drift, run serially and fill the context. `/hq` keeps the main session to coordination only:

1. **Decide whether splitting is worth it**: work expected to take under about 30 minutes, or that is tightly coupled, is done directly.
2. **Break it into a task graph**: shorten the critical path first, bundle small related tasks.
3. **Pick a model by difficulty**: each subtask is scored on 5 dimensions into a tier T0–T4, then mapped to a concrete model and thinking depth on the host.
4. **Throttle by resources**: CPU and memory are checked before each dispatch; work that does not fit locally waits or goes to the cloud.
5. **Review and merge**: a sub-session's result is merged only after review; each check-in merges everything delivered as one group and verifies once, and the full suite runs only at checkpoints.
6. **Record and retro**: each run's usage and outcome go into `.hq/runs/`, and `/hq-retro` uses them to calibrate tiers.

**Maturity**: Claude Code is the primary host and has been used for real; the other hosts' adapters follow official docs and most have not been run on a real host yet. See [Supported hosts](#supported-hosts) and [Known limitations](#known-limitations). Results depend on the model you use: see [How much the model matters](#how-much-the-model-matters).

## Quick start

**Claude Code** (as a plugin):
```
/plugin marketplace add lostoy0/hq-orchestrator
/plugin install hq-orchestrator@hq-orchestrator-marketplace
```

**Codex, OpenCode, Cursor, dsh, Antigravity** (one-line script that detects which tools you have):
```bash
curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v0.37.1/install.sh | bash -s -- --host auto
```

Start a new session and give it a goal:
```
/hq Add CSV export to the api service, with tests and docs
```
It sends you the plan (task table, tier and model for each task, run location, concurrency, estimated time) as a notification and **starts dispatching without waiting for confirmation**. Ask about progress at any time, or read `.hq/LEDGER.md`. After a few runs, run `/hq-retro`.

Other ways to install (in-project copies, cloud sessions, manual copying and more) are under [Installation](#installation).

## Command cheat sheet

| Command | What it does | Examples (copy as is) |
|---|---|---|
| `/hq <goal>` | Coordinate one goal (one batch) | `/hq add CSV export to the api, with tests and docs` |
| `/hq --stay [--auto [off]] [goal]` | Standing mode: this session keeps coordinating batch after batch until you say "exit standing mode"; `--auto` enables continuous batch-to-batch execution (`auto_continue: on`) when a clear task source exists; with no goal it explores the project, recommends tasks and waits for your pick | `/hq --stay`<br>`/hq --stay --auto finish the CSV export first` |
| `/hq --backlog [backlog path] [release or tasks]` | Execute the backlog `/hq-plan` produced; with no release it takes the first one with open tasks | `/hq --backlog R1`<br>`/hq --backlog B-003,B-004`<br>`/hq --backlog docs/plan/backlog.json R2` |
| `/hq --pack [N] [--model <platform,…\|auto\|model>] [--push branch\|direct] [--sop lite\|full] [goal]` | Works on any host: pulls a batch of parallel external task packs (default at most 5). Each pack = a model-neutral startup prompt + a check-in card. You paste them into sessions of any model; their sync cards come back to HQ for review and merge. Packs not yet started reserve their write scope so the next batch cannot overlap. See [Cross-model task packs](#cross-model-task-packs-one-coordinator-any-model-doing-the-work) | `/hq --pack`<br>`/hq --pack 3 --model auto`<br>`/hq --pack 2 --model codex,antigravity add CSV export to the api` |
| `/hq --coordinate [goal]` / `--coordinate off` | Coordinate-only mode, off by default: the main session only plans, dispatches, reviews and merges (merge conflicts and few-line fixes excepted) until you turn it off. Publishing task packs does not turn it on | `/hq --coordinate`<br>`/hq --coordinate off` |
| `/hq --fed` | Federated multi-session mode (Channel F): global write-locks, paired startup packs and automatic relay on sync; combines with `--stay` and `--backlog` | `/hq --stay --fed`<br>`/hq --fed --backlog R1` |
| `/hq --lock` | Register an external session's write lock; pasting an `【HQ 开工报备】` check-in card also triggers it | `/hq --lock`, then paste the check-in card |
| `/hq --pack [N] --publish [--where auto\|local]` | Same as `--pack`, but the batch goes to the coordination branch `hq/dispatch` instead of being pasted by hand. See [Automatic dispatch](#automatic-dispatch) | `/hq --pack 3 --model antigravity --publish` |
| `/hq --dispatch [--preflight\|--setup [--watch]\|--once\|--watch\|--dry-run\|--status\|--stop\|--resume] [options]` | On your own machine: `--preflight` checks auth/CLIs/trust read-only; `--setup --watch` initializes auth + interactive CLI trust + watch in one terminal command; works with `--only`/`--max`/`--max-platform`/`--limit`/`--where`/`--allow-local`/`--max-local`/`--detach`. See [Automatic dispatch](#automatic-dispatch) | `/hq --dispatch --preflight`<br>`/hq --dispatch --setup --watch --only antigravity`<br>`/hq --dispatch --watch --only antigravity --max 5 --limit 50 --allow-local`<br>`/hq --dispatch --status` / `--stop` / `--resume` |
| `/hq --watch [off]` / `/hq --sync [--status\|--watch]` without a card | Collect results from the coordination branch; `--status` is read-only; `--watch` starts short-slice background polling (`--wake-on actionable --check-pending`, `/hq --watch off` stops it) | `/hq --sync --status`<br>`/hq --watch` |
| `/hq --sync` | Fetch an external session's commits, audit scope, review, merge and release the lock, then issue the next packs; pasting an `【HQ 同步汇报卡片】` sync card also triggers it | `/hq --sync`, then paste the sync card |
| `/hq --unlock <session-id>` | Release the lock of an aborted external session, or cancel a reserved pack that never started; unfinished tasks go back to the ready queue | `/hq --unlock S2` |
| `/hq --handoff` | Update the handoff doc and emit a takeover prompt for a new HQ session (with active external locks and all rules) | `/hq --handoff` |
| `/hq --report [final]` | Read-only status report (never edits code or interrupts running work); `final` writes it as a completion or termination report; in an external session it emits a copy-ready card | `/hq --report`<br>`/hq --report final` |
| `/hq --stop [--push\|--no-push\|--now]` | Graceful stop: halt at the nearest safe checkpoint → verify and commit/push per policy (unverified WIP never goes to `main`, it goes to `hq/wip-*`) → update progress, clean worktrees → emit a termination report. See [Status reports and graceful stop](#status-reports-and-graceful-stop) | `/hq --stop`<br>`/hq --stop --push`<br>`/hq --stop --no-push`<br>`/hq --stop --now` |
| `/hq --update` | Upgrade hq in this project and your personal directory to the latest release and check for duplicate installs (for a plugin install it tells you how to update in `/plugin`) | `/hq --update` |
| `/hq --assist <list> [--assist-max <tier>] <goal>` | Hand low- and mid-difficulty tasks to assist workers for this run; `off` turns them off for this run | `/hq --assist codex add CSV export to the api`<br>`/hq --assist codex,kimi --assist-max T3 <goal>`<br>`/hq --assist off <goal>` |
| `/hq --assist … --save` / `--save-project` | Save assist settings (every project / this project only) without starting a run; takes `--assist-models`, `--assist-effort`, `--assist-cli`, `--assist-env-file`. See [Assist workers](#assist-workers-the-main-model-takes-the-hard-tasks-codex--kimi-take-the-easier-ones) | `/hq --assist codex --save`<br>`/hq --assist codex --assist-models T2=gpt-6.2-sol --assist-effort T2=high --save`<br>`/hq --assist off --save-project` |
| `/hq --assist-show` | Show the effective assist settings (which layer each comes from) and validate them | `/hq --assist-show` |
| `/hq-retro [--export]` | Review run data and make evidence-backed suggestions; `--export` only exports anonymized data | `/hq-retro`<br>`/hq-retro --export` |
| `/hq-research`, `/hq-prd`, `/hq-design`, `/hq-arch`, `/hq-plan` | Stage skills: research, requirements, design, architecture, plan. Examples for every option: [Stage skill options](#stage-skill-options) | `/hq-research a budgeting app for indie developers`<br>`/hq-plan --release MVP` |
| `/hq-blueprint` | Run the stages above in one go and write a project blueprint | `/hq-blueprint a budgeting app for indie developers` |
| `/hq-launch` | Launch readiness check against a 46-item checklist | `/hq-launch --release R1` |
| `/hq-update-models [vendor…] [--check]` | Update the model comparison data and tier recommendations. **Only works in a session on this repository**; not installed with the plugin. See [Keeping the model data current](#keeping-the-model-data-current) | `/hq-update-models`<br>`/hq-update-models --check` |

Installed as a Claude Code plugin, the commands carry a prefix, such as `/hq-orchestrator:hq`.

### Invoking it from sessions on different hosts

The table above uses Claude Code syntax. Other hosts trigger skills differently, but the arguments (`--stay`, `--backlog`, `--assist`, and so on) and behavior are the same: put them after the skill name. On hosts without slash commands, name the skill in a sentence and include the arguments as written.

| Host (model in the session) | How to invoke | Example | Status |
|---|---|---|---|
| Claude Code (Claude models; local CLI, desktop, IDE, cloud sessions) | Slash command; with the plugin install, prefix `hq-orchestrator:`. Saying "HQ mode" or "act as coordinator" also lets the model pick `/hq` | `/hq add CSV export to the api`<br>`/hq-orchestrator:hq --stay` | In real use |
| Claude Code on DeepSeek or another backend (`ANTHROPIC_BASE_URL` pointing elsewhere) | Same as Claude Code; the backend doesn't change invocation | `/hq --backlog R1` | Same as Claude Code |
| Codex CLI (GPT models) | Mention the skill with `$`, or type `/skills` and pick it; the model also picks it when the description matches | `$hq add CSV export to the api`<br>`$hq-retro` | Per official docs, not run on a machine |
| Codex on DeepSeek | Same as Codex | `$hq --assist kimi <goal>` | Same as Codex |
| DeepSeek Harness (dsh, DeepSeek models) | Name the skill in a sentence; whether `/hq`-style slash triggers work is unverified. Before the first run, enable subagent model selection per `hosts/dsh.md` | `Use the hq skill: add CSV export to the api` | Docs only |
| OpenCode (models from any provider) | Name the skill in a sentence; the model loads it through the `skill` tool | `Use the hq skill, --stay: add CSV export to the api` | Docs only |
| Antigravity (`agy` CLI or desktop, Gemini models) | Slash command, same as Claude Code; saying "HQ mode" also works. Non-interactive: `agy -p "/hq <goal>"` | `/hq add CSV export to the api`<br>`/hq-plan` | Slash invocation, subagent dispatch, messaging, kill and schedule run on a real machine (agy 1.5.27 + desktop) |
| Cursor (Agent mode) | Name the skill in a sentence in Agent (basic support: W channel or fallback mode) | `Use the hq skill: add CSV export to the api` | Docs only |
| Other tools that read SKILL.md | Use the tool's own skill trigger; if it has none, name the skill in a sentence | `Use the hq-retro skill for a retro` | See `hosts/generic.md` |

**Kimi is not a host**: you don't invoke hq inside its sessions. Kimi and Antigravity can both be assist workers that any host above hands tasks to (when Antigravity is the host, it doesn't use itself as an assist):

```
/hq --assist kimi add CSV export to the api          # Claude Code
$hq --assist antigravity add CSV export to the api   # Codex
```

In Claude Code the stage skills (`/hq-research`, `/hq-prd`, and so on) can only be invoked by typing the command; the model won't pick them on its own. On other hosts, name them the same way as above, for example `$hq-plan` in Codex or `/hq-plan` in Antigravity.

---

## Basic use

```
/hq Add CSV export to the api service, with tests and docs; frontend changes must be run end-to-end on my machine
```

What one run does:

1. **Recon**: reads `.hq/PLAYBOOK.md` (this project's lessons and authorization), detects the host, the available channels and local resources.
2. **Plan**: breaks the goal into a task graph, writes it to the ledger `.hq/LEDGER.md` and sends you the plan as a notification.
3. **Dispatch**: picks a model per tier and throttles concurrency by resources; work that needs local resources runs locally, long parallel tasks go to the cloud.
4. **Monitor and re-tier**: a stuck sub-session is handed to a new session one tier higher that continues from its branch.
5. **Review and merge**: merges into the integration branch only after review, merging and verifying everything delivered at a check-in together, with the full suite only at checkpoints; merging into the default branch and opening PRs ask you by default.
6. **Report and record**: reports the result and writes usage to `.hq/runs/`.

## Standing mode: keep one session as the coordinator

By default `/hq <goal>` handles one batch. To keep going batch after batch in the same session (for example, when the session already holds a lot of context and you don't want to start over), use standing mode:
```
/hq --stay Finish the CSV export first
```

- **No goal**: with just `/hq --stay`, it first explores the project (ledger, roadmap, TODOs, open issues, recent commits, test status and so on; for a large project it sends a read-only sub-task to look) and gives numbered recommendations with their sources, then waits for you: reply "do 1 and 3" to run only those, "go with the recommendation" to run all of them, or state your own goal. On entry it always waits for your choice and never starts on its own. If it finds no clear pending work, it lists what it checked and asks you for a goal.
- **Next batch**: just state the next goal, such as "next batch: add permission checks to the export". Each batch ends with a report whose last line says it is standing by for the next goal; asking questions in between does not exit.
- **Recommendations**: after each batch report it recommends the next batch (up to 5 items, each with its source, estimated tier and time), drawn from the ledger's backlog, unfinished items from the earlier conversation, the roadmap, TODOs, open issues and failing tests. When nothing actionable is left and the overall goal is met, it says plainly that all project tasks are done and lists the sources it checked. It does not invent work to fill the list; things that need keys, a deploy or your own action are listed separately. Enable continuous batch-to-batch execution with `/hq --stay --auto` (disable with `--auto off`) or PLAYBOOK `standing.auto_continue: true`: the ledger header persists `auto_continue: on|off` across compaction, restarts and `/hq --handoff`, and once a batch merges with a clear task source it plans and dispatches the next batch (`coord.py publish --auto` on coordination branches) until all tasks finish, a hard stop or safety brake hits, or pause is set. Goal-less first entry still waits for your selection.
- **Exit / safe stop**: say "exit standing mode", "stop safely", or run `/hq --stop` (optional `--push` / `--no-push` / `--now`): halts at the nearest safe checkpoint, updates progress and the ledger (`mode: off`, preserving state so `/hq --stay` can resume anytime), runs tiered verification and safe commit/push, and emits a termination or sync report card. For a read-only status or termination report without interrupting execution, run `/hq --report` (or `/hq --report final`).

**Taking over a session that is already open**: a skill installed after a session started usually only shows up in `/hq` after you reopen the session. To avoid that, type this in the session (replace the path with your skill directory; `find ~/.claude ~/.agents -path '*hq/SKILL.md'` finds it):
```
Read ~/.claude/skills/hq/SKILL.md in full, then references/modes/standing.md next to it, and take over this session in standing mode: first write what we have already finished and decided into the ledger's takeover background, then wait for my goal.
```
In a session without file access, paste all of `PROMPT.md` and then say "standing".

Notes:
- The main session records the skill path in the `.hq/LEDGER.md` header (`skill_path`) and rereads the skill and the ledger after context compaction. If it ever starts doing the work itself instead of dispatching, say "reread SKILL.md and stay in standing mode".
- Sub-sessions cannot see the chat, so earlier progress goes into the ledger's takeover background. Even if you later have to open a new session, it can pick up by reading SKILL.md and the ledger.
- Each batch still starts by deciding whether orchestration is worth it, and small goals are done directly; to force dispatching, add "dispatch this batch too" to the goal.

### Status reports and graceful stop

These two are control commands: they run at once and never plan new tasks or start new workers. They work in the HQ session, in external sessions and in ordinary sessions.

| Situation | Type | What happens |
|---|---|---|
| See where things stand without interrupting anything | `/hq --report` | Read-only: goal progress, what is done (with branches and commits), what is running or blocked, active external locks, next steps |
| Get a wrap-up or termination report to forward | `/hq --report final` | Same, written as a final report with the stop point and remaining risk of every unfinished item |
| Hand in work from an external session (`S1`…) | `/hq --report` | Emits an 【HQ 同步汇报卡片】 sync card if commits were pushed, otherwise an 【HQ 释放锁报备】 release card; paste it into HQ |
| Stop safely, commit and push per project policy | `/hq --stop` | Stop dispatching → let short in-flight steps reach a clean boundary → verify → commit and push as PLAYBOOK allows → update the ledger, clean worktrees → termination report |
| Stop and push to the target branch (explicit approval for this time) | `/hq --stop --push` | Verified changes are fetched, rebased and pushed to the target branch; unverified WIP still only goes to `hq/wip-*` |
| Stop with local commits only | `/hq --stop --no-push` | Commits locally, pushes nothing |
| Stop right now, without waiting for running work | `/hq --stop --now` | Stops running workers immediately, then verifies, pushes and reports |
| Continue after a stop | `/hq --stay` | The ledger and locks are kept; work resumes where it stopped |

Plain words work too: "give me a report", "final report", "stop safely", "wrap up and push", "stop now".

### Running a backlog

Once `/hq-plan` has written `docs/plan/backlog.json`, `/hq --backlog` dispatches from it and writes status back as tasks finish:

```text
/hq --backlog                               # the first release with open tasks
/hq --backlog R1                            # release R1
/hq --backlog B-003,B-004                   # just these two tasks (unfinished dependencies come along)
/hq --backlog docs/plan/backlog.json R2     # explicit backlog path and release
/hq --stay --backlog R1                     # standing: after R1, wait for the next batch
/hq --backlog R1 --assist codex             # hand low- and mid-difficulty tasks to codex
```

Saying "run R1" works too. If the backlog fails its check, nothing runs and you are told to run `/hq-plan` to fix it.

## Stage skills: from idea to launch

`/hq` handles how to get the work done; stage skills handle what to make. They run on the same engine (ledger, tiers, dispatch, review and records are all shared). The overall design and roadmap are in `docs/design-stages.md` (in Chinese).

```
/hq-research a budgeting app for indie developers   # research competitors online (10 by default, 3 in depth), every claim sourced
/hq-research --n 6 --deep 2 --market global
/hq-prd                                   # write or complete the requirements doc from ideas, screenshots and the research report
/hq-prd --scope accounts --ask            # only the "accounts" module; ask key decisions first
/hq-design --platform ios --explore 3     # design system + a high-fidelity prototype you can click end to end; 3 style directions first
/hq-arch --stack nextjs,postgres          # architecture and detailed design, with overview diagrams and decision records
/hq-plan                                  # read requirements, design, tech docs and existing code; produce a release plan and task backlog
/hq-plan --release MVP solo developer, ship in two weeks
/hq --backlog R1                          # execute the first release from the backlog (or just say "execute R1")
/hq-blueprint a budgeting app for indie developers   # one command: research → requirements → design and architecture (in parallel) → plan, skipping finished stages
/hq-blueprint --until build --skip design  # go on to build the first release; skip design for a backend-only product
/hq-launch                                # check launch readiness against a 46-item checklist and give a verdict
```

### What each stage produces

| Skill | Output | Highlights |
|---|---|---|
| `/hq-research` | `docs/research/competitors.md` | Competitors are grouped as direct, indirect and substitutes; in-depth entries cover positioning, features, pricing, user numbers, user reviews, strengths and weaknesses; the report ends with a comparison matrix, pricing comparison, opportunities and "suggestions for the requirements". Every fact carries a source id, and the source table at the end has links and access dates; inferences are marked as such. Without web access (including search-only access that can't open source pages) it doesn't pass off model memory as research; it first tries to fix access — a dedicated environment that allows only the competitors' domains, or a handoff to your local session — and only with your explicit consent does `--offline` write a version marked unverified. In review, the researcher spot-checks 5 claims against their sources |
| `/hq-prd` | `docs/product/prd.md` | Target users, first-release scope and "not doing", each feature's user story, acceptance criteria and all UI states, non-functional requirements, monetization, success metrics and tracking, a launch-essentials table (sign-up and sign-in, password reset, account deletion, privacy policy and so on, 24 items, each marked included, not doing or not applicable), and a requirement index that `/hq-plan` reads directly. Without a research report it first runs a 5-competitor quick scan (`--no-research` skips it). An existing requirements doc is completed to the launch standard without deleting what you wrote; one in another format is left untouched and a new doc is written alongside. Reviewers: design, architecture, QA, plus security when accounts, payments or personal data are involved |
| `/hq-design` | `docs/design/` | A design system (tokens, components, interaction, copy, accessibility), a pages-and-flows doc, and a high-fidelity clickable prototype that opens offline. The prototype is built on a bundled starter kit: mock sign-in with demo accounts (new user, existing user, paying user, admin and so on), realistic mock data, empty, loading, error, no-permission and first-use states on every page, main flows (including sign-up and sign-in) that click through end to end, and a toolbar in the bottom-left to switch pages, states and accounts. `prototype-check.py` checks it statically and `prototype-walk.mjs` uses Playwright to screenshot every page in every state and run every flow; a designer role then reviews the screenshots. The default style is clear and modern, with an explicit list of "AI-looking" patterns to avoid. Reviewers: product, engineering, QA |
| `/hq-arch` | `docs/tech/architecture.md`, `detailed-design.md`, `adr/` | Constraints and quality attributes; six kinds of diagrams (system context, containers, components, data model, key-flow sequences, deployment) in Mermaid, drawn per `skills/hq-arch/diagram-style.md` (one layer per diagram, at most 15 nodes, subgraphs for boundaries, labeled edges, one color scheme); module responsibilities and requirement mapping; non-functional design; technology choices with decision records; risks to validate (which `/hq-plan` schedules as early research tasks). It defaults to mature, managed options one person can run. Reviewers: engineering, security, QA, plus ops when there are deployment or cost constraints |
| `/hq-plan` | `docs/plan/roadmap.md`, `docs/plan/backlog.json` | The roadmap is for people: releases, scope, release criteria, dependency graph, requirement coverage. The backlog is for `/hq`: each task's dependencies, owned files, acceptance criteria, verification level, and an estimated tier from the 5-dimension score. An existing docs directory in the project is reused. Tasks waiting on someone else's decision are marked `hold` and never dispatched; tasks that need a real device, a store account, a payment test account, a customer document or a manual check are marked `needs_human`, so the AI prepares scripts and a checklist and hands that step to you; external readiness is written as milestones (`milestones`, `ready_after`), and the critical path includes the wait. Reviewers: architect, engineer, QA (plus product when there is no requirements doc) |
| `/hq-blueprint` | `docs/blueprint.md` | Runs the stages above in one go. It first uses `stage-status.py` to see, for each stage, whether its outputs are complete, whether checks find errors and whether the upstream it was built on has changed, and runs only what is needed; when an upstream stage is rerun, downstream stages are brought in line. Design and architecture run in parallel. Every stage has to pass a check gate before the next starts. After the requirements stage, if big decisions such as the business model or target market are still open, it asks you once (`--no-pause` skips this). It ends with a project index summarizing each stage's outputs, decisions waiting for you and next steps |
| `/hq-launch` | `docs/launch/checklist.md` | 46 items across product completeness, quality, security, privacy and compliance, ops, growth, business and release. Anything a command can verify is actually run (full tests, build, dependency vulnerability audit, secret scan); every "pass" needs evidence, and an independent sub-session spot-checks 5 of them. The verdict follows fixed rules (go / go with conditions / no-go) and lists blockers and the items only you can confirm (company filings, store consoles, real payments). Missing materials are drafted: ops runbook, release notes, launch plan, store listing copy, and draft privacy policy, terms and refund policy (marked as needing review by a legal professional; not legal advice). It never deploys or publishes |

### Stage skill options

Each option works on its own or combined; with none, the skill works from the documents already in the project.

| Skill | Option | What it does | Example |
|---|---|---|---|
| `/hq-research` | `[product description]` | The product to research; without it, the project's requirements are read | `/hq-research a budgeting app for indie developers` |
| | `--n <count>` | How many competitors, default 10, at most 20 | `/hq-research --n 6` |
| | `--deep <count>` | How many of them in depth, default 3, at most 5 | `/hq-research --n 6 --deep 2` |
| | `--market <market>` | `cn`, `global` or a region | `/hq-research --market Japan` |
| | `--offline` | You accept writing from model knowledge without network access (marked unverified) | `/hq-research --offline` |
| `/hq-prd` | `[notes]` | Extra requirements or limits | `/hq-prd first release is iOS only, no social features` |
| | `--from <file or dir>` | Inputs (idea doc, screenshots, old requirements); repeatable | `/hq-prd --from docs/idea.md --from screenshots/` |
| | `--scope <module>` | Write or complete one module only | `/hq-prd --scope accounts` |
| | `--no-research` | Skip the quick competitor scan when there is no research report (differentiation and pricing become assumptions) | `/hq-prd --no-research` |
| | `--convert` | When existing requirements use another format, write a copy in this format | `/hq-prd --convert` |
| `/hq-design` | `--platform web\|ios\|android\|mini` | Target platform (`mini` = mini program) | `/hq-design --platform ios` |
| | `--explore N` | Try N style directions first, then build out the chosen one | `/hq-design --explore 3` |
| | `--brand <file or notes>` | Brand assets: logo, main colors, fonts, existing designs | `/hq-design --brand assets/brand.md` |
| | `--scope <module or page>` | Design or complete one module's pages only | `/hq-design --scope payments` |
| | `--figma` | Push final screenshots to Figma when a Figma MCP is connected | `/hq-design --figma` |
| | `--convert` | Rebuild an existing prototype in this format | `/hq-design --convert` |
| `/hq-arch` | `--stack <preference>` | Tech-stack preference | `/hq-arch --stack nextjs,postgres` |
| | `--only arch\|detailed` | Architecture only, or only the detailed design on top of an existing architecture | `/hq-arch --only detailed` |
| | `--convert` | Rewrite an existing technical design in this format | `/hq-arch --convert` |
| `/hq-plan` | `--release <name>` | Plan up to this release only | `/hq-plan --release MVP` |
| | `--horizon <N>` | How many releases to plan | `/hq-plan --horizon 3` |
| | `--import` | Force importing an existing plan in another format into `backlog.json` | `/hq-plan --import` |
| `/hq-blueprint` | `[product description]` | A one-line idea; optional when documents exist | `/hq-blueprint a budgeting app for indie developers` |
| | `--until <stage>` | Stop after `research`, `prd`, `design`, `arch`, `plan` (default) or `build` (also run the first release) | `/hq-blueprint --until build` |
| | `--from <stage>` | Force a rerun from this stage; later stages follow | `/hq-blueprint --from arch` |
| | `--skip <stages>` | Stages to skip | `/hq-blueprint --skip design,research` |
| | `--no-pause` | Do not stop for open big decisions after the requirements stage | `/hq-blueprint --no-pause` |
| | stage options | Passed through to the matching stage | `/hq-blueprint --n 6 --platform web --stack nextjs,postgres --release MVP` |
| `/hq-launch` | `--release <release>` | Which release to check | `/hq-launch --release R1` |
| | `--market <region>` | Target market, which decides the compliance checks | `/hq-launch --market cn` |
| | `--check-only` | Check only, draft no documents | `/hq-launch --check-only` |
| Every stage | `--ask` | Ask the decisions that are yours before writing (not `/hq-launch`) | `/hq-prd --ask` |
| | `--review-only` | Review the existing output only, change nothing | `/hq-arch --review-only` |
| | `--rounds N` | Review rounds, default 2, at most 3 | `/hq-prd --rounds 3` |
| | `--panel roles` | Change the reviewers: `pm`, `designer`, `architect`, `engineer`, `qa`, `security`, `researcher`, `ops`, `legal`, `growth`, `business` | `/hq-prd --panel designer,architect,security` |

### Rules shared by every stage

- **Review**: several roles review in parallel. Findings are blocker, major or minor; at most 2 rounds by default, the second only checks blockers and majors, and anything still open at the limit goes to you, so it never loops. Role cards are in `skills/hq/references/roles/`.
- **Decisions**: made on its own in the order "compliance and security baseline > user value and experience > business viability > technical simplicity > cost". Decisions that cannot be undone (pricing and business model, brand naming, target market, legal risk) are yours, but they do not block writing: it writes with the recommended option, records the decision as pending, and asks you once at the end of the stage (with `--ask`, before writing). A document with pending decisions cannot be marked approved. Other assumptions are listed for you at the same time.
- **Checks**: `skills/hq/scripts/backlog-check.py` checks the backlog mechanically (unique ids, no dependency cycles, tier matches score, every P0 requirement covered by a task, no task depending on a task on hold, and a critical path that honours external milestones); `skills/hq/scripts/doc-check.py prd|research|arch|launch` checks requirements docs, research reports and architecture docs (architecture: every chapter's diagram present, node counts, shared color scheme, module fields, every requirement mapped to a module, ADR format; the rest: fields present, all UI states written, requirement index matches the body, every launch-essentials row decided, every cited source in the source table, enough sources per competitor).
- **Loop**: when `/hq` executes it re-scores tasks against the current code and records the planned tier; the `metrics.py` report has a "3e planned vs actual tier" section that `/hq-retro` uses to calibrate planning.
- **Projects that already have documents**: when a project already has requirements, a prototype, a technical design or a plan (made by another tool, or in the team's own format), nothing is started from scratch. `stage-status.py --discover` finds those documents across the repository and writes an artifact map, `hq-artifacts.json`; each stage gives foreign-format documents an **adoption review** that judges content against its completion standard rather than format, keeping the project's own ids. Frozen documents only get change proposals for you to decide on; unfrozen ones get gaps filled in place, in their own structure. A foreign plan is imported by `/hq-plan` into `backlog.json` with its ids kept, so `/hq --backlog` can execute it; a later change to the source plan is flagged for re-import.
- **Not invoked automatically**: stage skills are heavy, so in Claude Code they set `disable-model-invocation` and run only when you type the command; on other hosts the skill description ("use only when the user types it explicitly") is the fallback.

## Autonomous execution and stop conditions

- The main session clearly separates **Hard Stops** (below — never bypassed) from **Tactical Autonomy** (batch selection/ordering, `rework` vs `reclaim`, non-blocking Medium/Low triage, test recovery, merging to `hq/integration` and cleaning merged `hq/*` branches, defaulting cloud `runs_persist` to `branch`, and watch polling): routine tactical decisions must not pause to ask and are logged to `.hq/decisions.jsonl` via `record.py decision` (rendered into the ledger when `<!-- hq:decisions -->` markers are present and persisted with `runs-persist.sh`).
- It stops to ask you only in four cases, batching the questions into one message with a recommended option for each, while continuing unaffected work:
  1. it needs a password, key, account or payment, or needs you to act in a UI or on your own computer;
  2. an irreversible action or one that affects others, without prior authorization: unapproved merge/push to `main`, opening a PR, force-pushing, deleting data or non-`hq/*` branches, deploying, publishing externally, editing permissions/security/CI workflows, signing any human review trailer (such as `Human-Reviewed-By:`), or exceeding the budget;
  3. the requirement is ambiguous, still undecidable after research, and a wrong guess would cost more than about an hour of rework;
  4. a capability gap affects delivery quality or efficiency and the current session can't fix it itself (since v0.12.0, see below), or a safety brake trips (consecutive true failures, diverging rework limit, or budget cap).
- **Capability gaps are never silently downgraded or skipped** (since v0.12.0, `skills/hq/references/blockers.md`): during recon every task gets a capability preflight (web access, including actually opening source pages — search snippets alone don't count; keys; things on your computer; accounts or purchases; tools; permissions), checked once with the same tool the sub-task will use. When something is missing, approvals the current session can request itself (for example a dedicated cloud environment that allows only the needed domains, a secure key form, attaching your computer) are requested right away; otherwise the plan notice and every report get a "capability gaps and things that need your authorization" section: what's missing, which task and conclusion it affects, and remedies with the recommended one first plus cost and time, e.g. "dedicated environment (recommended) / local-session handoff / with your consent, a degraded version marked unverified". Degraded output only happens after you explicitly choose it; results delivered as PARTIAL or with weak evidence (e.g. facts only from search snippets) don't flow downstream. Work that needs your computer (a signed-in browser, a real device) gets a local-session handoff prompt (`references/handoff-template.md`); the local session pushes back to the same branch and you say "continue". For purchases it only tells you what to buy, why, the price and alternatives — it never buys. Denied operations are not retried or worked around, but the report says how you can allow them.
- Pushing `hq/*` branches and merging into `hq/integration` are automatic by default; merging into the default branch and opening PRs ask by default.

---

## Authorization settings

Set once in the "Authorization" section of the project's `.hq/PLAYBOOK.md` (created from `skills/hq/references/playbook-template.md` on the first `/hq` run); you are not asked again each time:
```yaml
merge_default: ask        # ask | auto-if-gates-pass | hq: where to merge
open_pr: ask              # ask | auto | never
budget_usd: 20            # spending cap per run; stops to ask before exceeding it
remote_concurrency: 4     # cap on concurrent remote sessions (default 4); changes concurrency only, never tiers
max_subtasks: 12          # max subtasks per batch (default 12)
autonomy: auto            # auto | confirm-plan: with confirm-plan, the plan waits for your confirmation before dispatch
worker_clis: []           # cross-vendor workers: any of codex/claude/opencode/cursor/dsh/antigravity; empty (off) by default
runs_persist: off         # off | branch | commit: whether run records are saved into the repository; asked once in the cloud if unset
assist: …                 # assist workers, see the next section; best set with commands
cost_weight: …            # quota cost per billing party; decides how far to round up when difficulty is uncertain
```

Edit `.hq/PLAYBOOK.md` directly and change the matching line to what the table shows (except `assist`: set it with the commands in [Assist workers](#assist-workers-the-main-model-takes-the-hard-tasks-codex--kimi-take-the-easier-ones)). Common cases:

| You want | Write in PLAYBOOK |
|---|---|
| Merge into the default branch automatically when all quality gates pass | `merge_default: auto-if-gates-pass` |
| Let HQ decide which branch to merge into (including `main`), no PRs | `merge_default: hq`<br>`open_pr: never` |
| Open a PR automatically after merging | `open_pr: auto` |
| Spend at most 20 USD per run, ask before going over | `budget_usd: 20` |
| Confirm the plan before dispatch | `autonomy: confirm-plan` |
| More cloud sessions at once | `remote_concurrency: 8` |
| Run a whole backlog release, with more tasks per batch | `max_subtasks: 20` |
| Allow the codex and claude CLIs as workers | `worker_clis: [codex, claude]` |
| Prefer GitHub Actions over local scripts for checks | `ci:`<br>`  prefer: github` |
| Retros across cloud sessions | `runs_persist: branch` |
| Sharded batches: about 30 minutes per shard, re-split stragglers automatically | `scale_out:`<br>`  target_shard_min: 30`<br>`  auto_resplit: true` |
| Full test run in a worker whenever shared components or state management change | `scale_out:`<br>`  shared_foundation: ["src/components/common/**", "src/store/**"]` |
| Federated mode (Channel F) on by default in this project | `federated:`<br>`  enabled: true` |
| External sessions push straight to the target branch after self-review (no HQ merge) | `federated:`<br>`  push_policy: direct` |
| Only one session at a time may change `package-lock.json` or migrations | `federated:`<br>`  convergent_files: ["package-lock.json", "migrations/"]` |
| Follow up automatically across standing batches | `standing:`<br>`  auto_continue: true` |
| Auto-enable short-slice `coord.py wait` polling when no passive notify exists | `federated:`<br>`  auto_watch: auto` |
| Lift the cumulative auto-relay task cap (keep budget/failure/pause brakes) | `federated:`<br>`  relay_max_total: 0` |

Indented lines go under their block (`ci:`, `scale_out:`, `federated:`); the template already has these blocks, so change only the matching line.

## Assist workers: the main model takes the hard tasks, Codex / Kimi take the easier ones

Off by default. When a large goal splits into many subtasks, the host can keep the hard, important tasks and hand well-specified low- and mid-difficulty tasks to a cheaper model, then review the result itself. This saves host quota and adds parallelism. **The host is whatever host and model hq is running in** (Claude Code, Codex, dsh and so on), not necessarily Claude.

### How it works

- **Routing** (`skills/hq/calibration.md` rule 10): a task goes to an assist worker only if its tier is ≤ `max_tier` (default T2), its risk is low, its requirements are clear, one command can tell whether it is right, and it is not a prerequisite such as a shared interface. High/e2e-level work, architecture, security, data, concurrency, migrations, unknown root causes and all reviews stay with the host; T3 and T4 stay with the host too unless `max_tier` is raised to T3 or T4.
- **Review**: assist output is always reviewed by the host, with no "one tier lower" discount; changes over about 150 lines also get an independent review, and so does every T3 or T4 task an assist worker did, whatever its size.
- **Failure**: after one failure the host takes over from the worker's branch one tier higher; a T3 or T4 task that fails or gets stuck is taken over by the host with its own mapping, never retried on the assist worker. An assist worker that is **unavailable** (CLI will not start, not logged in, rate-limited, missing key) is disabled at once; one that fails **twice in a row** or reaches `max_failures` (default 2) is disabled too. Once every assist worker is disabled, **the host does all remaining tasks itself** without stopping to ask, and says so once in its report.
- **Measuring it**: task records gain an `assist` field; section "3d" of the `metrics.py` report compares first-pass and take-over rates per tier, and `/hq-retro` uses it to suggest lowering `max_tier` or dropping a worker.
- **Caveats**: assist workers run on the W channel on this machine (or the cloud container) and use local CPU and memory; in a cloud session the CLI must be installed, the API host allowed and the key configured, otherwise everything stays with the host. Retries on an external model eat into the savings, so tasks of uncertain difficulty are not handed out.

### What you can configure

| Item | Notes |
|---|---|
| Platform (profile) | `codex` (works once the codex CLI is installed; models are read automatically); `kimi` can use the native Kimi Code CLI (log in with `kimi login`, needs a Kimi Code subscription; no sandbox) or go through the `claude` CLI against the Anthropic-compatible API with an `env_file` (see `skills/hq/references/hosts/kimi.md`); `opencode`, `cursor` and `dsh` CLIs also work, as does `antigravity` (the Antigravity CLI `agy`, run on a real machine; see `skills/hq/references/hosts/antigravity.md`). Several profiles are tried in order; when one is disabled the next is used |
| Tiers | By default only **T0–T2** go to an assist worker (`max_tier` defaults to T2); set `max_tier: T3` or `T4` (`--assist-max T3|T4`) explicitly to hand out tasks up to that tier as well, whose output is always independently reviewed. All reviews **always stay with the host**, using the host's own mapping (Claude Code: haiku/sonnet/opus, see section 3 of `skills/hq/references/hosts/claude-code.md`) |
| Model and effort per tier | Each profile's `models` and `effort` are set per T0, T1, T2 (plus T3/T4 when enabled); codex may leave them empty and get a suggestion from the local model catalog (a strong model for T3/T4); other CLIs must set models up to the enabled tier; an unset effort is recommended per tier and model by `scripts/tier_effort.py` (for example T1 medium, T2 xhigh on gpt-6.2-sol; T3 high on gpt-6.3-astra) |
| Relation to the host | Settings are not per host: in Claude Code the list is used as is; inside Codex, `codex` is the host itself, is skipped, and the next profile (for example kimi) is used |
| Precedence | user-level `~/.hq/config.yaml` (every project) < `assist` in the project's `.hq/PLAYBOOK.md` (that project only) < this run's `/hq --assist …` flags, **field by field**: a project that only changes the T2 model keeps everything else from the user level |

### For one run

```
/hq --assist codex,kimi <goal>            # this run, in order of preference
/hq --assist kimi --assist-max T1 <goal>  # hand out only T0–T1
/hq --assist codex --assist-max T3 <goal> # hand out T3 too (always reviewed)
/hq --assist codex --assist-max T4 <goal> # hand out T3 and T4 too (always reviewed)
/hq --assist off <goal>                   # off for this run
```

### Set once, keeps working

**Case 1: one setting for every project (global)**. In any project with hq installed, open a session and type:
```
/hq --assist codex --save
```
It only saves (no run): writes `~/.hq/config.yaml`, fills the codex models per tier from the local `codex debug models`, then lists each tier's model and effort. To pick some tiers yourself:
```
/hq --assist codex --assist-models T0=gpt-6-luna,T1=gpt-6.2-sol,T2=gpt-6.2-astra --assist-effort T2=high --save
```
To add Kimi as a second worker (native Kimi Code CLI, run `kimi login` first; the claude CLI route is in "Complete examples for each assist model" below):
```
/hq --assist kimi --assist-models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro --save
/hq --assist codex,kimi --save
```
Let assist workers take T3 or T4 as well (the default stops at T2; T3/T4 output always gets an independent review and failures go back to the host):
```
/hq --assist codex --assist-max T3 --assist-models T3=gpt-6.2-sol --assist-effort T3=xhigh --save
/hq --assist codex --assist-max T4 --assist-models T3=gpt-6.2-sol,T4=gpt-6.2-astra --assist-effort T3=xhigh,T4=xhigh --save
```
If a project's PLAYBOOK sets `max_tier` itself, the project value wins and `/hq --assist-show` warns about it; the untouched `max_tier: T2` line that templates before v0.15.0 shipped counts as unset.

Plain language works too, e.g. "from now on use codex as the assist worker, T2 on gpt-6.2-astra with high effort, save globally".

**Case 2: one project only**. Open a session in that project and use `--save-project` instead of `--save`; it writes that project's `.hq/PLAYBOOK.md` and overrides only what you set:
```
/hq --assist codex --assist-max T1 --save-project                    # this project hands out T0–T1 only
/hq --assist codex --assist-models T2=gpt-6.2-astra --save-project   # another T2 model here, the rest from the global setting
/hq --assist off --save-project                                      # assist off for this project
```

**Show and validate**: `/hq --assist-show` lists the effective list, each tier's model and effort, and which layer each value comes from, and checks that the models are still in codex's catalog, that the efforts are supported and that `env_file` has mode 600.

### From a terminal instead

The commands map one to one (`set --scope user` = `--save`, `set --scope project --project <path>` = `--save-project`). The script is `scripts/assist-config.py` in the hq skill directory; find it first:
```bash
S=$(find ~/.claude/skills ~/.claude/plugins ~/.agents/skills "$PWD/.claude/skills" -path '*hq/scripts/assist-config.py' 2>/dev/null | head -1); echo "$S"
```

| Command | What it does |
|---|---|
| `python3 "$S" models` | Models available to the local codex, their supported efforts and retirement dates |
| `python3 "$S" suggest` | Suggested T0–T4 mapping |
| `python3 "$S" set --scope user --use codex --auto-models` | Turn on codex globally, models filled from the suggestion |
| `python3 "$S" set --scope user --profile codex --models T2=gpt-6.2-astra --effort T2=high` | Change one tier globally |
| `python3 "$S" set --scope project --project ~/code/my-app --max-tier T1` | Change one project only |
| `python3 "$S" set --scope user --max-tier T3 --profile codex --models T3=gpt-6.2-sol --effort T3=xhigh` | Let assist workers take T3 everywhere (`--max-tier T4` goes up to T4) |
| `python3 "$S" show --project ~/code/my-app` | Effective settings for that project and where each comes from |
| `python3 "$S" check --project ~/code/my-app` | Validate models, efforts and `env_file` |

**Notes**
- Reading the global file needs hq v0.10.5 or later in the project. An older per-project copy (`.claude/skills/hq`) ignores `~/.hq/config.yaml`; upgrade it first: `./install.sh --update --scope project --project-dir <path>`.
- The codex suggestion is inferred from keywords in the model descriptions (the catalog has no price field); check `show` after saving and fix a tier with `--assist-models` if needed. `--auto-models` never overwrites a tier or effort you set; at project level it only fills what the user level leaves empty.
- The config holds only the `env_file` path; keys stay in that file, and the script never reads or prints its contents.
- Kimi can be reached two ways: the native Kimi Code CLI (`--cli kimi`, least setup, but no sandbox and no read-only; each project needs your one-time authorization before first use), or the `claude` CLI pointed at its Anthropic-compatible API, where `cli-worker.sh --env-file` injects the endpoint and key into that worker process only and never logs the values.

### Complete examples for each assist model

Every example below can be copied as is; just swap in model names your account actually has. Conventions:

- In-session commands with `--save` write the user-level `~/.hq/config.yaml` (every project); use `--save-project` instead to write only the current project's `.hq/PLAYBOOK.md`.
- For terminal commands, find `$S` (the path of `assist-config.py`) as in the previous section; `--scope user` matches `--save`, `--scope project --project <path>` matches `--save-project`.
- Each example makes that one worker the whole list (`use`); to use several, see "Combining" at the end of this section.
- They configure up to T2 (the default). To hand out T3/T4 as well, add `--assist-max T3|T4` and models for those tiers (examples in "Set once, keeps working" above).
- After saving, check the effective models, efforts and sources with `/hq --assist-show` (or `python3 "$S" check`).
- Assist workers do not need to be listed in `worker_clis`.

#### Codex

Needs: the `codex` CLI installed and logged in (`codex login`). Models may be left out and are then suggested from the local `codex debug models`; `python3 "$S" models` lists available models and supported efforts. Effort can be `low`, `medium`, `high`, `xhigh`, `max`, or one of Codex's two client modes, `ultra` (top reasoning plus automatic task delegation) and `persistent` (keeps working on long tasks); use what the model's catalog entry lists, and `max`, `ultra`, `persistent` only when you really need them.

```
/hq --assist codex --save
/hq --assist codex --assist-models T0=gpt-6-luna,T1=gpt-6.2-sol,T2=gpt-6.2-sol --assist-effort T0=medium,T1=medium,T2=xhigh --save
```
```bash
python3 "$S" set --scope user --use codex --profile codex --models T0=gpt-6-luna,T1=gpt-6.2-sol,T2=gpt-6.2-sol --effort T0=medium,T1=medium,T2=xhigh
```
```yaml
assist:
  use: [codex]
  profiles:
    codex:
      models: {T0: gpt-6-luna, T1: gpt-6.2-sol, T2: gpt-6.2-sol}
      effort: {T0: medium, T1: medium, T2: xhigh}
```

#### Claude (Claude Code CLI)

Useful when the host is Codex, dsh or another tool and you want Claude to take the easier tasks. Needs: the `claude` CLI installed and logged in. The aliases `haiku`, `sonnet` and `opus` work as model names. When hq runs inside Claude Code this profile is the host itself and is skipped.

```
/hq --assist claude --assist-models T0=haiku,T1=sonnet,T2=opus --assist-effort T0=low,T1=low,T2=low --save
```
```bash
python3 "$S" set --scope user --use claude --profile claude --models T0=haiku,T1=sonnet,T2=opus --effort T0=low,T1=low,T2=low
```
```yaml
assist:
  use: [claude]
  profiles:
    claude:
      models: {T0: haiku, T1: sonnet, T2: opus}
      effort: {T0: low, T1: low, T2: low}
```

#### Kimi

Two routes; pick one (details in `skills/hq/references/hosts/kimi.md`).

**Route 1: the native Kimi Code CLI.** CLI behavior verified on a real machine (kimi 2.7.3); Kimi models need an account with a Kimi Code subscription (the test account had none and got 403, so the models themselves are unconfirmed). Needs: Kimi Code CLI installed and `kimi login`. Model names are the aliases in `~/.kimi-code/config.toml` (list them with `grep '^\[models' ~/.kimi-code/config.toml`). Note: **no sandbox**; print mode allows every file, command and network access, so do not hand it read-only tasks. The CLI has no effort flag; each model runs at its default effort, so leave effort out.

```
/hq --assist kimi --assist-models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro --save
```
```bash
python3 "$S" set --scope user --use kimi --profile kimi --models T0=kimi-code/k3.1-pro,T1=kimi-code/k3.1-pro,T2=kimi-code/k3.1-pro
```
```yaml
assist:
  use: [kimi]
  profiles:
    kimi:
      models: {T0: kimi-code/k3.1-pro, T1: kimi-code/k3.1-pro, T2: kimi-code/k3.1-pro}
```

**Route 2: the claude CLI against the Anthropic-compatible API** (pay-as-you-go Moonshot API key). **Compiled from public docs, not run on a real machine**; take the API address and model names from the Moonshot console. First create the key file with mode 600:

```bash
mkdir -p ~/.hq/env
cat > ~/.hq/env/kimi.env <<'ENV'
ANTHROPIC_BASE_URL=https://api.moonshot.ai/anthropic
ANTHROPIC_AUTH_TOKEN=<your Moonshot API key>
ENV
chmod 600 ~/.hq/env/kimi.env
```
```
/hq --assist kimi --assist-cli claude --assist-env-file ~/.hq/env/kimi.env --assist-models T0=<Kimi model>,T1=<Kimi model>,T2=<Kimi model> --save
```
```bash
python3 "$S" set --scope user --use kimi --profile kimi --cli claude --env-file ~/.hq/env/kimi.env --models T0=<Kimi model>,T1=<Kimi model>,T2=<Kimi model>
```
```yaml
assist:
  use: [kimi]
  profiles:
    kimi:
      cli: claude
      env_file: ~/.hq/env/kimi.env
      models: {T0: <Kimi model>, T1: <Kimi model>, T2: <Kimi model>}
```

To switch from route 2 to route 1, save again with `python3 "$S" set --scope user --profile kimi --cli kimi --models …` (a leftover `env_file` does not affect the native CLI).

#### DeepSeek (dsh, DeepSeek Harness)

Needs: DeepSeek Harness installed. If the desktop app has not put `dsh` on PATH, the backend finds the bundled CLI (or set `HQ_DSH_BIN`). Without an `env_file` the key saved in the desktop app is used; to bill assist work separately, create a mode-600 file containing only `DEEPSEEK_API_KEY=<key>` and pass it with `--assist-env-file`. dsh efforts are only `off`/`low`/`high`/`max` (`medium` runs as `high`). Take model names from dsh's `list_subagent_models`; either `<provider>/<model>` or the bare model name works.

```
/hq --assist dsh --assist-models T0=deepseek-flash,T1=deepseek-flash,T2=deepseek-flash --assist-effort T0=low,T1=high,T2=high --save
```
```bash
python3 "$S" set --scope user --use dsh --profile dsh --models T0=deepseek-flash,T1=deepseek-flash,T2=deepseek-flash --effort T0=low,T1=high,T2=high
```
```yaml
assist:
  use: [dsh]
  profiles:
    dsh:
      models: {T0: deepseek-flash, T1: deepseek-flash, T2: deepseek-flash}
      effort: {T0: low, T1: high, T2: high}
      # env_file: ~/.hq/env/deepseek.env   # optional: only DEEPSEEK_API_KEY, mode 600
```

#### OpenCode

Needs: `opencode` installed with a provider configured (`opencode auth login`). Models are `<provider>/<model>`; list them with `opencode models` (the free models below are only examples). Effort is appended as `#<variant>`, and **not every model has low/medium/high**; if unsure, leave effort out or write `#<variant>` in the model name yourself. Note: OpenCode has no workspace-only sandbox, so `workspace-write` also allows shell (not run on a real machine).

```
/hq --assist opencode --assist-models T0=opencode/deepseek-v4.1-flash-free,T1=opencode/deepseek-v4.1-flash-free,T2=opencode/big-pickle --save
```
```bash
python3 "$S" set --scope user --use opencode --profile opencode --models T0=opencode/deepseek-v4.1-flash-free,T1=opencode/deepseek-v4.1-flash-free,T2=opencode/big-pickle
```
```yaml
assist:
  use: [opencode]
  profiles:
    opencode:
      models: {T0: opencode/deepseek-v4.1-flash-free, T1: opencode/deepseek-v4.1-flash-free, T2: opencode/big-pickle}
```

#### Cursor (cursor-agent)

**Written from the official flag reference, not run on a real machine.** Needs: `cursor-agent` installed and logged in (or `CURSOR_API_KEY` set), with headless mode not disabled by your team admin. The CLI has no effort flag, so tiers differ only by model; use model names your Cursor account offers. `workspace-write` also allows shell.

```
/hq --assist cursor --assist-models T0=<small model>,T1=<mid model>,T2=<mid model> --save
```
```bash
python3 "$S" set --scope user --use cursor --profile cursor --models T0=<small model>,T1=<mid model>,T2=<mid model>
```
```yaml
assist:
  use: [cursor]
  profiles:
    cursor:
      models: {T0: <small model>, T1: <mid model>, T2: <mid model>}
```

#### Antigravity (agy)

Run on a real machine (agy 1.5.27; efforts rechecked on 1.5.30). Needs: the Antigravity CLI installed and logged in, with `agy models` listing models (set `HQ_AGY_BIN` if `agy` is not on PATH; paid accounts list multiple model families such as `gemini-helium-*`, `gemini-4-hydrogen-*`, `gemini-4-carbon-*`, `gemini-4-neon-*`, `claude-sonnet-5-5-*`, `claude-opus-5-5-*`). Most model names carry their effort as a suffix (`-low`, `-medium`, `-high`, `-xhigh`), so leave effort out; or use a bare name (such as `gemini-helium`) and set effort. Efforts per model family (checked on agy 1.5.30, helium on 1.6.1): helium, hydrogen and neon low–xhigh; carbon, claude-opus and claude-sonnet low–high; `gemini-pro-orchestrator*` none; no family has `none` or `max`. An effort the family lacks is refused before anything starts; it is never moved to another level. The backend passes `--new-project` to isolate the worktree and cleans up the temporary project JSON on exit/stop. The workspace-write sandbox has no network, so do not hand it tasks that need the network; when the service is busy it returns 503, and hq disables it and gives the remaining tasks back to the host. Details in `skills/hq/references/hosts/antigravity.md`.

```
/hq --assist antigravity --assist-models T0=gemini-helium-medium,T1=gemini-helium-high,T2=gemini-helium-xhigh --save
```
```bash
python3 "$S" set --scope user --use antigravity --profile antigravity --models T0=gemini-helium-medium,T1=gemini-helium-high,T2=gemini-helium-xhigh
```
```yaml
assist:
  use: [antigravity]
  profiles:
    antigravity:
      models: {T0: gemini-helium-medium, T1: gemini-helium-high, T2: gemini-helium-xhigh}
```
Bare names with effort instead (same result; Neon when T3 is handed out too):
```
/hq --assist antigravity --assist-max T3 --assist-models T0=gemini-helium,T1=gemini-helium,T2=gemini-helium,T3=gemini-4-neon --assist-effort T0=medium,T1=high,T2=xhigh,T3=xhigh --save
```

#### Combining

Save each profile with the examples above first, then set the order: earlier entries win, and the next one is used once the previous is disabled; a profile that is the host itself is skipped.

```
/hq --assist codex,antigravity,kimi --save
```
```bash
python3 "$S" set --scope user --use codex,antigravity,kimi
```

The resulting `~/.hq/config.yaml` looks roughly like this (you can also write it by hand; keep only the profiles you use):

```yaml
assist:
  use: [codex, antigravity, kimi]
  max_tier: T2            # T0–T4, default T2; T3 and T4 must be set explicitly
  max_failures: 2         # disable a worker after this many failures in total
  profiles:
    codex:
      models: {T0: gpt-6-luna, T1: gpt-6.2-sol, T2: gpt-6.2-sol}
      effort: {T0: medium, T1: medium, T2: xhigh}
    antigravity:
      models: {T0: gemini-helium-medium, T1: gemini-helium-high, T2: gemini-helium-xhigh}
    kimi:                 # native Kimi Code CLI; for the claude CLI route add cli: claude and env_file
      models: {T0: kimi-code/k3.1-pro, T1: kimi-code/k3.1-pro, T2: kimi-code/k3.1-pro}
```

## Cross-model task packs: one coordinator, any model doing the work

Your machine can only run so many local sessions; a cloud session can only use its own model and cannot call another vendor's agent; and each model's quota runs out. `/hq --pack` lets whichever model is running HQ pull out a batch of parallel tasks with one command, which you then paste into sessions of any model:

```text
/hq --pack                      # up to 5 packs by default, using the current session's model
/hq --pack --model codex,antigravity <goal>   # recommended: name the platforms you have; each pack gets a model and effort by difficulty
/hq --pack 3 --model auto       # 3 packs, a model recommended per pack by difficulty (may cross vendors)
```

| Option | What it does | Example |
|---|---|---|
| `N` | At most this many packs; default `min(5, ready tasks that can run in parallel without conflicts)`; packs in progress and reserved count too | `/hq --pack 3` |
| `--model <platform,…>` | **Recommended.** One or more of `claude`, `codex`, `antigravity`, `deepseek`, `kimi`; each pack gets a first-choice model and effort by difficulty, with the other platforms listed as alternates | `/hq --pack --model codex`<br>`/hq --pack --model codex,antigravity` |
| `--model auto` | Recommend a model per pack by difficulty, across vendors | `/hq --pack --model auto` |
| `--model <model>` | Advanced: lock every pack to one model, only when you want that exact model. It can be wasteful on simple tasks; when it is too weak for a hard one the pack is marked ⚠, never downgraded; model names go out of date. Cursor and OpenCode have no fixed mapping, so they need this form | `/hq --pack --model <model>` |
| `--push branch` | Executors push to `hq/<session-id>` and HQ reviews and merges (default) | `/hq --pack --push branch` |
| `--push direct` | Executors self-review, verify locally, rebase and push to the target branch | `/hq --pack 2 --push direct` |
| `--sop lite` | One worktree per session; the prompt is generated by a script (default) | `/hq --pack --sop lite` |
| `--sop full` | The executor splits its pack 4–6 ways inside one session (e.g. Antigravity remote containers) | `/hq --pack 2 --sop full` |
| `[goal]` | Plan this goal first, then pack it; without it, packs come from the ready queue, backlog pool or backlog | `/hq --pack 4 add CSV export and permission checks to the api` |

**A complete round** (two packs):

1. In the HQ session: `/hq --pack 2 --model codex,antigravity`. Each pack shows a header (tier, recommended model and effort, alternates, how to set that effort in the executor, estimated time) and two blocks: the startup prompt and the check-in card.
2. Open a new session in the executor (any model, any machine, same git repository), set the model and effort from the header, and paste S1's startup prompt. Send S2 to another session the same way.
3. Once an executor starts, paste its 【HQ 开工报备】 check-in card into HQ (treated as `/hq --lock`).
4. When it finishes it prints an 【HQ 同步汇报卡片】 sync card; paste it into HQ (treated as `/hq --sync`): HQ fetches the branch, checks scope, reviews, merges, releases the lock and issues the next packs.
5. To drop a pack, or when an executor gives up: `/hq --unlock S2`, or paste the executor's 【HQ 释放锁报备】 release card into HQ.
6. To move HQ to another session: `/hq --handoff`, then send the takeover prompt to the new session.

**Standing federated mode**: to keep one HQ issuing packs, taking cards and relaying, use `/hq --stay --fed`; to work through a backlog, `/hq --stay --fed --backlog R1`.

From a terminal you can regenerate the prompts from the saved plan (find the scripts directory `$D` first):
```bash
D=$(dirname "$(find ~/.claude/skills ~/.claude/plugins ~/.agents/skills "$PWD/.claude/skills" -path '*hq/scripts/federated-locks.py' 2>/dev/null | head -1)"); echo "$D"
python3 "$D/federated-locks.py" render-prompt --file .hq/federated-locks.json --plan .hq/packs/<pack_id>/plan.json --out-dir .hq/packs/<pack_id> --markdown
```

Each pack shows its tier, recommended model and reasoning effort, and estimated time, followed by two blocks ready to copy:
1. **Startup prompt**: paste into a new session of any model. A script generates it from a fixed template with no model names, vendor names or tool-specific commands, so it works unchanged on whichever model you pick; the recommended model and reasoning effort appear only in the pack header, for you to set in the executor before sending. It is self-contained: the executor does not need hq installed. It opens its own worktree in the same git repository, edits only the files assigned to it, verifies, pushes to branch `hq/<session-id>` (never straight to the main branch), and ends with an 【HQ 同步汇报卡片】 sync card.
2. **Check-in card**: paste back into HQ once the executor starts, so HQ records the write lock.

When the executor finishes, paste its sync card back into HQ: HQ checks the changes stayed in scope, reviews, merges, updates the ledger and issues the next pack. Tiers follow task difficulty only, never the number of packs; if the model you name is weaker than a task needs, the pack is marked with ⚠. Packs are also saved under `.hq/packs/` for long prompts. A pack that has not started reserves its file scope (24 hours by default) so the next batch cannot overlap it; cancel one with `/hq --unlock <session-id>`. Full protocol: `skills/hq/references/federated-sessions.md`, section 0.

### Automatic dispatch

Pasting prompts and cards by hand can be replaced by a coordination branch in the same repository (`hq/dispatch`: tasks and state only, never merged). HQ publishes there, a small script on your machine starts the cloud sessions, and executors write their results back.

1. In the HQ session: `/hq --pack 3 --model antigravity --publish`.
2. On your machine, in a terminal inside the repository (`$D` as above). Check readiness read-only with `--preflight`, or complete repo authorization, interactive native CLI workspace trust (the script never edits `settings.json` or clicks trust dialogs) and start watching in one terminal command:
   ```bash
   python3 "$D/dispatch.py" --setup --watch
   ```
   (For Antigravity, `agy 1.6.7` was verified on macOS not to inherit parent-directory trust in local or `--remote-agent` mode, so each repo is trusted once individually.)
3. Back in HQ: `/hq --sync` collects results, checks scope, reviews and merges, exactly as with cards. `/hq --sync --status` shows every pack at any time; in a terminal it is `python3 "$D/coord.py" status`. On hosts without passive notifications, `/hq --watch` (or `federated.auto_watch: auto`) runs short-slice background `coord.py wait --timeout <min> --wake-on actionable --check-pending` (defaults: `15` local, `8` cloud) with time-based idle-spin stop guardrails (timeout JSON includes `counts`/`active`/`max_silent_min`/`paused`). A result that fails review goes back at most twice; if the second rework still fails, or a task passes twice its estimate with no code pushed for an hour, HQ takes it back and finishes it itself. Normal cold-review reworks under the cap do not trip `relay_max_failures`; `relay_max_total: 0` removes the cumulative count cap.

When the HQ session itself runs on your machine, steps 2 and 3 can be one command: `python3 "$D/dispatch.py" --plan <plan.json>` publishes, dispatches, and exits once every task has a result.

Common scenarios (copy as is):

```bash
# Read-only check of auth, CLIs, and workspace trust
python3 "$D/dispatch.py" --preflight

# One-command repo auth + interactive trust guide + watch (idempotent; jumps straight into --watch once initialized)
python3 "$D/dispatch.py" --setup --watch --only antigravity

# Raise total/per-platform concurrency and per-process launch limit (defaults: --max 3, --limit 20)
python3 "$D/dispatch.py" --watch --only antigravity,claude --max 5 --max-platform antigravity=3,claude=2 --limit 50

# Allow local execution and cap local concurrency (cloud + must_local tasks)
python3 "$D/dispatch.py" --watch --allow-local --max-local 2

# Force this run to execute all tasks locally
python3 "$D/dispatch.py" --watch --where local --allow-local --max-local 2

# Dry-run without launching / single round detaching right after start
python3 "$D/dispatch.py" --dry-run
python3 "$D/dispatch.py" --once --only antigravity --detach

# Retry one failed cloud launch locally
python3 "$D/dispatch.py" --where local --allow-local --task <session-id> --retry <session-id>

# Dispatch only one pack / check status / emergency stop and resume
python3 "$D/dispatch.py" --watch --pack <pack-id>
python3 "$D/dispatch.py" --status
python3 "$D/dispatch.py" --stop
python3 "$D/dispatch.py" --resume
```

Calling directly from a chat session (copy as is; best for already-initialized repos, read-only checks, or stop/resume):

```text
/hq --dispatch --preflight                                                      # Read-only check (prints one terminal command if gaps exist)
/hq --dispatch --status                                                         # Check local dispatcher and coordination branch status
/hq --dispatch --dry-run                                                        # Dry-run: show what would launch and with which command
/hq --dispatch --once --only antigravity --detach                               # Single round detaching right after start
/hq --dispatch --watch --only antigravity --max 5 --limit 50 --allow-local      # Watch with custom concurrency, launch limit, and local permission
/hq --dispatch --watch --where local --allow-local --max-local 2                # Force this run to execute all tasks locally
/hq --dispatch --where local --allow-local --task <session-id> --retry <session-id>  # Retry one failed cloud launch locally
/hq --dispatch --stop                                                           # Stop launching immediately and write remote pause marker
/hq --dispatch --resume                                                         # Clear local stop and remote pause markers
```

> Note: `--setup` and first-time `--authorize` require a real terminal (TTY) — run `/hq --dispatch --preflight` in chat to get the exact terminal command. Long-running `--watch` is also best kept in a separate terminal for live logs and `Ctrl-C`.

- Task state is read from GitHub only, never through the dispatcher. If your computer loses power or network, a cloud HQ session still sees how far each cloud task is and whether it finished. The status shows the current step and the time since the last sign of life, and flags tasks that look interrupted, stuck, on an offline computer, or not picked up by any dispatcher, each with what to do next. These are hints only; nothing is restarted by itself.
- An HQ session can check on a timer: Codex and Claude cloud sessions woke up by themselves in our test. Antigravity cloud `create_trigger` did not wake in testing; background `coord.py wait` auto-wakeup was verified on 2027-01-01 (cloud probe `n=1` hit an exact 600s non-daemon command limit, so cloud uses `--timeout 8` plus adaptive shrinking on exit `-1`/empty stdout, while local Form B has no 10-min cap and uses `--timeout 15`; real-task delivery loop and long container sleep are not yet verified on a real host), or send `/hq --sync --status` when you come back.
- Only one session reviews and merges a given result; a second one is told that another session is handling it.

- Tasks may use the same model as the HQ session: `--model codex` inside Codex, `--model antigravity` inside Antigravity. Each task gets its own cloud session and takes nothing from the HQ machine.
- When there are results, the dispatcher wakes the HQ session to collect them (Codex cloud and local, Claude cloud); an Antigravity HQ session waits in the background by itself. Set `dispatch_notify: false` in the PLAYBOOK to turn this off.
- Where a task runs depends on the command, not on its difficulty. `--where auto` (default) uses the platform's cloud; `--where local` runs the whole batch on your machine. A task the plan marks as local-only (`must_local`, with the reason) always runs on your machine.
- When the cloud cannot take a task, it stops and says why. It never moves to your machine by itself; the dispatcher prints the command that would do it.
- The exact model and thinking depth must be settable, or the task is refused. Antigravity, Claude Code and Codex (0.180.0 or later) work in the cloud and locally, DeepSeek only locally. Kimi, Cursor and OpenCode are refused; pasting prompts by hand still works for them.
- Running on your machine needs your permission: `--allow-local` for one run, or `python3 "$D/dispatch.py" --authorize --allow-local` once in a terminal.
- At most 3 tasks run at once per repository by default (`--max`, `--max-platform`), of which at most 2 on your machine (`--max-local`, and only if resources allow).
- You can publish more batches while others run. Overlapping write scopes are refused.
- For Antigravity the dispatcher keeps its small local process connected until the task delivers, because a disconnected session sometimes pauses. `--detach` lets go as soon as the task has started.
- A launch that failed, or may have happened, is never retried by itself: check the platform, then `--retry <session-id>`.
- `python3 "$D/dispatch.py" --stop` stops further launches everywhere. Tasks already running in the cloud keep running.
- In a public repository the task descriptions and results are public too. Anyone who can push to the repository can make the dispatcher start sessions on your account, and run tasks on your machine if you allowed that.

Details: `skills/hq/references/dispatch.md`.

## W channel and cross-vendor workers

Off by default. `skills/hq/scripts/cli-worker.sh` runs a CLI worker in the background in a separate git worktree (`.hq/worktrees/<id>`, branch `hq/<id>`); any host with a shell can use it:
```bash
W=$(find ~/.claude/skills ~/.claude/plugins ~/.agents/skills "$PWD/.claude/skills" -path '*hq/scripts/cli-worker.sh' 2>/dev/null | head -1); echo "$W"
bash "$W" start --id t2 --cli codex --model gpt-6.2-sol --effort medium --brief .hq/briefs/t2.md   # start in the background on branch hq/t2
bash "$W" status --id t2        # state (JSON): running / done / failed / commit_failed / commit_blocked
bash "$W" usage --id t2         # usage (JSON): tokens, cost_usd
bash "$W" stop --id t2          # abort
bash "$W" list                  # all workers
bash "$W" wait --timeout 30      # wait until any worker ends or the timeout passes (JSON; exit code 124 on timeout)
bash "$W" clean --id t2         # after merging, remove the worktree and branch; the same id can then start again
```

| Option | What it does | Example |
|---|---|---|
| `--id <id>` | Worker id; worktree `.hq/worktrees/<id>`, branch `hq/<id>` | `--id t2` |
| `--cli <cli>` | Which CLI: `codex`, `claude`, `opencode`, `cursor`, `dsh`, `antigravity`, `kimi` | `--cli antigravity` |
| `--model <model>` | Model name, as that CLI spells it | `--model gpt-6.2-sol`<br>`--model gemini-helium-high`<br>`--model sonnet` |
| `--effort <effort>` | Reasoning effort; a value the CLI or model lacks is refused, never moved to another level; leave it out to use the default | `--effort high` |
| `--brief <file>` | The task brief (written from `brief-template.md`) | `--brief .hq/briefs/t2.md` |
| `--base <branch or commit>` | Where the worktree starts, default the current `HEAD` | `--base hq/integration` |
| `--sandbox <mode>` | `read-only` (research or review), `workspace-write` (default), `danger-full-access` | `--sandbox read-only` |
| `--allow-dangerous` | Required together with `danger-full-access`, otherwise exit code 2 | `--sandbox danger-full-access --allow-dangerous` |
| `--owns <path or glob>` | The task's owned files, repeatable; the proxy commit only commits owned changes, and anything else stays in the worktree and is listed in `status` | `--owns src/auth --owns 'tests/**/test_auth*.py'` |
| `--env-file <file>` | `KEY=VALUE` file injected into this worker's CLI process only (must be mode 600); parsed as data, never run as a script; values never reach the logs | `--env-file ~/.hq/env/kimi.env` |
| `--label <name>` | Assist worker name; records write the model as `<name>:<model>` | `--label kimi` |
| `--verify-cmd <command>` | A project-approved verification command given by the main session; run in the worktree after a successful proxy commit, result in `status`'s `verify`; commands the worker suggests are never run | `--verify-cmd 'npm test -- auth'` |
| `wait [--id <id>]… [--timeout <minutes>]` | Block until any worker ends or the timeout passes; on timeout it adds `idle_sec` and resource readings | `bash "$W" wait --timeout 30` |
| `clean --id <id> [--force]` | Clean up a finished attempt; refuses when not merged, with unlisted changes or nothing delivered; `--force` removes anyway and prints the branch commit | `bash "$W" clean --id t2` |
| `commit --id <id> [--allow <path>]…` | Retry a proxy commit that failed or was blocked, after fixing the cause; `--allow` names a checked file to let through | `bash "$W" commit --id t2` |
| `allow-unsandboxed --cli <cli> [--sandbox <level>]` | After you agree, authorize for this project a backend that cannot provide the requested isolation (`workspace-write` on opencode, cursor, kimi); `revoke-unsandboxed` undoes it | `bash "$W" allow-unsandboxed --cli kimi` |
| `codex-rules [paths…]` | Print the Codex allow rules (for Codex as the host) | `bash "$W" codex-rules "$W" > ~/.codex/rules/hq.rules` |

Exit codes: 0 success; 1 runtime error (including a refused `clean` or a worker process that did not start); 2 bad arguments, CLI not installed, empty or oversized brief, or the backend cannot provide the requested isolation and this project has not authorized it; 3 blocked by the host sandbox (cannot create the worktree), with the fix in the output; `wait` also returns 124 (timeout) and 4 (no worker to wait for).
- **Turning it on**: using a CLI from a different vendor than the host as a worker (cross-vendor) requires `worker_clis` (e.g. `[codex, claude]`) in the Authorization section of `.hq/PLAYBOOK.md`. The host's own CLI (e.g. `--cli cursor` on a Cursor host) needs no authorization, and is how Cursor hosts get tiers to apply.
- **Sandbox**: defaults to `workspace-write`. `danger-full-access` disables all protection and **requires `--allow-dangerous` as well**; otherwise it is refused with exit code 2.
- **Commits**: workers do not commit themselves. Except in `read-only`, once the CLI exits cleanly cli-worker commits the changes to `hq/<id>` from outside the worker sandbox, naming the git directory explicitly and with hooks, fsmonitor and signing turned off. With `--owns` only owned files are committed; new files that look like secrets (`.env`, `*.pem`, `id_rsa` and so on), files over 10 MB (`HQ_COMMIT_MAX_MB`) and nested repositories are blocked, and then nothing is committed. The result is reported separately under `commit` in `status`; when the commit fails or is blocked the state is `commit_failed` / `commit_blocked`, which does not count as delivered: the changes stay in the worktree, do not clean it up, and retry with `commit` once the cause is fixed. So codex, dsh and antigravity keep their OS sandboxes and are not loosened just to commit. Those sandboxes keep `.git` read-only on purpose, so that a worker cannot plant hooks or config.
- **Host sandbox**: cli-worker itself must run outside the host's sandbox, because creating a worktree writes `.git` and workers need network. Called from inside a sandbox, `start` refuses with exit code 3 and says how to allow it. With Codex as the main host, install the allow rules once: `./install.sh --host codex --with-codex-rules` (see section 7 of `skills/hq/references/hosts/codex.md`).
- **Per CLI**: commands and sandbox mapping are in the W section of `skills/hq/references/runtimes.md`. The opencode and cursor backends are written from docs and source and tested only with fake CLIs, **not run on a real machine**. opencode, cursor and kimi have no workspace-only sandbox, so their `workspace-write` is in fact full access: the first time a project uses one, `start` refuses with exit code 2 and prints the actual permissions and the command to authorize it; once you agree, run `allow-unsandboxed` once. The authorization is stored in this project's git config (`git config --local hq-unsandboxed.<cli>.<level>`, never committed, not inherited by other projects), and you are not asked again. When such a worker finishes, `main_workspace` in `status` reports whether the main working tree changed while it ran. The dsh backend has been run on a real machine; its `workspace-write` is a real file sandbox (network is not restricted). When the desktop app has not put `dsh` on PATH, the backend finds the CLI bundled in the app (or set `HQ_DSH_BIN`). The antigravity backend has been run on a real machine; it passes `--new-project` to isolate the worktree (cleaning up the temporary project JSON on exit/stop), and its `workspace-write` uses `agy --sandbox` (files can be written; commands cannot write `.git` and have no network, so cli-worker commits for it). The kimi backend (Kimi Code CLI) has its CLI behavior verified on a real machine: print mode has no sandbox, allows every file, command and network access as `auto`, and does not support `read-only` (exit code 2).
- **Usage**: `usage` computes tokens with the common definition (input + output + cache_write, excluding cache_read).

---

## Installation

### Which method

| Your situation | Recommended |
|---|---|
| Only Claude Code, locally | [Claude Code plugin](#claude-code-plugin), or the [one-line script](#one-line-script-recommended-works-for-every-host) with `--host claude` |
| Codex, OpenCode, Cursor, dsh, Antigravity, or several tools together | [One-line script](#one-line-script-recommended-works-for-every-host) with `--host auto` |
| Claude Code cloud sessions, or pinning the version inside a project | [Install into the project repository](#cloud-sessions-and-in-project-copies) |
| No scripts | [Manual copy](#manual-copy) or [`npx skills add`](#community-installer) |

### One-line script (recommended, works for every host)

```bash
curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v0.37.1/install.sh | bash -s -- --host auto
```
When not run from inside the repository, the script first uses git to download the `v0.37.1` tag to `~/.hq-orchestrator/v0.37.1`, then installs. With a clone of this repository, run `./install.sh` directly. Full help: `./install.sh --help`.

**Common commands**

```bash
./install.sh --host auto                                   # detect your tools, install to the personal directory
./install.sh --host claude --scope project                 # install into the current project only
./install.sh --host codex --with-agents --model-map auto   # Codex, with tier templates built from the local models
./install.sh --list                                        # see where it would install; writes nothing
./install.sh --host auto --dry-run                         # print what it would do; writes nothing
./install.sh --update                                      # upgrade installed copies
./install.sh --uninstall                                   # remove installed copies
```

**Options**

| Option | What it does | Example |
|---|---|---|
| `--host <hosts>` | Which tools to install for, comma-separated. `auto` detects; `all` means every one; choose from `claude`, `codex`, `dsh`, `opencode`, `antigravity`, `cursor`; `both` is the old spelling for `claude,codex` | `--host auto`<br>`--host claude,codex` |
| `--scope user\|project` | `user` (default) installs to the personal directory, usable in every project; `project` installs into one project | `--scope project` |
| `--project-dir <path>` | With `--scope project`, the project to install into; defaults to the current directory | `--scope project --project-dir ~/code/my-app` |
| `--layout minimal\|per-host` | `minimal` (default) installs only into the fewest directories that cover the chosen tools; `per-host` uses each tool's own directory | `--host claude,codex --layout per-host` |
| `--with-agents` | Also install the tier sub-agent templates `hq-t0…hq-t4` (codex and opencode have templates); with `--update`, refresh the installed templates, keeping the models and efforts filled in | `--host codex --with-agents`<br>`--update --with-agents` |
| `--model-map <map>` | Fill in models while generating templates, for one host only; codex takes model names, optionally with `#effort` (needed when the model supports only some efforts; `auto` fills it in), opencode takes `provider/model[#effort]`; codex accepts `auto` | `--model-map auto`<br>`--model-map 'T0=<model>,T3=<model>'` |
| `--with-codex-agents` | Old spelling: install only the Codex templates, whatever `--host` says | `--host claude --with-codex-agents` |
| `--with-codex-rules` | For Codex as the main host: writes `~/.codex/rules/hq.rules` (project scope: `<project>/.codex/rules/`) so that the installed `cli-worker.sh` and the few git write commands hq uses run outside the Codex sandbox. Nothing is written without this flag; delete the file to undo. With `--update`, regenerate an existing rules file for the new version | `--host codex --with-codex-rules`<br>`--update --with-codex-rules` |
| `--dry-run` | Print what would be done, write nothing | `--host auto --dry-run` |
| `--force` | Overwrite existing targets (by default it refuses, exit code 3); with `--update`, overwrite local changes or downgrade, saving the old copy under `~/.hq-orchestrator/backup/` | `--host claude --force`<br>`--update --force` |
| `--list` | Show detected tools, installed copies and the install plan; writes nothing | `--list --scope project` |
| `--update` | Update copies this script installed to the current version; if a copy has local changes or would be downgraded, show the differences and change nothing (exit code 3); with `--host`, only those tools' copies | `--update --scope project --project-dir ~/code/my-app` |
| `--latest` | First look up the repository's latest release tag; if it is newer than this script, download that version and run it (usually with `--update` or `--list`). Cannot be combined with `HQ_REF` | `--update --latest` |
| `--uninstall` | Remove copies this script installed (only those with an install record); with `--host`, only those tools' copies, keeping directories other tools also read | `--uninstall`<br>`--uninstall --host codex` |

**Environment variables**

| Variable | What it does | Example |
|---|---|---|
| `HQ_REF` | Which tag or branch the one-line install downloads; defaults to `v0.37.1` | `HQ_REF=main` |
| `HQ_CACHE_DIR` | Download cache directory; defaults to `~/.hq-orchestrator` | `HQ_CACHE_DIR=/tmp/hq` |
| `HQ_REPO_URL` | Which git repository to download from; defaults to this one | `HQ_REPO_URL=https://example.com/fork.git` |
| `DSH_HOME` | dsh's home directory; defaults to `~/.dsh` | `DSH_HOME=~/tools/dsh` |
| `CODEX_AGENTS_DIR`, `OPENCODE_AGENTS_DIR` | Where to put the sub-agent templates instead | `CODEX_AGENTS_DIR=~/tmp/agents` |
| `CODEX_RULES_DIR` | Where to put the Codex allow rules instead | `CODEX_RULES_DIR=~/tmp/rules` |

**Where it installs**: `--host auto` detects installed tools by command (`claude`, `codex`, `opencode`, `agy`, `agy-plugin-proxy`, `cursor-agent`) or config/runtime directory (`~/.claude`, `~/.codex`, `~/.dsh`, `~/.config/opencode`, `~/.gemini/antigravity-cli`, `~/.gemini/antigravity`, `~/.gemini/skills`, `~/.gemini/config/skills`, `/opt/antigravity/bin`, `~/.cursor`). Many tools read the same directory, so by default (`--layout minimal`) the skills go only into the fewest directories that cover the chosen tools, avoiding duplicate copies on the same machine; for all tools that is just two (`~/.claude/skills` and `~/.agents/skills`). For Antigravity, local machines (Form B) use `~/.agents/skills` so you keep a single shared user directory without creating extra copies, while remote cloud devboxes (Form A) or machines that already have `~/.gemini/skills` use `~/.gemini/skills`:

| Directory (personal / project) | Read by |
|---|---|
| `~/.gemini/skills` / `-` (project scope falls back to `<project>/.agents/skills`) | antigravity (remote cloud devbox Form A / Customizations mount; local Form B defaults to `~/.agents/skills`) |
| `~/.gemini/config/skills` / `-` | antigravity (scanned by `--list` / `--update`) |
| `~/.agents/skills` / `<project>/.agents/skills` | codex, dsh, opencode, antigravity |
| `~/.claude/skills` / `<project>/.claude/skills` | claude, opencode, cursor |
| Tool-specific directory (used when installing for one tool or `--layout per-host`) | `${DSH_HOME:-~/.dsh}/skills`, `~/.config/opencode/skills`, `~/.cursor/skills` (project scope: `skills/` under `.dsh/`, `.opencode/`, `.cursor/`) |

OpenCode reads both of the first two, so with Claude Code and Codex both installed it sees two copies of the skill and loads one by its own rules.

**Tier sub-agent templates** (`--with-agents`): make T0–T4 actually use different models on the host. Codex goes to `~/.codex/agents/*.toml`, OpenCode to `~/.config/opencode/agents/*.md` (project scope: `<project>/.codex/agents/`, `<project>/.opencode/agents/`). `--model-map` generates templates with real models on the spot; without it, Codex templates hold placeholders (must be replaced) and OpenCode templates set no model (inherit the parent session's model, so tiers do not apply).
```bash
./install.sh --host codex --with-agents --model-map auto
./install.sh --host opencode --with-agents --model-map 'T0=<p/small>,T1=<p/mid>,T2=<p/mid>,T3=<p/best>,T4=<p/best>'
```

**Install records and exit codes**: it only copies files and changes no config (the one exception: an explicit `--with-codex-rules` writes one rules file); all targets are checked first, then the full set of new files is staged next to them and verified, and only then swapped in; if anything fails midway the old copies are restored, so it never installs halfway. Each copy gets a `.hq-install.json` (version, source, hosts) and a `.hq-install.sum` (a checksum per file, used on upgrade to spot local changes); the `hq` copy also carries `CHANGELOG.md`; personal scope also writes `~/.hq/skill-path` so the skill can find its scripts. Exit codes: 0 success; 2 invalid arguments; 3 target exists (add `--force`, or use `--update`), or on `--update` a copy has local changes or a newer version (add `--force` after reading the differences); 4 nothing to act on (no tool detected, nothing to update or remove); 5 download failed or incomplete package; 6 write failed (old copies restored).

**After installing**: Codex usage in `hosts/codex.md`; dsh first-run steps in `hosts/dsh.md`; OpenCode in `hosts/opencode.md`; Antigravity in section 4 of `hosts/antigravity.md`; Cursor in `hosts/generic.md`.

### Claude Code plugin

```
/plugin marketplace add lostoy0/hq-orchestrator      # or a local path
/plugin install hq-orchestrator@hq-orchestrator-marketplace
```
Then invoke them with `/hq-orchestrator:hq <goal>` and `/hq-orchestrator:hq-retro`.

### Community installer

Covers 70+ agent tools, skills only:
```bash
npx skills add lostoy0/hq-orchestrator                    # pick tools interactively
npx skills add lostoy0/hq-orchestrator -a opencode -a cursor
```
Whether it copies `scripts/` and `references/` in full is unverified; without the scripts, resource probing and the W channel do not work, so use the one-line script in that case.

### Manual copy

```bash
mkdir -p ~/.claude/skills && cp -r skills/hq skills/hq-retro skills/hq-plan skills/hq-prd skills/hq-research skills/hq-arch skills/hq-design skills/hq-blueprint skills/hq-launch ~/.claude/skills/
```
Then type `/hq <goal>` and `/hq-retro` in any project. A manual copy has no install record, so `--update` skips it.

### Cloud sessions and in-project copies

Each cloud session clones the repository into a fresh container and **cannot see your machine's `~/.claude`**; nothing installed locally carries over, including plugins installed with `/plugin install` on your machine. In testing, a cloud session gets skills and plugins from two places: `.claude/skills/` committed to the target project's repository, and plugins enabled for your claude.ai account or organization.

**Recommended (verified in the cloud): copy the skills into the project repository and commit them.**
```bash
./install.sh --host claude --scope project --project-dir <project path>
```
After committing `.claude/skills/`, cloud sessions started from this repository can use `/hq` and `/hq-retro`, and the helper scripts (such as `scripts/resources.sh`) run as well. It needs no network or marketplace and pins the version, but every project holds its own copy to upgrade.

**Alternative: account- or organization-level plugin.** Enable it for your account or organization in the claude.ai plugin directory (the plugin has to be in your organization's directory first, which may need an admin).

> ⚠️ **Do not rely on declaring the plugin in the project's `.claude/settings.json` for the cloud.** Declaring `hq-orchestrator@hq-orchestrator-marketplace` with `extraKnownMarketplaces` + `enabledPlugins` was tested in 2026-11: cloud sessions **do not install the plugin and report no error**, and `hq-orchestrator:hq` is missing from the skill list. If you set it up that way from another guide and it does not work, this is why; use the approach above instead.

You could also run `install.sh` from the environment's setup script or a SessionStart hook on every session, but this is untested and reinstalls every time; the approach above is usually simpler.

`.hq/` (the ledger, run records and retro reports) is not committed by default, so it is lost when the cloud container is reclaimed. To retro across cloud sessions, set `runs_persist: branch` in `.hq/PLAYBOOK.md`; see [Retros and data](#retros-and-data).

### Avoiding duplicate installs

The following describes Claude Code (per the ["skills that share a name" section of the official skills docs](https://code.claude.com/docs/en/skills), checked 2026-12). Other hosts resolve duplicate names differently; the principle is the same: keep one copy per machine and project.

| Situation | Effect | Recommendation |
|---|---|---|
| A personal copy (`~/.claude/skills/hq`) plus an in-project copy (`.claude/skills/hq`) | Personal wins for same-name skills: only the personal copy loads locally and the project copy is **silently shadowed** (no extra tokens). If you upgrade the project copy but not the personal one, you still run the old version locally; cloud sessions cannot read your personal directory and use the project copy, so local and cloud behaviour can differ | To support the cloud, keep only the project copy and remove the personal one (`./install.sh --uninstall`); for local-only use, keep only the personal copy. If you keep both, keep them on the same version |
| The plugin plus any copy (personal or project) | Plugin skills are namespaced, so **both load**: you get `/hq` and `/hq-orchestrator:hq`, the names and descriptions of all 9 skills take up context twice in every session, the model may pick either one, and the two versions drift apart over time | Pick one: if you only use the plugin, remove the copy; if you develop it locally, keep it and call `/hq` explicitly while debugging |
| Antigravity multi-directory coexistence (`~/.gemini/skills`, `~/.gemini/config/skills`, `~/.agents/skills`, plus project `.agents/skills`; in Form A also project `.claude/skills`) | Local Form B loads workspace `.agents/skills` > global `~/.gemini/config/skills` > `~/.agents/skills` (it does not read project `.claude/skills`); in a remote Antigravity cloud devbox (Form A), `lookup_skill` loads the mounted account Customizations copy at `~/.gemini/skills`, shadowing project `.agents/skills` and `.claude/skills` | Keep only `~/.agents/skills` on a local machine; in a remote cloud devbox (Form A), keep versions in sync (`./install.sh --update --host antigravity --force` and `/hq --update` to persist via `update_skill`) |
| Using any other copy while a personal copy exists (installed with `--scope user`) | The installer's `~/.hq/skill-path` points at the personal copy, and `/hq` reads it first when looking for helper scripts (`resources.sh`, `cli-worker.sh`, `metrics.py` and so on), so the plugin or project copy may run the personal copy's older scripts | As above: keep one copy, or keep versions identical |

The skill listing holds only names and descriptions; the full `SKILL.md` loads when a skill is invoked. So duplicates only cost tokens in the "plugin plus a copy" case, and not much; the main risk is **running a different version than you think**. The ledger and run records (`.hq/`, `~/.claude/hq/runs/`) are unaffected: every copy writes to the same place. If you are unsure what is installed locally, run `./install.sh --list` (add `--scope project --project-dir <path>` for project copies) and `ls ~/.claude/skills ~/.claude/plugins`.

## Upgrading and uninstalling

**Easiest** (from v0.19.0): type `/hq --update` in a session in the project. It finds the copies the installer put in this project and in your personal directory, upgrades them to the latest release, lists what changed in between, flags duplicate installs, and finally asks whether to commit the project copy. For a plugin install it only tells you how to update in `/plugin`.

Outside a session, first check what you have: `./install.sh --list` shows each installed copy with its path and version (from the copy's `.hq-install.json`) and flags duplicate installs. Then upgrade the same way you installed:

| Install method | How to upgrade |
|---|---|
| One-line script | `curl -fsSL https://raw.githubusercontent.com/lostoy0/hq-orchestrator/v0.37.1/install.sh \| bash -s -- --update --latest` |
| One-line script (cloned repository) | `./install.sh --update --latest` (or `git pull`, then `./install.sh --update`); for project scope add `--scope project --project-dir <path>` |
| Claude Code plugin | `/plugin marketplace update hq-orchestrator-marketplace`, then update `hq-orchestrator` from `/plugin`; for a marketplace added from a local path, `git pull` in that directory first (steps below the table) |
| `npx skills add` | Run the same command again to overwrite |
| Manual copy | Get the new version and run the `cp -r` command again (it overwrites the old files) |
| In-project copy | `./install.sh --update --latest --scope project --project-dir <path>`, then commit |

**Upgrading the Claude Code plugin** (`/hq --update` does not handle plugins):

1. Refresh the marketplace to fetch the latest version: `/plugin marketplace update hq-orchestrator-marketplace`. If you added the marketplace from a local path, `git pull` in that directory first.
2. Type `/plugin`, select `hq-orchestrator` in the installed list, and choose update.
3. Start a new session, or run `/reload-skills`, to load the new version.
4. Check the version in `/plugin`. If you also installed a copy with `install.sh` (`~/.claude/skills/hq` or `.claude/skills/hq` in a project), you get both `/hq` and `/hq-orchestrator:hq` and the two versions drift apart; keep only one (see [Avoiding duplicate installs](#avoiding-duplicate-installs)).

Notes:

- `--update` updates copies to the version of **the script you are running**. With `--latest` it first uses git to look up the repository's latest release tag (vX.Y.Z) and, if that is newer than the script, downloads and runs that version's script. Without it nothing goes online, so get the new script first (the one-line command with the new tag, or `git pull`). If an installed copy is newer than the script, `--update` refuses (exit code 3); it never downgrades.
- If you edited an installed copy (for example added your own mapping to `calibration.md`), `--update` first lists the changed files and the differences and changes nothing (exit code 3). To keep them, skip the upgrade or move the change into the project's own files (such as `.hq/PLAYBOOK.md`); to overwrite, add `--force` and the old copy is saved under `~/.hq-orchestrator/backup/<time>/`. Copies installed by v0.24.6 or earlier have no file list; when it cannot tell, it also saves the old copy before updating.
- Skills added in a new version (such as `hq-plan` in v0.6.0, `hq-blueprint` and `hq-launch` in v0.9.0): `--update` installs them next to each updated `hq`. Skills a new version removed, and copies in directories no longer supported (such as project-level `.gemini/skills` from the retired Gemini CLI), are marked "orphan" by `--list`, moved to the backup directory by `--update` and deleted by `--uninstall`. Personal `~/.gemini/skills` is actively managed for Antigravity and is never treated as an orphan.
- `--update` only silently updates copies with an install record. Manual copies or v0.3 copies in other directories are skipped with a notice (`./install.sh --host <host> --force` to reinstall). For Antigravity copies under `~/.gemini/skills` / `~/.gemini/config/skills` synced via Customizations or `update_skill` (which do not retain `.hq-install.json`), `--list` and `--update` flag them with diffs against the new version and refuse to overwrite by default (exit code 3); add `--force` to back up the old copy under `~/.hq-orchestrator/backup/` and take them over safely. In an Antigravity remote cloud devbox, `/hq --update` also walks you through persisting all 9 skills to account Customizations via `update_skill`.
- Sub-agent templates (`hq-t0…t4` installed with `--with-agents`) and the Codex rules file (`hq.rules`): `--update` compares them with the new version and, when they differ, shows the differences and the refresh command without changing them. Add `--with-agents` to refresh the templates (keeping the models and efforts filled in) or `--with-codex-rules` to refresh the rules; the old files are saved. To change models, reinstall with `./install.sh --host <host> --with-agents --model-map '…' --force`.
- Start a new session after upgrading so the host picks up the new skills (in Claude Code you can also run `/reload-skills`).

**Uninstalling**: `./install.sh --uninstall` (for project scope add `--scope project --project-dir <path>`) removes only copies this script installed and recorded; add `--host <host>` to remove only those tools' copies (directories other tools also read are kept, with a notice). Remove the plugin with `/plugin`.

---

## Retros and data

### Improvement loop: record → retro → change the plugin

1. **Record**: tasks are registered once per batch at dispatch (`record.py register`); at the end `record.py finish` / `close` write complete lines to `.hq/runs/<run_id>.jsonl`. The main session fills in only judgement fields; times, attempts, scope violations, review rounds and delivery state come from the worker status, git, the merge gate and the review records (format in `metrics-schema.md`, including `host`; local runs also keep a copy in `~/.claude/hq/runs/`, which the Codex host uses too). Cost is measured mainly by `cost_usd`; `tokens` excludes cache reads.
2. **Retro**: after roughly 5 runs or 20 tasks, the main session reminds you to run `/hq-retro`. It produces a metrics report with `metrics.py`, first checks earlier changes against their acceptance metrics in `CHANGELOG.md`, then has an independent sub-agent draft evidence-backed suggestions (a pattern must appear in at least 3 tasks or 2 runs). Project-specific lessons go straight into `.hq/PLAYBOOK.md`. Whether an earlier change met its target is decided, where possible, by `metrics.py --check-changelog` from the machine-checkable "验收判定" expressions in `CHANGELOG.md`, on data split by plugin version and with a quality guard, and the entry's conclusion follows its "验证方式" (regression: closed on merge; metric: waits for data; observation: parked when due and unobserved); the retro first reads its previous report (including rejected suggestions), and its prompt carries back only entries whose status changed plus open evidence; the report also groups results by version, verification level, rule flags (`flags`) and standing-mode recommendation acceptance.
3. **Change the plugin**: suggestions about the plugin itself need your approval. The report ends with a prompt you copy into a session on the hq-orchestrator repository; it edits the files, runs the same tests as CI and adds a "pending verification" entry to the unreleased section of `CHANGELOG.md`, leaving the version alone (the maintainer bumps every version string at release time with `scripts/bump-version.sh`). The next retro verifies the change and reverts it if it missed its target.

### Common commands

In a session:
```text
/hq-retro            # retro: metrics report + did the last change meet its target + evidence-backed suggestions + a prompt to change the plugin
/hq-retro --export   # no retro, just export anonymized data
```

In a terminal (`$D` is the hq skill's `scripts/` directory, found as shown at the end of [Cross-model task packs](#cross-model-task-packs-one-coordinator-any-model-doing-the-work)):

| Situation | Command |
|---|---|
| Metrics report for this project | `python3 "$D/metrics.py" .hq/runs` |
| Combine this project, the cloud archive and every local project | `python3 "$D/metrics.py" .hq/runs .hq/runs-archive ~/.claude/hq/runs` |
| Only the last 5 runs | `python3 "$D/metrics.py" .hq/runs --last 5` |
| One project from the cross-project directory | `python3 "$D/metrics.py" ~/.claude/hq/runs --project my-app` |
| Only runs on or after a plugin version | `python3 "$D/metrics.py" .hq/runs --since-version 0.24.0` |
| Only runs before a version (before/after comparison) | `python3 "$D/metrics.py" .hq/runs --before-version 0.24.0` |
| Judge pending changes by their CHANGELOG verdict expressions | `python3 "$D/metrics.py" .hq/runs --check-changelog CHANGELOG.md` |
| Check one batch's records (read-only; against the task ids the ledger says it should have) | `python3 "$D/metrics.py" .hq/runs --check-run <run_id> --task-ids t1,t2,t3` |
| Record the starting plugin version when a batch begins | `python3 "$D/metrics.py" .hq/runs --start-run <run_id>` |
| Fill in a missing version on the run line when you know it | `python3 "$D/metrics.py" .hq/runs --check-run <run_id> --fill-version <version>` |
| Pre-merge gate (shared by all channels: range, adds/deletes/renames, uncommitted items, scope) | `python3 "$D/merge-gate.py" check --base <dispatch base> --candidate hq/<id> --target hq/integration --owns 'src/x/**'` |
| Delivery state and running alerts of a batch | `python3 "$D/record.py" status --run <run_id>` |
| Re-render the ledger's task table | `python3 "$D/record.py" ledger --run <run_id> --write .hq/LEDGER.md` |
| Deterministic reads of recon (read-only: playbook, repository, CI triggers, resources, assist settings, doc stages) | `python3 "$D/preflight.py" --repo .` |
| JSON for other tools | `python3 "$D/metrics.py" .hq/runs --format json` |
| Export anonymized data (with per-record rows) | `python3 "$D/metrics.py" .hq/runs --export-anon --raw` |
| Save run records to the `hq/runs` branch and push | `bash "$D/runs-persist.sh" save branch` |
| Don't push (e.g. when wrapping up with `/hq --stop --no-push`): write only the local `hq/runs` branch, nothing goes to the remote | `bash "$D/runs-persist.sh" save branch --no-push` |
| Commit to the current branch (when the PLAYBOOK sets `runs_persist: commit`, or you agreed to it for this batch) | `bash "$D/runs-persist.sh" save commit` |
| Fetch records from `hq/runs` (into `.hq/runs-archive/`) | `bash "$D/runs-persist.sh" fetch` |

### Saving run records

The PLAYBOOK's `runs_persist`:

| Value | What happens | For |
|---|---|---|
| `off` | Records stay in local `.hq/runs/` (local runs also copy to `~/.claude/hq/runs/`) | Local-only use |
| `branch` | After each batch, `runs-persist.sh save branch` writes the records under `runs/` on a dedicated `hq/runs` branch and pushes it; append-only, safe with several sessions writing at once, never touches the working tree or the current branch | Cloud (recommended; `/hq` asks once at the end of the first cloud run) |
| `commit` | `runs-persist.sh save commit` commits only the record files to the current branch, pushed with the batch | Projects that cannot use a dedicated branch (your call; when `hq/runs` cannot be pushed the records stay on the local branch, and the setting is never switched here automatically) |

`/hq-retro` first runs `runs-persist.sh fetch` to copy the `hq/runs` records into `.hq/runs-archive/`, then summarizes them with the local records (each run counted once). `hq/runs` is a separate history branch; do not merge it into other branches.

### Sharing data to improve the plugin

Entirely voluntary, never uploaded automatically:

1. Run `/hq-retro --export`. It uses `metrics.py --export-anon` to export a whitelist: only enum and number fields such as tier, model, channel, duration, cost and pass rates are kept; all free text (task titles, goals, notes, verification output) and project names are removed, run ids are hashed, and timestamps are cut to dates. The whitelist is in `metrics-schema.md`.
2. The export is shown to you in full and saved to `.hq/retro/export-<date>.json`.
3. If you want to share it, open an issue with the [retro-data template](https://github.com/lostoy0/hq-orchestrator/issues/new?template=retro-data.md) and paste it. Issues are public; review the content once more before posting.

`/hq-retro` mentions this only once, at the end of the first retro report (tracked by `share_hint` in the PLAYBOOK).

---

## Supported hosts

`SKILL.md` only uses abstract capabilities (spawn_worker, monitor, ...); each host's concrete calls live under `skills/hq/references/hosts/`.

| Host | Host doc | Status |
|---|---|---|
| Claude Code (local CLI, cloud sessions, desktop, IDE) | `hosts/claude-code.md` | Primary host, used in practice since v0.2 |
| Codex CLI | `hosts/codex.md` + `adapters/codex/` | `codex exec`, the model catalog and the native sub-agents `hq-t0…t4` verified on a real machine (tiers take effect, at most 3 run at once by default; section 8); as the main host its sandbox keeps `.git` read-only, so the W channel and commits need the allow rules (`--with-codex-rules`, section 7); with them, dispatching a worker, the proxy commit and the merge have been run on a real machine |
| **DeepSeek Harness (dsh) · recommended DeepSeek path** | `hosts/dsh.md` | Native host: `subagent` sets provider/model/reasoning effort per call; **only the official docs were read, not run on a real machine** |
| DeepSeek backend · path 2: Claude Code with DeepSeek | `hosts/deepseek.md` | Tiers collapse to flash/pro; cloud sub-sessions (B) still use Claude models |
| DeepSeek backend · path 3: Codex with DeepSeek | `hosts/deepseek.md` + `hosts/codex.md` | Config example from official summaries, to be tested |
| **OpenCode (V2)** | `hosts/opencode.md` + `adapters/opencode/` | Native host: `hq-t0…t4` sub-agents each carry `provider/model#variant`, so tiers apply per task; **only the official docs were read, not run on a real machine** |
| Cursor | `hosts/generic.md` | Basic support: skill directories registered from the official docs, **not run on a real machine**; with a shell, use the W channel, otherwise **degraded mode** (the main session executes serially itself with the same plan, ledger and quality gates). Native sub-agent adapters are planned in `docs/design-more-hosts.md` |
| Other tools that support SKILL.md | `hosts/generic.md` | Same as above; installable with `npx skills add` |
| Kimi (assist worker, not a host) | `hosts/kimi.md` | Takes T0–T2 tasks (up to T3/T4 when `max_tier` says so) over the W channel; the native Kimi Code CLI (`--cli kimi`) behavior is verified on a real machine (kimi 2.7.3), Kimi models still need an account with a subscription to confirm; the claude CLI route is compiled from public docs, not run on a real machine |
| **Antigravity (Remote Cloud devbox / local `agy` & desktop)** | `hosts/antigravity.md` sections 2–6 | Native host (from v0.19.0) with two explicit morphologies: **Remote Cloud devbox** (`Workspace: "inherit"` + manual external `git worktree add`, 4–6 in-container subagents with `flock` for Docker IT, no W/B channel, scales across containers via **Channel F** federated multi-session `/hq --stay --fed`) and **Local desktop/CLI** (`Workspace="branch"/"share"`, local W channel `--new-project`, `transcript.jsonl` token usage); A channel defaults to `Model: "inherit"` unless the user explicitly asks to switch tiers |
| Antigravity as an assist worker | `hosts/antigravity.md` section 7 | On another host, takes T0–T2 tasks (up to T3/T4 when `max_tier` says so) over the W channel (`--cli antigravity`, command `agy --new-project`); run on a real machine (agy 1.5.27, including paid multi-model families) |

### How much the model matters

**The quality and efficiency of hq depend first on the models you can use.** The plugin picks a suitable model and thinking depth from what is available; it cannot close the gap between models. On a host with weaker models, the same goal usually takes more rework, and hard tasks may not be done well.

The models hq actually recommends, at each thinking depth, from public benchmarks compiled on 2026-12-28 (Artificial Analysis Coding Agent Index v2.1; a few models keep their 12-22 figures). Costs are at API prices, which is not the same as subscription quota use.

| Model | Thinking depth | Coding score | Cost per task | Time per task | Tiers where hq uses it |
|---|---|---|---|---|---|
| Claude Opus 5.6 | max | 60 | $10.92 | 66 min | - |
|  | xhigh | 60 | $3.11 | 24.3 min | - |
|  | high | 59 | $2.06 | 18.2 min | One try when a T3/T4 task stays unsolved |
|  | medium | 58 | $1.64 | 14.9 min | T3, T4 |
|  | low | 57 | $1.56 | 13.4 min | T2 |
| Claude Sonnet 5.6 | max | 57 | $3.93 | 42.1 min | - |
|  | xhigh | 57 | $1.68 | 24.1 min | - |
|  | high | 54 | $1.00 | 17.6 min | - |
|  | medium | 50 | $0.66 | 15.4 min | Step up from T1 when unsure |
|  | low | 48 | $0.51 | 12.9 min | T0 (code, lookups), T1 |
| Claude Haiku 5.5 | max | 30 | $2.25 | 78 min | - |
|  | low | no data | no data | no data | T0 (renames, formatting, copy and config) |
| GPT-6.3 Astra | max | 55 | $6.20 | 22.7 min | - |
|  | xhigh | 54 | $3.35 | 14.4 min | - |
|  | high | 54 | $2.15 | 10.5 min | T3, T4 |
|  | medium | 50 | $1.05 | 8.1 min | T2 when in a hurry |
|  | low | 34 | $0.52 | 6.1 min | - |
| GPT-6.2 Sol | max | 49 | $1.22 | 17.5 min | - |
|  | xhigh | 50 | $0.90 | 12.6 min | T2 |
|  | high | 47 | $0.76 | 10.6 min | - |
|  | medium | 45 | $0.57 | 8.4 min | T0 (code), T1 |
|  | low | 37 | $0.33 | 7.2 min | - |
| GPT-6 Luna | max | 26 | $0.19 | 23.5 min | - |
|  | medium | no data | no data | no data | T0 (non-code) |
| Gemini Helium | xhigh | 50 | $1.72 | 15.7 min | T2; T3, T4 without Neon ⚠ |
|  | high | 47 | $1.27 | 13.8 min | T1 |
|  | medium | 34 | $0.63 | 8.3 min | T0 (code) |
|  | low | 14 | $0.30 | 3.9 min | T0 (non-code) |
| Gemini 4 Neon | xhigh | 59 | $9.96 | 30.5 min | T3, T4 |
|  | high | 55 | $4.10 | 23.3 min | - |
| DeepSeek V4.1 Flash | max | 49 | $0.43 | 19.4 min | T3, T4 in dsh ⚠ |
|  | high | 47 | $0.36 | 16.8 min | T1, T2 ⚠ |
|  | low | no data | no data | no data | T0 |
| Kimi K3.1 Pro | max | 49 | $2.94 | 41.8 min | - |
|  | high | 39 | $2.50 | 23.4 min | T1–T4 ⚠ |
|  | low | no data | no data | no data | T0 |

Tiers are for code tasks unless marked "non-code"; T0 is the simplest and T4 the hardest. "-" means not used by default; ⚠ means the model is too weak for that tier and is used only when it is all you have. The native Kimi CLI cannot set a depth, so it runs at its default, high.

- **Deeper thinking does not always pay off**: from low to max, Opus gains only 3 points for 7 times the cost and about 5 times the time. Depth helps Sonnet more, from 48 at low to 57 at xhigh.
- **The top score is not always the best fit**: Neon / xhigh scores just 1 point above Opus / medium, at about 6 times the cost and 30 minutes per task instead of 15.
- **Run hard T3 and T4 tasks on Claude Code, Codex, or Antigravity with Gemini 4 Neon.** Gemini Helium tops out at 50 and suits work up to T2.
- **DeepSeek and Kimi work better as assist workers**: let one of the hosts above coordinate and review, and hand them the simple tasks. DeepSeek scores lower but is very cheap, so it is good value for T1 code; Kimi mainly makes sense for using up a subscription you already have.
- When a model is too weak for a task's tier, hq flags it with `⚠`. It does not quietly lower the tier or the review bar.
- Rankings change as models ship, and benchmarks are not your project. Other models, the general-purpose scores (which apply to non-code tasks), sources and gaps are in [model-data.md](skills/hq/references/model-data.md); use `/hq-retro` to see the real first-pass rate on your own work.
- The table is a snapshot of that date; the next section says how to update it.

### Keeping the model data current

Vendors release new models often, so the comparison table and tier recommendations go stale. Run this about once a month, or when an important model ships. Open a Claude Code session on the hq-orchestrator repository and type:

| Command | What it does |
|---|---|
| `/hq-update-models` | Researches the latest models and benchmarks of every vendor, then updates the [comparison data](skills/hq/references/model-data.md), supported models and per-tier recommendations |
| `/hq-update-models kimi deepseek` | Updates only the named vendors or models |
| `/hq-update-models --check` | Only researches and reports changes and suggestions; edits nothing |

- The two forms that edit files merge and push straight to main once every local check passes; no PR is opened.
- No release and no version bump. Your `~/.hq/config.yaml` and installed templates are left alone, and choices marked as the user's decision are not changed automatically.
- This command maintains this repository. It is not installed with the plugin, so it does not work in other projects.

## Design highlights

- **Orchestrate or not**: orchestration has a fixed overhead, so small tasks do not get sub-sessions.
- **Parallelism serves total wall time**: shorten the critical path first; bundle small related tasks, and split only large tasks whose files do not overlap.
- **Difficulty tiers**: scored on 5 dimensions in `calibration.md` into abstract tiers T0–T4, then mapped per host to concrete models (on Claude Code, haiku/low through opus/medium; T3 and T4 move to opus/high only after repeated failures). Tier choice includes the cost of failing and redoing; when difficulty is unclear, research first.
- **Depth follows the model**: the same depth name means different quality on different models, so dispatch, `/hq --pack --model <model>`, assist workers, reviews and handoffs all look up the depth with `scripts/tier_effort.py` and flag a model that is too weak for the tier.
- **Round up when unsure** (`calibration.md` rule 9): Codex, dsh and DeepSeek backends have cheaper quotas and go up a full tier; Claude Code goes up one step (T1 to sonnet/medium, T2 to opus/medium). T3 already uses the strongest model and does not go deeper for uncertainty, high risk or hard-to-automate verification (adjust with `cost_weight` in the PLAYBOOK).
- **Tiers depend only on difficulty, never on concurrency** (rule 11): when you ask to "run as many as possible", or there are many tasks, tight resources or quota, or rate limits, HQ runs fewer at once or queues them; it never lowers a model or thinking depth to fit more workers. It only does so when you explicitly say lower models are fine in order to run more, and even then data, security, top-tier tasks and all reviews stay put by default.
- **Dynamic re-tiering**: sub-sessions send a checkpoint on out-of-scope derived work, unexpected difficulty or repeated failure; a stuck task is handed to a new session one tier higher that continues from its branch. No downgrade handoffs.
- **Run-location routing**: tasks that need local resources always run locally; long tasks that can run in parallel go to the cloud; small tasks run in-process.
- **Resource protection**: resources are checked before every dispatch, and dispatch is controlled at three levels: GREEN/YELLOW/RED (UNKNOWN when some readings cannot be read, treated like YELLOW: at most one more). Each sub-session is given a build parallelism limit. At RED, the most recently started heavy task is stopped.
- **Quality control**: three quality gates; verification is graded by risk into doc/code/high/e2e, the main session re-runs acceptance commands itself only for high, and the full suite runs only at checkpoints; high-risk or large changes get a separate independent reviewer.
- **Large batches sharded by workload** (`references/scale-out.md`, `scripts/scale.py`): for tasks that repeat one kind of work unit many times (page walkthroughs, bulk file edits), the shard count comes from "units × minutes per unit + start-up overhead" and a target shard length (40 minutes by default), not from the number of modules (e.g. 600 pages × 1.5 min with a concurrency limit of 20 → 20 shards of about 53 minutes each, instead of 4 shards of about 4 hours each; if the limit is too low it asks you to raise it). Shared tools are fixed first by a prerequisite session, and each shared file gets a single owner. At each check-in an `HQ-PROGRESS` line gives the remaining time; a straggler with enough work left is split onto new sessions, one that is nearly done is left alone.
- **Layered verification, group merges**: sub-sessions run only type checks and related tests (the full suite only when they change shared foundation files); each check-in merges all delivered shards whose verification evidence has been checked, and verifies once; on a failure the changed paths only set the order of investigation: the most suspect shard is reverted first and the failing tests are rerun on the shards kept, which stay only if that rerun passes; the full suite waits for checkpoints such as a finished batch, every N merged shards or before pushing to main. Completion requires a `## 交付` (Delivery) section with a verification result, not just the word appearing somewhere; the script only answers "received" and "claims done", and whether a shard can be merged is decided by the main session after checking the evidence.
- **Monitoring starts minimal**: shard check-ins read only the progress line and the latest event, propose a re-split or re-plan when a shard lags or unit times were broadly misestimated, and send one reminder when a shard is idle; if a batch ends with severe or repeated problems, the report suggests running `/hq-retro`. Heavier machinery (threshold monitoring, rate-limited analysis, automatic calibration) waits for real run data (triggers in the "Deferred" section of `references/scale-out.md`).
- **Recoverable**: all state is written to the ledger, so work can continue after context compression or a session restart.

## Repository layout

```
Plugin and extension manifests
  .claude-plugin/plugin.json             Claude Code plugin manifest (v0.37.1)
  .claude-plugin/marketplace.json        for installing with /plugin marketplace add

Core skills /hq and /hq-retro
  skills/hq/SKILL.md                     core workflow: orchestrate or not → recon → plan → pick tier → pick location → control concurrency → dispatch → monitor and re-tier → review and merge → record data → report
  skills/hq/calibration.md               tier calibration: 5-dimension scoring, T0–T4 tiers, adjustment rules (retros only tune this file)
  skills/hq-retro/SKILL.md               /hq-retro: checks earlier changes, makes evidence-backed suggestions, generates a prompt for changing the plugin

Stage skills
  skills/hq-research/                    competitor research (template.md is the report format)
  skills/hq-prd/                         requirements doc (template.md is the doc format)
  skills/hq-design/                      design system and high-fidelity clickable prototype (prototype-starter/ is the starter kit)
  skills/hq-arch/                        architecture, detailed design and decision records (diagram-style.md is the diagram guide)
  skills/hq-plan/                        release plan and task backlog with estimated tiers
  skills/hq-blueprint/                   runs the stages in one go
  skills/hq-launch/                      launch check: 46-item checklist, verdict, drafted launch materials

Reference docs (skills/hq/references/)
  runtimes.md                            abstract capabilities, general rules for dispatch channels (A/B/C/D/W/F) and host index
  federated-sessions.md                  Channel F (federated multi-session): global write-lock matrix, convergent shared files, external self-closed-loop SOP, 3 protocol cards & auto-relay
  scale-out.md                           large batches: shard by workload, shared tools and ownership, straggler re-split, layered verification, group merges; deferred features and their triggers
  hosts/*.md                             per-host capability table, tier mapping, install/invocation, open items; kimi.md is an assist worker; antigravity.md covers both host and assist worker
  brief-template.md                      task brief template for sub-sessions (with verification level and checkpoints) and delivery format (with BLOCKERS)
  blockers.md                            capability-gap protocol: kinds, remedies, principles, preflight, how to tell the user
  handoff-template.md                    local-session handoff prompt template & new HQ takeover template (/hq --handoff)
  model-data.md                          benchmark data, sources and tiering rules for every model (basis for tier picks)
  metrics-schema.md                      run-data format (JSONL, v1) and usage definitions
  playbook-template.md                   template for the project playbook .hq/PLAYBOOK.md (including authorization settings)
  roles/*.md                             role cards (product, design, architecture, engineering, QA, security, research, ops, legal, growth, business)
  stages/common.md                       shared rules for stage skills: output layout, ids and traceability, modes, review protocol, decision order
  backlog-schema.md                      format of the backlog.json plan
  review-protocol.md                     how reviews close: full first round, item-by-item triage, round limits, late findings, Channel F closing (shared by code, docs and F)
  dispatch.md                            automatic dispatch: coordination branch, publish, dispatcher, collecting results, limits
  modes/*.md                             optional modes (assist workers, standing, backlog, federated and packs, report and safe stop), read on demand from step 0 of SKILL.md

Scripts (skills/hq/scripts/)
  resources.sh                           resource probing (Linux cgroup v1/v2 & macOS); outputs how many more local tasks can be started
  federated-locks.py                     Channel F validator (zero deps): zero-overlap write-lock check, convergent file ownership, git diff audit, lock table & check-in card rendering
  cli-worker.sh, backends/*.sh           W channel: runs each CLI in the background in a separate git worktree; one backend file per CLI
  assist-config.py                       assist worker settings: reads the codex model catalog, suggests tiers, writes user or project settings, validates
  metrics.py                             summarizes run data into a metrics report (read-only); --export-anon exports a whitelisted anonymized copy
  scale.py                               the sharding rules as code: shard count, stragglers and re-planning, delivery check, test scope, merge groups, failure location
  runs-persist.sh                        saves run records into the repository (dedicated hq/runs branch or the current branch) and fetches them back
  backlog-check.py                       backlog checker (read-only): ids, dependencies, tier vs score, requirement coverage, tasks on hold, critical path
  doc-check.py                           requirements doc, research report, architecture and launch checklist checker (read-only)
  prototype-check.py, prototype-walk.mjs static check and walk-through of clickable prototypes (walk-through needs Playwright; both adopt foreign prototypes)
  stage-status.py                        reports each stage's outputs: complete or not, check results with the error text, stale or not; --require-ok works as a gate; --trace lists each requirement's pages and flows, modules and tasks; --smoke-check reuses a passed smoke for the same build, environment and scope
  visual-diff.mjs                        screenshots of a running app by route, viewport, theme and role (needs Playwright), and a before / approved target / after comparison of any two or three folders of PNGs
  fetch-page.py                          fetches a page's text with curl through the session proxy (when the host's own fetch tool cannot reach sites)
  preflight.py                           the deterministic reads of step 1 (playbook, ledger, repository, CI triggers, resources, assist settings, doc stages); read-only, prints JSON
  coord.py, coord_exec.py                coordination branch: publish, status, sync, accept, rework, reclaim, cancel, pause; coord_exec.py is the small tool executors use to write their start mark and result
  dispatch.py, cloud-backends/*.py       runs on your machine: claims published packs and starts cloud sessions; one backend file per platform
  merge-gate.py                          pre-merge gate shared by A/B/W/F: dispatch base vs candidate commit, uncommitted items, both ends of adds/deletes/renames, scope; `same` confirms it is still the reviewed commit
  record.py                              run records: batch registration, delivery states kept apart, facts filled at finish with only judgement typed in, validated on write, running alerts, ledger task table

Repository maintenance (not installed with the plugin)
  .claude/skills/hq-update-models/       /hq-update-models: researches the latest models online, updates the data tables, supported models and recommended depths, merges into main after local checks

Adapters and installation
  scripts/bump-version.sh                release: updates every version number in one go (--check only verifies)
  install.sh                             one-command install: detects tools, copies the skills into the smallest covering set of directories, supports --list/--update/--uninstall
  adapters/hosts.tsv, skill-dirs.tsv     host registry and skill directory registry (add a line for a new host)
  adapters/tiers.tsv, render.sh          tier registry and template generator (single source for sub-agent templates)
  adapters/agent-dirs.tsv                install directories for sub-agent templates
  adapters/codex/, opencode/            each host's generated hq-t0…hq-t4 sub-agent templates

Docs, tests and repository housekeeping
  PROMPT.md                              condensed prompt to paste directly when the plugin is not installed
  CHANGELOG.md                           reason, acceptance metric and verification status of every change
  docs/design-stages.md                  design draft and roadmap for stage skills (in Chinese)
  docs/design-more-hosts.md              design draft and roadmap for more hosts (in Chinese)
  tests/                                 self-tests for the scripts (fake CLIs in tests/fixtures/)
  .github/                               issue templates, PR checklist, workflow listing all self-tests (manual runs only; checks run locally)
  LICENSE, CONTRIBUTING.md, SECURITY.md  license, contribution guide, private security reports
```

## Self-test

```bash
for t in tests/test_*.sh; do bash "$t" || echo "FAILED: $t"; done
python3 -m unittest discover tests
```
- `test_cli_worker.sh` uses the fake `codex`, `claude`, `opencode`, `cursor-agent`, `dsh` and `agy` under `tests/fixtures/fake-cli/` to test argument assembly and usage parsing; it never calls the real CLIs.
- `resources.sh` accepts `HQ_FAKE_CORES`, `HQ_FAKE_LOAD1`, `HQ_FAKE_MEM_TOTAL_MB` and similar environment variables to inject simulated readings, covering the GREEN/YELLOW/RED cases; `HQ_FAKE_UNREADABLE=cores,mem_total,…` simulates unreadable readings (UNKNOWN).

## Open items and on-machine verification checklist

dsh and some other tools cannot be installed in this repository's development environment, so the items below need testing on your machine. Please record results in the project's `.hq/PLAYBOOK.md` (host mapping) or open an issue.

**To be verified** (details in section 5 of each host doc):
- Codex: how the old and new concurrency-limit keys interact when both are set; real pushes from a Codex cloud session. (Template loading, tiers taking effect, monitoring, stopping and usage of native sub-agents were verified on a real machine on 2026-12-12; see section 8 of `hosts/codex.md`.)
- dsh: where the desktop app's sub-agent model-routing setting is; the concurrency-limit config key; the non-interactive CLI command (whether it can be a W-channel worker); the range of `reasoning_effort`; how to read usage and cost; how to stop a sub-agent; the tool name for Schedule.
- DeepSeek (paths 2 and 3): whether `CLAUDE_CODE_EFFORT_LEVEL=max` overrides the per-tier effort hq sets.
- Claude Code: the flags for starting cloud tasks from the local CLI (channel D).
- OpenCode: whether the `hq-t*` sub-agents are recognized and each tier's `model#variant` resolves; how to stop a sub-agent; token/cost fields in `opencode session export`; permission prompts when several background sub-agents run at once.
- W backends: run `start/status/usage/stop` once each with `opencode run` and `cursor-agent -p` on your machine; check the flags are accepted and `usage` returns tokens (cursor's usage field names are unknown).
- Cursor: after `--host auto`, whether it discovers and triggers the hq skill; whether Cursor also reads `~/.agents/skills`; whether `npx skills add` brings `scripts/` and `references/` along.

**Codex smoke test**:
```bash
codex --version
./install.sh --host codex --with-agents --model-map auto                       # builds ~/.codex/agents/hq-t*.toml from the local model catalog
echo "Reply only OK" | codex exec -m <model> -c model_reasoning_effort=low -s read-only --json - | tail -3   # inspect the usage fields of turn.completed
cd <some git repo> && echo "List the files in the repo root" > /tmp/b.md
bash <path>/cli-worker.sh start --id smoke --cli codex --model <model> --effort low --brief /tmp/b.md --sandbox read-only
bash <path>/cli-worker.sh status --id smoke; bash <path>/cli-worker.sh usage --id smoke   # tokens should not be null
```
Ask codex to list the available agents and confirm hq-t0…hq-t4 are recognized.

**Run one small task in dsh** (DeepSeek path 1, recommended): `./install.sh --host dsh` (skip if codex is already installed), then:
- enable sub-agent model selection in the desktop app;
- run `list_subagent_models` and map T0–T4 to the returned routes per section 3 of `hosts/dsh.md`, writing them into `.hq/PLAYBOOK.md`;
- run `/hq` on a small task (one T0, one T3) and check that the model and reasoning effort sub-agents actually used match the tier mapping, and note whether usage can be read.

**Run one small task on the DeepSeek backend** (path 2): set the environment variables per `hosts/deepseek.md`, run `/hq` in a small repository with one T0 task and one T3 task, then check:
- the model sub-agents actually used: flash for both T0 and T3 (set `ANTHROPIC_DEFAULT_OPUS_MODEL` as in `hosts/deepseek.md`; do not set `CLAUDE_CODE_SUBAGENT_MODEL`);
- effort: run once with and once without `CLAUDE_CODE_EFFORT_LEVEL=max` and compare time and usage, to tell whether per-tier effort is overridden;
- usage: whether tokens in `.hq/runs/*.jsonl` match the DeepSeek console bill (cost_usd is computed at Claude prices and is not reliable).

## Known limitations

- dsh, the DeepSeek backend and OpenCode/Cursor have no real-machine run data yet (Codex native sub-agents are now verified); see the previous section. Cursor only has basic support for now, so tiers do not apply; OpenCode sub-agents share the main session's working directory, so hq creates a worktree first for code-changing tasks.
- Whether the local CLI can create cloud sub-sessions directly depends on the CLI version (see channel D in runtimes.md). Monitoring these sub-sessions is weaker. When you need strong monitoring, put the main session in the cloud and handle local tasks through "connect computer".
- In-process sub-agents share the same machine as the main session. Resource protection can only control dispatch pacing and cannot limit processes that sub-agents start themselves. So the parallelism limits in task briefs matter.
- In-process sub-agents only report a token total that cannot be split out from cache reads, so `tokens` is left empty for those tasks and the total goes to `tokens_incl_cache_read`, reported separately (a different basis, never added to `tokens`); cost comparisons rely mainly on `cost_usd` from cloud sub-sessions.
- The tier table is an empirical default. You can adjust it in `skills/hq/calibration.md` based on your account and actual experience; adjusting it from data via `/hq-retro` is preferred.

---

## License and commercial use

This project is licensed under the [Apache License 2.0](LICENSE) with the [Commons Clause](https://commonsclause.com/) condition. The summary below is informal; **the [LICENSE](LICENSE) text governs**.

- **Anyone can use it for free**: individuals, companies internally, commercial projects. You may modify it and redistribute it free of charge, as long as you keep the license text and copyright notice and include the Commons Clause condition.
- **No selling**: you may not sell this project (or works derived from it), or charge for a product or service whose value derives mainly from it, including paid hosting, consulting and support.
- **The author is not bound by this**: the author may sell it, list it on plugin or skill marketplaces and charge for support. To work together or buy services, contact the author through [Issues](https://github.com/lostoy0/hq-orchestrator/issues).
- **Not "open source" in the OSI sense**: because of the restriction above, this project is source-available.

See [CONTRIBUTING.md](CONTRIBUTING.md) for contributing and [SECURITY.md](SECURITY.md) for security reports.
