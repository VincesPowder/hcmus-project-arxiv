"""Offline notebook integration, feature sharding and label compatibility."""
import contextlib
import importlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import pandas as pd
from src.matcher.workflow import export_features, normalize_labels
from src.matcher.features import build_features
from src.matcher.pairs import build_pairs

ROOT = Path(__file__).resolve().parents[1]


def cells(name):
    return json.loads((ROOT / "src" / "notebooks" / name).read_text())["cells"]


def execute(cell, namespace):
    exec(compile("".join(cell["source"]), "notebook-cell", "exec"), namespace)


class RestructuredNotebooks(unittest.TestCase):
    def test_all_modules_import_and_notebook_cells_compile(self):
        for path in (ROOT / "src").rglob("*.py"):
            name = ".".join(path.relative_to(ROOT).with_suffix("").parts)
            importlib.import_module(name)
        for name in ("milestone1.ipynb", "milestone2.ipynb", "milestone3.ipynb"):
            for cell in cells(name):
                if cell["cell_type"] == "code":
                    compile("".join(cell["source"]), name, "exec")

    def test_m1_all_cells_mock_crawler_and_backup_restart(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ns = {}
            previous = Path.cwd()
            def fake_command(args):
                work = Path(args[args.index("--work-dir") + 1])
                work.mkdir(parents=True, exist_ok=True)
                (work / "metrics.json").write_text('{"papers":5}')
                pd.DataFrame({"arxiv_id":["2606.00734"]}).to_csv(work / "papers_log.csv", index=False)
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    for c in cells("milestone1.ipynb"):
                        if c["cell_type"] != "code":
                            continue
                        execute(c, ns)
                        if "DATA_ROOT =" in "".join(c["source"]):
                            ns.update(USE_DRIVE=False, DATA_ROOT=root, CORPUS=root/"corpus", WORK=root/"work", BACKUP=root/"backup", command=fake_command)
                    self.assertTrue((root / "report_data.zip").is_file())
                    setup = next(c for c in cells("milestone1.ipynb") if "def backup_now" in "".join(c["source"]))
                    execute(setup, ns)  # restarting an unstarted thread must work
            finally:
                if "backup_stop" in ns:
                    ns["backup_stop"].set()
                os.chdir(previous)

    def fixture(self, root):
        papers = [f"2602.{11000+i:05d}" for i in range(5)]
        bib, refs, chosen = [], [], []
        for i,paper in enumerate(papers):
            chosen.append(dict(arxiv_id=paper,owner="24127465",kind="manual",partition=["train","train","train","valid","test"][i]))
            for j in range(20):
                bib.append(dict(arxiv_id=paper,citation_key=f"k{j}",title=f"Study {j}",authors=["Jane Doe"],year=2020))
                refs.append(dict(arxiv_id=paper,ref_arxiv_id=f"2001.{j+1:05d}",ref_title=f"Study {j}",ref_authors=["Jane Doe"],ref_submission_date="2020-01-01"))
        b, f, s = root/"bib.parquet",root/"refs.parquet",root/"selection.csv"
        pd.DataFrame(bib).to_parquet(b,index=False)
        pd.DataFrame(refs).to_parquet(f,index=False)
        pd.DataFrame(chosen).to_csv(s,index=False)
        return papers,b,f,s

    def test_m3_manual_notebook_and_model_pipeline(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            papers,bib,refs,sel=self.fixture(root)
            ns={}
            previous=Path.cwd()
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    for c in cells("milestone3.ipynb"):
                        if c["cell_type"]!="code":continue
                        s="".join(c["source"])
                        execute(c,ns)
                        if "# ===== CONFIG" in s:
                            ns.update(USE_DRIVE=False, INSTALL_DEPENDENCIES=False, INTERACTIVE_MATCHING=False,
                                      PAPERS=papers, REPO_DIR=str(ROOT), BIBTEX_DIR=str(bib), REFERENCES_PARQUET=str(refs),
                                      SELECTION_CSV=str(sel), OUTPUT_DIR=str(root/"sheets"), FILLED_DIR=str(root/"filled"), LABELS_OUT=str(root/"manual.csv"))
                        if "shutil.copy2(source, target)" in s:
                            for paper in papers:
                                p=root/"filled"/f"{paper}.csv"
                                frame=pd.read_csv(p,dtype=str,keep_default_na=False)
                                frame["ref_arxiv_id"]=[f"2001.{int(k[1:])+1:05d}" for k in frame.citation_key]
                                frame.to_csv(p,index=False)
                    self.assertEqual(len(pd.read_csv(root/"manual.csv")),100)
                    normalize_labels([root/"manual.csv"],root/"labels.csv")
                    n=export_features(bib,refs,sel,root/"features")
                    full=build_features(build_pairs(pd.read_parquet(bib),pd.read_parquet(refs)))
                    actual=pd.read_parquet(root/"features")
                    self.assertEqual(n,len(full))
                    pd.testing.assert_frame_equal(actual.reset_index(drop=True),full.reset_index(drop=True))
                    with self.assertRaises(FileExistsError):export_features(bib,refs,sel,root/"features")
                    for module,extra in [("train",["--out-dir",str(root/"models")]),("predict",["--model",str(root/"models/lgbm_ranker.txt"),"--feature-cols",str(root/"models/feature_cols.json"),"--out-dir",str(root/"predictions")])]:
                        result=subprocess.run([sys.executable,"-m",f"src.matcher.{module}","--features",str(root/"features"),"--labels",str(root/"labels.csv"),"--selection",str(sel),*extra],cwd=ROOT,capture_output=True,text=True)
                        self.assertEqual(result.returncode,0,result.stdout+result.stderr)
                    self.assertTrue(list((root/"predictions").glob("*.parquet")))
            finally:
                os.chdir(previous)

    def test_normalize_rejects_conflicts_and_feature_export_cleans_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            _,bib,refs,sel=self.fixture(root)
            a=pd.DataFrame([dict(arxiv_id="2602.11000",citation_key="k",ref_arxiv_id="none",source="manual")])
            a.to_csv(root/"a.csv",index=False)
            a.assign(ref_arxiv_id="2001.00001").to_csv(root/"b.csv",index=False)
            with self.assertRaises(ValueError):normalize_labels([root/"a.csv",root/"b.csv"],root/"merged.csv")
            with patch("src.matcher.workflow.build_features",side_effect=RuntimeError("interrupted")):
                with self.assertRaises(RuntimeError):export_features(bib,refs,sel,root/"features")
            self.assertFalse((root/"features").exists())
            self.assertFalse(list(root.glob(".features-*")))
