# HCMUS — arXiv: thu thập, phân tích LaTeX và reference matching

Đồ án Nhập môn Khoa học dữ liệu, **nhóm 2**, gồm ba milestone liên tiếp.
README này là tài liệu duy nhất của repo; notebook chứa cả giải thích lẫn các bước thực thi.
Python **3.10+**, chạy CPU trên macOS, Linux, Windows hoặc Google Colab.

| Milestone | Notebook | Input → Output |
|---|---|---|
| M1 — Crawling | [milestone1.ipynb](notebook/milestone1.ipynb) | ID arXiv → mọi version LaTeX/BibTeX, papers/references Parquet, logs/metrics |
| M2 — Hierarchical parsing | [milestone2.ipynb](notebook/milestone2.ipynb) | Corpus M1 → JSON cây, elements/hierarchy/bibtex Parquet, audit, biểu đồ |
| M3 — Reference matching | [milestone3.ipynb](notebook/milestone3.ipynb) | M1 references + M2 bibtex → nhãn, features, baselines/LambdaRank, MRR@5 và error analysis |

## Cấu trúc và quy ước

```text
hcmus-project-arxiv/
├── README.md                 # hướng dẫn và toàn bộ tài liệu milestone
├── requirements.txt          # nguồn dependencies duy nhất
├── modules/                  # Python package; imports dùng modules.*
│   ├── main.py, crawler_*.py  # crawler M1 dùng trong notebook
│   ├── source_download.py, publication_discovery.py, reference_metadata.py
│   ├── run_crawl.py           # staged crawler CLI bổ sung
│   ├── common/, discovery/, download/, references/
│   ├── pipeline.py, gather.py, hier_parser.py, assemble.py, refs.py
│   ├── tools/                # runner/audit/export M2, split M3
│   ├── labeling/             # tạo sheet và manual matching
│   ├── m3/                   # labelling, quality, workflow giới hạn RAM
│   ├── pairs.py, features.py, train.py, predict.py, evaluate.py
│   └── group_ids.txt         # bốn khoảng ID được giao
├── notebook/
│   ├── milestone1.ipynb
│   ├── milestone2.ipynb
│   └── milestone3.ipynb
└── tests/                    # unittest, fixtures tạo trong thư mục tạm
```

Dữ liệu phát sinh được tách khỏi mã: `corpus/`, `work/`, `work_m2/`, `parsed/`,
`work_m3/`, `labels/`, logs, SQLite, Parquet không commit. Giữ nguyên dữ liệu gốc;
không chạy nhiều runtime cùng ghi một output directory. CLI chính dùng `python -m modules.…`
từ thư mục gốc để imports và multiprocessing nhất quán trên các hệ điều hành.
Các module crawler cũ và staged crawler vẫn được giữ để không mất chức năng.

## Cài đặt một lần và mở notebook

```bash
git clone https://github.com/VincesPowder/hcmus-project-arxiv.git
cd hcmus-project-arxiv
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m ipykernel install --user --name arxiv-project --display-name "arXiv project"
python -m jupyterlab notebook/
```

Windows: dùng `python` thay `python3`, kích hoạt bằng `.venv\Scripts\Activate.ps1`.
Chọn kernel **arXiv project** trong Jupyter, chạy cell theo thứ tự. Mỗi notebook tự tìm
repo từ thư mục gốc hoặc `notebook/`. Không cần tự chỉnh `sys.path` hay copy module.
LightGBM cần OpenMP: nếu macOS báo thiếu `libomp.dylib`, cài `brew install libomp` rồi mở lại kernel.
`requirements.txt` bao gồm M1–M3, Jupyter và công cụ kiểm tra notebook; không có file requirements khác.

Colab: chọn CPU, clone **bản repo chứa thay đổi tái cấu trúc** vào `/content/hcmus-project-arxiv`,
chạy `%cd /content/hcmus-project-arxiv` và `%pip install -r requirements.txt` một lần.
Notebook có hỗ trợ mount Drive. Sau khi thay đổi này được push lên nhánh bạn dùng, có thể mở file
`notebook/milestoneN.ipynb` trực tiếp từ GitHub bằng Colab. Bản thay đổi local chưa có trên GitHub.
`SYNC_REPOSITORY=False` và `INSTALL_DEPENDENCIES=False` mặc định ở M2 để không cập nhật code/cài lại mỗi lượt.
Nếu muốn dùng clone tự động của M2, sửa `REPO_URL`, `BRANCH`, `REPO_DIR` đúng bản đã publish rồi bật sync.

## Chạy lần lượt ba milestone

### M1 — corpus và bảng metadata

Đặt biến môi trường trước khi mở Jupyter (PowerShell dùng `$env:TÊN="giá trị"`):

```bash
export CRAWLER_CONTACT_EMAIL="your-email@example.com"
export CRAWLER_USER_AGENT="HCMUS-arXiv/1.0 (mailto:your-email@example.com)"
export S2_API_KEY="your-key"
```

Không đưa key vào Git. Colab có thể đọc ba giá trị từ Secrets. Không có S2 key thì
reference crawling chậm hơn. Notebook mặc định `LIMIT=5`, ghi `test_corpus/test_work`;
kiểm tra logs rồi đặt `LIMIT=0` để chạy toàn bộ ID nhóm vào `corpus/work`.
`USE_DRIVE`, `DATA_ROOT`, `BACKUP` là các cấu hình cần chỉnh; backup chỉ phục vụ full run.
Khi ngắt phiên, dùng cùng corpus/work để resume.

```bash
python -m modules.main --ids-file modules/group_ids.txt --limit 5 --corpus-dir test_corpus --work-dir test_work
# Full group:
python -m modules.main --ids-file modules/group_ids.txt --corpus-dir corpus --work-dir work
```

Output gồm `paper.json`, `vN/metadata.json`, `.tex/.bib`, `work/tables/{papers,references}.parquet`,
logs CSV và `metrics.json`. `report_data.zip` chỉ chứa báo cáo nhỏ, không chứa corpus.

### M2 — cây phân cấp, reference union và Parquet

Sửa `CONFIG.CORPUS_DIRS` thành danh sách corpus **đã có từ M1**; `RUN_DIR` là thư mục output mới,
`USE_DRIVE=False` cho local. Chạy thử `LIMIT=5`, sau đó dùng `LIMIT=0` với **RUN_DIR mới** cho full input.
`WORKERS=2`, `TIMEOUT=120`, `SHARD_SIZE=250` là điểm khởi đầu; tăng workers theo RAM và tốc độ I/O.
Không crawl trong M2. Notebook hỗ trợ cả hai layout corpus mô tả bên dưới.

```bash
python -m modules.tools.run_m2_full --corpus-dirs corpus --run-dir work_m2/full --workers 2 --timeout 120
```

Notebook chạy inventory → parse mọi version → audit → xuất Parquet mới → thống kê/biểu đồ → ZIP → verification.
Đầu ra chính: `parsed/*.json`, `audit/*`, `exports/<export-id>/tables/{elements,hierarchy,bibtex}/*.parquet`,
`latest_result.json`, `work/parse_metrics.json`, `pipeline_verification.json`, `reports.zip`.
JSON hoàn tất được tái sử dụng khi resume. Đổi code parser, input, timeout hoặc bib scope cần output mới.
`partial` vẫn xuất được dữ liệu tốt; `checks=passed` chỉ xác nhận coverage/schema, không khẳng định
reference đã sạch hoặc toàn bộ 20.000 bài đã hoàn tất. Các citation key xung đột giữ đủ ứng viên và provenance.

### M3 — split, gán nhãn, features và mô hình

1. Tạo `selection.csv` từ candidates; chia theo **publication** để tránh leakage.
2. Sửa cell cấu hình M3: `MSSV`, `PAPERS`, `BIBTEX_DIR` (export M2), `REFERENCES_PARQUET` (M1),
   `SELECTION_CSV`, `OUTPUT_DIR`, `FILLED_DIR`. Các đường dẫn Drive sẵn có là ví dụ cần thay theo dữ liệu thật.
3. Chạy MAKE → kiểm tra CSV → chuẩn bị filled → MANUAL MATCHING → CHECK & COLLECT.
   `1`–`5` chọn gợi ý, `m` nhập ID, `n` xác nhận none, `s` bỏ qua, `q` lưu paper hiện tại.
   Cần ít nhất 5 paper × 20 nhãn = 100 nhãn/người. Không ghi đè file filled đã có.
