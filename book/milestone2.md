# Milestone 2 — Hierarchical Parsing and Standardization

M2 đọc corpus từ [Milestone 1](milestone1.md) và phân tích từng version để dựng cây nội dung, chuẩn hóa references và xuất ba bảng Parquet. Lượt `m2_full_v5` tạo dữ liệu gộp của bốn range. Milestone 3 dùng bảng `bibtex` thuộc export này để tạo truy vấn xếp hạng. [Hướng dẫn bàn giao của nhóm](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/docs/HUONG_DAN_NHOM_M3.md).

## Từ source LaTeX đến cây và bảng

1. **Tập hợp source.** `gather.py` xác định tệp TeX gốc từ các dấu hiệu như `\documentclass` hoặc `\documentstyle`, rồi theo `\input` và `\include` đệ quy. Chỉ ghép nội dung trên compilation path. Include thiếu, vòng lặp và các tệp không được dùng có thể được kiểm tra từ log hoặc JSON theo bài.
2. **Dựng cây theo version.** `hier_parser.py` dùng stack cho các cấp từ `part` tới `subparagraph`, kể cả heading có dấu sao và tài liệu bỏ qua một số cấp. List chứa các item. Lá chứa câu, công thức khối, hình hoặc bảng. Bibliography được trích riêng, còn appendix và acknowledgements được giữ trong cây.
3. **Chuẩn hóa.** Parser tách câu có xét viết tắt, số thập phân và inline math, lược lệnh trình bày và chuẩn hóa dấu phân cách toán. `assemble.py` dùng Unicode NFC và chuẩn hóa khoảng trắng khi so sánh nội dung.
4. **Hợp nhất rồi xuất.** Pipeline trích references, cập nhật citation aliases theo version, dedup nội dung, xác minh quan hệ trong cây và ghi JSON từng bài. Runner thực hiện audit và xuất một bộ shard Parquet mới. [Tập hợp source](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/gather.py), [Parser](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/hier_parser.py), [Pipeline](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/pipeline.py).

### References và khóa trích dẫn

- Parser đọc `\bibitem` trên compilation path và thư viện `.bib` được khai báo. `BIB_SCOPE=cited` giữ các entry `.bib` có key được cite hoặc nocite. `\nocite{*}` và chế độ `all` mở rộng tới mọi entry trong các thư viện được khai báo. Với `\bibitem` dạng văn bản tự do, các trường như title và authors được tách bằng heuristic.
- Hợp nhất references xuyên version xét DOI chuẩn hóa trước, sau đó xét title và citation key cùng các điều kiện tương thích metadata. Kết quả giữ một canonical `citation_key`, bổ sung trường thiếu và lưu giá trị mâu thuẫn trong JSON. Citation aliases được xác định theo version vì một key gốc có thể trỏ tới các công trình khác nhau giữa các version.
- Nếu một key trong cùng version dẫn tới nhiều công trình, pipeline giữ provenance và các ứng viên với key riêng. Citation gốc vẫn chưa phân giải và xuất hiện trong audit. Cơ chế này giữ được cây và các bảng của publication để rà soát. [Mã trích xuất và hợp nhất references](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/refs.py).

### Dedup nội dung và schema

Trong một publication, các version dùng chung `element_id` khi loại node, nội dung đã làm sạch và thứ tự xuất hiện của nội dung đó trùng nhau. Thứ tự xuất hiện giữ riêng hai câu giống hệt cùng nằm trong một version. Mỗi version có root riêng và lưu các cạnh của nó trong `hierarchy`, nên cùng một element có thể có parent khác nhau ở hai version. [Bộ ghép cây](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/assemble.py).

