# HCMUS — arXiv: Data Collection, LaTeX Parsing, and Reference Matching

Introduction to Data Science course project, **Group 2**, covering three consecutive milestones.
This README is the repository's single documentation file; the notebooks contain explanations and executable workflows.
Requires **Python 3.10+** and runs on CPU on macOS, Linux, Windows, or Google Colab.

| Milestone | Notebook | Input → Output |
|---|---|---|
| M1 — Crawling | [milestone1.ipynb](src/notebooks/milestone1.ipynb) | arXiv IDs → all LaTeX/BibTeX versions, papers/references Parquet, logs, and metrics |
| M2 — Hierarchical parsing | [milestone2.ipynb](src/notebooks/milestone2.ipynb) | M1 corpus → tree JSON, elements/hierarchy/bibtex Parquet, audits, and figures |
| M3 — Reference matching | [milestone3.ipynb](src/notebooks/milestone3.ipynb) | M1 references + M2 bibtex → labels, features, baselines/LambdaRank, MRR@5, and error analysis |

## Repository Structure and Conventions

```text
hcmus-project-arxiv/
├── README.md                     # instructions and all milestone documentation
├── src/                          # Python package; imports use src.*
│   ├── requirements.txt          # single dependency specification
│   ├── common/
│   │   └── monitor.py            # ResourceMonitor (peak/avg RAM, disk), shared by M1 and M2
│   ├── crawler/                  # Milestone 1 — crawling
│   │   ├── main.py               # primary CLI used by the notebook
│   │   ├── config.py, utils.py, discovery.py, download.py, references.py, crawl.py, tables.py
│   │   ├── group_ids.txt         # four assigned ID ranges
│   │   ├── legacy/               # earlier single-file crawler (kept for compatibility)
│   │   └── staged/               # staged crawler CLI (run_crawl.py) + common/discovery/download/references
│   ├── parser/                   # Milestone 2 — hierarchical parsing
│   │   ├── pipeline.py, gather.py, hier_parser.py, assemble.py, refs.py
│   │   ├── run_m2_full.py, audit_m2.py, export_verified_m2.py
│   │   └── dev_stubs.py          # stubs used only by plumbing tests
│   ├── matcher/                  # Milestone 3 — reference matching
│   │   ├── text_clean.py, pairs.py, features.py
│   │   ├── train.py, predict.py, evaluate.py, workflow.py
│   │   ├── label_tool.py, label_auto.py, check_labels.py
│   │   ├── labeling/             # labelling.py, quality.py, label_sheet.py, manual_match.py
│   │   └── selection/            # split.py, candidates.csv, selection.csv, selection_meta.json
│   └── notebooks/                # milestone1/2/3.ipynb, run_on_colab.ipynb, M3_manual_labeling.ipynb
├── docs/                         # M3 team guide, labelling guides
└── tests/                        # unittest; fixtures created in temporary directories
```

Generated data is kept separate from source code: do not commit `corpus/`, `work/`, `work_m2/`,
`parsed/`, `work_m3/`, `labels/`, logs, SQLite databases, or Parquet outputs. Preserve the original inputs;
do not let multiple runtimes write to one output directory. Run the primary CLIs as `python -m src.<crawler|parser|matcher>.…`
from the repository root for consistent imports and multiprocessing across operating systems.
The older crawler modules and the staged crawler are retained to preserve their functionality.

## Install Once and Open the Notebooks

```bash
git clone https://github.com/VincesPowder/hcmus-project-arxiv.git
cd hcmus-project-arxiv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r src/requirements.txt
python -m ipykernel install --user --name arxiv-project --display-name "arXiv project"
python -m jupyterlab src/notebooks/
```

On Windows, use `python` instead of `python3` and activate the environment with `.venv\Scripts\Activate.ps1`.
Select the **arXiv project** kernel in Jupyter and run cells in order. Each notebook locates the repository
from its root directory or `src/notebooks/`; no manual `sys.path` changes or module copying are needed.
LightGBM requires OpenMP: if macOS reports a missing `libomp.dylib`, run `brew install libomp` and restart the kernel.
`src/requirements.txt` includes M1–M3, Jupyter, and notebook validation tools; there are no other requirements files.

For Colab, select CPU and clone the **`Khoi` branch containing the restructured code** into
`/content/hcmus-project-arxiv`. Run `%cd /content/hcmus-project-arxiv` and
`%pip install -r src/requirements.txt` once. The notebooks support mounting Drive, and
`notebook/milestoneN.ipynb` can be opened from the published branch through Colab.
M2 defaults to `SYNC_REPOSITORY=False` and `INSTALL_DEPENDENCIES=False` to avoid updating code or
reinstalling packages on every run. To enable automatic cloning, first set `REPO_URL`, `BRANCH`, and
`REPO_DIR` to the published revision you intend to use, then enable synchronization.

## Run the Three Milestones in Order

### M1 — Corpus and Metadata Tables

Set environment variables before opening Jupyter (PowerShell syntax: `$env:NAME="value"`):

```bash
export CRAWLER_CONTACT_EMAIL="your-email@example.com"
export CRAWLER_USER_AGENT="HCMUS-arXiv/1.0 (mailto:your-email@example.com)"
export S2_API_KEY="your-key"
```

Keep API keys out of Git. Colab can read these three values from Secrets. Without an S2 key,
reference crawling is slower. The notebook defaults to `LIMIT=5`, writing to `test_corpus/test_work`.
Inspect the logs, then set `LIMIT=0` to process all group IDs into `corpus/work`.
Adjust `USE_DRIVE`, `DATA_ROOT`, and `BACKUP`; periodic backup is used for full runs only.
After a disconnection, reuse the same corpus/work directories to resume.

```bash
python -m src.crawler.main --ids-file src/crawler/group_ids.txt --limit 5 --corpus-dir test_corpus --work-dir test_work
# Full group:
python -m src.crawler.main --ids-file src/crawler/group_ids.txt --corpus-dir corpus --work-dir work
```

Outputs include `paper.json`, `vN/metadata.json`, `.tex/.bib` sources,
`work/tables/{papers,references}.parquet`, CSV logs, and `metrics.json`.
`report_data.zip` contains small reports only, not the corpus.

### M2 — Hierarchical Trees, Reference Union, and Parquet

Set `CONFIG.CORPUS_DIRS` to corpora **already collected by M1** and choose a new output `RUN_DIR`.
Use `USE_DRIVE=False` locally. Start with `LIMIT=5`, then use `LIMIT=0` with a **new RUN_DIR** for the full input.
`WORKERS=2`, `TIMEOUT=120`, and `SHARD_SIZE=250` are starting values; increase workers according to available
RAM and I/O throughput. M2 does not crawl. The notebook supports both corpus layouts described below.

```bash
python -m src.parser.run_m2_full --corpus-dirs corpus --run-dir work_m2/full --workers 2 --timeout 120
```

The workflow is inventory → parse every version → audit → fresh Parquet export → statistics/figures → ZIP → verification.
Main outputs are `parsed/*.json`, `audit/*`, `exports/<export-id>/tables/{elements,hierarchy,bibtex}/*.parquet`,
`latest_result.json`, `work/parse_metrics.json`, `pipeline_verification.json`, and `reports.zip`.
Completed JSON outputs are reused on resume. Parser code, input, timeout, or bibliography-scope changes require a new output directory.
A `partial` run still exports valid data. `checks=passed` confirms coverage/schema checks; it does not establish
clean references or completion of all 20,000 papers. Conflicting citation keys retain all candidates and their provenance.

### M3 — Splitting, Labelling, Features, and Models

1. Create `selection.csv` from candidates for a new selection; split by **publication** to prevent leakage.
   For the group's finalized v3 selection, reuse the existing file and follow the replacement procedure below.
2. Edit the M3 configuration cell: `MSSV`, `PAPERS`, `BIBTEX_DIR` (M2 export), `REFERENCES_PARQUET` (M1),
   `SELECTION_CSV`, `OUTPUT_DIR`, and `FILLED_DIR`. Existing Drive paths are examples to replace with your actual data paths.
3. Run MAKE → CSV validation → filled-directory preparation → MANUAL MATCHING → CHECK & COLLECT.
   Use `1`–`5` to choose a suggestion, `m` for a manual ID, `n` to confirm none, `s` to skip, and `q` to save the current paper.
   Each person needs at least 5 papers × 20 labels = 100 labels. Existing filled files are preserved.
4. Generate automatic labels with `src.matcher.label_auto` and validate them with `src.matcher.check_labels`; see the detailed labelling section.
   Manual and automatic papers are separate pools. Assess matcher quality against manual labels; automatic output is not independent ground truth.
5. Merge all members' labels and normalize their schema using the function below. Enable `RUN_MODELLING=True` only when all inputs are ready.
   The final notebook section exports features per publication, then runs training, baselines, ablation, and evaluation.

```bash
# For a new selection only; do not regenerate the group's finalized v3 selection.
python -m src.matcher.selection.split --candidates src/matcher/selection/candidates.csv --out-dir work_m3/selection
python -m src.matcher.label_auto --help
python -m src.matcher.check_labels --help
```

Normalize model labels in a Python cell or script launched from the repository root:

