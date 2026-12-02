"""Milestone 3 - Model Training, Baselines, Ensembling, and Feature Ablation Study.

Trains and compares:
1. Heuristic Baseline (single strongest similarity feature)
2. Binary Classification Baselines (LogisticRegression, LGBMClassifier)
3. Learning-to-Rank Models:
   - LightGBM Ranker (lambdarank / rank_xendcg, manual weighting, in-place ID-Dropout)
   - LightGBM GroupKFold CV Ensemble
   - XGBoost Ranker (rank:map) and CatBoost Ranker (QuerySoftMax) if installed
   - Validation-weighted Multi-Family Ensemble + Dustbin Sinkhorn OT post-processing
4. Zero-ID Stress Test, Feature-Group Ablation Study, and optional 2-Stage Semantic Rerank
"""
from __future__ import annotations

# Support both python -m src... and direct script execution.
if __package__ in (None, ""):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import argparse
import inspect
import json
import time
import warnings
from pathlib import Path
from typing import Iterable

import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from src.matcher.evaluate import CAND_COLS, evaluate_predictions, extract_errors
from src.matcher.text_clean import canonical_arxiv_id

try:
    import xgboost as xgb
except ImportError:
    xgb = None

try:
    from catboost import CatBoostRanker, Pool as CatBoostPool
except ImportError:
    CatBoostRanker = None
    CatBoostPool = None

warnings.filterwarnings("ignore", message=".*The argument 'eval_set' is deprecated.*")

ID_AND_META_COLS = {
    "arxiv_id",
    "citation_key",
    "ref_arxiv_id",
    "groundtruth_arxiv_id",
    "partition",
    "kind",
    "owner",
    "slot",
    "tier",
    "label",
    "label_source",
}

ARXIV_ID_FEATURE_COLS = ("entry_has_arxiv_id", "id_match", "id_conflict")

DEFAULT_SEARCH_GRID = [
    {
        "name": "lambdarank_reg_lr03",
        "objective": "lambdarank",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.6,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 1.0,
        "id_dropout": 0.0,
    },
    {
        "name": "lambdarank_manual_w10",
        "objective": "lambdarank",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.5,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 10.0,
        "id_dropout": 0.0,
    },
    {
        "name": "lambdarank_iddrop60",
        "objective": "lambdarank",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.5,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 10.0,
        "id_dropout": 0.6,
    },
    {
        "name": "xendcg_subcol50",
        "objective": "rank_xendcg",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.5,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 1.0,
        "id_dropout": 0.0,
    },
    {
        "name": "xendcg_manual_w10",
        "objective": "rank_xendcg",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.5,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 10.0,
        "id_dropout": 0.0,
    },
    {
        "name": "xendcg_iddrop60",
        "objective": "rank_xendcg",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.5,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 10.0,
        "id_dropout": 0.6,
    },
]


def _read_table(path: str | Path) -> pd.DataFrame:
    p = Path(path)
    if p.is_dir() or p.suffix.lower() == ".parquet":
        return pd.read_parquet(p)
    return pd.read_csv(p, dtype=str)


def _canon_id(val: object) -> str:
    s = str(val).strip()
    return canonical_arxiv_id(s) or s


def _source_mrr(eval_report: dict, key: str) -> float | None:
    entry = eval_report.get("by_partition_and_source", {}).get(key)
    return float(entry["mrr_at_5"]) if entry and entry.get("n_queries", 0) > 0 else None


def _fmt_opt(val: float | None) -> str:
    return f"{val:.4f}" if val is not None else "  N/A "


def _prep_matrix(df: pd.DataFrame, feature_cols: list[str], fill_nan_zero: bool = False) -> pd.DataFrame:
    X = df[feature_cols]
    return X.fillna(0.0) if fill_nan_zero else X


def load_training_frame(
    features_path: str | Path,
    labels_path: str | Path,
    selection_path: str | Path,
) -> tuple[pd.DataFrame, list[str], pd.DataFrame, pd.DataFrame]:
    """Load labeled pairs plus full per-paper pair matrices for valid and test."""
    feats = _read_table(features_path)
    labels = pd.read_csv(labels_path, dtype=str)
    selection = pd.read_csv(selection_path, dtype=str)

    feats["arxiv_id"] = feats["arxiv_id"].astype(str).str.strip()
    feats["citation_key"] = feats["citation_key"].astype(str).str.strip()
    feats["ref_arxiv_id"] = feats["ref_arxiv_id"].map(_canon_id)

    labels["arxiv_id"] = labels["arxiv_id"].astype(str).str.strip()
    labels["citation_key"] = labels["citation_key"].astype(str).str.strip()
    labels["groundtruth_arxiv_id"] = labels["groundtruth_arxiv_id"].map(_canon_id)
    labels = labels[labels["groundtruth_arxiv_id"].ne("") & labels["groundtruth_arxiv_id"].notna()].copy()

    selection["arxiv_id"] = selection["arxiv_id"].astype(str).str.strip()

    drop_pre = [c for c in ("partition", "kind", "owner") if c in feats.columns]
    if drop_pre:
        feats = feats.drop(columns=drop_pre)

    sel_active = selection[selection["partition"].isin(["train", "valid", "test"])][
        ["arxiv_id", "partition", "kind"]
    ].drop_duplicates(subset=["arxiv_id"])

    lbl_cols = ["arxiv_id", "citation_key", "groundtruth_arxiv_id"]
    if "label_source" in labels.columns:
        lbl_cols.append("label_source")
    labels_clean = labels[lbl_cols].drop_duplicates(subset=["arxiv_id", "citation_key"])

    feats_active = feats.merge(sel_active, on="arxiv_id", how="inner")
    feats_active = feats_active.drop_duplicates(subset=["arxiv_id", "citation_key", "ref_arxiv_id"])

    valid_full = feats_active[feats_active["partition"] == "valid"].sort_values(
        ["arxiv_id", "citation_key", "ref_arxiv_id"]
    ).reset_index(drop=True)
    test_full = feats_active[feats_active["partition"] == "test"].sort_values(
        ["arxiv_id", "citation_key", "ref_arxiv_id"]
    ).reset_index(drop=True)

    df = feats_active.merge(labels_clean, on=["arxiv_id", "citation_key"], how="inner")

    fallback_source = df["kind"].map(lambda k: "manual" if str(k).startswith("manual") else "auto")
    if "label_source" not in df.columns:
        df["label_source"] = fallback_source
    else:
        df["label_source"] = df["label_source"].where(
            df["label_source"].notna() & df["label_source"].astype(str).str.strip().ne(""),
            fallback_source,
        )

    df["label"] = (df["ref_arxiv_id"] == df["groundtruth_arxiv_id"]).astype(int)
    df.sort_values(["partition", "arxiv_id", "citation_key", "ref_arxiv_id"], inplace=True)
    df.reset_index(drop=True, inplace=True)

    feature_cols = [
        c
        for c in df.columns
        if c not in ID_AND_META_COLS and pd.api.types.is_numeric_dtype(df[c])
    ]
    if not feature_cols:
        raise ValueError("No numeric feature columns detected in features table.")

    return df, feature_cols, valid_full, test_full


def scores_to_predictions(df_part: pd.DataFrame, scores: np.ndarray) -> pd.DataFrame:
    """Convert pair-level scores into top-5 ranked candidates per (arxiv_id, citation_key)."""
    meta_cols = ["arxiv_id", "partition", "citation_key", "groundtruth_arxiv_id"]
    if "label_source" in df_part.columns:
        meta_cols.append("label_source")

    out_cols = ["arxiv_id", "partition", "citation_key", "groundtruth_arxiv_id", *CAND_COLS]
    if "label_source" in meta_cols:
        out_cols.append("label_source")

    if df_part.empty:
        return pd.DataFrame(columns=out_cols)

    scored = df_part[meta_cols + ["ref_arxiv_id"]].copy()
    scored["_score"] = scores
    scored.sort_values(
        ["arxiv_id", "citation_key", "_score", "ref_arxiv_id"],
        ascending=[True, True, False, True],
        kind="mergesort",
        inplace=True,
    )

    top5 = scored.groupby(["arxiv_id", "citation_key"], sort=False).head(5).copy()
    top5["_rank"] = top5.groupby(["arxiv_id", "citation_key"], sort=False).cumcount() + 1

    meta = top5.drop_duplicates(subset=["arxiv_id", "citation_key"])[meta_cols].reset_index(drop=True)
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
    return out[out_cols]


def _group_sizes(df_part: pd.DataFrame) -> list[int]:
    return df_part.groupby(["arxiv_id", "citation_key"], sort=False).size().tolist()


