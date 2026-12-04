# Milestone 1 — Data Crawling

Crawler tìm metadata và mọi version của publication đã giao, tải source `.tex` và `.bib` khi có, rồi lấy metadata trích dẫn qua Semantic Scholar. Corpus theo version là đầu vào của [Milestone 2](milestone2.md). Bảng `references` cung cấp ứng viên cho Milestone 3. [Danh sách ID của nhóm](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/crawler/group_ids.txt).

## Kết quả thu thập của bốn range

| Chỉ số | Giá trị |
| --- | ---: |
| Publication được giao / tìm thấy | 20.000 / 20.000 |
| Version đã kiểm kê | 29.085 |
| Version có TeX, `ok` | 27.492 (94,52%) |
| Version không có TeX, `no_tex` | 1.593 (5,48%) |
| Tệp `.tex` / `.bib` đã tải | 105.841 / 22.313 |
| Dòng `references` có arXiv ID | 372.085 |
| Dung lượng corpus | ~6,35 GB |

Các số liệu là tổng hợp của bốn lượt crawl đã ghi trong báo cáo M1. `no_tex` vẫn có metadata version để parser kiểm kê. [Số liệu M1 đã công bố](https://github.com/VincesPowder/hcmus-project-arxiv/blob/ca26e4433af27e601c5cc01398a6bb820a041609/book/milestone1.md).

```{image} _static/m1_versions.svg
:alt: 27.492 version có TeX và 1.593 version không có TeX
:width: 620px
:align: center
```

## Quy trình và đầu ra

1. **Discovery.** Đọc arXiv ID hoặc range và lưu metadata publication cùng danh sách version. ID trong bảng dùng dấu chấm, như `2606.00734`. Thư mục trong corpus dùng dấu gạch ngang, như `2606-00734`.
2. **Tải source và reference metadata.** Source tải từ arXiv theo từng version. Semantic Scholar cung cấp references theo publication, ưu tiên truy vấn theo batch và có thể chuyển sang truy vấn từng bài. Hai dịch vụ có bộ giới hạn tốc độ riêng. Cấu hình hiện tại đặt khoảng cách cơ sở của arXiv là 3 giây và tăng khoảng chờ khi bị throttling.
3. **Dựng bảng và lưu trạng thái.** `metadata.json` ghi trạng thái mỗi version. Lần chạy tiếp theo dùng lại các phần đã hoàn thành trong cùng `corpus` và `work`. Dùng `papers_log.csv`, `versions_log.csv` và `metrics.json` để đối chiếu coverage, lỗi và thời gian. [Crawler](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/crawler/main.py), [Cấu hình](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/crawler/config.py).

| Đầu ra | Nội dung |
| --- | --- |
| `corpus/<paper>/paper.json` | Metadata bài và danh sách version |
| `corpus/<paper>/vN/metadata.json` và source | Trạng thái version cùng các tệp TeX/BibTeX đã tải |
| `corpus/<paper>/references.json` | Metadata reference thu được từ Semantic Scholar |
| `work/tables/papers.parquet` | `arxiv_id`, `title`, `authors`, `submission_date`, `revised_dates`, `venue` |
| `work/tables/references.parquet` | `arxiv_id`, `ref_arxiv_id`, `ref_title`, `ref_authors`, `ref_submission_date`, `ref_s2_id` |

`references.json` có thể giữ trích dẫn thiếu arXiv ID. Khi dựng bảng, crawler chỉ xuất reference có trường này. `ref_submission_date` lấy ngày công bố của Semantic Scholar hoặc năm nếu thiếu ngày. [Mã dựng bảng](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/crawler/tables.py).

## Bàn giao bảng references cho prediction

Notebook prediction dùng các tệp hoặc shard Parquet thuộc bảng `references` trong `<range>/work/tables/` của **cả bốn range**. Có đủ dữ liệu cho một owner vẫn chưa đủ để tạo features cho toàn bộ selection. `arxiv_id` là bài chứa trích dẫn và `ref_arxiv_id` là ứng viên được trích dẫn. Khi tạo pairs, matcher chuẩn hóa ID ứng viên, bỏ ID không hợp lệ và giữ một dòng cho mỗi ID ứng viên trong cùng publication. Bài thiếu ứng viên sẽ không tạo pairs. [Notebook prediction](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/Khoi/notebook/m3_predictions_colab.ipynb), [Mã tạo pairs](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/pairs.py).

Trong `candidates.csv` dùng khi chọn bài M3, 17.441/20.000 publication có `n_refs > 0`, còn 2.559 bài có `n_refs = 0`. Tổng cột `n_refs` trong CSV là **372.084**. Bảng đầu chương dẫn số **372.085** từ báo cáo crawl. Việc đối soát chênh lệch một dòng cần các shard Parquet của đợt crawl. [Danh sách ứng viên M3](https://github.com/VincesPowder/hcmus-project-arxiv/blob/096cdd8/src/matcher/selection/candidates.csv).

## Chi phí crawl và chạy lại

Các số thời gian dưới đây là tổng của bốn lượt lịch sử. RAM đỉnh là giá trị lớn nhất của một lượt. [Báo cáo hiệu năng M1](https://github.com/VincesPowder/hcmus-project-arxiv/blob/ca26e4433af27e601c5cc01398a6bb820a041609/book/milestone1.md#hi%E1%BB%87u-n%C4%83ng).

| Chỉ số | Giá trị |
| --- | ---: |
| Tổng wall time | ~73.153 giây (~20 giờ 19 phút) |
| Tổng discovery time | ~2.177 giây (~36 phút 17 giây) |
| Request arXiv / bị throttling | 15.789 / 79 |
| Request Semantic Scholar / bị throttling | 408 / 207 |
| RAM đỉnh lớn nhất / RAM trung bình có trọng số | ~418 MB / ~187 MB |

Chạy từ thư mục gốc repo. `--limit 5` cho phép kiểm tra nhanh trong thư mục riêng. Notebook M1 hướng dẫn cấu hình, lấy `S2_API_KEY` từ Colab Secrets và sao lưu để tiếp tục sau khi ngắt phiên. [Notebook M1 trên Colab](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/Khoi/notebook/milestone1.ipynb).

```bash
python -m pip install -r requirements.txt
python -m modules.main --ids-file modules/group_ids.txt --limit 5 \
  --corpus-dir test_corpus --work-dir test_work
python -m modules.main --ids-file modules/group_ids.txt
```