```python
from src.matcher.workflow import normalize_labels, export_features
normalize_labels(["labels/labels_manual_24127192.csv", "labels/labels_auto.csv"], "work_m3/labels.csv")
export_features("work_m2/full/exports/EXPORT_ID/tables/bibtex",
                "work/tables/references.parquet", "work_m3/selection/selection.csv", "work_m3/features")
```

The function converts `ref_arxiv_id/source` to `groundtruth_arxiv_id/label_source`, preserves `none`,
drops empty labels, and rejects conflicting labels for the same `(arxiv_id,citation_key)`.
`export_features` requires a fresh directory and publishes the dataset only after completion, without mixing old shards.
It does not convert none into a candidate. Under the current protocol, MRR includes only queries with valid arXiv ground truth.

```bash
python -m src.matcher.train --features work_m3/features --labels work_m3/labels.csv --selection work_m3/selection/selection.csv --out-dir work_m3/models
python -m src.matcher.predict --features work_m3/features --labels work_m3/labels.csv --selection work_m3/selection/selection.csv --out-dir work_m3/predictions
python -m src.matcher.evaluate --help
```

Training compares a heuristic, Logistic Regression, and LightGBM LambdaRank, with early stopping on validation data
and a held-out test set. Outputs include feature importance, feature-group ablation, top-five candidates, and `errors_test`.
Do not report model results before running on real data.

## Performance and Reproducibility

- M1 uses incremental backup that copies only changed files and one stoppable thread. Commands use argument lists;
  crawler failures propagate to the notebook. Packages are not reinstalled every run, and `tee` does not hide exit codes.
- M2 retains multiprocessing, timeout, resume, and concurrent inventory reads. CSV previews read only ten rows;
  Parquet previews use Arrow `head` rather than loading complete tables to display a few rows.
- M3 filters each publication with Arrow before generating its cross product and writes feature shards rather than
  retaining the corpus-wide matrix in RAM. Vectorized MRR comparison preserves first-match ranks for duplicate candidates.
  Training still loads all selected features into RAM; reduce the selected publication count if memory is insufficient.
- Record the commit, Python/dependency versions (`python -m pip freeze`), configuration, input fingerprint, worker count,
  elapsed time, peak RSS, and fresh/resume status. Compare benchmarks on the same inputs and runtime.
  No full-corpus benchmark has been performed for this restructuring.

## Validation

```bash
python -m pip check
python -m unittest discover -s tests -v
```

Tests use small fixtures and do not download 20,000 papers. Every M2 code cell is executed with cloning,
installation, and Drive disabled, checking JSON, typed Parquet schemas, audits, conflicts, resume, figures, and ZIP output.
Offline M1 tests mock the crawler; M3 tests use small inputs for MAKE/COLLECT and train/predict.
These are integration and regression checks. Full crawling, Drive access, and real manual labelling require the group's data and environment.

### Local Measurement of MRR Computation

On December 1, 2026, using Python 3.13 and a venv installed from `src/requirements.txt`, the original and vectorized
`compute_query_ranks` functions were compared on 20,000 synthetic queries with five candidates each and the correct
answer ranked third. Median times over three runs were **2.5449 seconds → 0.0900 seconds** (approximately 28 times faster).
The resulting DataFrames were checked for equivalence, ignoring rank dtype differences.
This measurement covers only rank computation on synthetic data; it does not represent total notebook runtime or real-corpus model performance.
All original Python functions and classes were retained after relocation.

## Complete Technical Documentation and Handover Notes

The following sections consolidate the original M1/M2 README, M3 team guide, labelling guide, and manual labelling instructions.
Their statistics, assignments, Drive paths, and dates are **historical records from the original version**, not new measurements
from the restructuring. Use the instructions above when older environment instructions differ.
This checkout contains neither `book/` nor `reports/`, so the referenced Jupyter Book and external report files cannot be
built or checked here. All report content available in this repository is retained below.

---

## Consolidated M1/M2 Technical Guide

### arXiv project — Milestone 1 (crawling) and Milestone 2 (hierarchical parsing)

This repository holds the source code of the group project. It is cumulative: each milestone adds
modules to `src/` without removing the previous ones.

| Milestone | Entry point | What it does |
|---|---|---|
| 1 — Crawling | `src/crawler/main.py` | Discovers the assigned arXiv papers, downloads the `.tex`/`.bib` files of **every version**, crawls reference metadata from Semantic Scholar, builds the `papers` and `references` tables. |
| 2 — Parsing | `src/parser/pipeline.py` | Turns the crawled LaTeX into a hierarchical tree per version, cleans and normalizes it, converts references to BibTeX, deduplicates across versions, and produces the `elements`, `hierarchy` and `bibtex` tables. |

Works on Windows, macOS, Linux and Google Colab. **Python 3.10+** required.
No data is stored in this repository (`corpus/`, `work/`, `parsed/` are git-ignored).

#### Group 2 — members and assigned publications

The group is assigned **20,000 publications**: four non-overlapping ranges of 5,000 IDs each (inclusive endpoints). Counts refer to publications, not versions.

| Student ID | Full name | Assigned arXiv IDs |
|---|---|---|
| 24127192 | Dương Huỳnh Minh Khôi | `2606.00734`–`2606.05733` |
| 24127262 | Đỗ Thành Vinh | `2605.02338`–`2605.07337` |
| 24127465 | Tạ Mai Như Ngọc | `2602.09870`–`2602.14869` |
| 24127534 | Trương Quang Tạo | `2512.18231`–`2512.23230` |

#### Jupyter Book Reports in the Original Version

