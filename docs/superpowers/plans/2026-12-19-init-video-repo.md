# `init-video-repo` and `new-video` Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Two subcommands of `video-as-code`: `init-video-repo` (a ready git repository for video work, optionally on GitHub) and `new-video` (a video folder with a validating `project.yaml`, inside a repo or on its own).

**Architecture:** One new module, `src/video_as_code/videorepo.py`, holds the logic (texts, files, git, `gh`) and raises `VideoRepoError`; `cli.py` only parses arguments, asks the questions (`[y/N]`) and prints messages from `i18n.py` (English and Spanish). Tests use real `git` in `tmp_path` and a stub `gh` on `PATH`.

**Tech Stack:** Python 3 stdlib (`subprocess`, `pathlib`, `shutil`, `argparse`), pytest, `git`; `gh` optional at run time.

**Spec:** `docs/superpowers/specs/2026-12-19-init-video-repo-design.md`

## Global Constraints

- Branch: work on `init-video-repo` (already created); one atomic commit per task, files added by explicit path, never `git add -A`; commit messages end with `Co-Authored-By: Claude Sonnet 5.5 <noreply@anthropic.com>`.
- The new repo's branch is `main`; its first commit is made by explicit paths.
- GitHub repositories are created **private** only; never public; never created or pushed without a yes (`--github` or `y` at the prompt); no prompt and no upload when stdin is not a terminal and no flag was given.
- Never touches an existing `.git` (init refuses), never overwrites a file (it is skipped and reported).
- `new-video` commits only on a yes at the prompt, and commits that one file by path; message `"NAME: start the video"`.
- The GitHub repository's name is the folder's name; no option to change it.
- The skeleton `project.yaml` is the smallest YAML `video-as-code validate` accepts: `project:` block, `bin: []`, `timeline: {tracks: []}`.
- Every user-visible string goes through `i18n.msg` with keys in both `_EN` and `_ES` (Spanish with full diacritics); code comments and docs in English.
- Run tests with `VIDEO_AS_CODE_LANG=en python3 -m pytest` (an `es_ES` locale makes two unrelated YouTube tests fail).

## Review Focus

- Git has no identity (`user.name`/`user.email`): `init-video-repo` keeps the files and the `git init`, says the commit failed and how to set the identity, skips GitHub, exits 0. (Task 2)
- `PATH` is an existing file, or already has a `.git`, or `new-video`'s folder already has a `project.yaml`: error exit 1, nothing written. (Tasks 1, 2)
- `gh` missing, not signed in, or `gh repo create` fails (name taken): local repo intact, gh's own message shown, manual commands printed. (Tasks 3, 5)
- A folder name with a space or a non-ASCII letter (`mi vídeo ñ`): works, and the manual commands are shell-quoted. (Tasks 2, 3)
- No terminal: no prompt, no commit by `new-video`, no upload; `--github` together with `--no-github` is an argparse error. (Tasks 4, 5)

---

### Task 1: The skeleton, the texts and `create_video`

**Files:**
- Create: `src/video_as_code/videorepo.py`, `tests/test_videorepo.py`
- Modify: `src/video_as_code/i18n.py` (no keys yet)

**Interfaces:**
- Produces:
  - `class VideoRepoError(KdenliveAsCodeError)` (import from `.errors`)
  - `def repo_root(path: Path) -> Optional[Path]`: the nearest folder, `path` itself included and walking up, that contains `.git` (a folder or a file); `None` if none.
  - `def gitignore_text() -> str`: the generic `.gitignore`.
  - `def readme_text(name: str, lang: str) -> str`: `lang` in `{"en","es"}`, any other falls back to `"en"`.
  - `def project_skeleton(title: str) -> str`: the skeleton YAML text.
  - `def create_video(folder: Path) -> Path`: creates `folder` if needed, writes `folder/project.yaml`, returns its path; raises `VideoRepoError` if `folder` is a file or already has `project.yaml`.

- [ ] **Step 1: Write the failing tests** in `tests/test_videorepo.py`