| Bảng | Các trường và kiểu |
| --- | --- |
| `elements` | `element_id` và `arxiv_id` (string, non-null), `kind` (dictionary), `content` (string) |
| `hierarchy` | `arxiv_id`, `element_id`, `parent_id` (string, non-null), `version` (int32) |
| `bibtex` | `arxiv_id` và `citation_key` (string, non-null), `entry_type` (dictionary), `title`, `doi`, `journal`, `url` (string), `authors` (list of strings), `year` (int32, nullable) |

## Kết quả lượt gộp `m2_full_v5`

Nhóm ghi nhận **20.000 publication có output, 0 publication thất bại**, với các trạng thái version dưới đây. Đơn vị đếm của mỗi dòng là version. [Số liệu lượt chạy trong tài liệu bàn giao](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/docs/HUONG_DAN_NHOM_M3.md).

| Trạng thái | Version |
| --- | ---: |
| Có trong kiểm kê | 29.085 |
| `parsed` | 27.487 (94,51%) |
| `empty` | 1.593 |
| `no_root` | 4 |
| `timeout` | 1 |

Cả 29.085 version đều có trạng thái. Năm version có source dừng ở bước xác định root hoặc hết thời gian. File `audit/coverage.csv` liệt kê trạng thái theo version, còn `audit/publications.csv` tổng hợp theo bài.

| Bảng Parquet | Số dòng |
| --- | ---: |
| `elements` | 9.913.475 |
| `hierarchy` | 13.309.173 |
| `bibtex` | 904.091 |

Từ số dòng xuất, **13.309.173 node** trước dedup được lưu thành **9.885.988 element ngoài root** sau dedup, giảm **25,72%**. Mỗi node ngoài root có một cạnh trong từng version, và bảng `elements` chứa thêm 27.487 root. Tổng `n_bib` trong snapshot M3 cũng là **904.091**. Số BibTeX trước dedup nằm ở `totals.bib_before_dedup` trong `audit/summary.json` của lượt chạy. [Mã audit](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/audit_m2.py), [Snapshot ứng viên](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/selection/candidates.csv).

**74 publication** có cờ xung đột key trong snapshot M3. Đối chiếu `candidates.csv` với `selection.csv` cho thấy cả 74 bài đều vắng mặt trong selection v3. Số `no_root` trong bảng trên là số version, còn cột `bad_version` của `candidates.csv` có một giá trị trên mỗi publication. [Selection v3](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/selection/selection.csv).

## Bàn giao BibTeX cho prediction

Dùng thư mục `bibtex/` trong export `m2_full_v5/exports/20261120-203957-9b2330/tables/` cùng bảng M1 `references` của bốn range. Giữ nguyên canonical `citation_key` từ export đã dùng để gán nhãn. Matcher ghép `bibtex.arxiv_id` với `references.arxiv_id` trong cùng bài, rồi chấm các cặp `(citation_key, ref_arxiv_id)` theo title, authors, năm, dấu hiệu arXiv ID và các đặc trưng tương đối giữa ứng viên. [Hướng dẫn bàn giao](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/docs/HUONG_DAN_NHOM_M3.md), [Đặc trưng](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/features.py).

- **Phạm vi prediction.** Selection lưu 2.020 bài hoạt động, gồm 2.004 train, 8 valid và 8 test. Có thêm 16 bài dự phòng. Features tính từ các bài hoạt động của cả nhóm và `--owner` giới hạn đầu ra theo MSSV. Một bài thiếu entry hoặc ứng viên có thể vắng mặt trong `predictions`. [Tạo features](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/workflow.py), [Tạo predictions](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/predict.py).
- **Mô hình và schema.** Notebook prediction dùng `lgbm_ranker.txt` với `feature_cols.json`. Nếu có `ensemble_config.json`, matcher có thể chấm bằng các mô hình được cấu hình và hậu xử lý Sinkhorn nếu được bật. Output gồm `arxiv_id`, `partition`, `citation_key`, `groundtruth_arxiv_id` và `cand_1` đến `cand_5`. Nếu có ít hơn năm ứng viên, các cột cuối để null. [Notebook prediction](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/Khoi/notebook/m3_predictions_colab.ipynb).
- **Đánh giá.** Trên các dòng có ground truth, MRR@5 lấy trung bình `1/rank` nếu khớp top 5, hoặc 0 nếu không khớp. Dòng không có nhãn hoặc được gán `none` bị loại khỏi phép tính. [Mã đánh giá](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/evaluate.py).