4. Sinh nhãn auto bằng `modules.label_auto`, kiểm tra bằng `modules.check_labels` (chi tiết labelling bên dưới).
   Manual và auto là hai nhóm riêng; kiểm tra chất lượng matcher trên manual, không lấy auto làm ground truth độc lập.
5. Gộp labels tất cả người, chuyển schema bằng hàm bên dưới. Chỉ bật `RUN_MODELLING=True` khi có đủ dữ liệu.
   Phần cuối notebook sinh features theo từng publication rồi chạy train, baselines, ablation và đánh giá.

```bash
python -m modules.tools.split --candidates modules/tools/candidates.csv --out-dir work_m3/selection
python -m modules.label_auto --help
python -m modules.check_labels --help
```

Chuẩn hóa schema labels cho mô hình (cell Python hoặc script từ repo root):

```python
from modules.m3.workflow import normalize_labels, export_features
normalize_labels(["labels/labels_manual_24127192.csv", "labels/labels_auto.csv"], "work_m3/labels.csv")
export_features("work_m2/full/exports/EXPORT_ID/tables/bibtex",
                "work/tables/references.parquet", "work_m3/selection/selection.csv", "work_m3/features")
```

Hàm chuyển `ref_arxiv_id/source` → `groundtruth_arxiv_id/label_source`, giữ `none`, bỏ nhãn rỗng,
phát hiện nhãn mâu thuẫn trên cùng `(arxiv_id,citation_key)`. `export_features` yêu cầu thư mục mới,
chỉ xuất toàn bộ dataset khi hoàn tất, không trộn shard cũ. Không biến none thành candidate;
MRR chỉ tính query có ground truth arXiv hợp lệ theo protocol hiện tại.

```bash
python -m modules.train --features work_m3/features --labels work_m3/labels.csv --selection work_m3/selection/selection.csv --out-dir work_m3/models
python -m modules.predict --features work_m3/features --labels work_m3/labels.csv --selection work_m3/selection/selection.csv --out-dir work_m3/predictions
python -m modules.evaluate --help
```

Mô hình so sánh heuristic, Logistic Regression và LightGBM LambdaRank, early stopping trên validation;
giữ test để đánh giá. Có feature importance, ablation theo nhóm feature, top-5 candidates và errors_test.
Không suy diễn số liệu mô hình khi chưa chạy trên dữ liệu thật.

## Hiệu năng và tái lập kết quả

- M1: backup tăng dần chỉ copy file đổi, một thread có thể dừng được; dùng list arguments thay shell pipeline,
  lỗi crawler được truyền về notebook. Không cài lại package mỗi lượt, không che exit code bằng `tee`.
- M2: giữ multiprocessing/timeout/resume và đọc inventory đồng thời sẵn có; preview CSV chỉ đọc 10 dòng,
  preview Parquet bằng Arrow `head`, không tải cả bảng chỉ để hiển thị vài dòng.
- M3: Arrow lọc từng publication trước khi tạo cross product; ghi feature theo shard, tránh giữ toàn bộ
  ma trận corpus trong RAM. MRR vector hóa so khớp năm candidate, giữ nguyên thứ hạng khi candidate trùng.
  Training vẫn nạp toàn bộ feature đã chọn vào RAM; giảm số publication nếu môi trường không đủ RAM.
- Ghi commit, Python/dependency versions (`python -m pip freeze`), cấu hình, fingerprint input,
  workers, thời gian, peak RSS và fresh/resume. Chỉ so sánh benchmark trên cùng dữ liệu và runtime;
  chưa có benchmark full corpus cho bản tái cấu trúc này.

## Kiểm tra

```bash
python -m pip check
python -m unittest discover -s tests -v
```

Tests có fixture nhỏ, không tải 20.000 bài. M2 được thực thi từng code cell với clone/install/Drive tắt,
kiểm tra JSON, Parquet typed schema, audit, conflict, resume, biểu đồ và ZIP.
M1 dùng mock crawler ở kiểm thử offline; M3 dùng dữ liệu nhỏ cho MAKE/COLLECT và luồng train/predict.
Đây là kiểm chứng tích hợp và hồi quy; full crawl, tài khoản Drive và gán nhãn thật cần môi trường/dữ liệu của nhóm.

### Phép đo cục bộ cho bước tính MRR

Ngày 01/12/2026, Python 3.13, môi trường venv cài từ requirements.txt: so sánh
`compute_query_ranks` gốc với bản vector hóa trên 20.000 query tổng hợp, mỗi query có năm candidate
và ground truth ở vị trí thứ ba. Trung vị ba lượt: **2,5449 giây → 0,0900 giây** (khoảng 28 lần).
Hai DataFrame kết quả đã được đối chiếu tương đương, không tính khác biệt dtype của rank.
Phép đo này chỉ áp dụng cho hàm tính rank trên dữ liệu tổng hợp, không đại diện thời gian toàn notebook
hay kết quả mô hình trên corpus thật. Toàn bộ hàm/lớp Python từ repo gốc vẫn được giữ sau di chuyển.

## Tài liệu kỹ thuật và bàn giao đầy đủ

Các phần tiếp theo hợp nhất nội dung của README M1/M2, hướng dẫn nhóm M3, labelling và manual labelling
đã có trong repo. Các số liệu, phân công, đường dẫn Drive và mốc thời gian là **ghi nhận của nhóm ở phiên bản gốc**,
không phải kết quả đo lại sau tái cấu trúc. Ưu tiên hướng dẫn chạy ở trên khi gặp lệnh môi trường cũ.
Repo checkout này không chứa `book/` hay `reports/`; không thể build Jupyter Book hoặc kiểm tra báo cáo
được đề cập trong tài liệu gốc. Nội dung báo cáo hiện có được giữ ngay trong README này.


---

## Nội dung hợp nhất: README.md

### arXiv project — Milestone 1 (crawling) and Milestone 2 (hierarchical parsing)

This repository holds the source code of the group project. It is cumulative: each milestone adds
modules to `modules/` without removing the previous ones.

| Milestone | Entry point | What it does |
|---|---|---|
| 1 — Crawling | `modules/main.py` | Discovers the assigned arXiv papers, downloads the `.tex`/`.bib` files of **every version**, crawls reference metadata from Semantic Scholar, builds the `papers` and `references` tables. |
| 2 — Parsing | `modules/pipeline.py` | Turns the crawled LaTeX into a hierarchical tree per version, cleans and normalizes it, converts references to BibTeX, deduplicates across versions, and produces the `elements`, `hierarchy` and `bibtex` tables. |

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

#### Báo cáo Jupyter Book ở phiên bản gốc

Tài liệu gốc mô tả Jupyter Book M1/M2 và report_metrics.py nhưng các file này không có trong checkout.
Các biến M2_PARSED_DIRS và M2_METRICS_FILES từng dùng để đọc output/metrics có sẵn, không parse corpus.
Báo cáo công khai được nhóm ghi nhận: https://denver1106.github.io/hcmus-project-arxiv/.
Không dùng lệnh build book trong repo này.

---

#### Run the full Milestone 2 notebook on Colab

Metadata inventory uses at most eight concurrent readers to reduce small-file
latency on Drive. The notebook streams child-process logs into cell output, so
parse progress and failures remain visible while the full run is in progress.
`WORKERS` is honored even above the CPU count, allowing overlap of Drive reads.
Start with 2; increase within the runtime's RAM limit when input is I/O bound.

[Open the notebook from main](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/main/notebook/milestone2.ipynb).

Choose **CPU**, edit `CORPUS_DIRS` and `RUN_DIR` in the configuration cell, then **Run all**.
`LIMIT=0` processes the complete supplied input. Several corpus directories are supported;
each must directly contain publication folders in either the standard M1 layout or
`paper_metadata.json + sources/vN/manifest.json` layout.

The notebook clones this branch, installs only M2 dependencies, mounts Drive if enabled,
parses every declared version, applies version-specific reference aliases, audits results,
exports fresh Parquet shards and displays actual coverage/quality/performance.
It never crawls or downloads the corpus.

The final notebook cell writes `pipeline_verification.json` and checks selected-input
coverage, schema and the previously failing publications present in that input. It raises
if those checks fail, after preserving exported files. Passing these checks does not clear
reference/source quality flags or turn a `partial` result into full M2 completion.
The verified 5,000-paper Colab run (`reports/m2_colab_full_2606_20261120.md`, tài liệu gốc)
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
pip install -r requirements.txt
python modules/tools/run_m2_full.py --corpus-dirs /path/to/corpus1 /path/to/corpus2 --run-dir /path/to/new-output --workers 2 --timeout 120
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