def _query_ids(df_part: pd.DataFrame) -> np.ndarray:
    return df_part.groupby(["arxiv_id", "citation_key"], sort=False).ngroup().to_numpy(dtype=np.int32)


def _filter_positive_queries(df_part: pd.DataFrame) -> tuple[pd.DataFrame, int]:
    """Keep only queries with at least one positive candidate."""
    if df_part.empty:
        return df_part, 0
    has_pos = df_part.groupby(["arxiv_id", "citation_key"], sort=False)["label"].transform("max") > 0
    n_dropped = int(df_part.loc[~has_pos, ["arxiv_id", "citation_key"]].drop_duplicates().shape[0])
    return df_part.loc[has_pos].reset_index(drop=True), n_dropped


def _query_weights(df_part: pd.DataFrame, manual_weight: float = 1.0) -> np.ndarray | None:
    if manual_weight == 1.0 or "label_source" not in df_part.columns:
        return None
    return np.where(df_part["label_source"].to_numpy() == "manual", float(manual_weight), 1.0)


def _group_level_weights(df_part: pd.DataFrame, manual_weight: float = 1.0) -> np.ndarray | None:
    if manual_weight == 1.0 or "label_source" not in df_part.columns:
        return None
    first_src = df_part.groupby(["arxiv_id", "citation_key"], sort=False)["label_source"].first().to_numpy()
    return np.where(first_src == "manual", float(manual_weight), 1.0)


def _apply_id_dropout_inplace(df_train: pd.DataFrame, rate: float, seed: int = 42) -> pd.DataFrame:
    """Mask arXiv ID features to zero in-place on a random fraction of auto queries."""
    if rate <= 0.0 or df_train.empty:
        return df_train
    id_cols = [c for c in ARXIV_ID_FEATURE_COLS if c in df_train.columns]
    if not id_cols:
        return df_train

    out = df_train.copy()
    has_id_col = "entry_has_arxiv_id" if "entry_has_arxiv_id" in out.columns else id_cols[0]
    eligible = out[has_id_col].fillna(0.0) > 0
    if "label_source" in out.columns:
        eligible = eligible & (out["label_source"] == "auto")

    qids = _query_ids(out)
    eligible_qids = np.unique(qids[eligible.to_numpy()])
    if len(eligible_qids) == 0:
        return out

    n_mask = max(1, int(round(len(eligible_qids) * min(rate, 1.0))))
    rng = np.random.default_rng(seed)
    chosen_qids = rng.choice(eligible_qids, size=n_mask, replace=False)
    row_mask = np.isin(qids, chosen_qids)

    for col in id_cols:
        out.loc[row_mask, col] = 0.0
    return out


def _mask_id_features(df_part: pd.DataFrame) -> pd.DataFrame:
    out = df_part.copy()
    for col in ARXIV_ID_FEATURE_COLS:
        if col in out.columns:
            out[col] = 0.0
    return out


def compute_listwise_ce(y_true: np.ndarray, y_pred: np.ndarray, group_sizes: list[int]) -> float:
    """Compute listwise softmax cross-entropy across query groups."""
    total_loss = 0.0
    n_groups = 0
    offset = 0
    y_pred_f = np.asarray(y_pred, dtype=np.float64)
    y_true_a = np.asarray(y_true)

    for size in group_sizes:
        end = offset + size
        yt = y_true_a[offset:end]
        yp = y_pred_f[offset:end]
        offset = end
        pos_mask = yt > 0
        if not np.any(pos_mask):
            continue
        m = float(np.max(yp))
        lse = m + float(np.log(np.sum(np.exp(yp - m))))
        total_loss += float(np.mean(lse - yp[pos_mask]))
        n_groups += 1

    return total_loss / n_groups if n_groups else 0.0


def standardize_scores(
    scores: np.ndarray,
    mean: float | None = None,
    std: float | None = None,
) -> tuple[np.ndarray, float, float]:
    """Scale scores to unit variance using global statistics."""
    arr = np.asarray(scores, dtype=np.float64)
    mu = float(np.mean(arr)) if mean is None else float(mean)
    sd = float(np.std(arr)) if std is None else float(std)
    if sd < 1e-8:
        sd = 1.0
    return (arr - mu) / sd, mu, sd


def compute_normalized_ranking_stats(
    y_true: np.ndarray,
    y_pred: np.ndarray,
    group_sizes: list[int],
) -> tuple[float, float]:
    """Return scale-invariant (norm_list_ce, norm_margin) on unit-variance standardized scores."""
    z_scores, _, _ = standardize_scores(y_pred)
    norm_ce = compute_listwise_ce(y_true, z_scores, group_sizes)

    margins = []
    offset = 0
    y_true_a = np.asarray(y_true)
    for size in group_sizes:
        end = offset + size
        yt = y_true_a[offset:end]
        zp = z_scores[offset:end]
        offset = end
        pos_mask = yt > 0
        neg_mask = ~pos_mask
        if np.any(pos_mask) and np.any(neg_mask):
            margins.append(float(np.max(zp[pos_mask]) - np.max(zp[neg_mask])))

    norm_margin = float(np.mean(margins)) if margins else 0.0
    return norm_ce, norm_margin


def _make_list_ce_feval(group_sizes: list[int]):
    expected = int(sum(group_sizes))

    def _eval_list_ce(y_true: np.ndarray, y_pred: np.ndarray):
        if len(y_true) != expected:
            return "list_ce", 0.0, False
        loss = compute_listwise_ce(y_true, y_pred, group_sizes)
        return "list_ce", loss, False

    return _eval_list_ce


def _make_early_stopping(stopping_rounds: int, min_delta: float = 1e-4):
    kwargs: dict = {"stopping_rounds": stopping_rounds, "verbose": False}
    if "min_delta" in inspect.signature(lgb.early_stopping).parameters:
        kwargs["min_delta"] = min_delta
    return lgb.early_stopping(**kwargs)


def _logsumexp(arr: np.ndarray, axis: int) -> np.ndarray:
    m = np.max(arr, axis=axis, keepdims=True)
    return m + np.log(np.sum(np.exp(arr - m), axis=axis, keepdims=True))


def apply_sinkhorn_postproc(
    df_pairs: pd.DataFrame,
    scores: np.ndarray,
    alpha: float = 0.0,
    blend: float = 0.25,
    temp: float = 1.0,
    n_iters: int = 15,
) -> np.ndarray:
    """Apply Dustbin Log-Sinkhorn OT per paper over the full m x n pair matrix."""
    scores_arr = np.asarray(scores, dtype=np.float64)
    if df_pairs.empty or blend <= 0.0:
        return scores_arr.copy()

    out = scores_arr.copy()
    work = df_pairs[["arxiv_id", "citation_key", "ref_arxiv_id"]].copy()
    work["_pos"] = np.arange(len(df_pairs))

    for _, grp in work.groupby("arxiv_id", sort=False):
        pos = grp["_pos"].to_numpy()
        rows, row_uniques = pd.factorize(grp["citation_key"], sort=False)
        cols, col_uniques = pd.factorize(grp["ref_arxiv_id"], sort=False)
        m, n = len(row_uniques), len(col_uniques)
        if m < 2 or n < 2:
            continue

        mat = np.full((m, n), -1e9, dtype=np.float64)
        mat[rows, cols] = scores_arr[pos]

        log_p = np.full((m + 1, n + 1), float(alpha), dtype=np.float64)
        log_p[:m, :n] = mat / max(float(temp), 1e-4)

        log_a = np.log(np.concatenate([np.ones(m), [float(n)]]))[:, None]
        log_b = np.log(np.concatenate([np.ones(n), [float(m)]]))[None, :]

        for _ in range(n_iters):
            log_p = log_p - _logsumexp(log_p, axis=1) + log_a
            log_p = log_p - _logsumexp(log_p, axis=0) + log_b

        sinkhorn_vals = log_p[rows, cols]
        out[pos] = (1.0 - blend) * scores_arr[pos] + blend * sinkhorn_vals

    return out


def _project_full_scores_to_labeled(
    df_full: pd.DataFrame,
    full_scores: np.ndarray,
    df_labeled: pd.DataFrame,
) -> np.ndarray:
    score_df = df_full[["arxiv_id", "citation_key", "ref_arxiv_id"]].copy()
    score_df["_s"] = full_scores
    merged = df_labeled[["arxiv_id", "citation_key", "ref_arxiv_id"]].merge(
        score_df, on=["arxiv_id", "citation_key", "ref_arxiv_id"], how="left"
    )
    return merged["_s"].fillna(-1e9).to_numpy(dtype=np.float64)


