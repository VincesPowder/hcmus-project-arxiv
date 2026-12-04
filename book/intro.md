# IntroDS — Nhóm 2

Jupyter Book ghi lại quy trình thu thập dữ liệu arXiv (Milestone 1), phân tích và chuẩn hóa LaTeX (Milestone 2), cùng cách hai đầu ra được dùng để xếp hạng ứng viên trích dẫn trong Milestone 3. [Mã nguồn dự án](https://github.com/VincesPowder/hcmus-project-arxiv).

## Phạm vi dữ liệu

Nhóm phụ trách **20.000 publication**. Mỗi thành viên có một khoảng 5.000 arXiv ID, tính cả hai đầu mút. Một publication có thể có nhiều version.

| MSSV | Thành viên | Khoảng arXiv ID |
| --- | --- | --- |
| 24127192 | Dương Huỳnh Minh Khôi | `2606.00734` – `2606.05733` |
| 24127262 | Đỗ Thành Vinh | `2605.02338` – `2605.07337` |
| 24127465 | Tạ Mai Như Ngọc | `2602.09870` – `2602.14869` |
| 24127534 | Trương Quang Tạo | `2512.18231` – `2512.23230` |

## Dữ liệu qua từng milestone

| Milestone | Đầu vào | Đầu ra dùng ở bước sau |
| --- | --- | --- |
| M1 · Thu thập | ID được giao, arXiv API và Semantic Scholar | Corpus LaTeX theo version và bảng `papers`, `references` |
| M2 · Phân tích | Corpus M1 | Cây nội dung, bảng `elements`, `hierarchy` và `bibtex` |
| M3 · Ghép trích dẫn | M1 `references`, M2 `bibtex`, selection đã chốt, nhãn và mô hình | Bảng `predictions` với tối đa 5 ứng viên cho mỗi citation key có cặp ứng viên |

M3 tạo cặp trong phạm vi **cùng một publication**. Khóa `arxiv_id` xác định bài đang trích dẫn, `citation_key` xác định entry BibTeX và `ref_arxiv_id` xác định bài ứng viên. Notebook tạo features cho các publication thuộc train, valid, test của cả nhóm, sau đó xuất dự đoán theo `OWNER`. [Notebook prediction trên Colab](https://colab.research.google.com/github/VincesPowder/hcmus-project-arxiv/blob/Khoi/notebook/m3_predictions_colab.ipynb).

## Nội dung

```{tableofcontents}
```