Xem cây thư mục hợp nhất ở đầu README. Các entry point M1/M2 được giữ trong modules/.

#### 2. Setup

**Windows (PowerShell)**
```powershell
cd <repo>
python -m venv .venv
.\.venv\Scripts\Activate.ps1        # if blocked: Set-ExecutionPolicy -Scope Process Bypass
pip install -r requirements.txt
```
**macOS / Linux**
```bash
cd <repo>
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```
**Google Colab:** `!pip install -q -r requirements.txt` (see [section 5](#5-running-on-google-colab)).

`requirements.txt` must contain at least:
```
arxiv>=4.0.0
requests>=2.31
pandas>=2.0
pyarrow>=14.0
psutil>=5.9
```
(`pyarrow` is required by Milestone 2 to write the Parquet tables.)

All commands below are run **from the repository root** with `python modules/<script>.py`.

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
in a notebook cell *before* running `!python modules/main.py` (the child process cannot read Secrets itself);
the run log must say `Semantic Scholar key: True`. In PowerShell the `$` before `env:` is mandatory and
`export` does not exist. Never commit or share the key. Stop manually at any time with `Ctrl+C`
(progress is saved; rerun to resume).

##### 3.2 Run

```bash
### smoke test: first 3 ids only (~1-2 min), separate folders
python modules/main.py --range 2605.02338 2605.07337 --limit 3 --corpus-dir test_corpus --work-dir test_work

### full run
python modules/main.py --range 2605.02338 2605.07337
### or: python modules/main.py --ids-file ids.txt     (one arXiv id per line)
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
python modules/pipeline.py --corpus-dir test_corpus --out-dir test_parsed --work-dir test_work_m2 --limit 5 --force --workers 1

### full run (resumable)
python modules/pipeline.py --corpus-dir corpus --out-dir parsed --work-dir work_m2 --workers 2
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
!pip install -q -r requirements.txt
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
!python modules/pipeline.py --corpus-dir /content/corpus --out-dir /content/parsed --work-dir /content/work_m2 --limit 5 --force --workers 2
!python modules/pipeline.py --corpus-dir /content/corpus --out-dir /content/parsed --work-dir /content/work_m2 --workers 2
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

Independent peak-RAM check on Linux/Colab: `/usr/bin/time -v python modules/pipeline.py ...`
("Maximum resident set size"). On Windows rely on `parse_metrics.json`.
For a clean benchmark: empty `parsed/` and the work folder, Colab CPU runtime, no `--limit`. A resumed
run only measures the part that was re-executed.

#### 8. Troubleshooting

| Symptom | Fix |
|---|---|
| `FileNotFoundError ... 'corpus'` (WinError 3) | The corpus folder does not exist relative to where you run: pass `--corpus-dir <path>` or run the Milestone 1 smoke test first |
| `ModuleNotFoundError: pyarrow` / `psutil` | Activate the venv, then `pip install -r requirements.txt` |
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

## Nội dung hợp nhất: HUONG_DAN_NHOM_M3.md

### Hướng dẫn nhóm — Milestone 3 (Reference Matching)

Tài liệu này giải thích M3 đang ở đâu, dữ liệu nằm ở đâu, mỗi người làm gì, và các file trao đổi giữa các bước.
Những chỗ ghi **(đề xuất)** là gợi ý của người soạn, nhóm cần thống nhất; những chỗ còn lại lấy từ đề bài, bảng phân công hoặc kết quả đã chạy.

---

#### 1. Tình trạng hiện tại

| Hạng mục | Trạng thái |
|---|---|
| M1 (crawl) | Xong, dữ liệu thô nằm trên Drive dùng chung `arXiv-metadata-hcmus/` |
| M2 (parse) | Xong cho cả 20.000 bài (chạy chung một lượt), 0 publication thất bại |
| Chọn bài M3 (`split.py`) | Xong, đã chốt phiên bản **v3** |
| Công cụ gán nhãn, matcher tự động | Đã triển khai `label_tool.py`, `label_auto.py`; đã kiểm thử dữ liệu giả, chưa chạy dữ liệu Drive thật |
| Gán nhãn thủ công | Chưa bắt đầu |
| Đặc trưng, mô hình, `predictions` | Chưa bắt đầu |
| Dataset Hugging Face, poster | Chưa bắt đầu |

##### Số liệu M2 cần nhớ (lượt chạy `m2_full_v5`)

- 20.000 publication, 29.085 version: 27.487 `parsed`, 1.593 `empty` (chỉ có PDF), 4 `no_root`, 1 `timeout`.
- Bảng M2: `elements` 9.913.475 dòng, `hierarchy` 13.309.173 dòng, `bibtex` 904.091 dòng.
- Bảng M1 `references` (chỉ giữ reference có arXiv ID): 372.085 dòng, thuộc 17.441 bài. Khoảng 2.559 bài không có reference nào nên không dùng được cho M3.
- 74 bài có citation key mâu thuẫn trong cùng một version: key trong `bibtex` của các bài này là key tổng hợp (dạng `...__candidate`). Các bài này **đã bị loại khỏi mọi pool chọn**.
- Phiên bản parser: commit `29a14fd`, `parser_sha256` bắt đầu `3b3abaed…` (lấy đủ chuỗi trong `parse_metrics.json`). **Không dùng** các bảng M2 cũ ở `arxiv_m2_outputs/range_*/m2_*` (commit `1b7f421`, thiếu 74 bài).

---

#### 2. Dữ liệu nằm ở đâu

Các đường dẫn dưới đây là trên **Drive của người đã chạy M2**. Người đó cần chia sẻ thư mục cho cả nhóm (quyền xem) và mỗi người thêm shortcut vào Drive của mình.

| Dữ liệu | Đường dẫn |
|---|---|
| Parquet M2 (3 bảng, gộp 4 range) | `IntroDS/milestone2_outputs/m2_full_v5/exports/20261120-203957-9b2330/tables/{elements,hierarchy,bibtex}/` |
| Kiểm tra chất lượng M2 | `m2_full_v5/audit/` (`coverage.csv`, `reference_conflicts.jsonl`, ...) |
| JSON từng bài (đầy đủ thông tin chẩn đoán) | `m2_full_v5/parsed/<arxiv-id>.json` (tên dùng dấu gạch ngang) |
| Bảng M1 `papers`, `references` theo từng range | `arxiv_m2_outputs/range_<TAG>/m1_tables/` hoặc `arXiv-metadata-hcmus/<range>/work/tables/` |
| Danh sách ứng viên (20.000 bài, kèm cột đếm) | `IntroDS/m3_selection/candidates.csv` |
| **Kết quả chọn bài (dùng chung)** | `m3_selection_v3/selection.csv` và `selection_meta.json` |

Quy tắc dữ liệu:

- Thư mục dùng chung `arXiv-metadata-hcmus/` chỉ được **đọc**, không ghi vào.
- Không đẩy dữ liệu (Parquet, JSON, zip) lên GitHub. Chỉ code và các file nhỏ dạng danh sách ID.
- `arxiv_id` dùng dấu chấm trong bảng (`2602.09870`), nhưng tên thư mục/tên file JSON dùng dấu gạch ngang (`2602-09870`).

##### ID range từng người

| MSSV | Họ tên | ID range |
|---|---|---|
| 24127192 | Dương Minh Huỳnh Khôi | `2606.00734` – `2606.05733` |
| 24127262 | Đỗ Thành Vinh | `2605.02338` – `2605.07337` |
| 24127465 | Tạ Mai Như Ngọc | `2602.09870` – `2602.14869` |
| 24127534 | Trương Quang Tạo | `2512.18231` – `2512.23230` |

---

#### 3. Yêu cầu của đề (tóm tắt)

- Mỗi người gán nhãn thủ công **5 bài trong ID range của mình**, mỗi bài **≥ 20 cặp** (entry bibtex ↔ reference arXiv) khớp, mỗi người **≥ 100 cặp**.
- Gán nhãn tự động cho **≥ 10%** số bài còn lại (khoảng 500 bài mỗi người), không trùng bài thủ công.
- Chia tập (gộp cả nhóm): **Test** 4 thủ công + 4 tự động, **Valid** 4 + 4, **Train** phần còn lại.
- Không gian ứng viên của mỗi bài: ma trận `m × n` (m = số entry bibtex, n = số reference có arXiv ID của **cùng bài đó**).
- Mô hình trả về top 5 ứng viên (`cand_1` … `cand_5`). Đúng reference nằm ngoài top 5 thì điểm entry đó bằng 0.
- Đánh giá bằng **MRR@5** trên các cặp có nhãn của tập test. Entry không có reference thì không tính.
- Nộp: **mỗi người tự upload một Hugging Face Dataset cho ID range của mình** (sharded Parquet, 6 bảng, có dataset card), dán link công khai vào bài nộp. Code nằm trên 1 repo GitHub chung; poster là 1 file `.pptx` A2 dọc.

Nguồn: các file "Yêu cầu đồ án", "Phân công công việc và quy tắc chọn bộ dataset cho Milestone 3", "Yêu cầu, quy tắc nộp Milestone 3".

---

#### 4. Kết quả chọn bài (`split.py`, phiên bản v3)

`split.py` được chạy **một lần cho cả nhóm**. Không ai chạy lại. Nếu chạy lại thì danh sách bài thay đổi và nhãn đã gán mất ý nghĩa.

##### Thông số đã chốt (ghi vào báo cáo)

| Mục | Giá trị |
|---|---|
| Lệnh | `python split.py --candidates candidates.csv --out-dir m3_selection_v3 --hard-ratio 0.7 --manual-max-bib 150 --manual-max-refs 250` |
| Seed | `m3-2026` (xếp hạng bằng SHA-256, không phụ thuộc phiên bản thư viện) |
| SHA-256 của `candidates.csv` | `182ace6b68d05ccdef6b340de6c8c820bd59b12636634c2d51c44257dc9d6517` |
| Mỗi người | 5 bài thủ công + 4 dự phòng + 500 bài tự động |

##### Cách đọc `selection.csv`

| Cột | Ý nghĩa |
|---|---|
| `arxiv_id`, `owner` | Bài và MSSV chủ range |
| `kind` | `manual` (đang dùng), `manual_reserve` (dự phòng), `manual_dropped` (đã thay), `auto` |
| `partition` | `train`, `valid`, `test`, `reserve` hoặc `dropped` |
| `slot` | Ô vai trò của bài thủ công (`test`, `valid`, `train1`…); bài dự phòng thế chỗ thừa hưởng đúng ô này |
| `tier` | Độ khó: `thap` (khó), `vua` (vừa), `cao` (dễ) |
| `n_bib`, `n_refs`, `n_any_hit`, `ratio` | Số entry bibtex, số reference arXiv, số cặp ước lượng, và `n_any_hit / n_refs` |

Lọc phần của mình:

```python
import pandas as pd
sel = pd.read_csv("selection.csv", dtype=str)
mine = sel[(sel.owner == "24127465") & (sel.kind == "manual")]    # 5 bài thủ công
auto = sel[(sel.owner == "24127465") & (sel.kind == "auto")]      # 500 bài tự động
```

##### Độ khó nghĩa là gì

`ratio` là tỷ lệ reference mà regex ID / tiêu đề trùng hệt bắt được. Bài có `ratio` thấp là bài mà nhiều entry **không** chứa arXiv ID, nên mô hình phải dựa vào tác giả, năm, độ tương tự tiêu đề. Test thủ công lấy từ tầng khó (`ratio` 0,54 – 0,68). Đây là mức khó vừa phải, không cực đoan: gần như mọi bài trong tập có `ratio` rất cao, vì reference của Semantic Scholar vốn là những bài có arXiv ID.

##### Bài thủ công của từng người

`n_any_hit` là **ước lượng cận dưới** số cặp khớp (chỉ đếm entry có ID hoặc tiêu đề trùng hệt), chưa phải nhãn.

**24127192 (2606)** — tổng ước lượng 131

| Ô | Bài | Tầng | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2606.02285` | khó | 73 | 39 | 24 |
| valid | `2606.04955` | vừa | 29 | 24 | 20 |
| train1 | `2606.01753` | dễ | 44 | 25 | 25 |
| train2 | `2606.04575` | vừa | 55 | 51 | 42 |
| train3 | `2606.04623` | khó | 42 | 30 | 20 |
| Dự phòng | `2606.05537` (khó, 20), `2606.02689` (khó, 36), `2606.03024` (vừa, 21), `2606.04295` (dễ, 40) | | | | |

**24127262 (2605)** — tổng ước lượng 193

| Ô | Bài | Tầng | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2605.06550` | khó | 64 | 44 | 30 |
| valid | `2605.03025` | vừa | 66 | 65 | 50 |
| train1 | `2605.06342` | dễ | 43 | 35 | 35 |
| train2 | `2605.02890` | vừa | 86 | 66 | 53 |
| train3 | `2605.04281` | khó | 123 | 39 | 25 |
| Dự phòng | `2605.04816` (khó, **19**), `2605.03635` (khó, 28), `2605.02404` (vừa, 25), `2605.06200` (dễ, 23) | | | | |

**24127465 (2602)** — tổng ước lượng 133

| Ô | Bài | Tầng | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2602.11395` | khó | 27 | 37 | 20 |
| valid | `2602.12886` | vừa | 37 | 25 | 21 |
| train1 | `2602.11055` | dễ | 63 | 23 | 23 |
| train2 | `2602.10677` | vừa | 37 | 26 | 21 |
| train3 | `2602.11244` | khó | 55 | 77 | 48 |
| Dự phòng | `2602.11694` (khó, **13**), `2602.14763` (khó, 21), `2602.10645` (vừa, 44), `2602.14214` (dễ, 25) | | | | |

**24127534 (2512)** — tổng ước lượng 147

| Ô | Bài | Tầng | n_bib | n_refs | n_any_hit |
|---|---|---|---|---|---|
| test | `2512.19910` | khó | 120 | 31 | **17** |
| valid | `2512.21432` | vừa | 53 | 44 | 37 |
| train1 | `2512.22854` | dễ | 47 | 45 | 45 |
| train2 | `2512.21582` | vừa | 49 | 33 | 28 |
| train3 | `2512.19906` | khó | 62 | 30 | 20 |
| Dự phòng | `2512.21255` (khó, 26), `2512.19916` (khó, 23), `2512.19239` (vừa, 39), `2512.19848` (dễ, 26) | | | | |

##### Phân vùng gộp cả nhóm

| | Thủ công | Tự động |
|---|---|---|
| Test | 4 (1 mỗi người, tầng khó) | 4 (1 mỗi người) |
| Valid | 4 (1 mỗi người, tầng vừa) | 4 (1 mỗi người) |
| Train | 12 | 1.992 |

Bài tự động vào test/valid được chọn có `n_any_hit ≥ 20` để MRR@5 có đủ cặp để đo.

---

#### 5. Bàn giao theo người

Thứ tự phụ thuộc:

```
selection.csv (xong)
   |
   +--> label_tool / label_auto (Khôi) --> labels.csv --+
   |                                                    |
   +--> pairs / features (Ngọc) ------------------------+--> train / evaluate (Tạo) --> predictions
   |                                                                                        |
   +--> build_dataset / validate (Vinh) ----------------------------------------------------+--> upload HF
```

| Người | Công việc (theo bảng phân công) | Làm được ngay? | Đầu vào | Đầu ra |
|---|---|---|---|---|
| **Khôi** (24127192) | `label_tool.py`: công cụ duyệt từng reference arXiv, gợi ý 5–10 entry gần nhất, cảnh báo một entry gán hai reference | **Có**, và đây là đường găng vì mọi người phải chờ công cụ này để gán nhãn thủ công | `selection.csv`, `bibtex`, `references` | công cụ + `labels_manual.csv` |
| | `label_auto.py`: matcher bằng regex arXiv ID và so khớp tiêu đề/tác giả/năm, gán nhãn 500 bài mỗi người | **Có** | `selection.csv` (dòng `auto`), `bibtex`, `references` | `labels_auto.csv` |
| | Đo độ chính xác của matcher trên bài thủ công | Chờ nhãn thủ công | `labels_manual.csv`, kết quả matcher | bảng chính xác |
| **Ngọc** (24127465) | `text_clean.py`, `pairs.py`: chuẩn hóa văn bản, tạo bảng cặp (entry, reference) cho từng bài | **Có**, không cần nhãn | `bibtex`, `references` | bảng cặp `m × n` |
| | `features.py`: đặc trưng tiêu đề, tác giả, năm, arXiv ID, đặc trưng tương đối trong nhóm | **Có**, không cần nhãn | bảng cặp | bảng đặc trưng |
| | Biểu đồ phân tích cho poster | Chờ | các bảng trên | hình |
| **Tạo** (24127534) | `evaluate.py`: hàm MRR@5 (viết và kiểm tra trên dữ liệu giả) | **Có** | quy tắc MRR@5 trong mục 3 | hàm + test |
| | `train.py`: baseline và LightGBM xếp hạng, bảng loại bỏ đặc trưng, phân tích lỗi | Chờ bảng đặc trưng và nhãn | đặc trưng, `labels_*.csv`, `selection.csv` | mô hình, báo cáo |
| | `predict.py`: sinh `predictions` | Chờ mô hình | mô hình, `selection.csv` | bảng `predictions` |
| **Vinh** (24127262) | `build_dataset.py`: lọc 5 bảng theo ID range từng người, ghi shard Parquet | **Có** | bảng M2 gộp, bảng M1 | 5 bảng cho mỗi range |
| | `validate_dataset.py`: kiểm tra schema, số dòng, ID | **Có** | các bảng trên | báo cáo kiểm tra |
| | `upload_hf.py`, dataset card, README, poster | Chờ `predictions` | 6 bảng, tài khoản HF | link dataset |

Nếu một người đảm nhận hai vai trò (ví dụ Vinh và Ngọc), người đó vẫn phải gán nhãn tay **5 bài trong mỗi ID range** (tức 10 bài), vì đề yêu cầu mỗi người gán trong ID range của mình. Điều này nên xác nhận lại với giảng viên.

##### Định dạng file trao đổi giữa các bước **(đề xuất)**

Để các module khớp nhau, đề xuất thống nhất:

**`labels.csv`** (gộp thủ công và tự động, mỗi dòng là một entry đã gán)

| Cột | Ý nghĩa |
|---|---|
| `arxiv_id` | Bài chứa entry |
| `citation_key` | Key của entry trong bảng `bibtex` |
| `groundtruth_arxiv_id` | arXiv ID reference đã khớp; không rỗng trong labels. Entry chưa khớp không xuất hiện trong labels |
| `label_source` | `manual` hoặc `auto` |

Các cột `arxiv_id`, `citation_key`, `groundtruth_arxiv_id` trùng với bảng `predictions` của đề, nên có thể nối trực tiếp.

**`pairs`**: mỗi dòng là một cặp (entry, reference) của cùng một bài, khóa `(arxiv_id, citation_key, ref_arxiv_id)`. Đặc trưng nối vào bằng khóa này.

**Bảng `predictions`** (theo đề): `arxiv_id`, `partition` (`train`/`valid`/`test`), `citation_key`, `groundtruth_arxiv_id` (có thể rỗng), `cand_1` … `cand_5` (có thể rỗng). Chỉ chứa các bài thật sự dùng trong train/valid/test. Bài dự phòng chưa được thế chỗ và bài `manual_dropped` **không** đưa vào.

---

#### 6. Quy trình gán nhãn thủ công

1. Mở danh sách 5 bài `manual` của mình trong `selection.csv` (mục 4).
2. **Gán các bài rủi ro trước** để còn kịp thay: những bài có `n_any_hit` ≤ 20 (xem bảng ở mục 4), đặc biệt bài test.
3. Với mỗi bài, duyệt từng reference arXiv và chọn entry bibtex tương ứng. Một entry chỉ khớp với một reference. Nhiều entry cùng trỏ về một reference (do bibliography lặp) vẫn hợp lệ.
4. Nếu bài gán xong **chưa đủ 20 cặp**, thay bằng bài dự phòng cùng người và **cùng tầng** (ưu tiên):

```powershell
python split.py --out-dir m3_selection_v3 --replace <bài_không_đủ> <bài_dự_phòng>
```

Bài dự phòng thừa hưởng đúng `partition` và `slot` của bài bị thay. Mỗi lần thay được ghi vào `selection_log.json`. Cập nhật `selection.csv` mới cho cả nhóm sau mỗi lần thay.

5. Khi đủ, kiểm tra: mỗi bài ≥ 20 cặp, tổng ≥ 100 cặp mỗi người.

Lưu ý rủi ro đã biết:

- `2512.19910` (test, Tạo) chỉ có ước lượng 17 cặp, cần tìm thêm cặp khớp mờ; nếu không đủ thì thay bằng `2512.19916` hoặc `2512.21255`.
- Một số bài sát ngưỡng (đúng 20): `2606.04623`, `2606.04955`, `2602.11395`, `2512.19906`.
- Dự phòng `2605.04816` (ước lượng 19) và `2602.11694` (ước lượng 13) có thể không đủ 20 cặp, nên cân nhắc khi thế chỗ.
- Công gán không đều: Vinh xem khoảng 382 entry (có bài 123 entry), Tạo khoảng 331, Khôi 243, Ngọc 219.

---

#### 7. Mô hình và đánh giá

- Mỗi entry bibtex chỉ được so với các reference của **cùng bài** (ma trận `m × n`).
- Mô hình trả về 5 ứng viên tốt nhất. MRR@5 của một entry là `1/hạng` nếu reference đúng nằm trong top 5, ngược lại bằng 0; entry không có reference đúng thì không tính. MRR@5 là trung bình trên các entry có nhãn của tập test.
- Báo cáo **tách riêng** MRR@5 của test thủ công và test tự động. Lý do: nhãn tự động có thể thiên lệch theo quy tắc matcher. Theo QnA STT 4, matcher tạo nhãn phải tách khỏi model huấn luyện; không mặc nhiên coi test tự động là circular evaluation.
- Test thủ công chỉ có 4 bài (khoảng 120 cặp ước lượng), nên MRR@5 có độ nhiễu lớn. Nên ghi rõ trong báo cáo.
- Độ khó đo bằng `ratio` là độ khó đối với regex, chưa chắc là độ khó đối với mô hình có đặc trưng tiêu đề và tác giả. Kết luận độ khó thật chỉ có sau khi chạy baseline.
- Đề cho phép dùng mô hình ngoài (LLM, pretrained) trong giới hạn Colab CPU, nhưng chấm tách khỏi các phương pháp ML truyền thống.

---

#### 7b. Giới hạn đã biết của dữ liệu

- 31.914 entry thiếu title và 34.909 entry thiếu authors trong bảng `bibtex` (khoảng 3,5% và 3,9%), ảnh hưởng đặc trưng tiêu đề và tác giả.
- 118.168 cặp (bài, version, key) trích dẫn chưa phân giải được.
- 74 bài có key mâu thuẫn đã bị loại; 4 bài có version `timeout`/`no_root` cũng bị loại khỏi pool.
- Các con số này là tỷ lệ trường bị thiếu, không phải độ chính xác của parser.

---

#### 8. Nộp bài

##### Hugging Face dataset (mỗi người một dataset, theo ID range của mình)

Sáu bảng, dạng sharded Parquet, không dùng đối tượng lồng nhau hay JSON blob:

| Bảng | Nguồn | Cách làm |
|---|---|---|
| `papers`, `references` | M1 (`m1_tables/`) | Kiểm tra `arxiv_id` nằm trong range, rồi dùng |
| `elements`, `hierarchy`, `bibtex` | M2 gộp (`m2_full_v5`) | **Lọc theo `arxiv_id` trong range** rồi ghi shard mới |
| `predictions` | Bước mô hình | Chỉ các bài dùng trong train/valid/test của range đó |

**Không chạy lại M2 cho từng range.** Output M2 của mỗi bài không phụ thuộc bài khác, nên lọc từ bản chung là đúng. Không copy shard gốc, vì shard gốc được cắt theo 250 bài, không theo range, nên lẫn bài của nhiều người.

Kiểm tra sau khi lọc:

- Tổng số dòng của 4 range bằng bản chung: `elements` 9.913.475, `hierarchy` 13.309.173, `bibtex` 904.091.
- `arxiv_id` nhỏ nhất và lớn nhất mỗi bảng đúng với range.
- Mỗi range đủ 5.000 `arxiv_id`.

Dataset card (`README.md`) cần ghi: commit M2 `29a14fd` và `parser_sha256`, commit/seed của `split.py`, giới hạn đã biết ở mục 7b, ghi chú về 74 bài có key `...__candidate`.

##### GitHub (1 repo chung)

Chỉ code (`modules/`), `requirements.txt`, `README.md`. Không có dữ liệu. `selection.csv` là danh sách ID nhỏ, nên chia sẻ qua Drive hoặc commit tùy nhóm thống nhất, còn `candidates.csv` thì không đưa lên Git.

##### Poster

1 file `.pptx`, 1 trang, A2 dọc. Nội dung: đặc trưng, kiến trúc mô hình, kết quả MRR@5, số liệu nổi bật của pipeline M2 và M3.

---

#### 9. Checklist

**Việc cần làm ngay (người giữ dữ liệu)**
- [ ] Đổi tên và lưu `selection.csv`, `selection_meta.json` của v3
- [ ] Chia sẻ thư mục Drive (M2 `m2_full_v5`, `m3_selection_v3`, `m1_tables`) cho cả nhóm
- [ ] Gửi tài liệu này cho cả nhóm, xác nhận trạng thái `label_tool.py` với Khôi

**Dữ liệu và code**
- [ ] `candidates.csv` và `selection.csv` khớp `candidates_sha256` trong `selection_meta.json`
- [ ] Mọi người dùng cùng bản M2 `m2_full_v5` (commit `29a14fd`)
- [ ] Không ai chạy lại `split.py` sau khi đã chia sẻ

**Gán nhãn**
- [ ] Mỗi bài thủ công đạt ≥ 20 cặp, mỗi người ≥ 100 cặp
- [ ] Bài không đạt đã được thay bằng dự phòng, `selection_log.json` đã cập nhật
- [ ] Nhãn tự động cho 500 bài mỗi người đã sinh

**Mô hình và nộp**
- [ ] `predictions` đủ train/valid/test, có `cand_1`–`cand_5`
- [ ] 6 bảng của mỗi range qua `validate_dataset.py`
- [ ] Mỗi người upload dataset và dán link công khai
- [ ] Poster A2 dọc


#### 10. Cập nhật bàn giao phần Khôi (22/11/2026)

- Đã có công cụ CLI gán thủ công và tự động; cách chạy tại `M3_LABELLING.md`.
- Đã có `modules/check_labels.py`: kiểm tra nhãn theo selection và dữ liệu nguồn,
  xuất bảng precision/recall/coverage/accuracy của matcher theo owner/partition,
  gộp nhãn hợp lệ thành `labels.csv`. Đây là đánh giá matcher của Khôi, không thay
  thế `evaluate.py` MRR@5 của Tạo.
- Công cụ thủ công ưu tiên bài rủi ro, hỗ trợ xóa nhãn sai bằng `clear:KEY`, cảnh
  báo gán lại và lưu sau mỗi lựa chọn.
- Chưa hoàn tất gán tay 5 bài của Khôi, sinh nhãn tự động 500 bài/người và đo độ
  chính xác trên nhãn thật: repo hiện chưa có dữ liệu M1/M2 hoặc nhãn thủ công.
  Không dùng kết quả kiểm thử giả thay cho các sản phẩm này.
- Chưa xác nhận/chia sẻ Drive, chưa upload Hugging Face; các bước cần dữ liệu,
  tài khoản và kết quả mô hình vẫn giữ trạng thái chưa hoàn tất.
- Không chạy lại `split.py`, không thay bài hoặc sửa selection trong lần cập nhật này.


#### 11. Hiệu chỉnh theo QnA TA (22/11/2026)

Nguồn: [trang Milestone 3, STT 4](https://docs.google.com/spreadsheets/d/1D9JuNExdR3Mh0_8G1thL2p-7fMevDy7uOMPlnh_p51Q/edit#gid=1061532440).

- Nhãn là cặp entry–reference tìm được; không bắt buộc gán mọi entry và không
  tạo nhãn âm cho entry chưa khớp. Module đã bỏ FINALIZE sinh nhãn rỗng.
- Labels manual/auto chỉ chứa cặp khớp; abstention nằm trong audit riêng.
- Kiểm tra auto tách số bài xử lý và số bài có cặp; bài không có cặp khiến bàn
  giao chưa đạt. Không tự sửa selection hoặc chạy lại split để bù bài.
- Bài manual không được đưa vào pipeline sinh nhãn auto. Chẩn đoán matcher trên
  cặp manual chỉ để đo, không dùng output đó thay nhãn người hoặc đưa vào train.
- MRR@5 chỉ tính trên cặp matching; precision/coverage matcher đo trên tập cặp
  manual đã biết phải ghi rõ phạm vi. Không tính true negative từ entry chưa gán.
- Thuật toán gán nhãn auto là quy tắc định trước, tách khỏi model học từ nhãn;
  không kết luận có circular evaluation chỉ vì test có nhãn auto. Báo cáo riêng
  manual/auto vẫn hữu ích để nhận diện thiên lệch nhãn quy tắc.
- Schema predictions có thể có null theo đề; không suy diễn null thành sample
  âm. Dưới 5 references thì cand_* thiếu được null, ứng viên phải thuộc cùng bài.
- Kết quả che ID/URL/DOI chỉ là phân tích phụ bên cạnh kết quả chính theo đề.


---

## Nội dung hợp nhất: M3_LABELLING.md

### Labelling Module

Áp dụng phản hồi TA tại [QnA M3](https://docs.google.com/spreadsheets/d/1D9JuNExdR3Mh0_8G1thL2p-7fMevDy7uOMPlnh_p51Q/edit#gid=1061532440)

Không chạy lại `split.py`. Dùng `selection.csv` đã chốt; công cụ không sửa selection,
meta hay dữ liệu nguồn. Các đường dẫn dưới đây là ví dụ, thay bằng dữ liệu thực tế.
Chỉ dùng M2 `m2_full_v5` đã xác minh; không dùng các bản range cũ.

Cài dependencies đã có trong `requirements.txt` (pyarrow cho Parquet).
Chạy từ root repo, Python 3.10+. SQLite và matcher dùng thư viện chuẩn.
Chuẩn bị thư mục output riêng trong repo (ví dụ `work_m3/`, không commit).
Nguồn M1 có thể truyền nhiều thư mục/file để đọc cả bốn range.

```bash
mkdir -p work_m3
python modules/label_tool.py --selection modules/tools/m3_selection/selection.csv --owner 24127192 --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet --cache work_m3/index.sqlite --output work_m3/labels_manual.csv
python modules/label_auto.py --selection modules/tools/m3_selection/selection.csv --owner 24127192 --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet --cache work_m3/index.sqlite --output work_m3/labels_auto.csv
```

Bỏ `--owner` để xử lý cả nhóm. Các cột ID luôn được đọc dạng chuỗi.
Hỗ trợ Parquet shards hoặc CSV có đúng schema M1/M2; authors trong CSV là JSON list.
Không đọc các bảng elements/hierarchy. Cache SQLite có chỉ mục theo bài; đọc input
batch 8192 dòng, tái sử dụng khi đường dẫn/kích thước/mtime không đổi. Thay dữ liệu
mà giữ nguyên cả kích thước và mtime thì cần dùng cache mới. Duplicate có metadata
mâu thuẫn sẽ báo lỗi thay vì âm thầm chọn một dòng.

#### Công cụ và thư viện được sử dụng

Bộ công cụ gán nhãn được viết riêng cho M3 bằng Python, chạy trong terminal.
Người gán nhãn quyết định nhãn thủ công; điểm gợi ý chỉ hỗ trợ tìm entry phù hợp.

| Thành phần | Vai trò |
|---|---|
| `modules/label_tool.py` | Giao diện dòng lệnh để duyệt reference, chọn entry, kiểm tra gán lại và lưu nhãn thủ công. |
| `modules/label_auto.py` | Sinh nhãn tự động cho danh sách đã chọn, xuất nhãn và file audit để rà soát. |
| `modules/m3/labelling.py` | Logic dùng chung: đọc dữ liệu, lọc selection, lập chỉ mục, chuẩn hóa, tính điểm và ghi CSV. |
| `pyarrow.dataset` | Đọc các shard Parquet M1/M2 theo batch; đây là thư viện bên ngoài cần cài. |
| `sqlite3` | Lưu chỉ mục dữ liệu cục bộ theo loại bảng, bài và citation key/reference ID. |
| `re`, `unicodedata` | Trích arXiv ID; chuẩn hóa Unicode NFKD, chữ hoa/thường, lệnh LaTeX và dấu phân cách. |
| `difflib.SequenceMatcher` | Tính độ tương tự chuỗi tiêu đề, với `autojunk=False`. |
| `csv`, `json`, `hashlib`, `pathlib` | Đọc/ghi dữ liệu, tạo fingerprint cache và quản lý đường dẫn. |
| `unittest` | Kiểm thử logic matcher và khả năng lập chỉ mục dữ liệu giả. |

Ngoài PyArrow, các thư viện trên thuộc thư viện chuẩn Python. Matcher hiện tại
là phương pháp dựa trên quy tắc; chưa sử dụng LLM, embedding, dịch vụ gán nhãn
bên ngoài hoặc mô hình học máy đã huấn luyện.

##### Cách tính điểm gợi ý và chọn nhãn

Với mỗi cặp entry–reference của cùng bài, matcher thực hiện:

1. Trích ID từ `url`, `doi`, `title`, `citation_key` của entry, so với
   `ref_arxiv_id`. Một ID duy nhất khớp được điểm 1 và được nhận nhãn tự động.
   Nếu entry có ID nhưng không khớp, không dùng so khớp mờ để ghi đè tín hiệu đó.
2. Nếu entry không có ID, tính điểm metadata:

   `score = 0.85 × max(Jaccard_title, SequenceMatcher_title) + 0.10 × author_overlap + 0.05 × year_ok`

   `Jaccard_title` là tỷ lệ giao/hợp của tập token tiêu đề. `author_overlap`
   là số họ tác giả chung chia cho số họ của phía ít tác giả hơn (mẫu số tối
   thiểu 1); họ được xấp xỉ bằng token cuối của tên đã chuẩn hóa. `year_ok`
   bằng 1 nếu năm entry và năm trong `ref_submission_date` lệch không quá 1.
3. Nhận nhãn metadata chỉ khi tiêu đề entry có ít nhất 4 token khác nhau,
   tiêu đề chuẩn hóa trùng hệt hoặc độ tương tự chuỗi đạt 0.94, có họ tác giả
   chung và năm phù hợp. Đồng thời điểm phải đạt `--threshold` (mặc định 0.94)
   và hơn ứng viên thứ hai ít nhất `--margin` (mặc định 0.04).

Công cụ thủ công xếp hạng entry cho từng reference bằng điểm trên, nhưng cho
phép người dùng chọn bất kỳ citation key nào. Công cụ tự động xếp hạng reference
cho từng entry và chỉ nhận kết quả khi thỏa điều kiện. Nhiều entry cùng khớp một
reference là hợp lệ; một entry chỉ lưu một reference đúng.

So khớp họ bằng token cuối có thể sai với tên nhiều thành phần hoặc thứ tự tên
khác nhau. Năm xuất bản và năm nộp arXiv cũng có thể lệch hơn một năm. Các trường
hợp này cần rà soát thủ công; điểm cao chưa bảo đảm nhãn đúng.

##### File kết quả và các entry chưa khớp

| File | Nội dung |
|---|---|
| `labels_manual.csv` | Chỉ các cặp khớp do người dùng xác nhận; entry chưa gán không xuất hiện. |
| `labels_auto.csv` | Chỉ các cặp được matcher nhận; mọi groundtruth đều có giá trị. |
| `labels_auto.csv.audit.csv` | Bốn cột nhãn, thêm `score` và `reason` của ứng viên đứng đầu để rà soát. |
| `labels_auto.csv.papers.csv` | Số entry, cặp khớp, abstention và trạng thái từng bài được xử lý. |
| `index.sqlite` | Cache cục bộ có thể tái tạo từ nguồn M1/M2, không phải sản phẩm nộp. |

Trong audit, `id` và `metadata` là nhãn được nhận; các lý do như
`abstain_review`, `abstain_id_conflict`, `abstain_missing_title` biểu thị chưa
nhận nhãn. Groundtruth rỗng chỉ xuất hiện trong audit để ghi nhận abstention,
không đưa vào labels hoặc coi là bằng chứng không có reference đúng.
Công cụ báo lỗi nếu bài cần xử lý thiếu bibtex hoặc references trong nguồn đầu vào.

#### Gán thủ công

Duyệt từng reference, hiện 5–10 gợi ý (`--top`), tiêu đề/tác giả/năm và nhãn đã gán.
Nhập số (hoặc nhiều số cách nhau bởi dấu phẩy) hay `key:CITATION_KEY`.
`clear:KEY` xóa nhãn gán nhầm và lưu ngay; entry đó cần được duyệt lại.
`all` hiện toàn bộ entry; `skip` bỏ qua reference; `quit` lưu và thoát.
Một reference có thể khớp nhiều entry. Đổi một entry sang reference khác cần nhập
`REASSIGN` sau cảnh báo. Mỗi lần chọn lưu CSV nguyên tử; chạy lại cùng lệnh để
xem và sửa nhãn đã lưu. Công cụ duyệt lại các reference để tránh bỏ sót; không tự
coi một bài đã hoàn tất. Không còn thao tác `FINALIZE`: sau khi duyệt reference,
công cụ lưu các cặp đã chọn; các entry còn lại giữ trạng thái chưa gán.
Không cần duyệt hoặc tạo nhãn cho mọi entry để bài có đủ số cặp hợp lệ.
Sau mỗi bài kiểm tra >=20 cặp, tổng mỗi owner >=100. Nếu thiếu, thực hiện quy trình
thay dự phòng cùng owner/tier trong hướng dẫn nhóm, dùng output mới sau khi thay
selection (output cũ có bài ngoài selection sẽ bị từ chối).

#### Gán tự động và quy mô

Mặc định chỉ xử lý kind=auto, partition=train/valid/test (500 bài/người).
Không gán bài manual/reserve/dropped. `--all-papers` là chế độ chẩn đoán trên toàn
bộ bài trong index trừ mọi bài manual/reserve/dropped; không dùng output này làm
nhãn nộp thay cho danh sách auto đã chốt.

Ưu tiên một arXiv ID duy nhất trùng reference cùng bài (bỏ hậu tố phiên bản).
ID mâu thuẫn/đa ID bị từ chối. Fallback dùng title + surname tác giả + năm ±1,
ngưỡng mặc định .94 và khoảng cách với ứng viên thứ hai >=.04. Thiếu tín hiệu
hoặc mơ hồ sẽ không xuất nhãn; audit ghi groundtruth rỗng với lý do abstention.
`--threshold` và `--margin` chỉ hiệu chỉnh trên train/valid, không dùng test.
CSV audit lưu score/reason để phân biệt abstention. Output chính đúng 4 cột đề xuất:
`arxiv_id,citation_key,groundtruth_arxiv_id,label_source`.
Không suy diễn nhãn từ các bài khác và không dùng nhãn tự động làm nhãn thủ công.

Input được index một lần trên đĩa; chỉ giữ entry/reference của một bài trong RAM,
output ghi streaming. Chi phí matcher O(sum(m*n)), không tạo ma trận toàn corpus;
chuẩn hóa reference trước vòng lặp entry. Không tải mô hình hoặc gọi mạng.
Chạy lại auto tái sử dụng index nhưng tính lại nhãn; chỉ thay CSV chính sau khi
hoàn tất tính toán. Nếu bài nào không tìm được cặp, vẫn lưu kết quả và audit để
rá soát nhưng thoát mã khác 0, báo chưa hoàn tất. Không thay bài hoặc nới ngưỡng
ngầm. Chỉ tính bài đã có ít nhất một cặp hợp lệ là bài auto có nhãn; đây là điều
kiện tối thiểu để đếm bài, không phải ngưỡng chất lượng do TA quy định.
Không có resume theo bài cho auto; manual lưu sau từng lựa chọn.

Đã có test ID/version, ID conflict, abstention/tie, metadata và index 20.000 bài giả.
Đây không phải benchmark 20.000 bài thật. Cần đo tốc độ, RAM và precision trên nhãn
thủ công thực tế; chưa có dữ liệu Drive để xác nhận. Không coi score là xác suất.
Báo cáo độ chính xác matcher chỉ trên cặp có nhãn thủ công đã duyệt, kèm coverage;
không dùng output auto để chứng minh độ chính xác của chính matcher.


#### Kiểm tra bàn giao và đo độ chính xác matcher

`modules/check_labels.py` hoàn thành phần đo độ chính xác matcher của Khôi. Công cụ
chạy lại matcher với tham số cố định trên bài manual rồi so với quyết định của
người gán nhãn. Không ghi đè nhãn thủ công và không sinh nhãn manual từ matcher.
Ưu tiên duyệt độc lập trước khi xem kết quả matcher để giảm thiên lệch gợi ý.

Sau khi gán đủ 5 bài (mỗi bài >=20 cặp, tổng >=100), chạy:

```bash
python modules/check_labels.py --selection modules/tools/m3_selection/selection.csv --owner 24127192 --bibtex DATA/exports/tables/bibtex --references DATA/m1_tables/references.parquet --cache work_m3/index.sqlite --manual work_m3/labels_manual.csv --output work_m3/labels.csv
```

Thêm `--auto work_m3/labels_auto.csv` để kiểm tra 500 bài auto và gộp thành
`work_m3/labels.csv`. Bỏ `--owner` nếu cung cấp nhãn của toàn nhóm. Công cụ kiểm
tra số bài theo owner, key trùng/không tồn tại, source sai, reference ngoài cùng
bài, bài ngoài selection và ngưỡng cặp thủ công. Không yêu cầu nhãn mọi entry.
Mỗi bài auto trong selection phải có cặp khớp; báo cáo tách số bài được chọn với
số bài thực sự có nhãn. Labels manual/auto có groundtruth rỗng đều bị từ chối.

Chỉ xuất file gộp khi manual và auto đều hợp lệ. Nếu không hợp lệ, thoát mã 1,
đọc danh sách lỗi trong report; file gộp cũ (nếu có) không được cập nhật. Không dùng
file cũ khi report mới báo FAIL. Chế độ chỉ có `--manual` không xuất file gộp.

Các file báo cáo theo tiền tố `--output`:

| Hậu tố | Ý nghĩa |
|---|---|
| `.report.json` | PASS/FAIL, lỗi, số cặp từng bài/owner, metrics, tham số, SHA-256 selection/nhãn/code matcher và fingerprint cache nguồn. |
| `.metrics.csv` | Bảng metrics toàn bộ, từng owner, từng partition và owner–partition. |
| `.matcher.csv` | Chi tiết truth/predicted/score/reason từng entry manual. |

Metrics chỉ được tính trên các cặp manual hợp lệ, sau khi kiểm tra đủ quota:

- **Precision trên tập có nhãn** = số dự đoán đúng / số dự đoán được nhận trên
  các entry đã có cặp manual.
- **Recall** = số dự đoán đúng / số cặp manual.
- **Coverage trên tập có nhãn** = số dự đoán được nhận / số cặp manual.
- **Accuracy trên tập có nhãn** = số dự đoán đúng / số cặp manual; bằng recall
  trong thiết kế chỉ có nhãn matching này. Không có true negative.

Entry không có nhãn manual bị loại khỏi phép đo, không suy diễn là nhãn âm.
Precision/coverage này chỉ có ý nghĩa trên tập cặp đã biết; không chứng minh
precision toàn bộ output auto ở các entry chưa được người dùng kiểm tra.
Abstention hoặc chọn sai reference trên một cặp manual đều làm giảm recall.
Mẫu số bằng 0 cho JSON `null` và ô CSV rỗng. Các file `.matcher.csv` chỉ phục vụ
chẩn đoán matcher, không nhập vào labels_auto hay dữ liệu train của bài manual.
Không phải MRR@5 và không thay phần đánh giá mô hình của Tạo. Dùng train/valid
để hiệu chỉnh; giữ cố định tham số trước khi báo cáo test.

Có thể thêm `--meta modules/tools/m3_selection/selection_meta.json --candidates DATA/candidates.csv`
để kiểm tra SHA-256 candidates với meta mà không chạy split. Hash này xác nhận
đầu vào candidates; không chứng minh selection được sinh đúng thuật toán hoặc
thay thế kiểm tra nguồn gốc bản v3. Fingerprint cache dựa trên file stat, không
phải checksum nội dung Parquet.

Kiểm thử hiện tại:

```bash
python -m unittest discover -s tests -p 'test_m3*.py' -v
```

Đã kiểm thử luồng auto → kiểm tra → gộp trên dữ liệu giả 5 manual/500 auto,
precision/recall khi dự đoán sai hoặc abstain, từ chối nhãn trùng và reference
ngoài bài, cùng kiểm tra index 20.000 bài giả. Còn cần nhãn người thật và dữ liệu
M1/M2 thật trong phạm vi thư mục repo được cho phép để hoàn tất kết quả thực tế.


#### Chuyển từ output phiên bản cũ

Sao lưu nhãn cũ trong `work_m3/`, rồi tạo bản labels mới bằng cách giữ các dòng
có `groundtruth_arxiv_id` khác rỗng. Không xóa các cặp đã gán. Dùng bản mới để
resume hoặc kiểm tra; module báo lỗi rõ ràng nếu gặp dòng nhãn rỗng kiểu cũ.
Chạy lại auto với tên output mới để có audit và thống kê từng bài đồng bộ.
Không đưa các file nhãn, cache hay audit lên GitHub.

Khi tạo predictions ở bước sau: dùng các cặp manual đã gán; giữ trạng thái entry
chưa có nhãn tách khỏi groundtruth. MRR@5 chỉ tính trên cặp có nhãn matching.
Ứng viên thuộc references cùng bài; nếu ít hơn 5 thì điền null các cand_* thiếu.
Thực nghiệm che ID/URL/DOI là kết quả phụ, không thay kết quả chính theo đề.


---

## Nội dung hợp nhất: src/labeling/MANUAL_LABELLING.md

### M3 – MANUAL LABELING

#### 1. Mục tiêu

- Label **5 publications** trong `selection.csv`.
- Mỗi publication ≥ **20 citations**.
- Tổng ≥ **100 labels**.
- `ref_arxiv_id` = **ground truth do mình quyết định**.
- `best_suggestion` = **chỉ là gợi ý**, không được copy tự động.

#### 2. Cách chọn reference

Với mỗi citation, kiểm tra:

1. **Title**
2. **Authors** – ưu tiên tác giả đầu tiên
3. **Year**
4. **arXiv ID / DOI / Venue** nếu có

Sau đó đối chiếu với `<paper>_references.csv`.

##### Chọn:

#### Quy tắc xác định reference đúng

1. **Title**: phải xác định là cùng một publication.
2. **Authors**: dùng để xác nhận, đặc biệt tác giả đầu tiên.
3. **arXiv ID / DOI / Venue**: dùng để xác nhận nếu có.
4. **Year**:
   - `reference year ≤ publication year` → hợp lệ về mặt thời gian.
   - `reference year > publication year` → **không thể là reference đúng**, loại ngay.
   - Year giống hoặc nhỏ hơn chỉ là điều kiện hỗ trợ; vẫn phải kiểm tra title/authors/ID để xác định đúng publication.

##### Không được chọn  vì đáp ứng chỉ 1 yêu cầu
- Chỉ cùng chủ đề;
- hoặc chỉ cùng tác giả;
- hoặc chỉ cùng year;
- hoặc `best_suggestion` đề xuất.

##### Kết luận

> Chỉ chọn reference khi xác định đó là **cùng một publication** và **reference không xuất hiện sau publication đang xét**.

Nếu đã kiểm tra toàn bộ references mà không có publication phù hợp → chọn `none`.

**Không chọn chỉ vì cùng chủ đề hoặc cùng tác giả.**

#### 3. `best_suggestion`

```text
best_suggestion = gợi ý
ref_arxiv_id    = ground truth
```

Luôn kiểm tra lại suggestion trước khi chọn.

#### 4. Lưu ý arXiv ID

Đặt cột ID trong Google Sheets thành **Plain text**.

ArXiv có cả ID mới và ID cũ:

```text
1706.03762
cond-mat/0609392
hep-th/9901001
```

**ID kiểu cũ vẫn là arXiv ID hợp lệ → giữ nguyên, không đổi.**

#### 5. Sau khi label

Download:

**File → Download → Comma-separated values (.csv)**

Chỉ đưa 5 file publication vào:

```text
2602.11395.csv
2602.12886.csv
2602.11055.csv
2602.10677.csv
2602.11244.csv
```

Không đưa:

```text
*_references.csv
```

#### 6. Nguyên tắc quan trọng nhất

```text
best_suggestion → chỉ để tham khảo
ref_arxiv_id    → ground truth
none            → không tìm thấy reference đúng
```

**Không bao giờ copy `best_suggestion` sang `ref_arxiv_id` nếu chưa kiểm tra.**