### Kiểm tra MRR@5 trên tập test của nhóm

Ngày 04/12/2026, chạy lại ensemble lưu trong `work_m3/models` trên đủ **8 bài test của bốn thành viên** trong selection v3. Cấu hình dùng CatBoost với trọng số 0,8 và năm mô hình LightGBM với tổng trọng số 0,2. Sinkhorn tắt trong cấu hình. Dữ liệu đầu vào gồm các shard `work_m3/features`, nhãn tự động gộp từ `m3_labels/labels.csv` và bốn tệp `work_m3/labels_manual_*.csv`. [Danh sách chia tập](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/selection/selection.csv), [Mã chấm ensemble](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/predict.py).

| Tập test | Số bài | Trích dẫn có nhãn | MRR@5 | Khớp hạng 1 | Khớp top 5 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Toàn nhóm | 8 | 312 | **0,9893** | 307 | 311 |
| Nhóm bài gán nhãn thủ công | 4 | 117 | 0,9715 | 112 | 116 |
| Nhóm bài gán nhãn tự động | 4 | 195 | 1,0000 | 195 | 195 |

Mô hình xếp hạng 674 entry từ 29.164 cặp ứng viên. Cả 312 nhãn dương đều có trong tập ứng viên. Có hai nhãn khớp hạng 2, hai nhãn khớp hạng 3 và một nhãn của bài `2512.19910` ngoài top 5. Hai cách tính, dùng evaluator của repo và tính hạng độc lập, cho cùng kết quả. Bản `train_metrics.json` lưu trên Drive dùng 88 nhãn test, nên bảng này lấy số từ lần chạy lại với đủ bốn range.

## Chạy lại và kiểm tra chất lượng

Đặt `CORPUS_DIRS` trỏ tới các corpus có sẵn. Runner đọc cả layout M1 `paper.json` + `vN/metadata.json` và layout `paper_metadata.json` + `sources/vN/manifest.json`. Chọn `RUN_DIR` mới khi đổi đầu vào, parser, timeout hoặc phạm vi `.bib`. Bật Drive khi chạy với dữ liệu trong Drive trên Colab. `LIMIT=5` chạy thử trên vài bài. `LIMIT=0` xử lý toàn bộ đầu vào được cung cấp. [Notebook M2 trên Colab](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/Khoi/notebook/milestone2.ipynb).

```bash
python -m pip install -r requirements.txt
python -m modules.tools.run_m2_full \
  --corpus-dirs /path/to/corpus_2606 /path/to/corpus_2605 /path/to/corpus_2602 /path/to/corpus_2512 \
  --run-dir work_m2/full --workers 2 --timeout 120 --bib-scope cited
```

Kiểm tra `latest_result.json`, `audit/summary.json`, `audit/reference_conflicts.jsonl` và `audit/unresolved_citations.csv`. Notebook còn ghi `pipeline_verification.json` sau bước kiểm tra coverage và schema. `partial` có thể đi kèm Parquet đã xuất thành công. TeX macro tùy biến, tệp include thiếu và cách viết `\bibitem` vẫn có thể ảnh hưởng đến chất lượng nội dung.

Để ghi benchmark Colab CPU, lấy số worker, cache, wall time, RAM và kích thước output từ `work/parse_metrics.json`. Báo cáo bàn giao lượt gộp chưa kèm file metric để kiểm lại benchmark; nguồn số liệu trong chương này là báo cáo bàn giao và hai CSV selection được commit. [Runner M2](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/parser/run_m2_full.py).
