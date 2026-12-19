# `video-as-code init-video-repo` - design

Status: proposed, 2026-12-19. Size: a small change (one subcommand, its docs and tests).

## Intent

Someone who makes videos with video-as-code keeps them in a git repository of their own, apart from the tool's. Today
`projects/README.md` explains by hand what that repo should be (private remote, media out of git, only the "code" in)
and every user builds it from scratch. This command builds it, and offers to put it on GitHub.

The repo holds one video or several: a series (e.g. one Christmas video per year) or a single one. The command does
not decide that; it only prepares the repository.

## Goals

- One command leaves a ready repository: git initialised, a `.gitignore` for video work, a README, a first commit.
- Optionally (`--with-video NAME`) a first video folder with a `project.yaml` that validates.
- Optionally creates the repository on GitHub and pushes - always **private**, and never without asking.
- Works without `gh` installed or signed in: it says what is missing and prints the manual commands.
- Documented (README, `docs/making-a-video.md`, `projects/README.md`), with the CLI messages in English and Spanish
  like every other command.

## Non-goals

- No `new-video` command: adding a video to an existing repo is out of scope (`--with-video` only at creation).
- No public repositories, no other hosts than GitHub, no tokens or passwords handled by the tool (it only calls `gh`).
- No change to repositories that already exist: never touches an existing `.git`, never overwrites a file.
- No migration of an existing project into a repo.

## Anti-goals (would be a failure even if it works)

- A project's YAML names shared albums and links: pushing one to a public repository, or pushing without the user
  having said yes to that exact action, is the one thing this command must never do.

## Approaches considered

1. **A subcommand of `video-as-code`** (chosen). Fits the one executable, the i18n messages, `doctor`'s style and the
   docs build. Cost: lives in the package, so a few more lines in `cli.py`.
2. A separate shell script in `scripts/`. Simple to write, but outside the install (`pyproject.toml` has one entry
   point), outside i18n and tests. Rejected.
3. One command per model (`init-series`, `init-video-repo`). Two commands for what differs by one optional folder.
   Rejected: `--with-video` covers the single-video case.

Name: `init-video-repo` (Juan's pick): it does not say one video or many, and it says what it makes. `init-projects`
rejected: in this tool a *project* is one video's YAML. `init-repo` rejected: less faithful.

## Behaviour

```
video-as-code init-video-repo PATH [--with-video NAME] [--github | --no-github]
```

- `PATH`: the folder of the repo, like `git init PATH` (created if missing). Documented convention:
  `projects/NAME`, which the tool's own `.gitignore` already excludes.
- If `PATH` already has a `.git`: stops with a message, touches nothing. If the folder exists without `.git`: uses it;
  each generated file that already exists is skipped and reported.
- Writes `.gitignore`, `README.md` (language from the CLI's usual setting) and, with `--with-video NAME`,
  `NAME/project.yaml`. Then `git init` (branch `main`) and one commit with those files, by explicit path.
- GitHub step, after the commit:
  - `--github`: do it without asking. `--no-github`: skip it. Neither, in a terminal: ask
    "Create the private repository `NAME` on GitHub and push? [y/N]". Neither, not in a terminal: skip.
  - With `gh` signed in: `gh repo create NAME --private --source PATH --remote origin --push`.
  - Without `gh`, or not signed in: say so, and print the commands to do it by hand. Exit code 0: the local repo is
    done.
- Prints at the end what it created, and for GitHub only what was actually done.

### The `.gitignore`

Generic, from the one in Juan's White Christmas repo: raw media (video, audio, images), renders (`output/`), the
tool's caches and generated files (`.fetch_cache/`, `.derived/`, `.render_cache/`, `*.kdenlive`...), scratch work
(`.work/**` except its scripts and small JSON), Takeout exports. Versioned: YAML, `sources.lock.yaml`, scripts, logs.

### The README

Short: what the repo is, that the remote must stay private and why, how to fetch media and render
(`video-as-code fetch`, `render`), what the `.gitignore` leaves out.

## Calls I made (to be checked)

- Branch name `main`.
- A first commit is made (the repo is useful at once), by explicit paths, never `git add -A`.
- Repo name on GitHub = the folder's name; no `--github-name` option for now.
- Without a terminal and without `--github`, it does not ask and does not upload.
- The `--with-video` skeleton is the smallest YAML that `video-as-code validate` accepts.

## Left to the builder

- The exact skeleton of `project.yaml` and the wording of the README and the messages (both languages).
- How `gh` is detected and faked in tests (a stub on `PATH`); tests use real `git` in a temporary folder.
- Whether `video-as-code docs` needs a change to list the new page (only if a new doc page is added).
