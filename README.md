# HCMUS: arXiv Data Collection, LaTeX Parsing, and Reference Matching

Introduction to Data Science course project, **Group 2**, three consecutive milestones on the arXiv open repository.
This README is the repository's single documentation file: setup and reproduction, the design of each milestone, the M3 analysis (features, labels, model, results), and the dataset description.
Requires **Python 3.10+**, runs on CPU on macOS, Linux, Windows, or Google Colab.

| Milestone | Notebook | Input → Output |
|---|---|---|
| M1 Crawling | [milestone1.ipynb](src/notebooks/milestone1.ipynb) | arXiv IDs → all LaTeX/BibTeX versions, `papers` / `references` Parquet, logs, metrics |
| M2 Hierarchical parsing | [milestone2.ipynb](src/notebooks/milestone2.ipynb) | M1 corpus → tree JSON, `elements` / `hierarchy` / `bibtex` Parquet, audits, figures |
| M3 Reference matching | [milestone3.ipynb](src/notebooks/milestone3.ipynb), [M3_predict_lgbm_binary.ipynb](src/notebooks/M3_predict_lgbm_binary.ipynb) | M1 references + M2 bibtex → labels, features, LightGBM binary model, MRR@5, `predictions` |

Links: [code](https://github.com/VincesPowder/hcmus-project-arxiv) · [M1/M2 report (Jupyter Book)](https://denver1106.github.io/hcmus-project-arxiv/) · Hugging Face datasets `<<TODO: one link per member>>` · Poster `<<TODO: file/link>>`.

## Contents

1. [Results at a glance](#1-results-at-a-glance)
2. [Where each grading criterion is covered](#2-where-each-grading-criterion-is-covered)
3. [Repository structure and conventions](#3-repository-structure-and-conventions)
4. [Setup and reproduction](#4-setup-and-reproduction)
5. [Milestone 1: crawling](#5-milestone-1-crawling)
6. [Milestone 2: hierarchical parsing](#6-milestone-2-hierarchical-parsing)
7. [Milestone 3: reference matching](#7-milestone-3-reference-matching)
8. [Published dataset (Hugging Face)](#8-published-dataset-hugging-face)
9. [Code quality, tests and performance](#9-code-quality-tests-and-performance)
10. [Labelling tools (reference)](#10-labelling-tools-reference)
11. [Troubleshooting and known limitations](#11-troubleshooting-and-known-limitations)
12. [Team](#12-team)

## 1. Results at a glance

| Stage | Result |
|---|---|
| M1 | 20,000 of 20,000 assigned publications found; 29,085 versions (27,492 with TeX, 1,593 PDF-only); 105,841 `.tex` and 22,313 `.bib` files; 372,085 arXiv-keyed references; corpus about 6.35 GB |
| M2 | 27,487 of 29,085 versions parsed (94.5%), 1,593 empty (PDF-only), 4 `no_root`, 1 `timeout`, no failed publication; 9,913,475 elements, 13,309,173 hierarchy edges, 904,091 BibTeX entries |
| M3 data | 2,020 publications in the matching task (20 manual, 2,000 automatic; train 2,004 / valid 8 / test 8); 95,395 prediction rows; 42,560 labelled entries |
| M3 model | **LightGBM binary classifier**, 31 features; test MRR@5 **0.9922** (manual 0.9794, auto about 1.000) over 312 test queries; validation MRR@5 1.0000 |
| Baselines | One-feature title Jaccard 0.9890; logistic regression 0.9878; random about 0.046 |

Read the M3 numbers with the caveats in [section 7.7](#77-limitations-of-the-evaluation): the nine compared models differ by only 1 to 3 test queries, and each member trained a model on their own range.

## 2. Where each grading criterion is covered

| Criterion | Where |
|---|---|
| ML pipeline implementation (cleaning, labelling, features, modelling) | [7.1 cleaning](#71-cleaning), [7.2 labelling](#72-data-labelling), [7.3 features](#73-feature-engineering), [7.4 model](#74-model-and-split) |
| Evaluation and analysis (MRR, feature justification, insight) | [7.5 evaluation](#75-evaluation-metric-and-protocol), [7.6 results](#76-results-and-analysis), [7.7 limitations](#77-limitations-of-the-evaluation) |
| Dataset schema (Parquet, streaming-ready) | [8 published dataset](#8-published-dataset-hugging-face) |
| Code quality and reproducibility | [3 structure](#3-repository-structure-and-conventions), [4 setup](#4-setup-and-reproduction), [9 tests](#9-code-quality-tests-and-performance) |
| Poster and session | Single-page portrait A2 `.pptx`: pipeline overview, M1/M2/M3 statistics, features with importance, ablation, MRR@5 results, limitations |

## 3. Repository structure and conventions

```text
hcmus-project-arxiv/
├── README.md                     # this file
├── src/                          # Python package; imports use src.*
│   ├── requirements.txt          # single dependency specification
│   ├── common/monitor.py         # ResourceMonitor (peak/avg RAM, disk), shared by M1 and M2
│   ├── crawler/                  # M1: main.py (CLI), config, discovery, download, references, crawl, tables
│   │   ├── group_ids.txt         # four assigned ID ranges
│   │   ├── legacy/, staged/      # earlier crawlers kept for compatibility
│   ├── parser/                   # M2: pipeline, gather, hier_parser, assemble, refs, run_m2_full, audit_m2, export_verified_m2
│   ├── matcher/                  # M3: text_clean, pairs, features, train, predict, evaluate, workflow
│   │   ├── label_tool.py, label_auto.py, check_labels.py, labeling/
│   │   └── selection/            # split.py, candidates.csv, selection.csv, selection_meta.json
│   └── notebooks/                # milestone1/2/3.ipynb, M3_predict_lgbm_binary.ipynb, M3_manual_labeling.ipynb, run_on_colab.ipynb
└── tests/                        # unittest; fixtures are created in temporary directories
```

Conventions:

- Generated data stays out of Git: `corpus/`, `work/`, `work_m2/`, `parsed/`, `work_m3/`, `labels/`, logs, SQLite caches, Parquet files.
- Run the CLIs from the repository root as `python -m src.<crawler|parser|matcher>.<module>` so imports and multiprocessing behave the same on every OS.
- Never let two runtimes write to one output directory; use a new directory when code, input or configuration changes.
- The shared `arXiv-metadata-hcmus/` Drive folder is read-only. Tables use dotted IDs (`2602.09870`); folders and JSON files use hyphens (`2602-09870`).

## 4. Setup and reproduction

```bash
git clone https://github.com/VincesPowder/hcmus-project-arxiv.git
cd hcmus-project-arxiv
python3 -m venv .venv && source .venv/bin/activate     # Windows: py -3 -m venv .venv ; .\.venv\Scripts\Activate.ps1
python -m pip install -r src/requirements.txt
python -m ipykernel install --user --name arxiv-project --display-name "arXiv project"
python -m jupyterlab src/notebooks/
```

LightGBM needs OpenMP; on macOS run `brew install libomp` if `libomp.dylib` is missing. Select the **arXiv project** kernel and run cells in order.

**Google Colab (benchmark testbed, CPU only).** Select a CPU runtime and clone the `main` branch (the notebooks default to `BRANCH = "main"`). Set `REPO_URL`, `BRANCH` and `REPO_DIR` in the configuration cell, mount Drive, then run all cells. Copy corpus data from Drive to the local disk before heavy runs: reading thousands of small Drive files is slow and distorts benchmarks.

**Reproduction order.**

| Step | Command or notebook | Main outputs |
|---|---|---|
| 1. Crawl | `python -m src.crawler.main --ids-file src/crawler/group_ids.txt --corpus-dir corpus --work-dir work` | `corpus/`, `work/tables/{papers,references}.parquet` |
| 2. Parse | `python -m src.parser.run_m2_full --corpus-dirs corpus --run-dir work_m2/full --workers 2 --timeout 120` | `parsed/*.json`, `exports/<id>/tables/{elements,hierarchy,bibtex}` |
| 3. Label | `label_tool.py` (manual), `label_auto.py` (auto), `check_labels.py` (validate and merge) | `work_m3/labels.csv` |
| 4. Features | `export_features(...)` from `src.matcher.workflow` | `work_m3/features/` |
| 5. Train | `python -m src.matcher.train ...` | `work_m3/models/` (`lgbm_binary.txt`, `feature_cols.json`, `train_metrics.json`, ablation, importance) |
| 6. Predict | `python -m src.matcher.predict ...` or `M3_predict_lgbm_binary.ipynb` | `work_m3/predictions_<MSSV>/*.parquet` |

Always start with a small run (`--limit 5` for M1, `LIMIT=5` in the notebooks), inspect the logs, then run the full input. Record the commit, `python -m pip freeze`, configuration, input fingerprint, worker count, elapsed time and peak RSS for any benchmark.

## 5. Milestone 1: crawling

**Entry discovery.** The arXiv API (`arxiv>=4.0`, modern `client.results(search)` style) resolves each assigned ID and reveals the version list through the `vN` suffix of the latest identifier. OAI-PMH and the Kaggle snapshot are documented in the report but not needed for assigned IDs.

**Download.** Every version is fetched individually from `https://export.arxiv.org/src/{id}v{n}` (never from `arxiv.org`), with a descriptive User-Agent and 3 s pacing, sequentially. Only `.tex` and `.bib` files are extracted from the archive; figure binaries never enter the corpus, while `figure` environments and `\includegraphics` lines stay untouched in the TeX. A version without TeX (PDF-only) is kept as an empty record with `status = no_tex` instead of being dropped.

**References.** The Semantic Scholar Graph API (`references.title/authors/year/publicationDate/venue/externalIds`) is crawled per paper with an API key when available (1.1 s vs 3.1 s per request). All references are kept locally; only those with `externalIds.ArXiv` become rows of the published `references` table. Old-style IDs (`hep-th/9901001`) are preserved.

```bash
export CRAWLER_CONTACT_EMAIL="your-email@example.com"
export CRAWLER_USER_AGENT="HCMUS-arXiv/1.0 (mailto:your-email@example.com)"
export S2_API_KEY="your-key"                 # keep keys out of Git; on Colab use Secrets
python -m src.crawler.main --ids-file src/crawler/group_ids.txt --limit 5 --corpus-dir test_corpus --work-dir test_work   # smoke test
python -m src.crawler.main --ids-file src/crawler/group_ids.txt --corpus-dir corpus --work-dir work                       # full group
```

Options: `--skip-references`, `--corpus-dir`, `--work-dir`, `--limit N`, `--range A B`, `--ids-file`. Rerun the same command to resume: finished versions and references are skipped, failed ones retried.

```text
corpus/2605-02338/paper.json          paper metadata + version list
corpus/2605-02338/references.json     all Semantic Scholar references
corpus/2605-02338/v1/ ... vN/         .tex/.bib only + metadata.json (empty record if PDF-only)
work/tables/papers.parquet            arxiv_id, title, authors, submission_date, revised_dates, venue
work/tables/references.parquet        arxiv_id, ref_arxiv_id, ref_title, ref_authors, ref_submission_date, ref_s2_id
work/papers_log.csv, versions_log.csv, metrics.json, crawl.log
```

**Group results (4 ranges run one after another).**

| Metric | Value |
|---|---|
| Publications assigned / found | 20,000 / 20,000 |
| Version directories | 29,085 (27,492 `ok`, 1,593 `no_tex`) |
| `.tex` / `.bib` files | 105,841 / 22,313 |
| `references` rows (arXiv-keyed) | 372,085 over 17,441 publications (about 21.3 per publication with references) |
| Corpus size | about 6.35 GB |
| Total wall time | about 73,153 s (20 h 19 min), about 3.7 s per publication |
| Discovery time | about 2,177 s (36 min 17 s) |
| arXiv requests (throttled) | 15,789 (79, 0.5%); back-off about 4,694 s |
| Semantic Scholar requests (throttled) | 408 (207, 50.7%); back-off about 6,730 s |
| Peak / average RAM | about 418 MB / 187 MB |

Semantic Scholar is the bottleneck: more than half of its requests were throttled. Peak RAM, average RAM and disk are measured with `psutil` sampling (`src/common/monitor.py`); `/usr/bin/time -v` can cross-check peak RAM on Linux or Colab.

## 6. Milestone 2: hierarchical parsing

For each publication and each version listed in `paper.json`:

1. **Gather** (`gather.py`): find the publication root and compilation path.
2. **Parse** (`hier_parser.parse_document`): build the tree; leaves are sentences, block formulas and figures/tables; `itemize`-like blocks branch into items; the references section is excluded while acknowledgements and appendices are kept; cleanup and math normalisation are applied.
3. **References** (`refs.extract_references`): convert `\bibitem` entries and declared `.bib` files to BibTeX fields.

Then, once per publication and **in this order**: unify references across versions (`refs.unify_bibtex`), rename `\cite` keys in every node (`refs.rename_cites`), and assemble elements with cross-version deduplication (`assemble.PaperAssembler`). Order matters: if citations were not renamed first, the same sentence citing `vaswani2017` in v1 and `vit_transformer` in v3 would never match.

**Multi-file gathering.** The root is the `.tex` file with `\documentclass` (preference: has `\begin{document}`, not included by another file, largest flattened text, shallowest path; file names are never assumed). `\input`, `\include`, `\subfile`, `\import` and brace-less `\input file.tex` are followed transitively in reading order; commands inside `%` comments or `comment` blocks are plain text; `\includegraphics` is not an include. Paths resolve relative to the root first, then to the including file; missing targets are recorded, cycles cut, depth and size capped. Unreachable `.tex` files are ignored and counted. `.bib` files are read only when declared with `\bibliography{}` / `\addbibresource{}`.

**Reference scope.** By default (`--bib-scope cited`) only `.bib` entries cited in the text are kept, to avoid thousands of entries from shared libraries; `\bibitem` entries are always kept.

**Deduplication.** All versions share one element store. An element's identity is `(kind, cleaned content, occurrence index in the version)`, with content whitespace-collapsed and NFC-normalised, so the same text in two versions gets one `element_id` and `hierarchy` holds the per-version node-parent edges. Reference entries that describe the same work are merged under one key with the union of their fields. Versions without TeX are recorded with status `empty` (other statuses: `parsed`, `no_root`, `not_downloaded`, `parse_error`, `timeout`).

```bash
python -m src.parser.run_m2_full --corpus-dirs corpus --run-dir work_m2/full --workers 2 --timeout 120
python src/parser/pipeline.py --corpus-dir corpus --out-dir parsed --work-dir work_m2 --workers 2   # direct CLI
```

| Option | Default | Meaning |
|---|---|---|
| `--corpus-dir` / `--corpus-dirs` | `corpus` | M1 corpus (input); several directories are supported |
| `--out-dir` / `--run-dir` | `parsed` | one `<key>.json` per publication (the "done" marker) |
| `--workers` | CPU count | worker processes (`1` is easiest to debug) |
| `--timeout` | 120 | seconds per version (`SIGALRM`: Linux/macOS/Colab only) |
| `--bib-scope` | `cited` | `cited` or `all` |
| `--force`, `--merge-only`, `--no-merge`, `--limit`, `--only`, `--shard-size` | | see `--help` |

Resume by rerunning the same command; use a new output directory after changing parser code, input, timeout or bibliography scope. Conflicting citation keys keep all candidate entries with distinct keys (`...__candidate`) and the citation stays unresolved. Such runs remain `partial` until reviewed.

**Group results** (`m2_full_v5`, all 20,000 publications in one run, commit `29a14fd`, `parser_sha256` begins with `3b3abaed`):

| Metric | Value |
|---|---|
| Versions | 29,085: 27,487 `parsed` (94.5%), 1,593 `empty`, 4 `no_root`, 1 `timeout` |
| `elements` / `hierarchy` / `bibtex` rows | 9,913,475 / 13,309,173 / 904,091 |
| Elements per parsed version | about 361 |
| Publications with conflicting citation keys | 74 (excluded from every M3 pool) |
| Missing fields in `bibtex` | 31,914 entries without title (3.5%), 34,909 without authors (3.9%) |
| Unresolved citation occurrences | 118,168 |

The 27,492 M1 versions with TeX minus the 27,487 parsed versions equal the 4 `no_root` plus 1 `timeout`, so no version is lost between milestones. Runtime and RAM of the parser are written to `work/parse_metrics.json` and reported in the Jupyter Book. Statistics of this range are in the dataset card.

## 7. Milestone 3: reference matching

**Task.** For a publication with `m` BibTeX entries and `n` references that carry an arXiv ID, the candidate space is an `m × n` matrix. The model returns five ranked candidates per entry, always from the references of the same publication. Evaluation uses MRR@5 on labelled entries only.

### 7.1 Cleaning

`text_clean.py` normalises titles and author names with the same rules for labelling and features: Unicode NFKD and accent removal, lower-casing, removal of LaTeX commands and residue, stop-word removal, light stemming, and surname = last token of a normalised name. arXiv IDs are canonicalised without version suffix. Cleaning is applied before pairs are built; no label information is used.

### 7.2 Data labelling

Labels are matching pairs only: `arxiv_id, citation_key, groundtruth_arxiv_id, label_source` (`manual` or `auto`). Unlabelled entries are not negatives and an entry with no true reference is not a valid sample. Manual papers never enter the automatic pool.

| Pool | Method | Size |
|---|---|---|
| Manual | `label_tool.py` shows each reference with the 5 to 10 closest entries; the annotator confirms the pair. At least 20 pairs per paper and 100 per member | 5 papers per member, 662 labels in total (232, 144, 138, 148 for the four members) |
| Automatic | Rule matcher `label_auto.py`, independent of the learned model (details below) | 500 papers per member (10% of each 5,000-paper range), 41,898 labels in total |

**Automatic matcher.** A single arXiv ID in an entry's `url`, `doi`, `title` or `citation_key` that equals a reference ID of the same publication is accepted (conflicting or multiple IDs abstain). Otherwise `score = 0.85 × max(Jaccard_title, SequenceMatcher_title) + 0.10 × author_overlap + 0.05 × year_ok`; a pair is accepted only if the title has at least 4 distinct tokens, the score is at least 0.94, a surname is shared, years differ by at most one, and the score beats the runner-up by at least 0.04. Otherwise it abstains. Matcher precision, recall and coverage against manual labels are computed by `check_labels.py` `<<TODO: add the table from the real run>>`.

**Group-wide split (made once, `split.py`, seed `m3-2026`, SHA-256 ranking, selection v3).** Test and validation each hold one manual and one automatic publication per member; training holds the rest.

| Partition | Manual papers | Automatic papers | Labelled entries (manual / auto) |
|---|---|---|---|
| Train | 12 | 1,992 | 412 / 41,552 |
| Valid | 4 | 4 | 133 / 151 |
| Test | 4 (hard tier) | 4 | 117 / 195 |

Per member the labelled entries are 46.0% (2605), 41.4% (2512), 43.3% (2602) and 48.0% (2606) of all prediction rows. Every manual paper has at least 20 labels, and every member has at least 100.

### 7.3 Feature engineering

The task is framed as **pointwise binary classification over entry-reference pairs of one publication** (`pairs.py`, `features.py`). Candidates of an entry are all references of the same paper; the label of a pair is 1 if the reference is the entry's ground truth. There are 31 features in six families; family sizes overlap because relative features are derived from the others.

| Family | Features | Idea and evidence |
|---|---|---|
| Title (14) | exact normalised-key equality, token Jaccard, containment in both directions, character 3-gram Jaccard, length ratio, missing flags | Most references are cited with a near-verbatim title; character 3-grams tolerate abbreviations and LaTeX residue. Carries about 97% of model gain |
| Authors (7) | surname Jaccard and overlap coefficient, first-author match, missing flags | Confirms identity when titles are truncated; small gain because authors are often missing (3.9% of entries) |
| Year (5) | absolute year difference, within one year, missing flags, reference later than citing paper | Excludes temporally impossible pairs |
| arXiv ID (3) | entry cites exactly this ID, cites a different ID (conflict), cites any ID | Exploits IDs, DOIs and URLs written in the entry; also the signal shared with the automatic labeller |
| Relative (8) | rank and gap to the best pair of the same entry or reference | Converts absolute similarity into a within-entry comparison; top features are rank and gap variants |
| Context (2) | number of references and entries in the publication | Calibrates scores to matrix size |

Top features by gain (%, mean of four LightGBM ranker runs): title 3-gram Jaccard rank 46.3, title 3-gram Jaccard gap to best 27.2, title word Jaccard 16.4, title word Jaccard gap to best 2.4, references in publication 1.4. The three leading features account for 88 to 91% of gain in each run.

### 7.4 Model and split

**Final model: LightGBM binary classifier.** Objective `binary`, up to 550 trees with early stopping (50 rounds, `binary_logloss`) on the validation partition, learning rate 0.03, 31 leaves, depth 6, minimum 40 samples per leaf, row and column subsample 0.8, L1 1.0, L2 5.0, positive class weight min(negatives/positives, 50), seed 42, 31 features, and queries without a positive pair removed from training. Pair scores are sorted per entry to produce `cand_1` to `cand_5`. The file `work_m3/models/lgbm_binary.txt` is written by `train.py` together with `feature_cols.json`; `predict.py` loads it without retraining and the model list in `train_metrics.json` reports every compared model.

**Compared models** (all trained on CPU, from the group's own data): heuristic (title Jaccard), logistic regression, LightGBM binary (final), LightGBM LambdaRank with hyper-parameter search over six configurations (selected on validation), 5-fold GroupKFold LightGBM ensemble, XGBoost `rank:map`, CatBoost QuerySoftMax, validation-weighted multi-family ensemble, and the same ensemble with dustbin Sinkhorn post-processing. LightGBM binary is the group's final model. It has the highest test MRR@5 of the compared models and is the simplest of them (one model, no ensemble or post-processing), but validation cannot discriminate (all models reach 1.0000), so this choice is **not a statistically supported win**.

**No external knowledge.** No LLM, pretrained model, external corpus or network call is used while labelling, training or predicting.

```bash
python -m src.matcher.train --features work_m3/features --labels work_m3/labels.csv \
  --selection src/matcher/selection/selection.csv --out-dir work_m3/models
python -m src.matcher.predict --features work_m3/features --selection src/matcher/selection/selection.csv \
  --model work_m3/models/lgbm_binary.txt --feature-cols work_m3/models/feature_cols.json \
  --labels work_m3/labels.csv --owner <MSSV> --out-dir work_m3/predictions_<MSSV>
```

Do not pass `--ensemble-config`: that would produce the ensemble + Sinkhorn output instead of the binary model. After predicting, `M3_predict_lgbm_binary.ipynb` re-scores the test pairs with `lgbm_binary.txt` and checks that `cand_1` agrees with the predictions table.

### 7.5 Evaluation metric and protocol

$$\text{MRR@5} = \frac{1}{|Q|}\sum_{i=1}^{|Q|}\frac{1}{\text{rank}_i}$$

`Q` is the set of **labelled** test entries; `rank_i` is the position of the correct reference among the five candidates, and an entry whose reference is outside the top five scores 0. Entries without a label are not samples. Manual and automatic test publications are reported separately, because rule-based labels share signals with the features and may be biased. Model selection, early stopping and hyper-parameters use the validation partition only; the test partition is used once for reporting.

### 7.6 Results and analysis

**Group-wide test results** (weighted mean of the four members' independent runs; 312 test queries: 117 manual, 195 automatic; 284 validation queries). Validation MRR@5 is 1.0000 for every member and every model; automatic-label test MRR@5 is about 1.000 for every model (derived from the pooled and manual scores).

| Model | Test MRR@5 | Test manual MRR@5 |
|---|---|---|
| Heuristic (title Jaccard) | 0.9890 | 0.9708 |
| Logistic regression | 0.9878 | 0.9675 |
| **LightGBM binary (final)** | **0.9922** | **0.9794** |
| LightGBM LambdaRank | 0.9892 | 0.9711 |
| LightGBM GroupKFold ensemble | 0.9885 | 0.9694 |
| XGBoost `rank:map` | 0.9909 | 0.9758 |
| CatBoost QuerySoftMax | 0.9873 | 0.9661 |
| Multi-family ensemble | 0.9873 | 0.9661 |
| Ensemble + Sinkhorn | 0.9866 | 0.9644 |

Random ranking gives about 0.046 (about 50 candidates per query). One test top-1 miss costs about 0.003 of MRR, so the whole table lies within 1 to 3 queries of each other.

Per-member rows `<<TODO: per-member valid/test/manual/auto MRR@5 of the LightGBM binary run, and training time on Colab CPU>>`. For reference, in the earlier ensemble + Sinkhorn run Vinh, Tao, Ngoc and Khoi scored 1.0000, 0.9602 (manual 0.8250), 0.9852 and 1.0000 on test, and 1.0000 on validation.

**Ablation** (LightGBM ranker, 31 features, group-wide): retrain after dropping one feature group.

| Dropped group | Features left | Valid | Test | Test manual |
|---|---|---|---|---|
| None | 31 | 1.000 | 0.989 | 0.971 |
| Relative (8) | 23 | 1.000 | 0.987 | 0.966 |
| arXiv ID (3) | 28 | 1.000 | 0.991 | 0.975 |
| **Title (14)** | 17 | **0.981** | 0.976 | 0.944 |
| Author (7) | 24 | 1.000 | 0.988 | 0.969 |
| Year (5) | 26 | 1.000 | 0.987 | 0.967 |
| Context (2) | 29 | 1.000 | 0.990 | 0.974 |

Findings:

- **Title is the only group with a clear effect.** Removing it lowers validation MRR for all four members (0.974, 0.979, 0.982, 0.991). Other groups change MRR by less than 0.003.
- **The test effect is not consistent across members** (one member falls to 0.944, manual 0.881, while two others rise), because each test-manual set is a single paper with 20 to 39 queries.
- **A one-feature heuristic is competitive.** Complex models do not beat title Jaccard beyond noise, which means the task as posed is mostly solved by title similarity.
- **ID masking check.** A stress test that zeroes the ID features (`test_zero_id`) returns exactly the same score as the full model in every run, even though `id_conflict` still has gain in the importance table. Before claiming "IDs are not needed", verify that the mask reaches the model input.
- **Cross-validation.** 5-fold GroupKFold by publication on train gives 0.9996 ± 0.0003 (2605), 1.0000 ± 0.0001 (2512), 0.9997 ± 0.0003 (2602) and 0.9998 ± 0.0002 (2606) for the LightGBM ranker. Wilson 95% lower bound for 195 of 195 automatic test queries correct (ensemble run) is 0.981.

**Error analysis.** In the ensemble run, all four top-1 errors of one member came from a single manual test publication (`2512.19910`, 20 of its 120 entries labelled); three correct references fell outside the top five and one was at rank 2. Two entries (`liang2024b`, `zhang2024`) point to the same reference, so the bibliography probably contains duplicates, and title Jaccard against the top candidate was low (0.00 to 0.35), which suggests entries with garbled titles or label noise. Another member had one error (`radhakrishnan2024mechanism` in `2602.11395`, truth at rank 3); two members had no test errors. `<<TODO: regenerate errors_test.csv for the LightGBM binary run (read with dtype=str; IDs lose trailing zeros otherwise) and update this paragraph>>`.

### 7.7 Limitations of the evaluation

- **One model per member.** Each member trained on the labels of their own range (the split is group-wide, the training is not pooled); group figures are weighted means of four runs, not a shared model.
- **Tiny test sets.** 312 queries, 117 of them manual from four publications. Differences of a few hundredths, and the ordering of the nine models, are noise.
- **Easy candidate pool.** Candidates are references with arXiv IDs only; most are cited with near-verbatim titles, so a title heuristic is already strong. An extended pool with non-arXiv references or masked IDs would be a harder, more informative benchmark; it was not run.
- **Label bias.** Automatic labels and features share ID/title signals; automatic test scores must not be read as independent accuracy.
- **Missing data.** 3.5% of BibTeX entries have no title and 3.9% no authors; 12.8% of publications have no arXiv-keyed reference; 74 publications with key conflicts and 4 with `timeout`/`no_root` versions were excluded from the matching pool.
- **Scope.** The task covers 2,020 of the 20,000 publications.

## 8. Published dataset (Hugging Face)

Each member publishes one dataset for their own ID range: six tables as sharded Parquet with an explicit, flat schema, plus a dataset card (`README.md` with YAML `configs`, no loading script).

```text
<dataset-repo>/
├── README.md                # dataset card: schema, statistics, provenance, limitations
└── data/{papers,references,elements,hierarchy,bibtex,predictions}/*.parquet
```

| Table | Source | Key columns |
|---|---|---|
| `papers` | M1 | arxiv_id, title, authors (list), submission_date, revised_dates (list), venue |
| `references` | M1 (arXiv-keyed only) | arxiv_id, ref_arxiv_id, ref_title, ref_authors (list), ref_submission_date, ref_s2_id |
| `elements` | M2 | element_id, arxiv_id, kind, content |
| `hierarchy` | M2 | arxiv_id, version, element_id, parent_id |
| `bibtex` | M2 | arxiv_id, citation_key, entry_type, title, authors (list), year, doi, journal, url |
| `predictions` | M3 | arxiv_id, partition, citation_key, groundtruth_arxiv_id (nullable), cand_1 … cand_5 (nullable) |

`elements`, `hierarchy` and `bibtex` are filtered by `arxiv_id` range from the group-wide M2 export (do not rerun M2 per range and do not copy original shards, which mix ranges). `predictions` contains all BibTeX entries of the publications used for train, validation and test in that range; unlabelled entries have a null ground truth and are excluded from MRR@5. Checks before upload: four ranges add up to 9,913,475 / 13,309,173 / 904,091 rows of the three M2 tables; min and max `arxiv_id` stay inside the range; all 5,000 IDs appear in `papers`; predictions candidates and ground truths belong to the same publication's references; no duplicated `(arxiv_id, citation_key)`; no publication in two partitions; no duplicated candidate inside a row. The final model of the published `predictions` is the LightGBM binary classifier.

## 9. Code quality, tests and performance

```bash
python -m pip check
python -m unittest discover -s tests -v
python -m unittest discover -s tests -p 'test_m3*.py' -v     # M3 only
```

Tests use small fixtures built in temporary directories and do not download the corpus. M2 notebook cells are executed with cloning, installation and Drive disabled, checking JSON, typed Parquet schemas, audits, conflicts, resume, figures and ZIP output; M1 tests mock the crawler; M3 tests cover labelling matchers, indexing 20,000 synthetic papers, MAKE/COLLECT and train/predict on small inputs. These are integration and regression checks: full crawling, Drive access and real manual labelling need the group's data.

**Performance engineering.** M1 uses incremental backup, a single stoppable thread and argument-list subprocesses so failures propagate. M2 keeps multiprocessing, per-version timeout, resume and concurrent inventory reads. M3 filters each publication with Arrow before generating its cross product and writes feature shards instead of holding the corpus-wide matrix in RAM. On 1 December 2026 (Python 3.13), the vectorised `compute_query_ranks` took 0.0900 s instead of 2.5449 s (median of three runs, 20,000 synthetic queries with five candidates, truth at rank 3), about 28 times faster, with identical results; this does not describe notebook runtime or model performance. Training still loads all selected features into RAM.

**Seeds and provenance.** Selection seed `m3-2026` (SHA-256 ranking, independent of library versions), model seed 42, `candidates.csv` SHA-256 `182ace6b68d05ccdef6b340de6c8c820bd59b12636634c2d51c44257dc9d6517`, parser commit `29a14fd`.

## 10. Labelling tools (reference)

All tools are standard-library Python plus PyArrow; none uses an LLM, embeddings or a network call. They read M1 `references` and M2 `bibtex` (not `elements` or `hierarchy`) through a paper-indexed SQLite cache and never modify `selection.csv`.

```bash
mkdir -p work_m3
python src/matcher/label_tool.py --selection src/matcher/selection/selection.csv --owner <MSSV> \
  --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet \
  --cache work_m3/index.sqlite --output work_m3/labels_manual.csv
python src/matcher/label_auto.py  --selection src/matcher/selection/selection.csv --owner <MSSV> \
  --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet \
  --cache work_m3/index.sqlite --output work_m3/labels_auto.csv
python src/matcher/check_labels.py --selection src/matcher/selection/selection.csv --owner <MSSV> \
  --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet \
  --cache work_m3/index.sqlite --manual work_m3/labels_manual.csv --auto work_m3/labels_auto.csv --output work_m3/labels.csv
```

Normalise and merge labels programmatically with:

```python
from src.matcher.workflow import normalize_labels, export_features
normalize_labels(["work_m3/labels_manual.csv", "work_m3/labels_auto.csv"], "work_m3/labels.csv")
export_features("work_m2/full/exports/EXPORT_ID/tables/bibtex",
                "work/tables/references.parquet", "src/matcher/selection/selection.csv", "work_m3/features")
```

`normalize_labels` converts `ref_arxiv_id/source` to `groundtruth_arxiv_id/label_source`, drops empty labels and rejects conflicting labels for one `(arxiv_id, citation_key)`. `export_features` needs a fresh directory and publishes only after completion.

**Manual labelling.** Browse each reference with 5 to 10 suggestions (`--top`). Choose a suggestion number, comma-separated numbers or `key:CITATION_KEY`; `clear:KEY` removes a wrong label, `all` lists all entries, `skip` skips a reference, `quit` saves and exits. An entry matches at most one reference (several entries may match one reference); reassigning requires typing `REASSIGN`. Every choice is saved atomically; rerun the command to review. Decide by title first, then authors (especially the first), identifiers (arXiv ID, DOI, venue) and year (a reference dated after the citing paper is rejected); never copy `best_suggestion` without verification. Keep legacy IDs (`hep-th/9901001`) exactly as written and set ID columns to plain text in spreadsheets. Verify at least 20 pairs per paper and 100 per member; if a paper falls short, replace it with a reserve of the same owner and tier:

```bash
python src/matcher/selection/split.py --out-dir m3_selection_v3 --replace <insufficient_paper> <reserve_paper>
```

Do not regenerate the finalised selection otherwise: it invalidates existing labels. Papers used for manual labels must never enter automatic labelling.

**Matcher validation.** `check_labels.py` validates owner paper counts, duplicate or missing keys, references outside the paper, papers outside the selection and manual quotas, then reruns the matcher on manual papers and writes `.report.json`, `.metrics.csv` and `.matcher.csv`. Precision, recall, coverage and accuracy are computed on manually matched entries only (unlabelled entries are not negatives); accuracy equals recall in this matching-only design. These diagnostics are not MRR@5 and must not be fed into training data.

## 11. Troubleshooting and known limitations

| Symptom | Fix |
|---|---|
| `FileNotFoundError ... 'corpus'` | Pass `--corpus-dir <path>` or run the M1 smoke test first |
| `ModuleNotFoundError: pyarrow` / `psutil` / `lightgbm` | Activate the venv, then `pip install -r src/requirements.txt` |
| IDs like `2605.0234` in a table or CSV | Read with `dtype={"arxiv_id": str}` (also `errors_test.csv`) |
| `n_references` huge (thousands) | Shared `.bib` library; keep `--bib-scope cited` |
| `status = no_root` / `timeout` | Inspect the version folder; raise `--timeout` on Linux/Colab (no effect on Windows) |
| Many `HTTP 429/403` in M1 | Wait 10 to 15 min and rerun the same command; never lower the 3 s delay; check the User-Agent; add `S2_API_KEY` for Semantic Scholar |
| `refs_status = not_found` | Paper not indexed by Semantic Scholar (expected for some) |
| Predictions look like ensemble output | You passed `--ensemble-config`, or the model path is not `lgbm_binary.txt`; rerun the check in `M3_predict_lgbm_binary.ipynb` |
| Test MRR of predictions differs from `train_metrics.json` | The model directory was trained on another member's labels; train with the owner's `labels.csv` or pool labels first |
| `export ... not recognized` (PowerShell) | Use `$env:NAME = "..."`; use `py -3` if `python` is not found |
| Run interrupted | Rerun the same command; both M1 and M2 resume |

Known limitations of the parser and crawler: the per-version timeout uses `SIGALRM` (not on Windows); a worker killed for memory can stall `multiprocessing.Pool` (interrupt and rerun); comment handling is textual (`verbatim`, `\iffalse` regions are not special-cased) and includes generated by macros are not followed; `.bbl` files are not part of the corpus; arXiv serves about 97% of papers with source, the rest are PDF-only. Reported timing, RAM and size numbers belong to the reports and metrics files, not to this file.

## 12. Team

| Student ID | Name | arXiv ID range | Main M3 responsibility |
|---|---|---|---|
| 24127192 | Duong Huynh Minh Khoi | `2606.00734` – `2606.05733` | Labelling tools, automatic matcher, matcher accuracy |
| 24127262 | Do Thanh Vinh | `2605.02338` – `2605.07337` | Dataset build and validation, upload, README, poster |
| 24127465 | Ta Mai Nhu Ngoc | `2602.09870` – `2602.14869` | Cleaning, pairs, features, analysis figures |
| 24127534 | Truong Quang Tao | `2512.18231` – `2512.23230` | Training, evaluation, prediction |