The original documentation describes M1/M2 Jupyter Book reports and `report_metrics.py`, which are absent from this checkout.
`M2_PARSED_DIRS` and `M2_METRICS_FILES` were used to read existing outputs and metrics rather than parse the corpus.
The team recorded a [public report site](https://denver1106.github.io/hcmus-project-arxiv/).
Do not run a Jupyter Book build in this repository.

---

#### Run the full Milestone 2 notebook on Colab

Metadata inventory uses at most eight concurrent readers to reduce small-file
latency on Drive. The notebook streams child-process logs into cell output, so
parse progress and failures remain visible while the full run is in progress.
`WORKERS` is honored even above the CPU count, allowing overlap of Drive reads.
Start with 2; increase within the runtime's RAM limit when input is I/O bound.

[Open the notebook from main](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/main/src/notebooks/milestone2.ipynb).

Choose **CPU**, edit `CORPUS_DIRS` and `RUN_DIR` in the configuration cell, then **Run all**.
`LIMIT=0` processes the complete supplied input. Several corpus directories are supported;
each must directly contain publication folders in either the standard M1 layout or
`paper_metadata.json + sources/vN/manifest.json` layout.

When repository synchronization and dependency installation are enabled, the notebook prepares the configured branch
and the shared requirements. It mounts Drive if enabled, then
parses every declared version, applies version-specific reference aliases, audits results,
exports fresh Parquet shards and displays actual coverage/quality/performance.
It never crawls or downloads the corpus.

The final notebook cell writes `pipeline_verification.json` and checks selected-input
coverage, schema and the previously failing publications present in that input. It raises
if those checks fail, after preserving exported files. Passing these checks does not clear
reference/source quality flags or turn a `partial` result into full M2 completion.
The verified 5,000-paper Colab run (`reports/m2_colab_full_2606_20261120.md`, original documentation)
records the actual outputs and outstanding quality issues.

```text
RUN_DIR/
├── parsed/<paper>.json
├── paper_failures.json
├── input_inventory.json
├── run_identity.json
├── source_fingerprint.json
├── work/parse_metrics.json
├── work/parse.log
├── work/parse_errors.jsonl
├── audit/{summary.json,coverage.csv,publications.csv,...}
├── exports/<export-id>/
│   ├── tables/elements/*.parquet
│   ├── tables/hierarchy/*.parquet
│   ├── tables/bibtex/*.parquet
│   ├── logs/{parse_papers.csv,parse_versions.csv}
│   └── export_validation.json
├── figures/*.png
├── latest_result.json
├── pipeline_verification.json  # final notebook coverage/schema checks; separate from reports.zip
└── reports.zip
```

The three datasets exist with their typed schemas even if a table has zero rows.
If every publication fails, no data rows are fabricated; the notebook shows the errors
and skips preview of a nonexistent export. Individual paper failures do not prevent
exporting good papers. A `partial` result is not full group completion.

Repeated citation keys with conflicting metadata no longer discard a publication.
The parser preserves the tree and all reference candidates, assigns distinct canonical
keys, and leaves the ambiguous citation unresolved. Inspect `reference_conflicts` in
`parsed/<paper>.json`, `audit/reference_conflicts.jsonl` and
`audit/unresolved_citations.csv`. Candidate provenance is also retained in each JSON
reference's `ambiguous_source_keys`. Parquet retains the separate candidate rows;
the JSON/audit files explain their ambiguity. Such runs remain `partial` until reviewed.
An unchanged source conflict is not reparsed on resume; source edits require a fresh run.

Drive output supports resume. Source/input/configuration changes require a fresh `RUN_DIR`;
changing only worker count is allowed. Successful JSON is reused, and incomplete versions
can be retried. Every export uses a new directory to avoid stale shards.
Do not use one `RUN_DIR` concurrently from multiple runtimes. `reports.zip` contains small
reports; full parsed JSON/Parquet remain in `RUN_DIR` and are not in that ZIP.

Equivalent local/Colab CLI:

```bash
pip install -r src/requirements.txt
python src/parser/run_m2_full.py --corpus-dirs /path/to/corpus1 /path/to/corpus2 --run-dir /path/to/new-output --workers 2 --timeout 120
```

Full-notebook regression tests execute every Python code cell on isolated fixtures
(Drive/clone/package installation disabled), including an intentional reference conflict,
raw-layout input, empty-source versions, figures, ZIP, resume and typed Parquet validation.

---

#### Table of contents

1. [Repository layout](#1-repository-layout)
2. [Setup](#2-setup)
3. [Milestone 1 — crawler](#3-milestone-1--crawler)
4. [Milestone 2 — parser](#4-milestone-2--parser)
5. [Running on Google Colab](#5-running-on-google-colab)
6. [Tests](#6-tests)
7. [Performance measurement](#7-performance-measurement)
8. [Troubleshooting](#8-troubleshooting)
9. [Known limitations](#9-known-limitations)

---

#### 1. Repository layout

See the consolidated repository tree above. The M1/M2 entry points are retained under `src/`.

#### 2. Setup

**Windows (PowerShell)**
```powershell
cd <repo>
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # if blocked: Set-ExecutionPolicy -Scope Process Bypass
pip install -r src/requirements.txt
```
**macOS / Linux**
```bash
cd <repo>
python3 -m venv .venv && source .venv/bin/activate
pip install -r src/requirements.txt
```
**Google Colab:** `!pip install -q -r src/requirements.txt` (see [section 5](#5-running-on-google-colab)).

`src/requirements.txt` must contain at least:
```
arxiv>=4.0.0
requests>=2.31
pandas>=2.0
pyarrow>=14.0
psutil>=5.9
```
(`pyarrow` is required by Milestone 2 to write the Parquet tables.)

All commands below are run **from the repository root** with `python src/<script>.py`.

---

#### 3. Milestone 1 — crawler

Crawls an assigned range of arXiv papers: metadata of every version, `.tex`/`.bib` files of every
version (figures are never stored) and reference metadata from Semantic Scholar.

##### 3.1 Identify yourself (required, once per terminal)

arXiv asks for a descriptive User-Agent with a contact email. Replace the example below.

| Shell | Command |
|---|---|
| PowerShell | `$env:CRAWLER_USER_AGENT = "FIT-HCMUS-IntroDS-crawler/you@example.com"` |
| cmd.exe | `set CRAWLER_USER_AGENT=FIT-HCMUS-IntroDS-crawler/you@example.com` |
| bash / zsh | `export CRAWLER_USER_AGENT="FIT-HCMUS-IntroDS-crawler/you@example.com"` |

Optional Semantic Scholar key (faster reference crawl: 1.1 s vs 3.1 s per request):

| Shell | Command |
|---|---|
| PowerShell | `$env:S2_API_KEY = "your-key"` |
| bash / zsh | `export S2_API_KEY="your-key"` |

On Colab add a Secret named `S2_API_KEY` and export it with `os.environ["S2_API_KEY"] = userdata.get("S2_API_KEY")`
in a notebook cell *before* running `!python src/crawler/main.py` (the child process cannot read Secrets itself);
the run log must say `Semantic Scholar key: True`. In PowerShell the `$` before `env:` is mandatory and
`export` does not exist. Never commit or share the key. Stop manually at any time with `Ctrl+C`
(progress is saved; rerun to resume).

##### 3.2 Run

```bash
### smoke test: first 3 ids only (~1-2 min), separate folders
python src/crawler/main.py --range 2605.02338 2605.07337 --limit 3 --corpus-dir test_corpus --work-dir test_work

### full run
python src/crawler/main.py --range 2605.02338 2605.07337
### or: python src/crawler/main.py --ids-file ids.txt     (one arXiv id per line)
```
Options: `--skip-references` (crawl arXiv only; rerun later without it to fill references), `--corpus-dir`
(default `corpus`), `--work-dir` (default `work`), `--limit N`.
The full run takes several hours (3 s pacing per download). **Resume:** run the same command again;
finished versions/references are skipped, failed ones are retried.

##### 3.3 Outputs

```
corpus/2605-02338/paper.json        paper metadata + version list
corpus/2605-02338/references.json   ALL references from Semantic Scholar
corpus/2605-02338/v1/ ... vN/       .tex/.bib only + metadata.json (empty record if PDF-only)
work/tables/papers.parquet          arxiv_id, title, authors, submission_date, revised_dates, venue
work/tables/references.parquet      arxiv_id, ref_arxiv_id, ref_title, ref_authors, ref_submission_date, ref_s2_id
work/papers_log.csv, versions_log.csv, metrics.json, crawl.log
```
`corpus/<paper>/v<N>/metadata.json` is the "done" marker of a version; its `stats.status` is `ok`
(TeX kept), `no_tex` (empty record: PDF-only etc.) — a version without that file was never finished.
**Milestone 2 reads exactly this layout.**

---

#### 4. Milestone 2 — parser

##### 4.1 Pipeline

For each publication (one folder of the corpus), for each version listed in `paper.json`:

1. **Gather** (`gather.py`) — find the publication root and the compilation path (4.2).
2. **Parse** (`hier_parser.parse_document`) — build the tree of the flattened text; leaves are sentences,
   block formulas and figures/tables; `itemize`-like blocks branch into items; the references section is
   excluded, acknowledgements and appendices are included; cleanup and math normalization are applied.
3. **References** (`refs.extract_references`) — convert `\bibitem` entries and the declared `.bib` files
   to BibTeX fields.

Then, once per publication and in this order (the order matters, see 4.4):

4. **Unify references** across all versions (`refs.unify_bibtex`): one key per reference, fields unionized.
5. **Rename `\cite` keys** in the text of every node (`refs.rename_cites`) to the chosen key.
6. **Assemble** (`assemble.PaperAssembler`) — assign element ids, deduplicate full texts across versions,
   emit `elements` and `hierarchy` rows, and validate the trees.

The result of a publication is written to `parsed/<key>.json`; the report logs and the sharded Parquet
tables are rebuilt from those files, so nothing has to be re-parsed to regenerate them.

##### 4.2 Multi-file gathering rules (`gather.py`)

- **Root** = the `.tex` file with `\documentclass` (or `\documentstyle`). Several candidates are common
  (standalone figures, a copy of the paper); the choice is: has `\begin{document}` > not included by any
  other file > flattens to the largest text > shallowest path. File names (`main.tex`...) are never assumed.
- **Includes** `\input`, `\include`, `\subfile`, `\import` and the brace-less `\input file.tex` are followed
  transitively and inlined **in reading order**. Commands inside `%` comments or
  `\begin{comment}` blocks are treated as plain text, never as includes. `\%` is a real percent sign.
  `\includegraphics`, `\inputencoding`, `\includeonly` are **not** includes.
- **Paths:** relative to the root's folder first (as LaTeX does), then to the including file's folder;
  `.tex` suffix optional; `./`, sub-folders, wrong letter case and a unique basename are tolerated; paths
  escaping the version folder are refused.
- **Robustness:** missing targets are recorded (`missing_includes`) and skipped; include cycles are cut
  with a warning; depth and size are capped; sources are read as UTF-8 with a Latin-1 fallback.
- **Redundant files** (`.tex` not reachable from the root) are ignored and counted (`n_unreachable`).
- **Bibliographies:** `\bibliography{a,b}` / `\addbibresource{x.bib}` are resolved to real files
  (`bib_files`, `bib_missing`); `.bib` files that the paper does not declare are ignored.

##### 4.3 Reference scope (`--bib-scope`)

Papers often declare large shared libraries (e.g. a collaboration's 800 KB `.bib`). Taking every entry
would put thousands of non-references in the `bibtex` table, so by default
(`--bib-scope cited`) only the `.bib` entries whose key is cited with a `\cite`-like command in the
flattened text are kept (all of them if the paper uses `\nocite{*}`). `\bibitem` entries are always
kept: the `thebibliography` block is the paper's own reference list.
`--bib-scope all` keeps every entry of the declared `.bib` files (useful to report "before/after").

##### 4.4 Element identity and deduplication (`assemble.py`)

All versions of a publication share **one element store**.

- Identity of an element = `(kind, cleaned content, occurrence index within the version)`. The content is
  whitespace-collapsed and Unicode-NFC normalized; the comparison happens after cleanup.
- The same identity in two versions gets **one** `element_id`; `hierarchy` holds the per-version
  node-parent edges, so a shared sentence can hang under different parents in different versions.
- The *occurrence index* (n-th time the same kind+content appears in one version) keeps ids unique per
  version, so each version is a real tree even when "See Fig. 1." appears twice or two sections share a
  title.
- Each parsed version has its own root `…#root<v>` (kind `document`, content `Version <v> root`).
  Roots have no hierarchy row.
- Ids look like `2605-02338#s17`: publication key, `#`, kind prefix (`h` heading, `l` list, `i` item,
  `s` sentence, `f` formula, `g` figure/table) and a counter; they are deterministic.
- **Order matters:** reference keys are unified and `\cite{old}` is renamed to `\cite{chosen}` **before**
  texts are compared; otherwise the same sentence citing `vaswani2017` in v1 and `vit_transformer` in v3
  would never match.
- **Empty versions** (no TeX source) are recorded with status `empty` — never skipped — and produce no
  elements. Other statuses: `parsed`, `no_root`, `not_downloaded` (Milestone 1 never finished the version),
  `parse_error`, `timeout`.

##### 4.5 Run

```bash
### smoke test (needs a corpus; see the Milestone 1 smoke test above)
python src/parser/pipeline.py --corpus-dir test_corpus --out-dir test_parsed --work-dir test_work_m2 --limit 5 --force --workers 1

### full run (resumable)
python src/parser/pipeline.py --corpus-dir corpus --out-dir parsed --work-dir work_m2 --workers 2
```

| Option | Default | Meaning |
|---|---|---|
| `--corpus-dir` | `corpus` | Milestone 1 corpus (input) |
| `--out-dir` | `parsed` | one `<key>.json` per publication; its existence is the "done" marker |
| `--work-dir` | `work` | logs and metrics |
| `--tables-dir` | `<work-dir>/tables_m2` | sharded Parquet tables |
| `--workers` | CPU count | worker processes (`1` = sequential, easiest to debug) |
| `--timeout` | `120` | seconds allowed per version (needs `SIGALRM`: Linux/macOS/Colab, **no effect on Windows**) |
| `--limit N` | – | first N publications only |
| `--only KEY ...` | – | only these folders, e.g. `--only 2605-02342 2605-02347` |
| `--bib-scope` | `cited` | `cited` or `all` (see 4.3) |
| `--force` | off | reparse even if `parsed/<key>.json` exists |
| `--merge-only` | off | skip parsing; rebuild logs and tables from `parsed/` |
| `--no-merge` | off | parse only; skip logs and tables |
| `--shard-size` | `500` | publications per Parquet shard |

**Resume:** rerun the same command; publications with an existing `parsed/<key>.json` are skipped, failed
ones leave no file and are retried (reason in `parse_errors.jsonl`). Exit code is 1 if any publication failed.
The result of one publication is written atomically (temp file, then rename).
Use `--force` after changing parser code; delete `parsed/` and the work folder before a benchmark run.

##### 4.6 Outputs

```
parsed/2605-02338.json                     per publication: versions, elements, hierarchy, bibtex, stats
work/parse.log                             run log
work/parse_errors.jsonl                    publications that failed (one json per line)
work/parse_papers.csv                      one row per publication (report input)
work/parse_versions.csv                    one row per version (report input)
work/parse_metrics.json                    wall time, avg time/publication, peak RAM, output sizes
work/tables_m2/elements/elements-00000.parquet     (+ further shards)
work/tables_m2/hierarchy/hierarchy-00000.parquet
work/tables_m2/bibtex/bibtex-00000.parquet
```

**Tables** (the three tables specified by Milestone 2):

| Table | Columns |
|---|---|
| `elements` | `element_id` (string, non-null), `arxiv_id` (string, non-null), `kind` (dictionary), `content` (string) — one row per *distinct* element across all versions |
| `hierarchy` | `arxiv_id`, `version` (int), `element_id`, `parent_id` — one row per node-parent edge of each version |
| `bibtex` | `arxiv_id`, `citation_key`, `entry_type` (dictionary), `title`, `authors` (list of strings), `year` (int, nullable), `doi`, `journal`, `url` — unified entries after deduplication |

**`parse_papers.csv`:** `arxiv_id, n_versions, versions_parsed, versions_empty, versions_failed, seconds,
nodes_before_dedup, elements_after_dedup, bib_before_dedup, bib_after_dedup, hierarchy_problems, cite_renames`.

**`parse_versions.csv`:** `arxiv_id, version, status, root, n_tex, n_included, n_unreachable,
missing_includes, warnings, n_bib_files, bib_missing, nodes, n_references, error`.

> When reading these CSV files in the report, always use `pd.read_csv(path, dtype={"arxiv_id": str})`;
> otherwise ids such as `2605.02340` are read as numbers and lose the trailing zero.

##### 4.7 Contracts between modules

The assembler and the pipeline depend only on these functions, so each module can be developed and
tested separately.

```python
### assemble.py
@dataclass
class Node:                       # the tree contract
    kind: str                     # document | heading | list | item | sentence | formula | figure
    content: str = ""             # cleaned/normalized text (heading title, sentence, LaTeX of a formula...)
    children: list = ...

### gather.py
gather_version(version_dir) -> GatherResult      # .status ok|no_root|no_tex, .root, .text, .included,
                                                 # .unreachable, .missing, .warnings, .bib_files, .bib_missing
find_cited_keys(text) -> (set_of_keys, nocite_star)
load_bib_texts(version_dir, bib_files) -> {relpath: text}

### hier_parser.py
parse_document(text: str) -> Node                # root kind "document"; text = flattened, comment-free

### refs.py
extract_references(gathered, version_dir, bib_scope="cited") -> list[dict]
    # dict keys: citation_key, entry_type, title, authors(list[str]), year(int|None), doi, journal, url
unify_bibtex({version: [entry, ...]}) -> (unified_entries, {dropped_key: chosen_key})
rename_cites(text, {dropped_key: chosen_key}) -> str
```
`unify_bibtex` must keep one key per distinct reference, unionize the fields of duplicates, and never
merge entries that lack the information to be compared (e.g. entries with no title).

---

#### 5. Running on Google Colab

Copy the corpus from Drive to the local Colab disk first (reading thousands of small files from Drive is
slow and distorts benchmarks), write results locally, and back them up to Drive. Runtime → Change runtime
type → **CPU** (the benchmark testbed).

```python
### 1. code + requirements
!git clone https://github.com/VincesPowder/hcmus-project-arxiv.git repo 2>/dev/null || (cd repo && git pull)
%cd /content/repo
!pip install -q -r src/requirements.txt
```
```python
### 2. data from Drive (and restore previous progress; no-op the first time)
from google.colab import drive
drive.mount('/content/drive')
DRIVE = '/content/drive/MyDrive/arxiv_backup'
!mkdir -p /content/corpus /content/parsed /content/work_m2
!rsync -a --info=progress2 $DRIVE/corpus/ /content/corpus/
!rsync -a $DRIVE/parsed/ /content/parsed/ 2>/dev/null; rsync -a $DRIVE/work_m2/ /content/work_m2/ 2>/dev/null; echo ok
```
```python
### 3. smoke test, then the full run
!python src/parser/pipeline.py --corpus-dir /content/corpus --out-dir /content/parsed --work-dir /content/work_m2 --limit 5 --force --workers 2
!python src/parser/pipeline.py --corpus-dir /content/corpus --out-dir /content/parsed --work-dir /content/work_m2 --workers 2
```
```python
### 4. back up (repeat periodically for long runs)
!rsync -a /content/parsed/ $DRIVE/parsed/
!rsync -a /content/work_m2/ $DRIVE/work_m2/
```
If the session is lost, rerun cells 1, 2 and 3: finished publications are skipped. A Colab CPU instance has
about 2 cores, hence `--workers 2`. For the benchmark, start from empty `parsed/` and `work_m2/` and do not
use `--limit`.

---

#### 6. Tests

```bash
python -m unittest discover -s tests -v      # standard library only; pytest also works
```

`test_bibitem_fields.py` covers initials, author-year references, apostrophes, quoted titles,
formatted venues, explicit `bibinfo` fields and ambiguous entries. These cases have been added
but not executed in this update, following the requested no-tests constraint.

#### 7. Performance measurement

`work/parse_metrics.json` (Milestone 2) and `work/metrics.json` (Milestone 1) hold:

- wall time of the run and average seconds per publication (`parse_seconds`, `avg_seconds_per_paper`),
- peak and average RAM of the whole process tree sampled every second with `psutil` (`max_ram_mb`,
  `avg_ram_mb`; very short runs yield only a few samples),
- output size (`output_json_bytes`, `tables_bytes`) and disk growth.

Independent peak-RAM check on Linux/Colab: `/usr/bin/time -v python src/parser/pipeline.py ...`
("Maximum resident set size"). On Windows rely on `parse_metrics.json`.
For a clean benchmark: empty `parsed/` and the work folder, Colab CPU runtime, no `--limit`. A resumed
run only measures the part that was re-executed.

#### 8. Troubleshooting

| Symptom | Fix |
|---|---|
| `FileNotFoundError ... 'corpus'` (WinError 3) | The corpus folder does not exist relative to where you run: pass `--corpus-dir <path>` or run the Milestone 1 smoke test first |
| `ModuleNotFoundError: pyarrow` / `psutil` | Activate the venv, then `pip install -r src/requirements.txt` |
| Ids like `2605.0234` in a table | CSV read without `dtype={"arxiv_id": str}` |
| `n_references` huge (thousands) | A shared `.bib` library; use `--bib-scope cited` (default) |
| `status = no_root` | No file with `\documentclass`/`\documentstyle`; inspect the version folder |
| `status = timeout` on Linux/Colab | Raise `--timeout`; look at the paper in `parse_errors.jsonl`/`parse_versions.csv` |
| A hung paper on Windows | `--timeout` is a no-op there; run the full corpus on Colab/Linux |
| `export ... not recognized` | You are in PowerShell: use `$env:NAME = "..."` |
| `python` not found | Use `py -3` instead of `python` on Windows |
| Many `HTTP 429/403` (Milestone 1) | The crawler stops itself after 5 consecutive arXiv failures; wait 10-15 min and rerun the SAME command. Never lower the 3 s delay; check the User-Agent |
| `refs_status = failed` (HTTP 429) | Add `S2_API_KEY`, rerun |
| `refs_status = not_found` | Paper not indexed by Semantic Scholar (expected for some) |
| Path too long (Windows) | Move the project near the drive root, e.g. `C:\arxiv\` |
| Run interrupted | Rerun the same command (both milestones resume) |

#### 9. Known limitations

- Per-version `--timeout` relies on `SIGALRM` and therefore only works on Linux/macOS/Colab.
- Worker processes use `multiprocessing.Pool`; if the operating system kills a worker (out of memory) the run
  can stall: interrupt it and rerun, finished publications are kept.
- Comment handling is textual: `%` inside `verbatim`/`lstlisting` blocks and `\iffalse ... \fi` regions are
  not special-cased; includes produced by user macros or conditional on `\if...` are not followed.
- Unreachable-file detection is only as good as the include resolution; a file included through a macro
  would be reported as unreachable.
- `.bib` files are only read when declared with `\bibliography{}` / `\addbibresource{}`; `.bbl` files are not
  part of the corpus (Milestone 1 keeps `.tex` and `.bib` only).
- The measured numbers of a run (timing, RAM, sizes) belong in the report, not in this file.
  numbers in the report, not in this file.


---


---

## Consolidated Team Guide — Milestone 3 (Reference Matching)

This guide records the M3 project status, data locations, individual responsibilities, and exchange formats.
Items marked **(proposal)** are the author's suggestions and require team agreement; other items come from the assignment,
responsibility table, or previously completed runs. Status statements below describe the original handover date.

### 1. Project Status at Handover

| Item | Status |
|---|---|
| M1 crawling | Complete; raw data is on the shared `arXiv-metadata-hcmus/` Drive |
| M2 parsing | Complete for all 20,000 papers in one combined run; zero failed publications |
| M3 selection (`split.py`) | Complete; version **v3** finalized |
| Labelling tools and automatic matcher | `label_tool.py` and `label_auto.py` implemented and tested on synthetic inputs; not yet run on real Drive data |
| Manual labelling | Not started |
| Features, models, and `predictions` | Not started |
| Hugging Face datasets and poster | Not started |

#### Key M2 Statistics (`m2_full_v5`)

- 20,000 publications and 29,085 versions: 27,487 `parsed`, 1,593 `empty` (PDF only), four `no_root`, and one `timeout`.
- M2 tables: 9,913,475 `elements` rows, 13,309,173 `hierarchy` rows, and 904,091 `bibtex` rows.
- M1 `references`, retaining only references with arXiv IDs: 372,085 rows across 17,441 papers.
  Approximately 2,559 papers have no references and cannot be used for M3.
- Seventy-four papers contain conflicting citation keys within a version. Their `bibtex` keys are synthetic
  (such as `...__candidate`); these papers were **excluded from every selection pool**.
- Parser commit: `29a14fd`; `parser_sha256` starts with `3b3abaed…` (retrieve the complete value from `parse_metrics.json`).
  **Do not use** older M2 tables under `arxiv_m2_outputs/range_*/m2_*` (commit `1b7f421`, missing 74 papers).

### 2. Data Locations

These paths are on the **Drive of the person who ran M2**. That person must share the folders with the group
with read access, and each member should add a shortcut to their own Drive.

| Data | Path |
|---|---|
| M2 Parquet: three tables combining four ranges | `IntroDS/milestone2_outputs/m2_full_v5/exports/20261120-203957-9b2330/tables/{elements,hierarchy,bibtex}/` |
| M2 quality checks | `m2_full_v5/audit/` (`coverage.csv`, `reference_conflicts.jsonl`, etc.) |
| Per-paper JSON with complete diagnostics | `m2_full_v5/parsed/<arxiv-id>.json` (hyphenated filenames) |
| M1 `papers` and `references` per range | `arxiv_m2_outputs/range_<TAG>/m1_tables/` or `arXiv-metadata-hcmus/<range>/work/tables/` |
| Candidate list: 20,000 papers and count columns | `IntroDS/m3_selection/candidates.csv` |
| **Shared finalized selection** | `m3_selection_v3/selection.csv` and `selection_meta.json` |

Data conventions:

- The shared `arXiv-metadata-hcmus/` folder is **read-only**.
- Do not upload datasets (Parquet, JSON, ZIP) to GitHub; commit source code and small ID lists only.
- Tables use dotted `arxiv_id` values (`2602.09870`), while folders and JSON filenames use hyphens (`2602-09870`).

#### Individual ID Ranges

| Student ID | Full name | ID range |
|---|---|---|
| 24127192 | Dương Minh Huỳnh Khôi | `2606.00734` – `2606.05733` |
| 24127262 | Đỗ Thành Vinh | `2605.02338` – `2605.07337` |
| 24127465 | Tạ Mai Như Ngọc | `2602.09870` – `2602.14869` |
| 24127534 | Trương Quang Tạo | `2512.18231` – `2512.23230` |

### 3. Assignment Requirements

- Each member manually labels **five papers in their own ID range**, with **at least 20 matching pairs** per paper
  (BibTeX entry ↔ arXiv reference), for **at least 100 pairs** per member.
- Automatically label **at least 10%** of the remaining papers (approximately 500 per member), excluding manual papers.
- Combined group split: **test** has four manual and four automatic papers; **validation** has four of each;
  **training** contains the rest.
- A paper's candidate space is an `m × n` matrix: `m` BibTeX entries and `n` references with arXiv IDs from **that same paper**.
- The model returns five candidates (`cand_1` … `cand_5`); an entry scores zero if its correct reference is outside the top five.
- Evaluate **MRR@5** on labelled matching pairs in the test set. Entries without a matching reference are excluded.
- Each member uploads a public Hugging Face Dataset for their own range: six sharded Parquet tables and a dataset card.
  Include its public link in the submission. Use one shared GitHub repository and a single-page, portrait A2 `.pptx` poster.

Sources recorded by the team: “Project Requirements,” “Milestone 3 Responsibilities and Dataset Selection Rules,”
and “Milestone 3 Submission Requirements and Rules.”

### 4. Finalized Selection (`split.py`, v3)

`split.py` was run **once for the entire group**. Do not regenerate the finalized selection:
changing the selected papers invalidates existing labelling work.

#### Final Parameters to Record in the Report

| Item | Value |
|---|---|
| Command | `python split.py --candidates candidates.csv --out-dir m3_selection_v3 --hard-ratio 0.7 --manual-max-bib 150 --manual-max-refs 250` |
| Seed | `m3-2026` (SHA-256 ranking, independent of library versions) |
| `candidates.csv` SHA-256 | `182ace6b68d05ccdef6b340de6c8c820bd59b12636634c2d51c44257dc9d6517` |
| Per member | Five manual, four reserve, and 500 automatic papers |

#### Reading `selection.csv`

| Column | Meaning |
|---|---|
| `arxiv_id`, `owner` | Paper and student ID of the range owner |
| `kind` | `manual` (active), `manual_reserve`, `manual_dropped` (replaced), or `auto` |
| `partition` | `train`, `valid`, `test`, `reserve`, or `dropped` |
| `slot` | Manual-paper role (`test`, `valid`, `train1`, etc.); replacements inherit the same slot |
| `tier` | Difficulty codes retained in data: `thap` = hard, `vua` = medium, `cao` = easy |
| `n_bib`, `n_refs`, `n_any_hit`, `ratio` | BibTeX entry count, arXiv reference count, estimated matching-pair count, and `n_any_hit / n_refs` |

Filter your own papers:

```python
import pandas as pd
sel = pd.read_csv("selection.csv", dtype=str)
mine = sel[(sel.owner == "24127465") & (sel.kind == "manual")]  # five manual papers
auto = sel[(sel.owner == "24127465") & (sel.kind == "auto")]    # 500 automatic papers
```

#### Interpreting Difficulty

`ratio` measures the proportion of references found by ID regex or exact title matching. A low ratio means many
entries lack arXiv IDs, requiring the model to use authors, years, and title similarity.
Manual test papers come from the hard tier (`ratio` 0.54–0.68). This is moderate rather than extreme difficulty:
most papers in the pool have high ratios because Semantic Scholar references already correspond to papers with arXiv IDs.

#### Manual Papers by Member

`n_any_hit` is a **lower-bound estimate**, counting only entries with matching IDs or exact titles; it is not a label count.

**24127192 (2606)** — estimated total 131

| Slot | Paper | Tier | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2606.02285` | hard | 73 | 39 | 24 |
| valid | `2606.04955` | medium | 29 | 24 | 20 |
| train1 | `2606.01753` | easy | 44 | 25 | 25 |
| train2 | `2606.04575` | medium | 55 | 51 | 42 |
| train3 | `2606.04623` | hard | 42 | 30 | 20 |
| Reserve | `2606.05537` (hard, 20), `2606.02689` (hard, 36), `2606.03024` (medium, 21), `2606.04295` (easy, 40) | | | | |

**24127262 (2605)** — estimated total 193

| Slot | Paper | Tier | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2605.06550` | hard | 64 | 44 | 30 |
| valid | `2605.03025` | medium | 66 | 65 | 50 |
| train1 | `2605.06342` | easy | 43 | 35 | 35 |
| train2 | `2605.02890` | medium | 86 | 66 | 53 |
| train3 | `2605.04281` | hard | 123 | 39 | 25 |
| Reserve | `2605.04816` (hard, **19**), `2605.03635` (hard, 28), `2605.02404` (medium, 25), `2605.06200` (easy, 23) | | | | |

**24127465 (2602)** — estimated total 133

| Slot | Paper | Tier | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2602.11395` | hard | 27 | 37 | 20 |
| valid | `2602.12886` | medium | 37 | 25 | 21 |
| train1 | `2602.11055` | easy | 63 | 23 | 23 |
| train2 | `2602.10677` | medium | 37 | 26 | 21 |
| train3 | `2602.11244` | hard | 55 | 77 | 48 |
| Reserve | `2602.11694` (hard, **13**), `2602.14763` (hard, 21), `2602.10645` (medium, 44), `2602.14214` (easy, 25) | | | | |

**24127534 (2512)** — estimated total 147

| Slot | Paper | Tier | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2512.19910` | hard | 120 | 31 | **17** |
| valid | `2512.21432` | medium | 53 | 44 | 37 |
| train1 | `2512.22854` | easy | 47 | 45 | 45 |
| train2 | `2512.21582` | medium | 49 | 33 | 28 |
| train3 | `2512.19906` | hard | 62 | 30 | 20 |
| Reserve | `2512.21255` (hard, 26), `2512.19916` (hard, 23), `2512.19239` (medium, 39), `2512.19848` (easy, 26) | | | | |

#### Combined Group Partitions

| Partition | Manual | Automatic |
|---|---|---|
| Test | Four (one per member, hard tier) | Four (one per member) |
| Validation | Four (one per member, medium tier) | Four (one per member) |
| Training | 12 | 1,992 |

Automatic test/validation papers were selected with `n_any_hit ≥ 20` to provide enough pairs for MRR@5 evaluation.

### 5. Responsibilities and Handover

Dependency order:

```text
selection.csv (complete)
   |
   +--> label_tool / label_auto (Khoi) --> labels.csv --+
   |                                                   |
   +--> pairs / features (Ngoc) -----------------------+--> train / evaluate (Tao) --> predictions
   |                                                                                       |
   +--> build_dataset / validate (Vinh) ---------------------------------------------------+--> upload HF
```

| Member | Assigned work | Can start immediately? | Input | Output |
|---|---|---|---|---|
| **Khoi** (24127192) | `label_tool.py`: browse arXiv references, suggest 5–10 entries, warn when an entry is assigned to two references | **Yes**; this is the critical path for group manual labelling | `selection.csv`, `bibtex`, `references` | Tool and `labels_manual.csv` |
| | `label_auto.py`: arXiv-ID regex and title/author/year matching for 500 papers per member | **Yes** | Automatic selection rows, `bibtex`, `references` | `labels_auto.csv` |
| | Measure matcher accuracy on manual papers | Wait for manual labels | Manual labels and matcher output | Accuracy tables |
| **Ngoc** (24127465) | `text_clean.py`, `pairs.py`: normalize text and construct per-paper entry/reference pairs | **Yes**; labels are unnecessary | `bibtex`, `references` | `m × n` pair table |
| | `features.py`: title, author, year, arXiv-ID, and within-group relative features | **Yes**; labels are unnecessary | Pair table | Feature table |
| | Analysis figures for the poster | Wait | Tables above | Figures |
| **Tao** (24127534) | `evaluate.py`: implement MRR@5 and test on synthetic data | **Yes** | MRR@5 rules in section 3 | Function and tests |
| | `train.py`: baselines, LightGBM ranking, feature ablation, and error analysis | Wait for features and labels | Features, `labels_*.csv`, `selection.csv` | Models and reports |
| | `predict.py`: generate predictions | Wait for models | Models and selection | `predictions` table |
| **Vinh** (24127262) | `build_dataset.py`: filter five tables by each member's range and write Parquet shards | **Yes** | Combined M2 and M1 tables | Five tables per range |
| | `validate_dataset.py`: check schemas, counts, and IDs | **Yes** | Tables above | Validation report |
| | `upload_hf.py`, dataset card, README, and poster | Wait for predictions | Six tables and HF account | Dataset links |

If one person takes two roles (for example Vinh and Ngoc), the original guide calls for five manually labelled papers
per ID range (ten papers total), because the assignment is defined by each member's range. Confirm this interpretation with the instructor.

#### Exchange Formats **(Proposal)**

Agree on these formats so modules can interoperate.

**`labels.csv`** combines manual and automatic labels, one labelled entry per row:

| Column | Meaning |
|---|---|
| `arxiv_id` | Paper containing the entry |
| `citation_key` | Entry key in `bibtex` |
| `groundtruth_arxiv_id` | Matched reference's arXiv ID; nonempty in matching labels. Unmatched entries are omitted |
| `label_source` | `manual` or `auto` |

`arxiv_id`, `citation_key`, and `groundtruth_arxiv_id` match the assignment's `predictions` columns for direct joins.

**`pairs`** contains one entry/reference pair from the same paper per row, keyed by
`(arxiv_id, citation_key, ref_arxiv_id)`. Join features on that key.

**`predictions`**, as specified by the assignment, contains `arxiv_id`, `partition` (`train`/`valid`/`test`),
`citation_key`, nullable `groundtruth_arxiv_id`, and nullable `cand_1` … `cand_5`.
Include only papers actually used for training/validation/testing; unused reserves and `manual_dropped` papers are excluded.

### 6. Manual Labelling Procedure

1. Open your five active `manual` papers in `selection.csv` (section 4).
2. **Label high-risk papers first** so replacements remain possible: prioritize papers with `n_any_hit ≤ 20`, especially test papers.
3. For each arXiv reference, select the corresponding BibTeX entry. An entry matches at most one reference;
   multiple duplicate bibliography entries may legitimately match the same reference.
4. If a completed paper has **fewer than 20 pairs**, replace it with a reserve paper from the same owner and preferably the **same tier**:

```powershell
python split.py --out-dir m3_selection_v3 --replace <insufficient_paper> <reserve_paper>
```

The reserve inherits the original paper's `partition` and `slot`. Every replacement is recorded in `selection_log.json`.
Share the updated `selection.csv` with the whole group after each replacement.

5. Verify at least 20 pairs per paper and at least 100 per member.

Known risks:

- `2512.19910` (Tao's test paper) has only 17 estimated pairs. Find additional fuzzy matches or replace it with `2512.19916` or `2512.21255`.
- Papers exactly at the estimated threshold include `2606.04623`, `2606.04955`, `2602.11395`, and `2512.19906`.
- Reserves `2605.04816` (19 estimated pairs) and `2602.11694` (13) may not reach 20 pairs.
- Workload is uneven: approximately 382 entries for Vinh (including a 123-entry paper), 331 for Tao, 243 for Khoi, and 219 for Ngoc.

### 7. Models and Evaluation

- Compare each BibTeX entry only with references from **the same paper**, forming its `m × n` matrix.
- Return the five best candidates. Entry reciprocal rank is `1/rank` when the correct reference appears in the top five,
  otherwise zero. Exclude entries without a matching reference. MRR@5 averages over labelled test entries.
- Report manual-test and automatic-test MRR@5 **separately** to expose possible rule-induced label bias.
  Q&A item 4 requires the labelling matcher to be separate from the trained model; automatic test labels do not inherently imply circular evaluation.
- The manual test set has only four papers, approximately 120 estimated pairs, so its MRR@5 may be noisy; state this limitation.
- `ratio` measures regex difficulty, which may differ from difficulty for title/author features. Draw conclusions only after running baselines.
- The assignment allows external models (LLMs or pretrained models) within Colab CPU limits, but grades them separately from traditional ML methods.

### 7b. Known Data Limitations

- `bibtex` contains 31,914 entries missing titles and 34,909 missing authors (approximately 3.5% and 3.9%), affecting those features.
- There are 118,168 unresolved `(paper, version, key)` citation tuples.
- Seventy-four key-conflict papers were excluded, as were four papers with `timeout`/`no_root` versions.
- These are missing-field/quality counts, not parser accuracy measurements.

### 8. Submission

#### Hugging Face: One Dataset per Member's ID Range

Provide six sharded Parquet tables without nested objects or JSON blobs:

| Table | Source | Procedure |
|---|---|---|
| `papers`, `references` | M1 (`m1_tables/`) | Check that `arxiv_id` is within the assigned range |
| `elements`, `hierarchy`, `bibtex` | Combined M2 (`m2_full_v5`) | **Filter by `arxiv_id` range** and write new shards |
| `predictions` | Modelling step | Include only train/validation/test papers from that range |

**Do not rerun M2 per range.** Per-paper M2 outputs are independent, so filtering the combined export is valid.
Do not copy original shards: they were split every 250 papers and may mix members' ranges.

After filtering, check:

- Counts across all four ranges sum to the combined totals: 9,913,475 `elements`, 13,309,173 `hierarchy`, and 904,091 `bibtex` rows.
- Each table's minimum and maximum `arxiv_id` respect the assigned range.
- Each range contains all 5,000 assigned `arxiv_id` values.

The dataset card (`README.md`) must record M2 commit `29a14fd`, `parser_sha256`, the split commit/seed,
the limitations in section 7b, and the 74 papers with `...__candidate` keys.

#### GitHub: One Shared Repository

The original submission guide calls for source code (`src/`), `src/requirements.txt`, and `README.md`, without datasets.
`selection.csv` is a small ID list that may be shared on Drive or committed by team agreement;
`candidates.csv` is excluded from the intended submission under that guide.

#### Poster

Submit one `.pptx` file containing one portrait A2 page: features, model architecture, MRR@5 results,
and notable M2/M3 pipeline statistics.

### 9. Checklist

**Immediate actions for the data owner**

- [ ] Rename and preserve the v3 `selection.csv` and `selection_meta.json`.
- [ ] Share M2 `m2_full_v5`, `m3_selection_v3`, and `m1_tables` Drive folders with the group.
- [ ] Share this guide and confirm the status of `label_tool.py` with Khoi.

**Data and code**

- [ ] Verify `candidates.csv` and `selection.csv` against `candidates_sha256` in `selection_meta.json`.
- [ ] Ensure everyone uses M2 `m2_full_v5` (commit `29a14fd`).
- [ ] Do not regenerate the selection after sharing it.

**Labelling**

- [ ] At least 20 manual pairs per paper and 100 per member.
- [ ] Replace insufficient papers with reserves and update `selection_log.json`.
- [ ] Generate automatic labels for 500 papers per member.

**Models and submission**

- [ ] Provide train/validation/test predictions with `cand_1`–`cand_5`.
- [ ] Validate all six tables for each range with `validate_dataset.py`.
- [ ] Each member uploads a dataset and submits its public link.
- [ ] Prepare the portrait A2 poster.

### 10. Khoi's Handover Update — November 22, 2026

- Manual and automatic labelling CLIs were available; usage is preserved in the Labelling Module section below.
- `src/matcher/check_labels.py` validates labels against selection and source data, reports matcher precision/recall/coverage/accuracy
  by owner and partition, and merges valid labels into `labels.csv`. This is Khoi's matcher evaluation;
  it does not replace Tao's model MRR@5 evaluation in `evaluate.py`.
- The manual tool prioritizes risky papers, supports `clear:KEY`, warns on reassignment, and saves after every choice.
- Khoi's five manual papers, 500 automatic papers per member, and accuracy on real labels were not complete;
  M1/M2 data and manual labels were unavailable in the repository. Synthetic tests cannot substitute for these deliverables.
- Drive sharing/access and Hugging Face upload were unconfirmed; steps requiring data, accounts, and models remained incomplete.
- This update did not regenerate `split.py` output, replace papers, or edit the selection.

### 11. Clarifications from the TA Q&A — November 22, 2026

Recorded source: [Milestone 3 Q&A, item 4](https://docs.google.com/spreadsheets/d/1D9JuNExdR3Mh0_8G1thL2p-7fMevDy7uOMPlnh_p51Q/edit#gid=1061532440).

- Labels are discovered entry/reference matches. Not every entry must be labelled; unmatched entries do not become negatives.
  The FINALIZE operation that generated empty labels was removed.
- Manual/automatic matching labels contain matched pairs only; abstentions belong in separate audits.
- Automatic checks distinguish papers processed from papers containing accepted pairs. Papers without pairs leave the handover incomplete;
  do not silently edit the selection or rerun splitting to compensate.
- Manual papers must not enter automatic-label generation. Matcher diagnostics on manual pairs are for measurement only;
  do not replace human labels or feed those diagnostic predictions into training.
- Compute MRR@5 on matching pairs only. State the scope of precision/coverage measured on known manual pairs;
  do not count unlabelled entries as true negatives.
- The automatic labeller uses predefined rules and is separate from the model trained on labels. Automatic test labels alone
  do not imply circular evaluation. Separate manual/automatic results still help identify rule-induced bias.
- The prediction schema permits nulls; do not interpret them as negatives. If there are fewer than five references,
  missing `cand_*` values may be null. Candidates must belong to the same paper.
- Masking IDs/URLs/DOIs is an auxiliary analysis alongside the main results required by the assignment.

---

## Consolidated Labelling Module Guide

This guide incorporates the recorded feedback in the [M3 TA Q&A](https://docs.google.com/spreadsheets/d/1D9JuNExdR3Mh0_8G1thL2p-7fMevDy7uOMPlnh_p51Q/edit#gid=1061532440).

Do not regenerate `split.py` output. Use the finalized `selection.csv`; these tools do not modify selection,
metadata, or source datasets. Paths below are examples to replace with actual locations.
Use only the verified M2 `m2_full_v5` export, not older per-range exports.

Dependencies are included in `src/requirements.txt` (PyArrow handles Parquet). Run from the repository root with Python 3.10+.
SQLite and matcher utilities use the standard library. Create a separate output directory such as `work_m3/` and do not commit it.
Multiple M1 directories/files may be supplied to cover all four ranges.

```bash
mkdir -p work_m3
python src/matcher/label_tool.py --selection src/matcher/selection/selection.csv --owner 24127192 --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet --cache work_m3/index.sqlite --output work_m3/labels_manual.csv
python src/matcher/label_auto.py --selection src/matcher/selection/selection.csv --owner 24127192 --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet --cache work_m3/index.sqlite --output work_m3/labels_auto.csv
```

Omit `--owner` to process the whole group. IDs are always read as strings.
Inputs may be Parquet shards or CSV files with the M1/M2 schemas; CSV author fields must be JSON lists.
The tools do not read `elements` or `hierarchy`. A paper-indexed SQLite cache reads inputs in batches of 8,192 rows
and is reused when paths, sizes, and modification times are unchanged. If content changes while both size and mtime
remain the same, use a new cache. Duplicate records with conflicting metadata raise an error rather than silently selecting a row.

### Tools and Libraries

The M3 labelling tools are custom Python terminal applications. Human annotators decide manual labels;
suggestion scores only help locate plausible entries.

| Component | Role |
|---|---|
| `src/matcher/label_tool.py` | Browse references, select entries, validate reassignments, and save manual labels |
| `src/matcher/label_auto.py` | Generate labels for selected automatic papers and export labels plus review audits |
| `src/matcher/labeling/labelling.py` | Shared reading, selection, indexing, normalization, scoring, and CSV writing |
| `pyarrow.dataset` | Read M1/M2 Parquet shards in batches; an external dependency |
| `sqlite3` | Maintain a local index by table kind, paper, and citation key/reference ID |
| `re`, `unicodedata` | Extract arXiv IDs and normalize Unicode NFKD, case, LaTeX commands, and separators |
| `difflib.SequenceMatcher` | Compute title-string similarity with `autojunk=False` |
| `csv`, `json`, `hashlib`, `pathlib` | Read/write data, fingerprint caches, and manage paths |
| `unittest` | Test matcher logic and indexing with synthetic data |

Except for PyArrow, these libraries are part of Python's standard library. The labelling matcher is rule-based;
it does not use LLMs, embeddings, external labelling services, or a trained machine-learning model.

#### Suggestion Scores and Label Acceptance

For each entry/reference pair within one paper:

1. Extract IDs from the entry's `url`, `doi`, `title`, and `citation_key`, and compare them with `ref_arxiv_id`.
   A unique matching ID receives score 1 and is accepted automatically. If an entry contains an ID that does not match,
   fuzzy metadata matching does not override that evidence.
2. If the entry has no ID, compute:

   `score = 0.85 × max(Jaccard_title, SequenceMatcher_title) + 0.10 × author_overlap + 0.05 × year_ok`

   `Jaccard_title` is title-token intersection divided by union. `author_overlap` is the shared-surname count divided
   by the smaller surname-set size, with denominator at least one. Surnames are approximated by the last token of normalized names.
   `year_ok` is 1 when the entry year differs from the year in `ref_submission_date` by at most one.
3. Accept a metadata match only if the entry title has at least four distinct tokens; normalized titles match exactly
   or string similarity reaches 0.94; authors share a surname; and years agree within the tolerance.
   The score must also meet `--threshold` (default 0.94) and exceed the runner-up by at least `--margin` (default 0.04).

The manual tool ranks entries for each reference but lets the user choose any citation key.
The automatic tool ranks references for each entry and accepts a result only when the conditions hold.
Multiple entries may match one reference; an entry stores only one correct reference.

Last-token surname matching may fail for compound names or different name orders. Publication and arXiv submission years
may differ by more than one year. Review these cases manually; a high score does not guarantee a correct label.

#### Output Files and Unmatched Entries

| File | Contents |
|---|---|
| `labels_manual.csv` | Human-confirmed matching pairs only; unlabelled entries are omitted |
| `labels_auto.csv` | Matcher-accepted pairs only; every ground truth is populated |
| `labels_auto.csv.audit.csv` | Four label columns plus the top candidate's `score` and `reason` for review |
| `labels_auto.csv.papers.csv` | Entry counts, matched pairs, abstentions, and status per processed paper |
| `index.sqlite` | Rebuildable local M1/M2 cache, not a submission artifact |

Audit reasons `id` and `metadata` indicate accepted labels. Reasons such as `abstain_review`, `abstain_id_conflict`,
and `abstain_missing_title` indicate abstention. Empty ground truth appears only in the abstention audit;
it is neither a label nor evidence that no correct reference exists.
Missing BibTeX or reference data for a selected paper raises an error.

### Manual Labelling with `label_tool.py`

Browse references with 5–10 suggestions (`--top`), title/author/year metadata, and existing labels.
Enter a suggestion number, comma-separated numbers, or `key:CITATION_KEY`.
`clear:KEY` removes and immediately saves an incorrect label; review that entry again.
`all` displays all entries, `skip` skips a reference, and `quit` saves and exits.
A reference may match multiple entries. Assigning an entry to a different reference requires `REASSIGN` after a warning.
Every choice writes CSV atomically. Rerun the same command to inspect and edit saved labels.
The tool revisits references to avoid omissions and does not mark a paper complete automatically.
FINALIZE is no longer used: selected pairs are saved and other entries remain unlabelled.
Not every entry needs a label for a paper to satisfy its valid-pair quota.

After each paper, verify at least 20 pairs and at least 100 per owner overall. If insufficient,
follow the same-owner/same-tier reserve replacement procedure in the team guide. Use a fresh output after changing selection;
older outputs containing papers outside the new selection are rejected.

### Automatic Labelling and Scale

The default processes only `kind=auto`, `partition=train/valid/test` (500 papers per member).
Manual, reserve, and dropped papers are excluded. `--all-papers` is a diagnostic mode over indexed papers excluding every
manual/reserve/dropped paper; it does not replace the finalized automatic selection for submission.

Prefer a unique arXiv-ID match to a reference in the same paper, ignoring version suffixes.
Conflicting or multiple IDs cause abstention. The fallback uses title, author surname, and year ±1,
with default threshold 0.94 and runner-up margin at least 0.04. Missing or ambiguous evidence produces no label;
the audit records empty ground truth and an abstention reason. Tune `--threshold` and `--margin` on train/validation only.
The main output has the four proposed columns:
`arxiv_id,citation_key,groundtruth_arxiv_id,label_source`.
Do not infer labels from other papers or treat automatic labels as manual annotations.

Inputs are indexed on disk once; only one paper's entries/references are held in RAM and outputs are streamed.
Matcher cost is `O(sum(m*n))`; there is no corpus-wide matrix, and references are normalized before the entry loop.
No model is downloaded and no network requests are made.
Rerunning automatic labelling reuses the index but recomputes labels, replacing the main CSV only after computation finishes.
If any paper has no accepted pair, results and audits are preserved for review, but the process exits nonzero to report incomplete work.
It does not silently replace papers or relax thresholds. At least one valid pair is required to count an automatically labelled paper;
this is a minimum counting condition, not a TA-defined quality threshold.
Automatic labelling has no per-paper resume; manual choices are saved individually.

Tests cover IDs/version suffixes, ID conflicts, abstention/ties, metadata matching, and indexing 20,000 synthetic papers.
This is not a real 20,000-paper benchmark. Runtime, RAM, and precision still require measurement against real manual labels;
Drive data was unavailable for confirmation in the original handover. Scores are not probabilities.
Report matcher accuracy only on reviewed manual pairs with coverage; automatic output cannot establish the matcher's own accuracy.

### Handover Validation and Matcher Accuracy

`src/matcher/check_labels.py` implements Khoi's matcher evaluation. It reruns the matcher with fixed parameters on manual papers
and compares predictions with human decisions. It neither overwrites manual labels nor generates manual labels from the matcher.
Prefer independent annotation before viewing matcher results to reduce suggestion bias.

After completing five papers with at least 20 pairs each and at least 100 total, run:

```bash
python src/matcher/check_labels.py --selection src/matcher/selection/selection.csv --owner 24127192 --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet --cache work_m3/index.sqlite --manual work_m3/labels_manual.csv --output work_m3/labels.csv
```

Add `--auto work_m3/labels_auto.csv` to validate 500 automatic papers and merge into `work_m3/labels.csv`.
Omit `--owner` when supplying the entire group's labels. Validation checks per-owner paper counts,
duplicate/nonexistent keys, incorrect sources, references outside the paper, papers outside selection, and manual-pair quotas.
It does not require labels for every entry. Every selected automatic paper needs a matched pair;
reports distinguish selected papers from papers actually labelled. Empty ground truth is rejected in manual and automatic matching labels.

A merged file is written only when both manual and automatic inputs are valid. On failure, exit code is 1;
read the report's errors. An older merged file is preserved and must not be used if the latest report says FAIL.
Manual-only mode does not write a merged file.

Reports use the `--output` prefix:

| Suffix | Meaning |
|---|---|
| `.report.json` | PASS/FAIL, errors, per-paper/owner counts, metrics, parameters, selection/label/matcher-code SHA-256 values, and source-cache fingerprint |
| `.metrics.csv` | Overall, per-owner, per-partition, and owner/partition metrics |
| `.matcher.csv` | Per-manual-entry truth, prediction, score, and reason |

Metrics are computed on valid manual pairs after quota checks:

- **Precision on labelled entries** = correct predictions / accepted predictions on manually matched entries.
- **Recall** = correct predictions / manual pairs.
- **Coverage on labelled entries** = accepted predictions / manual pairs.
- **Accuracy on labelled entries** = correct predictions / manual pairs; it equals recall in this matching-only design, with no true negatives.

Unlabelled entries are excluded, not treated as negatives. These precision/coverage values apply only to the known-pair set;
they do not establish precision across unreviewed automatic output. Abstention and incorrect-reference predictions both reduce recall.
Zero denominators yield JSON `null` and empty CSV cells. `.matcher.csv` files are diagnostic only;
do not feed them into automatic labels or training data for manual papers.
This is not MRR@5 and does not replace Tao's model evaluation. Tune on train/validation and freeze parameters before reporting test results.

Optionally add `--meta src/matcher/selection/selection_meta.json --candidates DATA/candidates.csv`
to verify the candidates SHA-256 against metadata without splitting again. This verifies candidate input identity;
it does not prove the selection algorithm or replace v3 provenance checks. The cache fingerprint uses file statistics,
not checksums of Parquet contents.

Focused tests:

```bash
python -m unittest discover -s tests -p 'test_m3*.py' -v
```

The auto → validation → merge flow has been tested with five synthetic manual papers and 500 automatic papers,
including wrong/abstained predictions, duplicate-label rejection, out-of-paper references, and a 20,000-paper synthetic index.
Real human labels and M1/M2 data in permitted project locations are still required for actual results.

### Migrating Older Outputs

Back up older labels under `work_m3/`, then create a new labels file retaining rows with nonempty `groundtruth_arxiv_id`.
Do not discard assigned pairs. Use the new file for resume or validation; legacy empty labels cause an explicit error.
Rerun automatic labelling with a new output name to keep audits and per-paper statistics synchronized.
Do not upload labels, caches, or audits to GitHub.

When generating predictions, use assigned manual pairs and keep unlabelled entries separate from ground truth.
Compute MRR@5 only on matching labels. Candidates must come from the same paper; pad missing `cand_*` values with null
when fewer than five references exist. ID/URL/DOI masking is supplementary and does not replace the main required experiment.

---

## Consolidated Manual Labelling Instructions

### 1. Goal

- Label **five publications** from `selection.csv`.
- Label at least **20 citations per publication** and **100 labels in total**.
- `ref_arxiv_id` is the **ground truth you decide**.
- `best_suggestion` is **only a suggestion** and must not be copied automatically.

### 2. Choosing a Reference

For each citation, inspect its **title**, **authors** (especially the first author), **year**, and available
**arXiv ID / DOI / venue**, then compare with `<paper>_references.csv`.

The original manual guide applies these rules:

1. **Title:** establish that both records describe the same publication.
2. **Authors:** use them to confirm identity, especially the first author.
3. **arXiv ID / DOI / venue:** use these identifiers or metadata when available.
4. **Year:** `reference year ≤ publication year` is temporally acceptable; a reference dated after the paper is rejected under this guide.
   An equal or earlier year is supporting evidence only; still verify title, authors, and identifiers.

Do not select a reference solely because it shares a topic, author, or year, or because `best_suggestion` recommends it.

> Select a reference only after establishing that it is the **same publication** and that it **does not postdate the paper being examined**.

If you have reviewed every reference and none matches, select `none`. Matching topics or authors alone are insufficient.

### 3. `best_suggestion`

```text
best_suggestion = suggestion only
ref_arxiv_id    = ground truth
```

Always verify a suggestion before accepting it.

### 4. arXiv IDs

Set ID columns to **Plain text** in Google Sheets. Both modern and legacy arXiv IDs are valid:

```text
1706.03762
cond-mat/0609392
hep-th/9901001
```

**Preserve legacy IDs exactly; do not convert them.**

### 5. After Labelling

Download via **File → Download → Comma-separated values (.csv)**.
Include only the five publication CSV files:

```text
2602.11395.csv
2602.12886.csv
2602.11055.csv
2602.10677.csv
2602.11244.csv
```

Do not include reference-sheet files:

```text
*_references.csv
```

### 6. Main Principle

```text
best_suggestion → for reference only
ref_arxiv_id    → ground truth
none            → no correct reference found
```

**Never copy `best_suggestion` into `ref_arxiv_id` without verification.**
