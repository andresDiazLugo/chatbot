# Git policy

How work moves from an idea to a version in this repository. It applies to people and AI agents alike.

## The flow

```text
issue  ->  branch  ->  short commits  ->  pull request  ->  squash merge to main  ->  (when stable) tag + release
```

1. **Issue first.** No work starts without a GitHub issue that says what and why.
2. **One branch per issue**, created from an up-to-date `main`.
3. **Short commits** on the branch.
4. **One pull request per issue**, linked with `Closes #<issue>`.
5. **Squash merge** into `main`, then delete the branch.
6. **Tag a version** from `main` when something is ready to be tried.

`main` is the only long-lived branch. It must always build and pass checks. There are no `develop`, `release`, or long-running feature branches.

## Issues

- Title: what is wrong or wanted, in plain words. Example: `WhatsApp webhook answers duplicated messages twice`.
- Body: context, expected outcome, and how we will know it is done.
- Labels: `feature`, `bug`, `docs`, `chore`, `refactor`, `test`, plus the area when useful (`chatbot`, `appointments`, `finance`, `backend`, `infra`).
- Large work is split into several issues, each one deliverable on its own.

## Branches

Format: `<type>/<issue-number>-<short-slug>`

| Example | When |
|---|---|
| `feat/12-whatsapp-webhook` | New behavior |
| `fix/18-duplicate-replies` | Bug fix |
| `docs/21-git-policy` | Documentation only |
| `refactor/25-event-bus-typing` | Code change without behavior change |
| `test/30-workspace-isolation` | Tests only |
| `chore/33-update-dependencies` | Tooling, dependencies, configuration |

Lowercase, hyphens, at most about five words in the slug. Delete the branch after merging.

## Commits

[Conventional Commits](https://www.conventionalcommits.org/), short:

```text
<type>(<scope>): <subject>
```

- `type`: `feat`, `fix`, `docs`, `refactor`, `test`, `chore`, `perf`, `ci`, `build`.
- `scope` (optional): the module or area: `chatbot`, `appointments`, `finance`, `shared`, `backend`, `docs`, `infra`.
- `subject`: imperative, lowercase, no final period, **50 characters or fewer**.
- Body only when the reason is not obvious, wrapped at 72 characters. Never a list of every file changed.
- No AI or tool attribution trailers.

Good:

```text
feat(chatbot): resolve channel to chatbot
fix(appointments): reject overlapping bookings
test(shared): cover cross-workspace repository access
```

Bad: `update stuff`, `WIP`, `fix`, or a subject that narrates the whole change.

Each commit should leave the branch working. Tests and docs go in the same commit as the behavior they describe.

## Pull requests

- Title: a Conventional Commit subject, because it becomes the commit on `main`. Example: `feat(chatbot): resolve channel to chatbot`.
- Body: what changed, why, how it was tested, and `Closes #<issue>`.
- Small: aim for under about 400 changed lines. Split larger work into several issues and PRs.
- Before merging: checks pass (format, lint, strict types, tests) and the description says what was not tested.
- Merge with **squash**. `main` gets one commit per PR: `<PR title> (#<PR number>)`, with `Closes #<issue>` in the body.

Branch protection on `main` (require a PR, require checks) should be enabled if the GitHub plan allows it for this private repository. Until then, this policy is enforced by convention: nobody pushes directly to `main`.

## Versions: tags and releases

We do not keep branches per version. A version is a **tag**: a permanent name for one exact commit on `main`.

### What we use

1. **Annotated Git tags with Semantic Versioning** as the source of truth: `v0.1.0`, `v0.2.0`, `v0.2.1`.
   - Annotated (`git tag -a`) because it stores who tagged, when, and a message. A lightweight tag stores none of that.
   - Works with plain Git: anyone with repository access can get any version, even without GitHub.
2. **A GitHub Release for every tag**, as the human-readable page: notes generated from the merged PR titles, plus the source code archive to download. It costs one command and needs no extra tooling.

### Numbering

`vMAJOR.MINOR.PATCH`. While the product is pre-1.0 (the MVP):

| Change | Bump | Example |
|---|---|---|
| A usable new capability (an MVP step, a new micro-app) | MINOR | `v0.1.0` → `v0.2.0` |
| Fixes only | PATCH | `v0.2.0` → `v0.2.1` |
| First version we consider production-ready | MAJOR | `v1.0.0` |

A version that needs testing before we call it stable gets a pre-release suffix: `v0.2.0-rc.1`, `v0.2.0-rc.2`, then `v0.2.0`.

Suggested MVP mapping: step 1 → `v0.1.0`, step 2 → `v0.2.0`, step 3 → `v0.3.0`, step 4 → `v0.4.0`.

### When to tag

Only from `main`, only on a commit where all checks pass and the version was actually tried. Tags are never moved or deleted once pushed; a mistake gets a new PATCH version.

### Commands

Create a version:

```bash
git switch main && git pull
git tag -a v0.1.0 -m "v0.1.0: chatbot core and WhatsApp channel"
git push origin v0.1.0
gh release create v0.1.0 --title "v0.1.0" --generate-notes
```

Pre-release:

```bash
git tag -a v0.2.0-rc.1 -m "v0.2.0-rc.1"
git push origin v0.2.0-rc.1
gh release create v0.2.0-rc.1 --prerelease --generate-notes
```

Try an older version:

```bash
git fetch --tags
git tag --list "v*"
git switch --detach v0.1.0
```

Or download its source archive from the GitHub Releases page. To fix an old version, branch from `main`, not from the tag; the fix ships in the next version.