def _generate_weight_grid(n_families: int) -> list[tuple[float, ...]]:
    """Generate simplex weight candidates with step 0.2 plus uniform average."""
    if n_families == 1:
        return [(1.0,)]
    if n_families == 2:
        grid = [(round(i * 0.2, 2), round(1.0 - i * 0.2, 2)) for i in range(6)]
        grid.append((0.5, 0.5))
        return list(dict.fromkeys(grid))
    if n_families == 3:
        grid = []
        for a in range(6):
            for b in range(6 - a):
                c = 5 - a - b
                grid.append((round(a * 0.2, 2), round(b * 0.2, 2), round(c * 0.2, 2)))
        grid.append((1.0 / 3.0, 1.0 / 3.0, 1.0 / 3.0))
        return list(dict.fromkeys(grid))
    eq = tuple(1.0 / n_families for _ in range(n_families))
    corners = [tuple(1.0 if i == j else 0.0 for j in range(n_families)) for i in range(n_families)]
    return corners + [eq]


def _tune_family_weights(
    family_names: list[str],
    family_va_lbl: dict[str, np.ndarray],
    df_valid: pd.DataFrame,
    y_valid: np.ndarray,
    g_valid: list[int],
    selection_df: pd.DataFrame,
) -> dict[str, float]:
    """Select non-negative ensemble weights on VALID via (MRR@5, valid_manual, -norm_ce)."""
    arrays = [family_va_lbl[name] for name in family_names]
    best_weights = tuple(1.0 if i == 0 else 0.0 for i in range(len(family_names)))
    best_key = (-1.0, -1.0, -float("inf"))

    for weights in _generate_weight_grid(len(family_names)):
        blended = np.zeros_like(arrays[0], dtype=np.float64)
        for w, arr in zip(weights, arrays):
            if w > 0.0:
                blended += w * arr
        va_eval = evaluate_predictions(scores_to_predictions(df_valid, blended), selection_df=selection_df)
        va_o = float(va_eval["overall"]["mrr_at_5"])
        va_m = _source_mrr(va_eval, "valid_manual")
        norm_ce, _ = compute_normalized_ranking_stats(y_valid, blended, g_valid)
        key = (va_o, va_m if va_m is not None else -1.0, -norm_ce)
        if key > best_key:
            best_key = key
            best_weights = weights

    return {name: float(w) for name, w in zip(family_names, best_weights)}


def infer_feature_groups(feature_cols: list[str]) -> dict[str, list[str]]:
    """Group features by semantic category for ablation study."""
    groups = {
        "group_relative": [],
        "arxiv_id": [],
        "title": [],
        "author": [],
        "year": [],
        "paper_context": [],
        "other": [],
    }
    matched_any: set[str] = set()
    for col in feature_cols:
        low = col.lower()
        is_rel = any(
            tok in low
            for tok in ("_rank", "_gap_best", "_by_ref", "rel_", "rank_", "diff_", "zscore", "margin", "norm_")
        )
        if is_rel:
            groups["group_relative"].append(col)
            matched_any.add(col)
        if "arxiv" in low or low.startswith("id_") or low.endswith("_id"):
            groups["arxiv_id"].append(col)
            matched_any.add(col)
        if "title" in low:
            groups["title"].append(col)
            matched_any.add(col)
        if "author" in low or "surname" in low:
            groups["author"].append(col)
            matched_any.add(col)
        if "year" in low or "date" in low or low == "ref_after_pub":
            groups["year"].append(col)
            matched_any.add(col)
        if "in_paper" in low:
            groups["paper_context"].append(col)
            matched_any.add(col)

    for col in feature_cols:
        if col not in matched_any:
            groups["other"].append(col)

    return {k: v for k, v in groups.items() if v}


def train_lgbm_ranker(
    df_train: pd.DataFrame,
    df_valid: pd.DataFrame,
    feature_cols: list[str],
    params: dict | None = None,
    random_state: int = 42,
    stopping_rounds: int = 50,
    fill_nan_zero: bool = False,
) -> lgb.LGBMRanker:
    """Train LightGBM ranker with early stopping on validation listwise cross-entropy."""
    cfg = dict(DEFAULT_SEARCH_GRID[2])
    if params:
        cfg.update(params)

    manual_weight = float(cfg.pop("manual_weight", 1.0))
    id_dropout = float(cfg.pop("id_dropout", 0.0))
    cfg.pop("name", None)
    objective = cfg.get("objective", "lambdarank")

    tr_df = _apply_id_dropout_inplace(df_train, rate=id_dropout, seed=random_state) if id_dropout > 0 else df_train

    X_train = _prep_matrix(tr_df, feature_cols, fill_nan_zero)
    y_train = tr_df["label"].to_numpy()
    g_train = _group_sizes(tr_df)
    w_train = _query_weights(tr_df, manual_weight=manual_weight)

    X_valid = _prep_matrix(df_valid, feature_cols, fill_nan_zero)
    y_valid = df_valid["label"].to_numpy()
    g_valid = _group_sizes(df_valid)

    model_kwargs: dict = {
        "objective": objective,
        "metric": "None",
        "n_estimators": cfg.get("n_estimators", 550),
        "learning_rate": cfg.get("learning_rate", 0.03),
        "num_leaves": cfg.get("num_leaves", 31),
        "max_depth": cfg.get("max_depth", 6),
        "min_child_samples": cfg.get("min_child_samples", 40),
        "subsample": cfg.get("subsample", 0.8),
        "subsample_freq": cfg.get("subsample_freq", 1),
        "colsample_bytree": cfg.get("colsample_bytree", 0.5),
        "reg_alpha": cfg.get("reg_alpha", 1.0),
        "reg_lambda": cfg.get("reg_lambda", 5.0),
        "random_state": random_state,
        "n_jobs": -1,
        "verbose": -1,
    }
    if objective == "lambdarank":
        model_kwargs["lambdarank_truncation_level"] = 5

    model = lgb.LGBMRanker(**model_kwargs)
    model.fit(
        X_train,
        y_train,
        sample_weight=w_train,
        group=g_train,
        eval_set=[(X_valid, y_valid)],
        eval_group=[g_valid],
        eval_metric=_make_list_ce_feval(g_valid),
        callbacks=[_make_early_stopping(stopping_rounds=stopping_rounds, min_delta=1e-4)],
    )
    return model


def train_lgbm_binary_baseline(
    df_train: pd.DataFrame,
    df_valid: pd.DataFrame,
    feature_cols: list[str],
    random_state: int = 42,
    fill_nan_zero: bool = False,
) -> lgb.LGBMClassifier:
    """Train pointwise LightGBM binary classifier baseline."""
    y_train = df_train["label"].to_numpy()
    n_pos = max(1, int(y_train.sum()))
    n_neg = max(1, int(len(y_train) - n_pos))

    clf = lgb.LGBMClassifier(
        objective="binary",
        metric="binary_logloss",
        scale_pos_weight=min(n_neg / n_pos, 50.0),
        n_estimators=550,
        learning_rate=0.03,
        num_leaves=31,
        max_depth=6,
        min_child_samples=40,
        subsample=0.8,
        subsample_freq=1,
        colsample_bytree=0.8,
        reg_alpha=1.0,
        reg_lambda=5.0,
        random_state=random_state,
        n_jobs=-1,
        verbose=-1,
    )
    clf.fit(
        _prep_matrix(df_train, feature_cols, fill_nan_zero),
        y_train,
        eval_set=[(_prep_matrix(df_valid, feature_cols, fill_nan_zero), df_valid["label"].to_numpy())],
        callbacks=[_make_early_stopping(stopping_rounds=50, min_delta=1e-4)],
    )
    return clf


def train_xgb_ranker(
    df_train: pd.DataFrame,
    df_valid: pd.DataFrame,
    feature_cols: list[str],
    manual_weight: float = 10.0,
    id_dropout: float = 0.6,
    random_state: int = 42,
    fill_nan_zero: bool = False,
):
    """Train XGBoost ranker optimizing rank:map with listwise CE early stopping."""
    if xgb is None:
        return None

    tr_df = _apply_id_dropout_inplace(df_train, rate=id_dropout, seed=random_state) if id_dropout > 0 else df_train
    dtrain = xgb.DMatrix(_prep_matrix(tr_df, feature_cols, fill_nan_zero), label=tr_df["label"].to_numpy())
    dtrain.set_group(_group_sizes(tr_df))
    w_grp = _group_level_weights(tr_df, manual_weight=manual_weight)
    if w_grp is not None:
        dtrain.set_weight(w_grp)

    g_valid = _group_sizes(df_valid)
    dvalid = xgb.DMatrix(_prep_matrix(df_valid, feature_cols, fill_nan_zero), label=df_valid["label"].to_numpy())
    dvalid.set_group(g_valid)

    def _xgb_list_ce(preds: np.ndarray, dmat):
        return "list_ce", compute_listwise_ce(dmat.get_label(), preds, g_valid)

    params = {
        "objective": "rank:map",
        "disable_default_eval_metric": 1,
        "learning_rate": 0.04,
        "max_depth": 6,
        "min_child_weight": 20,
        "subsample": 0.8,
        "colsample_bytree": 0.5,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "tree_method": "hist",
        "seed": random_state,
        "nthread": -1,
    }
    train_kwargs: dict = {
        "params": params,
        "dtrain": dtrain,
        "num_boost_round": 500,
        "evals": [(dvalid, "valid")],
        "early_stopping_rounds": 45,
        "verbose_eval": False,
    }
    sig = inspect.signature(xgb.train).parameters
    if "custom_metric" in sig:
        train_kwargs["custom_metric"] = _xgb_list_ce
    else:
        train_kwargs["feval"] = _xgb_list_ce
    if "maximize" in sig:
        train_kwargs["maximize"] = False

    return xgb.train(**train_kwargs)


