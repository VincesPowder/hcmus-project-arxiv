"""Milestone 3 - Generate final `predictions` sharded Parquet table.

Loads a trained LightGBM LambdaRank model, scores all candidate pairs in
active `train`/`valid`/`test` partitions (excluding `reserve`/`dropped`),
and writes the 9-column `predictions` table conforming to the Hugging Face schema.

Supports single LightGBM model inference or multi-model CV/family ensemble
(via `ensemble_config.json`) with optional Dustbin Sinkhorn post-processing.
"""
from __future__ import annotations

# Support both python -m src... and direct script execution.
if __package__ in (None, ""):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import json
from pathlib import Path
from typing import Iterable

import lightgbm as lgb
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from src.matcher.evaluate import CAND_COLS
from src.matcher.text_clean import canonical_arxiv_id
from src.matcher.train import apply_sinkhorn_postproc, standardize_scores

try:
    import xgboost as xgb
except ImportError:
    xgb = None

try:
    from catboost import CatBoostRanker
except ImportError:
    CatBoostRanker = None

PREDICTIONS_SCHEMA = pa.schema(
    [
        pa.field("arxiv_id", pa.string(), nullable=False),
        pa.field("partition", pa.dictionary(pa.int8(), pa.string()), nullable=False),
        pa.field("citation_key", pa.string(), nullable=False),
        pa.field("groundtruth_arxiv_id", pa.string(), nullable=True),
        pa.field("cand_1", pa.string(), nullable=True),
        pa.field("cand_2", pa.string(), nullable=True),
        pa.field("cand_3", pa.string(), nullable=True),
        pa.field("cand_4", pa.string(), nullable=True),
        pa.field("cand_5", pa.string(), nullable=True),
    ]
)