```python
def test_skeleton_validates(tmp_path):
    yaml_path = videorepo.create_video(tmp_path / "wc2728")
    assert yaml_path == tmp_path / "wc2728" / "project.yaml"
    assert cli.main(["validate", str(yaml_path)]) == 0

def test_skeleton_title_comes_from_the_folder_name(tmp_path):
    text = videorepo.create_video(tmp_path / "wc2728").read_text(encoding="utf-8")
    assert "title: wc2728" in text

def test_create_video_refuses_an_existing_project_yaml(tmp_path):
    videorepo.create_video(tmp_path / "v")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.create_video(tmp_path / "v")

def test_create_video_refuses_a_file(tmp_path):
    (tmp_path / "v").write_text("x")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.create_video(tmp_path / "v")

def test_repo_root_walks_up_and_sees_git_files(tmp_path):
    (tmp_path / "a" / "b").mkdir(parents=True)
    assert videorepo.repo_root(tmp_path / "a" / "b") is None
    (tmp_path / "a" / ".git").write_text("gitdir: elsewhere")   # worktrees have a .git file
    assert videorepo.repo_root(tmp_path / "a" / "b") == tmp_path / "a"

def test_gitignore_keeps_media_out_and_code_in():
    text = videorepo.gitignore_text()
    for pattern in ("*.mp4", "*.MP4", "*.jpg", "output/", ".fetch_cache/", "*.kdenlive", "!**/.work/**/*.py"):
        assert pattern in text.splitlines()
    assert "project.yaml" not in text

@pytest.mark.parametrize("lang", ["en", "es", "fr"])
def test_readme_says_to_keep_the_remote_private(lang):
    text = videorepo.readme_text("series", lang)
    assert text.startswith("# series") and "private" in text.lower() + ("privad" if lang == "es" else "")
```