def train_catboost_ranker(
    df_train: pd.DataFrame,
    df_valid: pd.DataFrame,
    feature_cols: list[str],
    manual_weight: float = 10.0,
    id_dropout: float = 0.6,
    random_state: int = 42,
    fill_nan_zero: bool = False,
):
    """Train CatBoost ranker with QuerySoftMax loss and feature subsampling (rsm)."""
    if CatBoostRanker is None or CatBoostPool is None:
        return None

    tr_df = _apply_id_dropout_inplace(df_train, rate=id_dropout, seed=random_state) if id_dropout > 0 else df_train
    w_tr = _query_weights(tr_df, manual_weight=manual_weight)

    tr_pool = CatBoostPool(
        data=_prep_matrix(tr_df, feature_cols, fill_nan_zero),
        label=tr_df["label"].to_numpy(dtype=np.float32),
        group_id=_query_ids(tr_df),
        group_weight=w_tr,
    )
    va_pool = CatBoostPool(
        data=_prep_matrix(df_valid, feature_cols, fill_nan_zero),
        label=df_valid["label"].to_numpy(dtype=np.float32),
        group_id=_query_ids(df_valid),
    )

    model = CatBoostRanker(
        loss_function="QuerySoftMax",
        eval_metric="QuerySoftMax",
        iterations=450,
        learning_rate=0.05,
        depth=6,
        rsm=0.5,
        l2_leaf_reg=8.0,
        random_seed=random_state,
        early_stopping_rounds=45,
        verbose=False,
    )
    model.fit(tr_pool, eval_set=va_pool, use_best_model=True)
    return model


def run_group_cv(
    df_train: pd.DataFrame,
    feature_cols: list[str],
    best_params: dict,
    selection_df: pd.DataFrame,
    out_dir: Path,
    n_splits: int = 5,
    random_state: int = 42,
    fill_nan_zero: bool = False,
) -> tuple[dict, list[lgb.LGBMRanker], list[str]]:
    """Run GroupKFold CV grouped by arxiv_id and save fold models with POSIX paths."""
    n_papers = int(df_train["arxiv_id"].nunique())
    effective_splits = min(n_splits, n_papers)
    if effective_splits < 2:
        return {"n_splits": 0, "skipped_reason": f"only {n_papers} unique paper(s) in train"}, [], []

    gkf = GroupKFold(n_splits=effective_splits)
    oof_scores = np.zeros(len(df_train), dtype=np.float64)
    fold_metrics = []
    fold_models: list[lgb.LGBMRanker] = []
    fold_paths: list[str] = []

    cv_dir = out_dir / "cv_folds"
    cv_dir.mkdir(parents=True, exist_ok=True)

    for fold_idx, (tr_idx, va_idx) in enumerate(
        gkf.split(df_train, df_train["label"], groups=df_train["arxiv_id"]), start=1
    ):
        tr_fold = df_train.iloc[tr_idx].reset_index(drop=True)
        va_fold = df_train.iloc[va_idx].reset_index(drop=True)

        fold_model = train_lgbm_ranker(
            tr_fold,
            va_fold,
            feature_cols,
            params=best_params,
            random_state=random_state + fold_idx,
            fill_nan_zero=fill_nan_zero,
        )
        fold_file = cv_dir / f"lgbm_fold_{fold_idx}.txt"
        fold_model.booster_.save_model(str(fold_file))
        fold_models.append(fold_model)
        fold_paths.append((Path("cv_folds") / fold_file.name).as_posix())

        preds = fold_model.predict(_prep_matrix(va_fold, feature_cols, fill_nan_zero))
        oof_scores[va_idx] = preds

        fold_eval = evaluate_predictions(scores_to_predictions(va_fold, preds), selection_df=selection_df)
        fold_mrr = float(fold_eval["overall"]["mrr_at_5"])
        fold_norm_ce, fold_margin = compute_normalized_ranking_stats(
            va_fold["label"].to_numpy(), preds, _group_sizes(va_fold)
        )
        best_iter = int(fold_model.best_iteration_ or fold_model.n_estimators)
        fold_metrics.append(
            {
                "fold": fold_idx,
                "n_papers": int(va_fold["arxiv_id"].nunique()),
                "n_queries": int(fold_eval["overall"]["n_queries"]),
                "best_iteration": best_iter,
                "mrr_at_5": fold_mrr,
                "norm_list_ce": fold_norm_ce,
                "norm_margin": fold_margin,
                "hits_at_1": float(fold_eval["overall"]["hits_at_1"]),
                "hits_at_5": float(fold_eval["overall"]["hits_at_5"]),
            }
        )
        print(
            f"  [CV Fold {fold_idx}/{effective_splits}] "
            f"papers={va_fold['arxiv_id'].nunique():4d} | iter={best_iter:4d} | "
            f"norm_ce={fold_norm_ce:.4f} | MRR@5={fold_mrr:.4f}"
        )

    oof_eval = evaluate_predictions(scores_to_predictions(df_train, oof_scores), selection_df=selection_df)
    mrr_list = [m["mrr_at_5"] for m in fold_metrics]
    summary = {
        "n_splits": effective_splits,
        "mean_fold_mrr_at_5": float(np.mean(mrr_list)),
        "std_fold_mrr_at_5": float(np.std(mrr_list)),
        "oof_overall": oof_eval["overall"],
        "oof_by_source": oof_eval.get("by_partition_and_source", {}),
        "folds": fold_metrics,
    }
    return summary, fold_models, fold_paths


def _low_margin_mask(df_part: pd.DataFrame, z_scores: np.ndarray, margin_threshold: float) -> np.ndarray:
    """True for rows belonging to queries whose top1 - top2 standardized score margin < threshold."""
    mask = np.zeros(len(df_part), dtype=bool)
    offset = 0
    for size in _group_sizes(df_part):
        end = offset + size
        if size >= 2:
            seg = z_scores[offset:end]
            top2 = np.partition(seg, -2)[-2:]
            if float(top2[1] - top2[0]) < margin_threshold:
                mask[offset:end] = True
        offset = end
    return mask


