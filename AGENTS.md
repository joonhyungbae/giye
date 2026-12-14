# Giye rules (for every coding agent working here)

Giye is a provenance-first census archive of the Korean media art field, published at **giye.org**, and the
software that builds it. The author designs Giye and reviews every change. Coding agents (Claude Code
and Cursor) write code and text from the author's specifications; nothing is merged without the author's review.
When a spec does not cover a design decision, stop and leave it as a question in your
report. Do not decide it yourself.

## Repository layout: one working copy, two git directories (since 2026-10-05)
- This working copy is the checkout of the **public** repository github.com/joonhyungbae/giye (`.git`): the Python
  package `src/giye`, the website `web/` (giye.org is built from it), `tests/`, `docs/`, `examples/`, `deploy/` (the default field file ships in `src/giye/fields/`).
- Private paths stay in the same tree and are versioned by the **private** repository (`.git-private`, never made public;
  since 2026-12-14 its remote `origin` is a bare repository on the Seoul server, kept off GitHub so the ledger stays in Korea): `data/`, `research/`, `ref/`, `scripts/` (production pipeline and collectors not yet
  ported to the package), `tools/annotate/`, `tools/regress*`, `anno.sh`, `archive/`. They are listed in `.gitignore`.
- Use `git` for public paths and `./gitp` (= `git --git-dir=.git-private --work-tree=.`) for private ones. New private
  files need `./gitp add -f <path>` because `.gitignore` lists them. Never force-add a private path with plain `git`.
- Nothing from `data/`, no real person's name and no real artist URL may enter the public repository. Tests and the demo
  use fictitious people and example.org. Before every public push, scan the tree against `data/ledger/artists.csv` and
  `links.csv` (names as exact tokens, artist URLs).
- Verify the public package with `pytest -q && ruff check src tests tools` (venv `.venv`) and the site with
  `cd web && bunx tsc --noEmit -p . && bun run build`. No releases or tags until the author asks for the final version.
- Licence: GNU AGPL-3.0-only.

## Language
- Everything in this repository is written in **English**: code comments, docstrings, commit messages, README
  and other docs, user-facing notes in scripts. The website stays bilingual (Korean/English) through `t("…", "…")`.
- Existing Korean text is translated when a file is touched. Korean data values (names, titles, glossaries) stay as they are.

## Data
- The ledger `data/ledger/*.csv` is the source of truth. Change it only through scripts, and copy the file to
  `data/work/backups/<file>-<YYYYMMDD>-before-<task>.csv` before writing.
- A row without a source is never published. Every fact row has `source_url` and `collected_at`. Original bytes of
  cited URLs are kept (`scripts/archive_evidence.py`).
- Person IDs (`gy_id`, GY-000001) are permanent: never renumbered or deleted. Merges only through
  `scripts/merge_artists.py` (retired IDs stay in `gy_retired.csv` and redirect).
- Everyone on an admitted roster is published (a CV is not a condition). No person is ranked, recommended or featured.
- No cap, weight or sampling on a person's number of activities. Skew is handled in analysis methods.
- Every design and method choice is a reproducible data rule. No hand-picked exception lists; write the rule and its
  reason in code comments and docs.
- Derived values that do not edit the ledger go through `scripts/preprocess/` → `data/processed/` with the rule id
  and its reason.
- Never fetch hosts that robots.txt disallows or platforms whose terms forbid collection (e.g. Instagram).
  No public API and no bulk export on the website (`src/server.ts` scrape guard). Person-level data are shared
  only under a data-use agreement (see "Ethics and release" below).
- `data/`, `research/` data folders and `ref/` are never committed (see `.gitignore`).

## Ethics and release (author decisions, 2026-10-10; do not reopen)
- **No ethics-committee (IRB) review is sought.** Giye recruits no participants and contacts no one; it uses only
  published information: what programmes announced, and what artists or the galleries and institutions that
  present them published to present their work (author, 2026-12-14: a CV on a gallery or institution page is
  promotional material and is used like a CV on the artist's own site). Do not propose an IRB application, an exemption
  request, or ask about it again; the author decided this after checking the target journal's rules and precedents.
- Because there is no IRB confirmation, never write "exempt", "exemption" or "approved by an ethics committee" in a
  paper, a data card or the site. State the facts instead: no recruited participants; published information only;
  robots.txt and platform terms respected; person-level CV rows are pseudonymised and released only under a data-use
  agreement, for the stated legal reason that they combine many published facts into career profiles of living
  people; correction and withdrawal through giye.org/request.
- Dataset paper target: Journal of Open Humanities Data. Release is tiered (author decision 2026-12-14, evening,
  `[release] open_roster = true`, REL-GEO in docs/RELEASE.md): open on Zenodo with a DOI are the programme,
  institution and aggregate tables and the roster files (roster facts with the permanent identifier and source
  address, and the names), because they repeat what programmes announced and what giye.org already shows; the
  pseudonymised CV rows (`people.csv`, `activities.csv`) are held by the author and provided on request under a
  published data-use agreement; original evidence bytes and private CV sections are never released. Earlier the
  same day every person-level file had been made a request file; the author reversed that for the roster layer after
  comparing the practice of other datasets. A hide or withdrawal request is honoured by taking the record off the
  site, leaving it out of the next version and asking Zenodo to withdraw earlier versions; copies already downloaded
  cannot be recalled, and the privacy page says so. Decided 2026-10-10: no commercial use of the request files; the
  author reviews every access request personally (no automatic approval); no embargo. Licence of the open tier:
  CC BY-NC 4.0 (author decision 2026-12-13: non-commercial research use only; JOHD has published papers whose data
  are CC BY-NC).
- The dataset paper describes the data (dataset-level validation) and cites the SoftwareX paper for the pipeline;
  it does not repeat that paper's audits as its own contribution.

## Code
- Follow the surrounding style. Python scripts start with a docstring saying what, why and how to run; comments
  explain why. The website is TanStack Start + React + Tailwind and reads the file snapshot in `data/site/`.
- There is no database and no hosted editor: Supabase and Lovable have been removed. Do not reintroduce them.
- Verify: Python by running it; the website by `bunx tsc --noEmit -p .` and `bun run build`. After data changes run
  `python3 scripts/preprocess/run.py && python3 scripts/build_site_dataset.py`.
- Python interpreters: research scripts that need statsmodels run with `/usr/bin/python3` (the shell's anaconda
  `python3` cannot import statsmodels.api); embeddings, torch, igraph, leidenalg use `~/.venvs/giye-vec/bin/python`.
  Name the interpreter in the docstring's usage line.
- Commits and pushes are allowed once the checks above pass (user decision, 2026-10-04). One change per commit,
  English message saying what and why. Never force-push or rewrite pushed history.
- When done, end with a report: files changed, checks run and their results, open problems and questions.