(The last test's check is deliberately loose for `es`: the Spanish README must say `privado`; make it `assert "privado" in text.lower()` when `lang == "es"`, `"private"` otherwise, and `fr` equals the English text.)

- [ ] **Step 2: Run** `VIDEO_AS_CODE_LANG=en python3 -m pytest tests/test_videorepo.py -q` → fails: no module `videorepo`.
- [ ] **Step 3: Implement the five functions** in `src/video_as_code/videorepo.py`. `gitignore_text` is the media/renders/caches/`.work` part of `projects/white-christmas/.gitignore` (the lowercase and uppercase media extensions, `.kdenlive`, `.titles/`, `.boomerang_cache/`, `.render_cache/`, `.render_split.*/`, `.proxies/`, `melt_split*.log`, `.fetch_cache/`, `.derived/`, `output/`, `.tools/`, `*.tmp`, `__pycache__/`, the `.work` block with its `!` exceptions, `*.zip`, `**/takeout/`) with a comment line above each group. `project_skeleton`: `project:` with `id`, `title`, `fps: 30`, `width: 1920`, `height: 1080`, then `bin: []` and `timeline: {tracks: []}`, with comments on where clips, music and `sources:` go. The README text is short (what the repo is; keep the remote private because YAML names albums and links; `video-as-code fetch` / `render` / `validate`; what `.gitignore` leaves out) in both languages.
- [ ] **Step 4: Run the tests** → PASS.
- [ ] **Step 5: Commit** `src/video_as_code/videorepo.py tests/test_videorepo.py` with message `videorepo: the skeleton, the .gitignore, the README and create_video`.

### Task 2: `init_repo` and `commit_paths`

**Files:**
- Modify: `src/video_as_code/videorepo.py`, `tests/test_videorepo.py`

**Interfaces:**
- Consumes: Task 1's functions.
- Produces:
  - `@dataclass class InitResult: created: list[Path]; skipped: list[Path]; commit_error: Optional[str]` (`commit_error is None` means the commit was made).
  - `def init_repo(folder: Path, with_video: Optional[str], lang: str) -> InitResult`: raises `VideoRepoError` if `folder/.git` exists or `folder` is a file. Creates `folder`; writes `.gitignore` and `README.md` (README title = `folder.resolve().name`), each only if absent (else into `skipped`); with `with_video`, `create_video(folder / with_video)` (a `VideoRepoError` there propagates before any `git init`); runs `git init -b main`; commits the created files by explicit path with message `Start the video repository`; a failing commit fills `commit_error` with git's stderr and does not raise.
  - `def commit_paths(repo: Path, paths: list[Path], message: str) -> None`: `git -C repo add -- paths` then `git -C repo commit -m message -- paths`; raises `VideoRepoError(stderr)` on failure.
- Test fixture `git_identity(monkeypatch)` sets `GIT_AUTHOR_NAME`, `GIT_AUTHOR_EMAIL`, `GIT_COMMITTER_NAME`, `GIT_COMMITTER_EMAIL`, and `GIT_CONFIG_GLOBAL` to an empty file, `GIT_CONFIG_NOSYSTEM=1`. A second fixture `no_git_identity(monkeypatch, tmp_path)` empties those and sets `GIT_CONFIG_COUNT=1`, `GIT_CONFIG_KEY_0=user.useConfigOnly`, `GIT_CONFIG_VALUE_0=true`.

- [ ] **Step 1: Write the failing tests**

```python
def _git(folder, *args):
    return subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True).stdout.strip()

def test_init_repo_makes_a_committed_main_branch(tmp_path, git_identity):
    folder = tmp_path / "white-christmas"
    result = videorepo.init_repo(folder, None, "en")
    assert result.commit_error is None and result.skipped == []
    assert _git(folder, "branch", "--show-current") == "main"
    assert sorted(_git(folder, "ls-files").splitlines()) == [".gitignore", "README.md"]
    assert _git(folder, "log", "--format=%s") == "Start the video repository"

def test_init_repo_with_a_video(tmp_path, git_identity):
    result = videorepo.init_repo(tmp_path / "r", "wc2728", "en")
    assert "wc2728/project.yaml" in _git(tmp_path / "r", "ls-files").splitlines()

def test_init_repo_refuses_an_existing_repo_and_a_file(tmp_path, git_identity):
    videorepo.init_repo(tmp_path / "r", None, "en")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.init_repo(tmp_path / "r", None, "en")
    (tmp_path / "f").write_text("x")
    with pytest.raises(videorepo.VideoRepoError):
        videorepo.init_repo(tmp_path / "f", None, "en")

def test_init_repo_never_overwrites(tmp_path, git_identity):
    (tmp_path / "r").mkdir()
    (tmp_path / "r" / "README.md").write_text("mine")
    result = videorepo.init_repo(tmp_path / "r", None, "en")
    assert result.skipped == [tmp_path / "r" / "README.md"]
    assert (tmp_path / "r" / "README.md").read_text() == "mine"

def test_init_repo_without_identity_keeps_the_files(tmp_path, no_git_identity):
    result = videorepo.init_repo(tmp_path / "r", None, "en")
    assert result.commit_error
    assert (tmp_path / "r" / ".gitignore").exists() and (tmp_path / "r" / ".git").exists()

def test_init_repo_in_a_folder_with_a_space_and_an_enye(tmp_path, git_identity):
    result = videorepo.init_repo(tmp_path / "mi vídeo ñ", None, "en")
    assert result.commit_error is None

def test_commit_paths_commits_only_those_paths(tmp_path, git_identity):
    videorepo.init_repo(tmp_path / "r", None, "en")
    (tmp_path / "r" / "a.txt").write_text("a"); (tmp_path / "r" / "b.txt").write_text("b")
    videorepo.commit_paths(tmp_path / "r", [tmp_path / "r" / "a.txt"], "add a")
    assert _git(tmp_path / "r", "show", "--name-only", "--format=", "HEAD") == "a.txt"
```

- [ ] **Step 2: Run** them → fail (`init_repo` undefined).
- [ ] **Step 3: Implement** `InitResult`, `init_repo`, `commit_paths` as specified; one private helper `_git(repo, *args)` that runs `git -C repo ...` with `capture_output=True, text=True` and returns the `CompletedProcess`; `init_repo` validates everything it can (file, `.git`, the video skeleton's own refusal) before running `git init`, so a refusal leaves no half-made repo.
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Commit** `src/video_as_code/videorepo.py tests/test_videorepo.py` with message `videorepo: init_repo makes the repository and its first commit`.

### Task 3: The GitHub helpers

**Files:**
- Modify: `src/video_as_code/videorepo.py`, `tests/test_videorepo.py`

**Interfaces:**
- Produces:
  - `def gh_status() -> str`: `"not-installed"` if `shutil.which("gh")` is `None`; `"not-signed-in"` if `gh auth status` exits non-zero; else `"ready"`.
  - `def github_create(folder: Path) -> None`: runs `gh repo create <folder name> --private --source <folder> --remote origin --push`; raises `VideoRepoError(stderr)` on non-zero exit.
  - `def manual_github_commands(folder: Path) -> list[str]`: the lines to do it by hand, shell-quoted with `shlex.quote`: `gh repo create NAME --private --source PATH --remote origin --push`, and the plain-git route (`git -C PATH remote add origin git@github.com:<your-user>/NAME.git`, `git -C PATH push -u origin main`) after the note to create the private repository on github.com.
- Test helper: `fake_gh(tmp_path, monkeypatch, auth_ok=True, create_ok=True)` writes an executable shell script named `gh` into a folder put first on `PATH`; it returns the Path of `gh.log` (created only when gh runs), logs its arguments there, exits 0 for `auth status` per `auth_ok` and for `repo create` per `create_ok` (printing `name already exists` on stderr when it fails).

- [ ] **Step 1: Write the failing tests**

```python
def test_gh_status(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))                     # no gh at all
    assert videorepo.gh_status() == "not-installed"
    fake_gh(tmp_path, monkeypatch, auth_ok=False)
    assert videorepo.gh_status() == "not-signed-in"
    fake_gh(tmp_path, monkeypatch)
    assert videorepo.gh_status() == "ready"

def test_github_create_is_private_and_named_after_the_folder(tmp_path, monkeypatch):
    log = fake_gh(tmp_path, monkeypatch)
    videorepo.github_create(tmp_path / "series")
    line = log.read_text()
    assert "repo create series --private" in line and "--public" not in line and "--push" in line

def test_github_create_failure_carries_ghs_message(tmp_path, monkeypatch):
    fake_gh(tmp_path, monkeypatch, create_ok=False)
    with pytest.raises(videorepo.VideoRepoError, match="already exists"):
        videorepo.github_create(tmp_path / "series")

def test_manual_commands_are_quoted(tmp_path):
    lines = videorepo.manual_github_commands(tmp_path / "mi vídeo ñ")
    assert any("'" in l and "mi vídeo ñ" in l for l in lines)
```

- [ ] **Step 2: Run** them → fail.
- [ ] **Step 3: Implement** the three functions; every `subprocess.run` with `capture_output=True, text=True` and no `shell=True`.
- [ ] **Step 4: Run** the tests → PASS.
- [ ] **Step 5: Commit** the same two files with message `videorepo: gh helpers - status, private create, manual commands`.

### Task 4: The `new-video` subcommand

**Files:**
- Modify: `src/video_as_code/cli.py` (a `cmd_new_video` next to `cmd_validate` at ~line 282; the subparser in `build_parser()` after `validate`), `src/video_as_code/i18n.py` (keys in `_EN` and `_ES`), `tests/test_videorepo.py` or a new `tests/test_cli_video_repo.py`

**Interfaces:**
- Consumes: `videorepo.create_video`, `repo_root`, `commit_paths`, `VideoRepoError`.
- Produces: `def _interactive() -> bool` in `cli.py` (`sys.stdin.isatty()`), and `def _ask(question: str) -> bool` (prints the question, reads `input()`, `True` only for `y`/`yes`/`s`/`si`/`sí`, case-insensitive); both are what tests monkeypatch. Messages (keys, both languages): `cli.help.new_video`, `cli.help.new_video_path`, `cli.new_video_done` (`{path}`), `cli.new_video_in_repo` (`{repo}`), `cli.new_video_outside_repo`, `cli.new_video_ask_commit` (`{path}`), `cli.new_video_committed`, `cli.new_video_commit_lines` (`{lines}`), `cli.new_video_failed` (`{exc}`), `cli.new_video_commit_failed` (`{exc}`).

Behaviour: `video-as-code new-video PATH` creates the video (error → message on stderr, exit 1), validates the new YAML through `load_and_resolve` before reporting; if `repo_root(PATH)` is a repo it prints `cli.new_video_in_repo`, then: interactive → `_ask`; yes → `commit_paths(repo, [yaml], f"{PATH.name}: start the video")`; no, or not interactive → print `cli.new_video_commit_lines` with the two lines `git -C <repo> add -- <yaml>` and `git -C <repo> commit -m "<name>: start the video" -- <yaml>`, shell-quoted. No repo → `cli.new_video_outside_repo` (names `init-video-repo`). A failed commit prints `cli.new_video_commit_failed` and exits 1 (the file stays).

- [ ] **Step 1: Write the failing tests** (a helper makes the repo with `videorepo.init_repo(tmp_path / "series", None, "en")` under `git_identity`)

```python
def test_new_video_outside_a_repo(tmp_path, capsys):
    assert cli.main(["new-video", str(tmp_path / "v")]) == 0
    out = capsys.readouterr().out
    assert (tmp_path / "v" / "project.yaml").exists() and "init-video-repo" in out

def test_new_video_in_a_repo_without_a_terminal_prints_the_lines(tmp_path, git_identity, monkeypatch, capsys):
    videorepo.init_repo(tmp_path / "series", None, "en")
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    assert cli.main(["new-video", str(tmp_path / "series" / "wc2728")]) == 0
    assert "git -C" in capsys.readouterr().out
    assert "wc2728" not in _git(tmp_path / "series", "log", "--format=%s")      # nothing committed

def test_new_video_commits_on_yes_only_that_file(tmp_path, git_identity, monkeypatch):
    videorepo.init_repo(tmp_path / "series", None, "en")
    (tmp_path / "series" / "other.txt").write_text("x")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda q: True)
    assert cli.main(["new-video", str(tmp_path / "series" / "wc2728")]) == 0
    assert _git(tmp_path / "series", "log", "-1", "--format=%s") == "wc2728: start the video"
    assert "other.txt" not in _git(tmp_path / "series", "show", "--name-only", "--format=", "HEAD")

def test_new_video_on_no_commits_nothing(tmp_path, git_identity, monkeypatch):
    videorepo.init_repo(tmp_path / "series", None, "en")
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda q: False)
    cli.main(["new-video", str(tmp_path / "series" / "v")])
    assert _git(tmp_path / "series", "log", "--format=%s") == "Start the video repository"

def test_new_video_refuses_an_existing_project_yaml(tmp_path, capsys):
    cli.main(["new-video", str(tmp_path / "v")])
    assert cli.main(["new-video", str(tmp_path / "v")]) == 1
    assert capsys.readouterr().err
```

- [ ] **Step 2: Run** them → fail (`invalid choice: 'new-video'`).
- [ ] **Step 3: Implement** the subparser (`p_new_video.add_argument("path", help=msg("cli.help.new_video_path"))`, `set_defaults(func=cmd_new_video)`), the two helpers, the command and the messages in both catalogs. Also check `tests/test_cli.py`/`test_i18n`-style tests, if any, that every `_EN` key exists in `_ES`.
- [ ] **Step 4: Run** `VIDEO_AS_CODE_LANG=en python3 -m pytest tests -q -k "videorepo or cli or i18n"` → PASS.
- [ ] **Step 5: Commit** `src/video_as_code/cli.py src/video_as_code/i18n.py` and the test file with message `new-video: a video folder with a project.yaml that validates`.

### Task 5: The `init-video-repo` subcommand

**Files:**
- Modify: `src/video_as_code/cli.py`, `src/video_as_code/i18n.py`, the test file of Task 4

**Interfaces:**
- Consumes: `videorepo.init_repo`, `gh_status`, `github_create`, `manual_github_commands`, `InitResult`; `cli._interactive`, `cli._ask` from Task 4; `i18n.LOCALE` for the README language.
- Produces: `cmd_init_video_repo`; arguments `path`, `--with-video NAME`, and a mutually exclusive group `--github` / `--no-github`. Message keys (both languages): `cli.help.init_video_repo`, `cli.help.init_video_repo_path`, `cli.help.init_video_repo_with_video`, `cli.help.init_video_repo_github`, `cli.help.init_video_repo_no_github`, `cli.init_repo_done` (`{path}`, `{files}`), `cli.init_repo_skipped` (`{files}`), `cli.init_repo_commit_failed` (`{exc}`), `cli.init_repo_github_ask` (`{name}`), `cli.init_repo_github_done` (`{name}`), `cli.init_repo_github_no_gh`, `cli.init_repo_github_not_signed_in`, `cli.init_repo_github_failed` (`{exc}`), `cli.init_repo_github_manual` (`{lines}`).

Behaviour: after `init_repo` prints what was created (and skipped), then the GitHub step: `--no-github` → nothing; `--github` → go; neither → only when `_interactive()`, ask `cli.init_repo_github_ask` ("Create the private repository `NAME` on GitHub and push? [y/N]") and go only on yes; if the commit failed, skip GitHub and print the commit-failed message (with how to set `user.name`/`user.email`), exit 0. "Go" = `gh_status()`: `"ready"` → `github_create` (failure → `cli.init_repo_github_failed` with gh's message, then the manual lines, exit 1); `"not-installed"` / `"not-signed-in"` → say so and print `manual_github_commands`, exit 0.

- [ ] **Step 1: Write the failing tests**

```python
def test_init_video_repo_local_only(tmp_path, git_identity, monkeypatch, capsys):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series")]) == 0
    assert not log.exists()                                          # no terminal, no flag: gh never ran

def test_init_video_repo_github_flag_creates_a_private_repo(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert "--private" in log.read_text() and "--public" not in log.read_text()

def test_init_video_repo_asks_and_no_means_no(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda q: False)
    log = fake_gh(tmp_path / "bin", monkeypatch)
    cli.main(["init-video-repo", str(tmp_path / "series")])
    assert not log.exists()

def test_init_video_repo_no_github_flag_never_asks(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: True)
    monkeypatch.setattr(cli, "_ask", lambda q: pytest.fail("asked"))
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--no-github"]) == 0

def test_init_video_repo_without_gh_prints_the_manual_lines(tmp_path, git_identity, monkeypatch, capsys):
    monkeypatch.setenv("PATH", "/usr/bin:/bin")                      # no gh there; git is
    monkeypatch.setattr(shutil, "which", lambda name, *a, **k: None if name == "gh" else "/usr/bin/" + name)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert "gh repo create" in capsys.readouterr().out

def test_init_video_repo_gh_failure_keeps_the_local_repo(tmp_path, git_identity, monkeypatch, capsys):
    fake_gh(tmp_path / "bin", monkeypatch, create_ok=False)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 1
    assert "already exists" in capsys.readouterr().err and (tmp_path / "series" / ".git").exists()

def test_init_video_repo_without_identity_skips_github(tmp_path, no_git_identity, monkeypatch):
    log = fake_gh(tmp_path / "bin", monkeypatch)
    assert cli.main(["init-video-repo", str(tmp_path / "series"), "--github"]) == 0
    assert not log.exists()

def test_init_video_repo_github_and_no_github_conflict(tmp_path):
    with pytest.raises(SystemExit):
        cli.main(["init-video-repo", str(tmp_path / "s"), "--github", "--no-github"])

def test_init_video_repo_with_video_and_refusing_an_existing_repo(tmp_path, git_identity, monkeypatch):
    monkeypatch.setattr(cli, "_interactive", lambda: False)
    assert cli.main(["init-video-repo", str(tmp_path / "s"), "--with-video", "wc2728"]) == 0
    assert (tmp_path / "s" / "wc2728" / "project.yaml").exists()
    assert cli.main(["init-video-repo", str(tmp_path / "s")]) == 1
```

- [ ] **Step 2: Run** them → fail.
- [ ] **Step 3: Implement** the subparser, `cmd_init_video_repo` and the messages in both catalogs, as in the behaviour block. The Spanish messages say `privado`, never `público`.
- [ ] **Step 4: Run** the full suite `VIDEO_AS_CODE_LANG=en python3 -m pytest -q` → PASS (the suite had 884 passed, 115 skipped before this work).
- [ ] **Step 5: Commit** `src/video_as_code/cli.py src/video_as_code/i18n.py` and the test file with message `init-video-repo: a ready git repository for video work, on GitHub if asked`.

### Task 6: Documentation

**Files:**
- Modify: `README.md` (the Usage block at ~line 49 gets two lines; a new section `### video-as-code init-video-repo and new-video: a repository for your videos` before `### Language`), `docs/making-a-video.md` (a short "0. Where it lives" step before `## 1. Write the YAML`), `projects/README.md` is ignored by the tool's repo's `.gitignore` rule except itself (`!projects/README.md`) so it IS versioned: modify it to say that `init-video-repo projects/NAME` makes such a repo, `ROADMAP.md` if it lists commands, `BACKLOG.md` if it mentions this idea.

- [ ] **Step 1: Write the section**: what the two commands do with a copy-paste example each (`video-as-code init-video-repo projects/white-christmas --with-video wc2728 --github`, `video-as-code new-video projects/white-christmas/wc2829`), the privacy rule (private only, never uploads without a yes; why: YAML names albums and links), what the `.gitignore` leaves out, what happens without `gh`, that `new-video` asks before committing.
- [ ] **Step 2: Check** `grep -n "init-video-repo\|new-video" README.md docs/making-a-video.md projects/README.md` shows each file; check no real album link or personal path is in the text (`grep -rn "photos.app.goo.gl" README.md docs projects/README.md` must print nothing new).
- [ ] **Step 3: Run** `VIDEO_AS_CODE_LANG=en python3 -m pytest tests/test_docs.py -q` → PASS (the docs build reads README and `docs/*.md`).
- [ ] **Step 4: Commit** the changed docs by explicit path with message `docs: init-video-repo and new-video`.