def run_semantic_rerank_bonus(
    df_valid: pd.DataFrame,
    valid_scores: np.ndarray,
    df_test: pd.DataFrame,
    test_scores: np.ndarray,
    bibtex_path: str | Path,
    references_path: str | Path,
    selection_df: pd.DataFrame,
    model_name: str,
    top_k: int = 10,
    gate_margin: float = 2.5,
) -> dict:
    """2-stage CPU bi-encoder reranker on top-K candidates (evaluated separately)."""
    try:
        from sentence_transformers import SentenceTransformer
    except ImportError as exc:
        raise RuntimeError(
            "Install sentence-transformers to use --semantic-model (pip install sentence-transformers)."
        ) from exc

    needed_ids = sorted(set(df_valid["arxiv_id"].tolist() + df_test["arxiv_id"].tolist()))

    def _load_subset(path: str | Path) -> pd.DataFrame:
        p = Path(path)
        if p.is_dir() or p.suffix.lower() == ".parquet":
            return pd.read_parquet(p, filters=[("arxiv_id", "in", needed_ids)])
        frame = pd.read_csv(p, dtype=str)
        return frame[frame["arxiv_id"].isin(needed_ids)].copy()

    def _fmt_authors(val) -> str:
        if val is None or (isinstance(val, float) and np.isnan(val)):
            return ""
        if isinstance(val, str):
            return val
        return ", ".join(str(x) for x in list(val)[:5])

    bib = _load_subset(bibtex_path)
    refs = _load_subset(references_path)
    bib["arxiv_id"] = bib["arxiv_id"].astype(str).str.strip()
    bib["citation_key"] = bib["citation_key"].astype(str).str.strip()
    refs["arxiv_id"] = refs["arxiv_id"].astype(str).str.strip()
    refs["ref_arxiv_id"] = refs["ref_arxiv_id"].map(_canon_id)

    entry_text = {
        (r["arxiv_id"], r["citation_key"]): f"{r.get('title') or ''}. {_fmt_authors(r.get('authors'))}".strip()
        for r in bib.drop_duplicates(["arxiv_id", "citation_key"]).to_dict("records")
    }
    ref_text = {
        (r["arxiv_id"], r["ref_arxiv_id"]): f"{r.get('ref_title') or ''}. {_fmt_authors(r.get('ref_authors'))}".strip()
        for r in refs.drop_duplicates(["arxiv_id", "ref_arxiv_id"]).to_dict("records")
    }

    encoder = SentenceTransformer(model_name, device="cpu")

    def _extract_topk_sem(df_part: pd.DataFrame, base_scores: np.ndarray) -> np.ndarray:
        tmp = df_part[["arxiv_id", "citation_key", "ref_arxiv_id"]].copy()
        tmp["_pos"] = np.arange(len(df_part))
        tmp["_s"] = base_scores
        topk = (
            tmp.sort_values(["arxiv_id", "citation_key", "_s"], ascending=[True, True, False], kind="mergesort")
            .groupby(["arxiv_id", "citation_key"], sort=False)
            .head(top_k)
        )
        e_keys = sorted({(a, k) for a, k in zip(topk["arxiv_id"], topk["citation_key"])})
        r_keys = sorted({(a, r) for a, r in zip(topk["arxiv_id"], topk["ref_arxiv_id"])})

        e_emb = encoder.encode([entry_text.get(k, "") for k in e_keys], normalize_embeddings=True, show_progress_bar=False)
        r_emb = encoder.encode([ref_text.get(k, "") for k in r_keys], normalize_embeddings=True, show_progress_bar=False)
        e_map = dict(zip(e_keys, e_emb))
        r_map = dict(zip(r_keys, r_emb))

        sem = np.zeros(len(df_part), dtype=np.float64)
        for pos, aid, ck, rid in zip(topk["_pos"], topk["arxiv_id"], topk["citation_key"], topk["ref_arxiv_id"]):
            sem[pos] = float(np.dot(e_map[(aid, ck)], r_map[(aid, rid)]))
        return sem

    va_sem = _extract_topk_sem(df_valid, valid_scores)
    te_sem = _extract_topk_sem(df_test, test_scores)

    va_z, _, _ = standardize_scores(valid_scores)
    te_z, _, _ = standardize_scores(test_scores)
    g_valid = _group_sizes(df_valid)
    y_valid = df_valid["label"].to_numpy()

    best_beta = 0.5
    best_key = (-1.0, -float("inf"))
    for beta in (0.25, 0.5, 1.0, 1.5):
        blended = va_z + beta * va_sem
        va_eval = evaluate_predictions(scores_to_predictions(df_valid, blended), selection_df=selection_df)
        norm_ce, _ = compute_normalized_ranking_stats(y_valid, blended, g_valid)
        key = (float(va_eval["overall"]["mrr_at_5"]), -norm_ce)
        if key > best_key:
            best_key = key
            best_beta = beta

    va_global = evaluate_predictions(scores_to_predictions(df_valid, va_z + best_beta * va_sem), selection_df=selection_df)
    te_global = evaluate_predictions(scores_to_predictions(df_test, te_z + best_beta * te_sem), selection_df=selection_df)

    va_gate = _low_margin_mask(df_valid, va_z, gate_margin)
    te_gate = _low_margin_mask(df_test, te_z, gate_margin)
    va_gated_scores = np.where(va_gate, va_z + best_beta * va_sem, va_z)
    te_gated_scores = np.where(te_gate, te_z + best_beta * te_sem, te_z)

    return {
        "model_name": model_name,
        "top_k": top_k,
        "best_beta": best_beta,
        "gate_margin": gate_margin,
        "test_gated_queries": int(df_test.loc[te_gate, ["arxiv_id", "citation_key"]].drop_duplicates().shape[0]),
        "valid": va_global,
        "test": te_global,
        "gated_valid": evaluate_predictions(scores_to_predictions(df_valid, va_gated_scores), selection_df=selection_df),
        "gated_test": evaluate_predictions(scores_to_predictions(df_test, te_gated_scores), selection_df=selection_df),
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train Milestone 3 baselines, rankers, and ensemble.")
    parser.add_argument("--features", required=True, help="Path to pairs+features Parquet dir/file or CSV.")
    parser.add_argument("--labels", required=True, help="Path to merged labels.csv.")
    parser.add_argument("--selection", default="src/matcher/selection/selection.csv", help="Path to selection.csv.")
    parser.add_argument("--baseline-col", default=None, help="Feature column for heuristic baseline.")
    parser.add_argument("--out-dir", default="work_m3/models", help="Output directory for model & reports.")
    parser.add_argument("--cv-folds", type=int, default=5, help="GroupKFold CV splits on train (0 to disable).")
    parser.add_argument("--skip-tuning", action="store_true", help="Skip hyperparameter search and use default config.")
    parser.add_argument("--fill-nan-zero", action="store_true", help="Fill NaNs with 0.0 (for legacy predict.py).")
    parser.add_argument("--no-sinkhorn", action="store_true", help="Disable Dustbin Sinkhorn post-processing.")
    parser.add_argument("--semantic-model", default=None, help="Optional SentenceTransformer model for CPU bonus rerank.")
    parser.add_argument("--bibtex", default=None, help="BibTeX table path (required only with --semantic-model).")
    parser.add_argument("--references", default=None, help="References table path (required only with --semantic-model).")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    started = time.perf_counter()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    fill_zero = bool(args.fill_nan_zero)

    df, feature_cols, valid_full, test_full = load_training_frame(args.features, args.labels, args.selection)
    selection_df = pd.read_csv(args.selection, dtype=str)

    df_train_raw = df[df["partition"] == "train"].copy()
    df_valid = df[df["partition"] == "valid"].reset_index(drop=True)
    df_test = df[df["partition"] == "test"].reset_index(drop=True)

    df_train, dropped_tr = _filter_positive_queries(df_train_raw)
    print(
        f"Loaded pairs -> train: {len(df_train):,} (dropped {dropped_tr} zero-pos queries), "
        f"valid: {len(df_valid):,}, test: {len(df_test):,}"
    )
    print(
        f"Papers -> train: {df_train['arxiv_id'].nunique()}, "
        f"valid: {df_valid['arxiv_id'].nunique()}, test: {df_test['arxiv_id'].nunique()}"
    )
    print(f"Detected {len(feature_cols)} features | native NaN={'OFF (fillna 0)' if fill_zero else 'ON'}")

    g_valid = _group_sizes(df_valid)
    y_valid = df_valid["label"].to_numpy()
    df_test_zero_id = _mask_id_features(df_test)
    results: dict = {}

    # 1. Heuristic Baseline
    base_col = args.baseline_col
    if base_col is None:
        if "title_jaccard" in feature_cols:
            base_col = "title_jaccard"
        else:
            title_cands = [c for c in feature_cols if "title" in c.lower()]
            base_col = title_cands[0] if title_cands else feature_cols[0]

    heur_valid_pred = scores_to_predictions(df_valid, df_valid[base_col].fillna(-1.0).to_numpy())
    heur_test_pred = scores_to_predictions(df_test, df_test[base_col].fillna(-1.0).to_numpy())
    results["baseline_heuristic"] = {
        "feature_used": base_col,
        "valid": evaluate_predictions(heur_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(heur_test_pred, selection_df=selection_df),
    }

    # 2. Logistic Regression Baseline
    lr_pipe = Pipeline(
        [
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", C=1.0, random_state=args.seed)),
        ]
    )
    lr_pipe.fit(df_train[feature_cols], df_train["label"].to_numpy())
    lr_valid_pred = scores_to_predictions(df_valid, lr_pipe.predict_proba(df_valid[feature_cols])[:, 1])
    lr_test_pred = scores_to_predictions(df_test, lr_pipe.predict_proba(df_test[feature_cols])[:, 1])
    results["baseline_logreg"] = {
        "valid": evaluate_predictions(lr_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(lr_test_pred, selection_df=selection_df),
    }

    # 3. Pointwise LightGBM Baseline
    lgb_bin = train_lgbm_binary_baseline(
        df_train, df_valid, feature_cols, random_state=args.seed, fill_nan_zero=fill_zero
    )
    bin_valid_pred = scores_to_predictions(
        df_valid, lgb_bin.predict_proba(_prep_matrix(df_valid, feature_cols, fill_zero))[:, 1]
    )
    bin_test_pred = scores_to_predictions(
        df_test, lgb_bin.predict_proba(_prep_matrix(df_test, feature_cols, fill_zero))[:, 1]
    )
    results["baseline_lgbm_binary"] = {
        "best_iteration": int(lgb_bin.best_iteration_ or lgb_bin.n_estimators),
        "valid": evaluate_predictions(bin_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(bin_test_pred, selection_df=selection_df),
    }

    # 4. LightGBM Ranker Tuning
    search_grid = [DEFAULT_SEARCH_GRID[2]] if args.skip_tuning else DEFAULT_SEARCH_GRID
    tuning_rows = []
    best_ranker = None
    best_cfg = None
    best_key = (-1.0, -1.0, -float("inf"))

    print(f"\n=== TUNING LGBMRanker ({len(search_grid)} config(s) on VALID) ===")
    for cfg in search_grid:
        model = train_lgbm_ranker(
            df_train, df_valid, feature_cols, params=cfg, random_state=args.seed, fill_nan_zero=fill_zero
        )
        va_scores = model.predict(_prep_matrix(df_valid, feature_cols, fill_zero))
        va_eval = evaluate_predictions(scores_to_predictions(df_valid, va_scores), selection_df=selection_df)

        va_overall = float(va_eval["overall"]["mrr_at_5"])
        va_manual = _source_mrr(va_eval, "valid_manual")
        va_auto = _source_mrr(va_eval, "valid_auto")
        norm_ce, norm_margin = compute_normalized_ranking_stats(y_valid, va_scores, g_valid)
        best_iter = int(model.best_iteration_ or model.n_estimators)

        tuning_rows.append(
            {
                "config": cfg["name"],
                "objective": cfg["objective"],
                "colsample": cfg["colsample_bytree"],
                "manual_weight": cfg["manual_weight"],
                "id_dropout": cfg["id_dropout"],
                "best_iter": best_iter,
                "valid_norm_ce": norm_ce,
                "valid_norm_margin": norm_margin,
                "valid_mrr_at_5": va_overall,
                "valid_manual_mrr_at_5": va_manual,
                "valid_auto_mrr_at_5": va_auto,
            }
        )
        print(
            f"- {cfg['name']:22s} | iter={best_iter:4d} | norm_ce={norm_ce:.4f} | "
            f"margin={norm_margin:.3f} | valid={va_overall:.4f} "
            f"(manual={_fmt_opt(va_manual)}, auto={_fmt_opt(va_auto)})"
        )

        rank_key = (va_overall, va_manual if va_manual is not None else -1.0, -norm_ce)
        if rank_key > best_key:
            best_key = rank_key
            best_ranker = model
            best_cfg = dict(cfg)

    tuning_df = pd.DataFrame(tuning_rows).sort_values(
        ["valid_mrr_at_5", "valid_norm_ce"], ascending=[False, True]
    )
    tuning_df.to_csv(out_dir / "tuning_results.csv", index=False)

    assert best_ranker is not None and best_cfg is not None
    print(f"--> Selected best LightGBM config on VALID: {best_cfg['name']}")

    best_ranker.booster_.save_model(str(out_dir / "lgbm_ranker.txt"))
    (out_dir / "feature_cols.json").write_text(json.dumps(feature_cols, indent=2), encoding="utf-8")

    lgb_va_scores = best_ranker.predict(_prep_matrix(df_valid, feature_cols, fill_zero))
    lgb_te_scores = best_ranker.predict(_prep_matrix(df_test, feature_cols, fill_zero))
    lgb_te_zero_scores = best_ranker.predict(_prep_matrix(df_test_zero_id, feature_cols, fill_zero))

    lgb_valid_pred = scores_to_predictions(df_valid, lgb_va_scores)
    lgb_test_pred = scores_to_predictions(df_test, lgb_te_scores)
    results["main_lgbm_ranker"] = {
        "best_config": best_cfg,
        "best_iteration": int(best_ranker.best_iteration_ or best_ranker.n_estimators),
        "valid": evaluate_predictions(lgb_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(lgb_test_pred, selection_df=selection_df),
        "test_zero_id": evaluate_predictions(
            scores_to_predictions(df_test_zero_id, lgb_te_zero_scores), selection_df=selection_df
        ),
    }

    # 5. GroupKFold CV & CV Ensemble
    family_members: dict[str, list[dict]] = {}
    family_va_full: dict[str, np.ndarray] = {}
    family_va_lbl: dict[str, np.ndarray] = {}
    family_te_full: dict[str, np.ndarray] = {}
    family_te_zero: dict[str, np.ndarray] = {}

    if args.cv_folds > 1:
        print(f"\n=== GROUP K-FOLD CV ON TRAIN ({args.cv_folds} folds by arxiv_id) ===")
        cv_summary, fold_models, fold_paths = run_group_cv(
            df_train,
            feature_cols,
            best_params=best_cfg,
            selection_df=selection_df,
            out_dir=out_dir,
            n_splits=args.cv_folds,
            random_state=args.seed,
            fill_nan_zero=fill_zero,
        )
        results["train_group_cv"] = cv_summary
        (out_dir / "cv_results.json").write_text(json.dumps(cv_summary, indent=2), encoding="utf-8")
        if "mean_fold_mrr_at_5" in cv_summary:
            print(
                f"--> Train CV MRR@5: {cv_summary['mean_fold_mrr_at_5']:.4f} "
                f"+/- {cv_summary['std_fold_mrr_at_5']:.4f} "
                f"(OOF={cv_summary['oof_overall']['mrr_at_5']:.4f})"
            )

        if fold_models:
            cv_va_parts, cv_te_parts, cv_zero_parts = [], [], []
            fold_w = 1.0 / len(fold_models)
            lgb_members = []
            for f_model, f_path in zip(fold_models, fold_paths):
                va_raw_full = f_model.predict(_prep_matrix(valid_full, feature_cols, fill_zero))
                va_raw_lbl = _project_full_scores_to_labeled(valid_full, va_raw_full, df_valid)
                _, mu, sd = standardize_scores(va_raw_lbl)

                va_z_full, _, _ = standardize_scores(va_raw_full, mu, sd)
                te_z_full, _, _ = standardize_scores(
                    f_model.predict(_prep_matrix(test_full, feature_cols, fill_zero)), mu, sd
                )
                ze_z, _, _ = standardize_scores(
                    f_model.predict(_prep_matrix(df_test_zero_id, feature_cols, fill_zero)), mu, sd
                )
                cv_va_parts.append(va_z_full)
                cv_te_parts.append(te_z_full)
                cv_zero_parts.append(ze_z)
                lgb_members.append(
                    {"type": "lightgbm", "path": f_path, "mean": mu, "std": sd, "sub_weight": fold_w}
                )

            cv_va_full_scores = np.mean(cv_va_parts, axis=0)
            cv_te_full_scores = np.mean(cv_te_parts, axis=0)
            cv_va_lbl_scores = _project_full_scores_to_labeled(valid_full, cv_va_full_scores, df_valid)
            cv_te_lbl_scores = _project_full_scores_to_labeled(test_full, cv_te_full_scores, df_test)
            cv_te_zero_scores = np.mean(cv_zero_parts, axis=0)

            family_members["lgbm_cv"] = lgb_members
            family_va_full["lgbm_cv"] = cv_va_full_scores
            family_va_lbl["lgbm_cv"] = cv_va_lbl_scores
            family_te_full["lgbm_cv"] = cv_te_full_scores
            family_te_zero["lgbm_cv"] = cv_te_zero_scores

            results["lgbm_cv_ensemble"] = {
                "n_folds": len(fold_models),
                "valid": evaluate_predictions(
                    scores_to_predictions(df_valid, cv_va_lbl_scores), selection_df=selection_df
                ),
                "test": evaluate_predictions(
                    scores_to_predictions(df_test, cv_te_lbl_scores), selection_df=selection_df
                ),
                "test_zero_id": evaluate_predictions(
                    scores_to_predictions(df_test_zero_id, cv_te_zero_scores), selection_df=selection_df
                ),
            }

    if not family_va_full:
        _, mu, sd = standardize_scores(lgb_va_scores)
        va_z_full, _, _ = standardize_scores(
            best_ranker.predict(_prep_matrix(valid_full, feature_cols, fill_zero)), mu, sd
        )
        te_z_full, _, _ = standardize_scores(
            best_ranker.predict(_prep_matrix(test_full, feature_cols, fill_zero)), mu, sd
        )
        ze_z, _, _ = standardize_scores(lgb_te_zero_scores, mu, sd)
        family_members["lgbm_single"] = [
            {"type": "lightgbm", "path": "lgbm_ranker.txt", "mean": mu, "std": sd, "sub_weight": 1.0}
        ]
        family_va_full["lgbm_single"] = va_z_full
        family_va_lbl["lgbm_single"] = _project_full_scores_to_labeled(valid_full, va_z_full, df_valid)
        family_te_full["lgbm_single"] = te_z_full
        family_te_zero["lgbm_single"] = ze_z

    # 6. Additional Ranking Families (XGBoost rank:map & CatBoost QuerySoftMax)
    mw = float(best_cfg.get("manual_weight", 10.0))
    idd = float(best_cfg.get("id_dropout", 0.6))

    if xgb is not None:
        print("\n=== TRAINING XGBoost Ranker (rank:map) ===")
        xgb_model = train_xgb_ranker(
            df_train, df_valid, feature_cols, manual_weight=mw, id_dropout=idd,
            random_state=args.seed, fill_nan_zero=fill_zero,
        )
        xgb_path = out_dir / "xgb_ranker.json"
        xgb_model.save_model(str(xgb_path))

        xgb_va_raw_full = xgb_model.predict(xgb.DMatrix(_prep_matrix(valid_full, feature_cols, fill_zero)))
        xgb_va_raw_lbl = _project_full_scores_to_labeled(valid_full, xgb_va_raw_full, df_valid)
        _, mu_x, sd_x = standardize_scores(xgb_va_raw_lbl)

        xgb_va_full_z, _, _ = standardize_scores(xgb_va_raw_full, mu_x, sd_x)
        xgb_te_full_z, _, _ = standardize_scores(
            xgb_model.predict(xgb.DMatrix(_prep_matrix(test_full, feature_cols, fill_zero))), mu_x, sd_x
        )
        xgb_zero_z, _, _ = standardize_scores(
            xgb_model.predict(xgb.DMatrix(_prep_matrix(df_test_zero_id, feature_cols, fill_zero))), mu_x, sd_x
        )
        xgb_va_lbl_z = _project_full_scores_to_labeled(valid_full, xgb_va_full_z, df_valid)
        xgb_te_lbl_z = _project_full_scores_to_labeled(test_full, xgb_te_full_z, df_test)

        family_members["xgb_map"] = [
            {"type": "xgboost", "path": xgb_path.name, "mean": mu_x, "std": sd_x, "sub_weight": 1.0}
        ]
        family_va_full["xgb_map"] = xgb_va_full_z
        family_va_lbl["xgb_map"] = xgb_va_lbl_z
        family_te_full["xgb_map"] = xgb_te_full_z
        family_te_zero["xgb_map"] = xgb_zero_z

        results["xgb_ranker_map"] = {
            "best_iteration": int(getattr(xgb_model, "best_iteration", 0) or 0),
            "valid": evaluate_predictions(
                scores_to_predictions(df_valid, xgb_va_raw_lbl), selection_df=selection_df
            ),
            "test": evaluate_predictions(
                scores_to_predictions(df_test, xgb_te_lbl_z), selection_df=selection_df
            ),
            "test_zero_id": evaluate_predictions(
                scores_to_predictions(df_test_zero_id, xgb_zero_z), selection_df=selection_df
            ),
        }
    else:
        print("\n[Info] xgboost not installed; skipping XGBRanker (pip install xgboost to enable).")

    if CatBoostRanker is not None:
        print("\n=== TRAINING CatBoost Ranker (QuerySoftMax) ===")
        cb_model = train_catboost_ranker(
            df_train, df_valid, feature_cols, manual_weight=mw, id_dropout=idd,
            random_state=args.seed, fill_nan_zero=fill_zero,
        )
        cb_path = out_dir / "catboost_ranker.cbm"
        cb_model.save_model(str(cb_path))

        cb_va_raw_full = cb_model.predict(_prep_matrix(valid_full, feature_cols, fill_zero))
        cb_va_raw_lbl = _project_full_scores_to_labeled(valid_full, cb_va_raw_full, df_valid)
        _, mu_c, sd_c = standardize_scores(cb_va_raw_lbl)

        cb_va_full_z, _, _ = standardize_scores(cb_va_raw_full, mu_c, sd_c)
        cb_te_full_z, _, _ = standardize_scores(
            cb_model.predict(_prep_matrix(test_full, feature_cols, fill_zero)), mu_c, sd_c
        )
        cb_zero_z, _, _ = standardize_scores(
            cb_model.predict(_prep_matrix(df_test_zero_id, feature_cols, fill_zero)), mu_c, sd_c
        )
        cb_va_lbl_z = _project_full_scores_to_labeled(valid_full, cb_va_full_z, df_valid)
        cb_te_lbl_z = _project_full_scores_to_labeled(test_full, cb_te_full_z, df_test)

        family_members["catboost_qsm"] = [
            {"type": "catboost", "path": cb_path.name, "mean": mu_c, "std": sd_c, "sub_weight": 1.0}
        ]
        family_va_full["catboost_qsm"] = cb_va_full_z
        family_va_lbl["catboost_qsm"] = cb_va_lbl_z
        family_te_full["catboost_qsm"] = cb_te_full_z
        family_te_zero["catboost_qsm"] = cb_zero_z

        results["catboost_querysoftmax"] = {
            "best_iteration": int(cb_model.get_best_iteration() or 0),
            "valid": evaluate_predictions(
                scores_to_predictions(df_valid, cb_va_raw_lbl), selection_df=selection_df
            ),
            "test": evaluate_predictions(
                scores_to_predictions(df_test, cb_te_lbl_z), selection_df=selection_df
            ),
            "test_zero_id": evaluate_predictions(
                scores_to_predictions(df_test_zero_id, cb_zero_z), selection_df=selection_df
            ),
        }
    else:
        print("\n[Info] catboost not installed; skipping CatBoostRanker (pip install catboost to enable).")

    # 7. Validation-Weighted Multi-Family Ensemble + Dustbin Sinkhorn Post-Processing
    family_names = list(family_va_full.keys())
    family_weights = _tune_family_weights(
        family_names, family_va_lbl, df_valid, y_valid, g_valid, selection_df
    )
    print(f"\n--> Tuned ensemble weights on VALID: {family_weights}")

    ens_va_full = np.zeros(len(valid_full), dtype=np.float64)
    ens_te_full = np.zeros(len(test_full), dtype=np.float64)
    ens_te_zero = np.zeros(len(df_test_zero_id), dtype=np.float64)
    ensemble_members: list[dict] = []

    for fam, w in family_weights.items():
        if w <= 0.0:
            continue
        ens_va_full += w * family_va_full[fam]
        ens_te_full += w * family_te_full[fam]
        ens_te_zero += w * family_te_zero[fam]
        for m in family_members[fam]:
            ensemble_members.append(
                {
                    "type": m["type"],
                    "path": m["path"],
                    "mean": m["mean"],
                    "std": m["std"],
                    "weight": float(w * m["sub_weight"]),
                }
            )

    ens_va_lbl = _project_full_scores_to_labeled(valid_full, ens_va_full, df_valid)
    ens_te_lbl = _project_full_scores_to_labeled(test_full, ens_te_full, df_test)
    ens_test_pred = scores_to_predictions(df_test, ens_te_lbl)

    results["multi_family_ensemble"] = {
        "families": family_names,
        "weights": family_weights,
        "valid": evaluate_predictions(scores_to_predictions(df_valid, ens_va_lbl), selection_df=selection_df),
        "test": evaluate_predictions(ens_test_pred, selection_df=selection_df),
        "test_zero_id": evaluate_predictions(
            scores_to_predictions(df_test_zero_id, ens_te_zero), selection_df=selection_df
        ),
    }

    sinkhorn_cfg = {"enabled": False, "alpha": 0.0, "blend": 0.0, "temp": 1.0, "n_iters": 15}
    final_test_pred = ens_test_pred
    final_va_lbl = ens_va_lbl
    final_te_lbl = ens_te_lbl

    if not args.no_sinkhorn and not valid_full.empty:
        neg_scores = ens_va_lbl[y_valid == 0]
        pos_scores = ens_va_lbl[y_valid == 1]
        default_alpha = (
            float(0.5 * (np.median(pos_scores) + np.quantile(neg_scores, 0.90)))
            if len(pos_scores) and len(neg_scores)
            else 0.0
        )

        best_sk = (0.0, default_alpha)
        best_sk_key = (-1.0, -1.0, -float("inf"))
        for blend in (0.0, 0.15, 0.30, 0.45):
            va_post_full = apply_sinkhorn_postproc(
                valid_full, ens_va_full, alpha=default_alpha, blend=blend, temp=1.0, n_iters=15
            )
            va_post_lbl = _project_full_scores_to_labeled(valid_full, va_post_full, df_valid)
            va_eval = evaluate_predictions(scores_to_predictions(df_valid, va_post_lbl), selection_df=selection_df)
            va_o = float(va_eval["overall"]["mrr_at_5"])
            va_m = _source_mrr(va_eval, "valid_manual")
            norm_ce, _ = compute_normalized_ranking_stats(y_valid, va_post_lbl, g_valid)
            key = (va_o, va_m if va_m is not None else -1.0, -norm_ce)
            if key > best_sk_key:
                best_sk_key = key
                best_sk = (blend, default_alpha)

        chosen_blend, chosen_alpha = best_sk
        sinkhorn_cfg = {
            "enabled": chosen_blend > 0.0,
            "alpha": chosen_alpha,
            "blend": chosen_blend,
            "temp": 1.0,
            "n_iters": 15,
        }
        sk_va_full = apply_sinkhorn_postproc(valid_full, ens_va_full, alpha=chosen_alpha, blend=chosen_blend)
        sk_te_full = apply_sinkhorn_postproc(test_full, ens_te_full, alpha=chosen_alpha, blend=chosen_blend)
        sk_va_lbl = _project_full_scores_to_labeled(valid_full, sk_va_full, df_valid)
        sk_te_lbl = _project_full_scores_to_labeled(test_full, sk_te_full, df_test)
        sk_test_pred = scores_to_predictions(df_test, sk_te_lbl)

        results["ensemble_plus_sinkhorn"] = {
            "sinkhorn": sinkhorn_cfg,
            "valid": evaluate_predictions(scores_to_predictions(df_valid, sk_va_lbl), selection_df=selection_df),
            "test": evaluate_predictions(sk_test_pred, selection_df=selection_df),
        }
        if sinkhorn_cfg["enabled"]:
            final_test_pred = sk_test_pred
            final_va_lbl = sk_va_lbl
            final_te_lbl = sk_te_lbl

    ensemble_config = {
        "feature_cols": feature_cols,
        "fill_nan_zero": fill_zero,
        "members": ensemble_members,
        "sinkhorn": sinkhorn_cfg,
    }
    (out_dir / "ensemble_config.json").write_text(json.dumps(ensemble_config, indent=2), encoding="utf-8")

    # 8. Optional Bonus: 2-Stage Semantic Rerank (separate pretrained benchmark)
    if args.semantic_model:
        if not args.bibtex or not args.references:
            raise ValueError("--semantic-model requires both --bibtex and --references.")
        print(f"\n=== BONUS: 2-STAGE SEMANTIC RERANK ({args.semantic_model}) ===")
        results["bonus_semantic_rerank"] = run_semantic_rerank_bonus(
            df_valid=df_valid,
            valid_scores=final_va_lbl,
            df_test=df_test,
            test_scores=final_te_lbl,
            bibtex_path=args.bibtex,
            references_path=args.references,
            selection_df=selection_df,
            model_name=args.semantic_model,
        )

    # Feature Importances & Test Errors
    gain = best_ranker.booster_.feature_importance(importance_type="gain")
    split = best_ranker.booster_.feature_importance(importance_type="split")
    total_gain = float(gain.sum()) or 1.0
    fi_df = pd.DataFrame(
        {
            "feature": feature_cols,
            "importance_gain": gain,
            "importance_gain_pct": 100.0 * gain / total_gain,
            "importance_split": split,
        }
    ).sort_values("importance_gain", ascending=False)
    fi_df.to_csv(out_dir / "feature_importance.csv", index=False)

    test_errors = extract_errors(final_test_pred, pairs_df=df_test, partition="test")
    test_errors.to_csv(out_dir / "errors_test.csv", index=False)

    # 9. Feature-Group Ablation Study (using best LightGBM config)
    full_valid = results["main_lgbm_ranker"]["valid"]
    full_test = results["main_lgbm_ranker"]["test"]
    full_va_mrr = float(full_valid["overall"]["mrr_at_5"])
    full_te_mrr = float(full_test["overall"]["mrr_at_5"])
    full_te_man = _source_mrr(full_test, "test_manual")
    full_te_auto = _source_mrr(full_test, "test_auto")

    ablation_rows = [
        {
            "dropped_group": "None (Full Model)",
            "n_features": len(feature_cols),
            "valid_mrr_at_5": full_va_mrr,
            "test_mrr_at_5": full_te_mrr,
            "test_manual_mrr_at_5": full_te_man,
            "test_auto_mrr_at_5": full_te_auto,
            "delta_valid": 0.0,
            "delta_test": 0.0,
            "delta_test_manual": 0.0 if full_te_man is not None else None,
        }
    ]
    for grp_name, grp_cols in infer_feature_groups(feature_cols).items():
        drop_set = set(grp_cols)
        sub_cols = [c for c in feature_cols if c not in drop_set]
        if not sub_cols:
            continue
        sub_cfg = dict(best_cfg)
        if grp_name == "arxiv_id":
            sub_cfg["id_dropout"] = 0.0
        sub_ranker = train_lgbm_ranker(
            df_train, df_valid, sub_cols, params=sub_cfg, random_state=args.seed, fill_nan_zero=fill_zero
        )
        sub_va_eval = evaluate_predictions(
            scores_to_predictions(df_valid, sub_ranker.predict(_prep_matrix(df_valid, sub_cols, fill_zero))),
            selection_df=selection_df,
        )
        sub_te_eval = evaluate_predictions(
            scores_to_predictions(df_test, sub_ranker.predict(_prep_matrix(df_test, sub_cols, fill_zero))),
            selection_df=selection_df,
        )
        sub_va_mrr = float(sub_va_eval["overall"]["mrr_at_5"])
        sub_te_mrr = float(sub_te_eval["overall"]["mrr_at_5"])
        sub_te_man = _source_mrr(sub_te_eval, "test_manual")
        sub_te_auto = _source_mrr(sub_te_eval, "test_auto")
        ablation_rows.append(
            {
                "dropped_group": f"- {grp_name} ({len(drop_set)} cols)",
                "n_features": len(sub_cols),
                "valid_mrr_at_5": sub_va_mrr,
                "test_mrr_at_5": sub_te_mrr,
                "test_manual_mrr_at_5": sub_te_man,
                "test_auto_mrr_at_5": sub_te_auto,
                "delta_valid": sub_va_mrr - full_va_mrr,
                "delta_test": sub_te_mrr - full_te_mrr,
                "delta_test_manual": (
                    sub_te_man - full_te_man
                    if (sub_te_man is not None and full_te_man is not None)
                    else None
                ),
            }
        )

    ablation_df = pd.DataFrame(ablation_rows)
    ablation_df.to_csv(out_dir / "ablation_results.csv", index=False)

    results["runtime_seconds"] = round(time.perf_counter() - started, 2)
    (out_dir / "train_metrics.json").write_text(json.dumps(results, indent=2), encoding="utf-8")

    print("\n=== MODEL COMPARISON (MRR@5) ===")
    ordered_keys = [
        "baseline_heuristic",
        "baseline_logreg",
        "baseline_lgbm_binary",
        "main_lgbm_ranker",
        "lgbm_cv_ensemble",
        "xgb_ranker_map",
        "catboost_querysoftmax",
        "multi_family_ensemble",
        "ensemble_plus_sinkhorn",
        "bonus_semantic_rerank",
    ]
    for name in ordered_keys:
        if name not in results:
            continue
        res = results[name]
        va_o = res["valid"]["overall"]["mrr_at_5"]
        te_o = res["test"]["overall"]["mrr_at_5"]
        te_m = _source_mrr(res["test"], "test_manual")
        te_a = _source_mrr(res["test"], "test_auto")
        extra = ""
        if "test_zero_id" in res:
            z_o = res["test_zero_id"]["overall"]["mrr_at_5"]
            z_m = _source_mrr(res["test_zero_id"], "test_manual")
            extra = f" | zero_id={z_o:.4f} (man={_fmt_opt(z_m)})"
        elif name == "bonus_semantic_rerank":
            g_o = res["gated_test"]["overall"]["mrr_at_5"]
            g_m = _source_mrr(res["gated_test"], "test_manual")
            extra = f" | beta={res['best_beta']} | gated={g_o:.4f} (man={_fmt_opt(g_m)})"
        print(
            f"- {name:23s}: valid={va_o:.4f} | test={te_o:.4f} "
            f"(manual={_fmt_opt(te_m)}, auto={_fmt_opt(te_a)}){extra}"
        )

    print("\n=== ABLATION STUDY ===")
    print(ablation_df.to_string(index=False))
    print(f"\nFinished in {results['runtime_seconds']:.1f}s. Artifacts saved in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())