def _read_table(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if p.is_dir() or p.suffix.lower() == ".parquet":
        return pd.read_parquet(p)
    return pd.read_csv(p, dtype=str)


def _canon_id(val: object) -> str:
    s = str(val).strip()
    return canonical_arxiv_id(s) or s


def _score_ensemble(df: pd.DataFrame, config_path: Path) -> np.ndarray:
    cfg = json.loads(config_path.read_text(encoding="utf-8"))
    base_dir = config_path.parent
    feature_cols = cfg["feature_cols"]
    fill_zero = bool(cfg.get("fill_nan_zero", False))
    X = df[feature_cols].fillna(0.0) if fill_zero else df[feature_cols]

    total_scores = np.zeros(len(df), dtype=np.float64)
    total_weight = 0.0

    for member in cfg["members"]:
        m_type = member["type"]
        m_path = base_dir / member["path"]
        weight = float(member["weight"])
        mu = float(member["mean"])
        sd = float(member["std"])

        if m_type == "lightgbm":
            booster = lgb.Booster(model_file=str(m_path))
            raw = booster.predict(X)
        elif m_type == "xgboost":
            if xgb is None:
                raise RuntimeError("xgboost is required to load xgb_ranker in ensemble_config.json.")
            booster = xgb.Booster()
            booster.load_model(str(m_path))
            raw = booster.predict(xgb.DMatrix(X))
        elif m_type == "catboost":
            if CatBoostRanker is None:
                raise RuntimeError("catboost is required to load catboost_ranker in ensemble_config.json.")
            model = CatBoostRanker()
            model.load_model(str(m_path))
            raw = model.predict(X)
        else:
            raise ValueError(f"Unsupported ensemble member type: {m_type}")

        z_scores, _, _ = standardize_scores(raw, mu, sd)
        total_scores += weight * z_scores
        total_weight += weight

    if total_weight > 0:
        total_scores /= total_weight

    sk = cfg.get("sinkhorn", {})
    if sk.get("enabled", False):
        total_scores = apply_sinkhorn_postproc(
            df,
            total_scores,
            alpha=float(sk.get("alpha", 0.0)),
            blend=float(sk.get("blend", 0.0)),
            temp=float(sk.get("temp", 1.0)),
            n_iters=int(sk.get("n_iters", 15)),
        )
    return total_scores


def generate_predictions(
    features_path: str | Path,
    selection_path: str | Path,
    model_path: str | Path,
    feature_cols_path: str | Path,
    labels_path: str | Path | None = None,
    owner: str | None = None,
    ensemble_config_path: str | Path | None = None,
    fill_nan_zero: bool = False,
) -> pd.DataFrame:
    """Score candidate pairs and return the 9-column predictions DataFrame."""
    feats = _read_table(features_path)
    selection = pd.read_csv(selection_path, dtype=str)

    feats["arxiv_id"] = feats["arxiv_id"].astype(str).str.strip()
    feats["citation_key"] = feats["citation_key"].astype(str).str.strip()
    feats["ref_arxiv_id"] = feats["ref_arxiv_id"].map(_canon_id)
    selection["arxiv_id"] = selection["arxiv_id"].astype(str).str.strip()

    drop_pre = [c for c in ("partition", "kind", "owner") if c in feats.columns]
    if drop_pre:
        feats = feats.drop(columns=drop_pre)

    sel_active = selection[selection["partition"].isin(["train", "valid", "test"])].copy()
    if owner:
        sel_active = sel_active[sel_active["owner"].astype(str).str.strip() == str(owner).strip()]
    sel_active = sel_active[["arxiv_id", "partition"]].drop_duplicates(subset=["arxiv_id"])

    df = feats.merge(sel_active, on="arxiv_id", how="inner")
    df = df.drop_duplicates(subset=["arxiv_id", "citation_key", "ref_arxiv_id"]).reset_index(drop=True)

    schema_cols = [f.name for f in PREDICTIONS_SCHEMA]
    if df.empty:
        return pd.DataFrame(columns=schema_cols)

    if labels_path:
        labels = pd.read_csv(labels_path, dtype=str)
        labels["arxiv_id"] = labels["arxiv_id"].astype(str).str.strip()
        labels["citation_key"] = labels["citation_key"].astype(str).str.strip()
        labels["groundtruth_arxiv_id"] = labels["groundtruth_arxiv_id"].map(_canon_id)
        labels = labels[labels["groundtruth_arxiv_id"].ne("") & labels["groundtruth_arxiv_id"].notna()]
        labels = labels[["arxiv_id", "citation_key", "groundtruth_arxiv_id"]].drop_duplicates(
            subset=["arxiv_id", "citation_key"]
        )
        df = df.merge(labels, on=["arxiv_id", "citation_key"], how="left")
    else:
        df["groundtruth_arxiv_id"] = None

    if ensemble_config_path:
        df["_score"] = _score_ensemble(df, Path(ensemble_config_path))
    else:
        booster = lgb.Booster(model_file=str(model_path))
        feature_cols = json.loads(Path(feature_cols_path).read_text(encoding="utf-8"))
        X = df[feature_cols].fillna(0.0) if fill_nan_zero else df[feature_cols]
        df["_score"] = booster.predict(X)

    df.sort_values(
        ["arxiv_id", "citation_key", "_score", "ref_arxiv_id"],
        ascending=[True, True, False, True],
        kind="mergesort",
        inplace=True,
    )

    top5 = df.groupby(["arxiv_id", "citation_key"], sort=False).head(5).copy()
    top5["_rank"] = top5.groupby(["arxiv_id", "citation_key"], sort=False).cumcount() + 1

    meta = top5.drop_duplicates(subset=["arxiv_id", "citation_key"])[
        ["arxiv_id", "partition", "citation_key", "groundtruth_arxiv_id"]
    ].reset_index(drop=True)
    meta["groundtruth_arxiv_id"] = meta["groundtruth_arxiv_id"].where(
        meta["groundtruth_arxiv_id"].notna() & (meta["groundtruth_arxiv_id"].astype(str).str.strip() != ""),
        None,
    )

    pivoted = (
        top5.pivot(index=["arxiv_id", "citation_key"], columns="_rank", values="ref_arxiv_id")
        .rename(columns={i: f"cand_{i}" for i in range(1, 6)})
        .reset_index()
    )
    for col in CAND_COLS:
        if col not in pivoted.columns:
            pivoted[col] = None
        else:
            pivoted[col] = pivoted[col].where(pivoted[col].notna(), None)

    out = meta.merge(pivoted[["arxiv_id", "citation_key", *CAND_COLS]], on=["arxiv_id", "citation_key"], how="left")
    return out[schema_cols]


def write_sharded_parquet(df: pd.DataFrame, out_dir: Path, shard_size: int = 50000) -> list[Path]:
    """Write predictions DataFrame into sharded Parquet files matching Hugging Face schema."""
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    if df.empty:
        table = pa.Table.from_pandas(df, schema=PREDICTIONS_SCHEMA, preserve_index=False)
        target = out_dir / "predictions-00000.parquet"
        pq.write_table(table, target)
        return [target]

    for idx, start in enumerate(range(0, len(df), shard_size)):
        chunk = df.iloc[start : start + shard_size]
        table = pa.Table.from_pandas(chunk, schema=PREDICTIONS_SCHEMA, preserve_index=False)
        target = out_dir / f"predictions-{idx:05d}.parquet"
        pq.write_table(table, target)
        written.append(target)
    return written


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Milestone 3 predictions Parquet shards.")
    parser.add_argument("--features", required=True, help="Path to pairs+features Parquet dir/file or CSV.")
    parser.add_argument("--selection", default="src/matcher/selection/selection.csv", help="Path to selection.csv.")
    parser.add_argument("--model", default="work_m3/models/lgbm_ranker.txt", help="Path to trained LightGBM model.")
    parser.add_argument("--feature-cols", default="work_m3/models/feature_cols.json", help="Path to feature_cols.json.")
    parser.add_argument("--ensemble-config", default=None, help="Optional ensemble_config.json from train.py.")
    parser.add_argument("--fill-nan-zero", action="store_true", help="Fill NaNs with 0.0 for legacy models.")
    parser.add_argument("--labels", default=None, help="Optional merged labels.csv for groundtruth_arxiv_id.")
    parser.add_argument("--owner", default=None, help="Optional MSSV owner filter for per-member HF dataset.")
    parser.add_argument("--out-dir", default="work_m3/predictions", help="Directory to write sharded Parquet files.")
    parser.add_argument("--shard-size", type=int, default=50000, help="Rows per Parquet shard.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    pred_df = generate_predictions(
        features_path=args.features,
        selection_path=args.selection,
        model_path=args.model,
        feature_cols_path=args.feature_cols,
        labels_path=args.labels,
        owner=args.owner,
        ensemble_config_path=args.ensemble_config,
        fill_nan_zero=args.fill_nan_zero,
    )
    shards = write_sharded_parquet(pred_df, Path(args.out_dir), shard_size=args.shard_size)
    print(f"Wrote {len(pred_df):,} prediction rows across {len(shards)} shard(s) in {args.out_dir}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())