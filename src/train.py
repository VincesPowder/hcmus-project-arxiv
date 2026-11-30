"""Milestone 3 - Model Training, Tuning, GroupKFold CV, Baselines, and Ablation Study.

Trains and compares:
1. Heuristic Baseline (single strongest similarity feature, default: title_jaccard)
2. Linear Pointwise Baseline (StandardScaler + LogisticRegression)
3. Tree Pointwise Baseline (LGBMClassifier)
4. Main Model: Tuned LightGBM Ranker (LGBMRanker: lambdarank / rank_xendcg)
   - Hyperparameters and manual-query weighting selected strictly on `valid` (never `test`)
   - GroupKFold CV (grouped by arxiv_id) on `train` for mean +/- std stability
5. Feature-Group Ablation Study (reporting overall, test_manual, and test_auto MRR@5)
"""
from __future__ import annotations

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
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from evaluate import CAND_COLS, evaluate_predictions, extract_errors
from text_clean import canonical_arxiv_id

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
        "colsample_bytree": 0.8,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 1.0,
    },
    {
        "name": "lambdarank_subcol50",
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
        "manual_weight": 1.0,
    },
    {
        "name": "lambdarank_compact",
        "objective": "lambdarank",
        "learning_rate": 0.03,
        "num_leaves": 15,
        "max_depth": 4,
        "min_child_samples": 50,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.6,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 1.0,
    },
    {
        "name": "lambdarank_manual_w5",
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
        "manual_weight": 5.0,
    },
    {
        "name": "lambdarank_manual_w15",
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
        "manual_weight": 15.0,
    },
    {
        "name": "xendcg_reg_lr03",
        "objective": "rank_xendcg",
        "learning_rate": 0.03,
        "num_leaves": 31,
        "max_depth": 6,
        "min_child_samples": 40,
        "subsample": 0.8,
        "subsample_freq": 1,
        "colsample_bytree": 0.8,
        "reg_alpha": 1.0,
        "reg_lambda": 5.0,
        "manual_weight": 1.0,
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


def load_training_frame(
    features_path: str | Path,
    labels_path: str | Path,
    selection_path: str | Path,
) -> tuple[pd.DataFrame, list[str]]:
    """Join features with groundtruth labels and train/valid/test partitions."""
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

    df = feats.merge(sel_active, on="arxiv_id", how="inner")
    df = df.merge(labels_clean, on=["arxiv_id", "citation_key"], how="inner")
    df = df.drop_duplicates(subset=["arxiv_id", "citation_key", "ref_arxiv_id"])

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

    return df, feature_cols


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


def _make_list_ce_feval(group_sizes: list[int]):
    def _eval_list_ce(y_true: np.ndarray, y_pred: np.ndarray):
        loss = compute_listwise_ce(y_true, y_pred, group_sizes)
        return "list_ce", loss, False

    return _eval_list_ce


def _make_early_stopping(stopping_rounds: int, min_delta: float = 1e-4):
    kwargs: dict = {"stopping_rounds": stopping_rounds, "verbose": False}
    if "min_delta" in inspect.signature(lgb.early_stopping).parameters:
        kwargs["min_delta"] = min_delta
    return lgb.early_stopping(**kwargs)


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
) -> lgb.LGBMRanker:
    """Train LightGBM ranker with early stopping on validation listwise cross-entropy."""
    cfg = dict(DEFAULT_SEARCH_GRID[1])
    if params:
        cfg.update(params)

    manual_weight = float(cfg.pop("manual_weight", 1.0))
    cfg.pop("name", None)
    objective = cfg.get("objective", "lambdarank")

    X_train = df_train[feature_cols].fillna(0.0)
    y_train = df_train["label"].to_numpy()
    g_train = _group_sizes(df_train)
    w_train = _query_weights(df_train, manual_weight=manual_weight)

    X_valid = df_valid[feature_cols].fillna(0.0)
    y_valid = df_valid["label"].to_numpy()
    g_valid = _group_sizes(df_valid)

    model_kwargs: dict = {
        "objective": objective,
        "metric": "None",
        "n_estimators": cfg.get("n_estimators", 600),
        "learning_rate": cfg.get("learning_rate", 0.03),
        "num_leaves": cfg.get("num_leaves", 31),
        "max_depth": cfg.get("max_depth", 6),
        "min_child_samples": cfg.get("min_child_samples", 40),
        "subsample": cfg.get("subsample", 0.8),
        "subsample_freq": cfg.get("subsample_freq", 1),
        "colsample_bytree": cfg.get("colsample_bytree", 0.6),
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
) -> lgb.LGBMClassifier:
    """Train pointwise LightGBM binary classifier baseline."""
    y_train = df_train["label"].to_numpy()
    n_pos = max(1, int(y_train.sum()))
    n_neg = max(1, int(len(y_train) - n_pos))

    clf = lgb.LGBMClassifier(
        objective="binary",
        metric="binary_logloss",
        scale_pos_weight=min(n_neg / n_pos, 50.0),
        n_estimators=600,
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
        df_train[feature_cols].fillna(0.0),
        y_train,
        eval_set=[(df_valid[feature_cols].fillna(0.0), df_valid["label"].to_numpy())],
        callbacks=[_make_early_stopping(stopping_rounds=50, min_delta=1e-4)],
    )
    return clf


def run_group_cv(
    df_train: pd.DataFrame,
    feature_cols: list[str],
    best_params: dict,
    selection_df: pd.DataFrame,
    n_splits: int = 5,
    random_state: int = 42,
) -> dict:
    """Run GroupKFold cross-validation grouped by arxiv_id on the train set."""
    n_papers = int(df_train["arxiv_id"].nunique())
    effective_splits = min(n_splits, n_papers)
    if effective_splits < 2:
        return {"n_splits": 0, "skipped_reason": f"only {n_papers} unique paper(s) in train"}

    gkf = GroupKFold(n_splits=effective_splits)
    oof_scores = np.zeros(len(df_train), dtype=np.float64)
    fold_metrics = []

    for fold_idx, (tr_idx, va_idx) in enumerate(
        gkf.split(df_train, df_train["label"], groups=df_train["arxiv_id"]), start=1
    ):
        tr_fold = df_train.iloc[tr_idx].reset_index(drop=True)
        va_fold = df_train.iloc[va_idx].reset_index(drop=True)

        fold_model = train_lgbm_ranker(
            tr_fold, va_fold, feature_cols, params=best_params, random_state=random_state + fold_idx
        )
        preds = fold_model.predict(va_fold[feature_cols].fillna(0.0))
        oof_scores[va_idx] = preds

        fold_eval = evaluate_predictions(scores_to_predictions(va_fold, preds), selection_df=selection_df)
        fold_mrr = float(fold_eval["overall"]["mrr_at_5"])
        fold_ce = compute_listwise_ce(va_fold["label"].to_numpy(), preds, _group_sizes(va_fold))
        best_iter = int(fold_model.best_iteration_ or fold_model.n_estimators)
        fold_metrics.append(
            {
                "fold": fold_idx,
                "n_papers": int(va_fold["arxiv_id"].nunique()),
                "n_queries": int(fold_eval["overall"]["n_queries"]),
                "best_iteration": best_iter,
                "mrr_at_5": fold_mrr,
                "list_ce": fold_ce,
                "hits_at_1": float(fold_eval["overall"]["hits_at_1"]),
                "hits_at_5": float(fold_eval["overall"]["hits_at_5"]),
            }
        )
        print(
            f"  [CV Fold {fold_idx}/{effective_splits}] "
            f"papers={va_fold['arxiv_id'].nunique():4d} | "
            f"best_iter={best_iter:4d} | list_ce={fold_ce:.4f} | MRR@5={fold_mrr:.4f}"
        )

    oof_eval = evaluate_predictions(scores_to_predictions(df_train, oof_scores), selection_df=selection_df)
    mrr_list = [m["mrr_at_5"] for m in fold_metrics]
    return {
        "n_splits": effective_splits,
        "mean_fold_mrr_at_5": float(np.mean(mrr_list)),
        "std_fold_mrr_at_5": float(np.std(mrr_list)),
        "oof_overall": oof_eval["overall"],
        "oof_by_source": oof_eval.get("by_partition_and_source", {}),
        "folds": fold_metrics,
    }


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train Milestone 3 baselines and LightGBM ranker.")
    parser.add_argument("--features", required=True, help="Path to pairs+features Parquet dir/file or CSV.")
    parser.add_argument("--labels", required=True, help="Path to merged labels.csv.")
    parser.add_argument("--selection", default="src/tools/m3_selection/selection.csv", help="Path to selection.csv.")
    parser.add_argument("--baseline-col", default=None, help="Feature column for heuristic baseline.")
    parser.add_argument("--out-dir", default="work_m3/models", help="Output directory for model & reports.")
    parser.add_argument("--cv-folds", type=int, default=5, help="GroupKFold CV splits on train (0 to disable).")
    parser.add_argument("--skip-tuning", action="store_true", help="Skip hyperparameter search and use default config.")
    parser.add_argument("--seed", type=int, default=42, help="Random seed.")
    args = parser.parse_args(list(argv) if argv is not None else None)

    started = time.perf_counter()
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    df, feature_cols = load_training_frame(args.features, args.labels, args.selection)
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
    print(f"Detected {len(feature_cols)} features: {feature_cols}")

    results: dict = {}

    # 1. Heuristic Baseline
    base_col = args.baseline_col
    if base_col is None:
        if "title_jaccard" in feature_cols:
            base_col = "title_jaccard"
        else:
            title_cands = [c for c in feature_cols if "title" in c.lower()]
            base_col = title_cands[0] if title_cands else feature_cols[0]

    heur_valid_pred = scores_to_predictions(df_valid, df_valid[base_col].fillna(0.0).to_numpy())
    heur_test_pred = scores_to_predictions(df_test, df_test[base_col].fillna(0.0).to_numpy())
    results["baseline_heuristic"] = {
        "feature_used": base_col,
        "valid": evaluate_predictions(heur_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(heur_test_pred, selection_df=selection_df),
    }

    # 2. Logistic Regression Baseline
    lr_pipe = Pipeline(
        [
            ("scaler", StandardScaler()),
            ("clf", LogisticRegression(max_iter=1000, class_weight="balanced", C=1.0, random_state=args.seed)),
        ]
    )
    lr_pipe.fit(df_train[feature_cols].fillna(0.0), df_train["label"].to_numpy())
    lr_valid_pred = scores_to_predictions(df_valid, lr_pipe.predict_proba(df_valid[feature_cols].fillna(0.0))[:, 1])
    lr_test_pred = scores_to_predictions(df_test, lr_pipe.predict_proba(df_test[feature_cols].fillna(0.0))[:, 1])
    results["baseline_logreg"] = {
        "valid": evaluate_predictions(lr_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(lr_test_pred, selection_df=selection_df),
    }

    # 3. Pointwise LightGBM Baseline
    lgb_bin = train_lgbm_binary_baseline(df_train, df_valid, feature_cols, random_state=args.seed)
    bin_valid_pred = scores_to_predictions(df_valid, lgb_bin.predict_proba(df_valid[feature_cols].fillna(0.0))[:, 1])
    bin_test_pred = scores_to_predictions(df_test, lgb_bin.predict_proba(df_test[feature_cols].fillna(0.0))[:, 1])
    results["baseline_lgbm_binary"] = {
        "best_iteration": int(lgb_bin.best_iteration_ or lgb_bin.n_estimators),
        "valid": evaluate_predictions(bin_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(bin_test_pred, selection_df=selection_df),
    }

    # 4. Main Model: LightGBM Ranker
    search_grid = [DEFAULT_SEARCH_GRID[1]] if args.skip_tuning else DEFAULT_SEARCH_GRID
    g_valid = _group_sizes(df_valid)
    y_valid = df_valid["label"].to_numpy()
    tuning_rows = []
    best_ranker = None
    best_cfg = None
    best_key = (-1.0, -1.0, -float("inf"))

    print(f"\n=== TUNING LGBMRanker ({len(search_grid)} config(s) on VALID) ===")
    for cfg in search_grid:
        model = train_lgbm_ranker(df_train, df_valid, feature_cols, params=cfg, random_state=args.seed)
        va_scores = model.predict(df_valid[feature_cols].fillna(0.0))
        va_pred = scores_to_predictions(df_valid, va_scores)
        va_eval = evaluate_predictions(va_pred, selection_df=selection_df)

        va_overall = float(va_eval["overall"]["mrr_at_5"])
        va_manual = _source_mrr(va_eval, "valid_manual")
        va_auto = _source_mrr(va_eval, "valid_auto")
        va_ce = compute_listwise_ce(y_valid, va_scores, g_valid)
        best_iter = int(model.best_iteration_ or model.n_estimators)

        tuning_rows.append(
            {
                "config": cfg["name"],
                "objective": cfg["objective"],
                "colsample": cfg["colsample_bytree"],
                "num_leaves": cfg["num_leaves"],
                "manual_weight": cfg["manual_weight"],
                "best_iter": best_iter,
                "valid_list_ce": va_ce,
                "valid_mrr_at_5": va_overall,
                "valid_manual_mrr_at_5": va_manual,
                "valid_auto_mrr_at_5": va_auto,
                "valid_hits_at_1": float(va_eval["overall"]["hits_at_1"]),
            }
        )
        print(
            f"- {cfg['name']:22s} | iter={best_iter:4d} | list_ce={va_ce:.4f} | "
            f"valid={va_overall:.4f} (manual={_fmt_opt(va_manual)}, auto={_fmt_opt(va_auto)})"
        )

        rank_key = (va_overall, va_manual if va_manual is not None else -1.0, -va_ce)
        if rank_key > best_key:
            best_key = rank_key
            best_ranker = model
            best_cfg = dict(cfg)

    tuning_df = pd.DataFrame(tuning_rows).sort_values(
        ["valid_mrr_at_5", "valid_list_ce"], ascending=[False, True]
    )
    tuning_df.to_csv(out_dir / "tuning_results.csv", index=False)

    assert best_ranker is not None and best_cfg is not None
    print(f"--> Selected best config on VALID: {best_cfg['name']}")

    best_ranker.booster_.save_model(str(out_dir / "lgbm_ranker.txt"))
    (out_dir / "feature_cols.json").write_text(json.dumps(feature_cols, indent=2), encoding="utf-8")

    lgb_valid_pred = scores_to_predictions(df_valid, best_ranker.predict(df_valid[feature_cols].fillna(0.0)))
    lgb_test_pred = scores_to_predictions(df_test, best_ranker.predict(df_test[feature_cols].fillna(0.0)))
    results["main_lgbm_ranker"] = {
        "best_config": best_cfg,
        "best_iteration": int(best_ranker.best_iteration_ or best_ranker.n_estimators),
        "valid": evaluate_predictions(lgb_valid_pred, selection_df=selection_df),
        "test": evaluate_predictions(lgb_test_pred, selection_df=selection_df),
    }

    # 5. GroupKFold CV on Train
    if args.cv_folds > 1:
        print(f"\n=== GROUP K-FOLD CV ON TRAIN ({args.cv_folds} folds by arxiv_id) ===")
        cv_summary = run_group_cv(
            df_train,
            feature_cols,
            best_params=best_cfg,
            selection_df=selection_df,
            n_splits=args.cv_folds,
            random_state=args.seed,
        )
        results["train_group_cv"] = cv_summary
        (out_dir / "cv_results.json").write_text(json.dumps(cv_summary, indent=2), encoding="utf-8")
        if "mean_fold_mrr_at_5" in cv_summary:
            print(
                f"--> Train CV MRR@5: {cv_summary['mean_fold_mrr_at_5']:.4f} "
                f"+/- {cv_summary['std_fold_mrr_at_5']:.4f} "
                f"(OOF={cv_summary['oof_overall']['mrr_at_5']:.4f})"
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

    test_errors = extract_errors(lgb_test_pred, pairs_df=df_test, partition="test")
    test_errors.to_csv(out_dir / "errors_test.csv", index=False)

    # 6. Feature-Group Ablation Study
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
        sub_ranker = train_lgbm_ranker(df_train, df_valid, sub_cols, params=best_cfg, random_state=args.seed)
        sub_va_eval = evaluate_predictions(
            scores_to_predictions(df_valid, sub_ranker.predict(df_valid[sub_cols].fillna(0.0))),
            selection_df=selection_df,
        )
        sub_te_eval = evaluate_predictions(
            scores_to_predictions(df_test, sub_ranker.predict(df_test[sub_cols].fillna(0.0))),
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
    for name in ("baseline_heuristic", "baseline_logreg", "baseline_lgbm_binary", "main_lgbm_ranker"):
        res = results[name]
        va_o = res["valid"]["overall"]["mrr_at_5"]
        te_o = res["test"]["overall"]["mrr_at_5"]
        te_m = _source_mrr(res["test"], "test_manual")
        te_a = _source_mrr(res["test"], "test_auto")
        print(
            f"- {name:22s}: valid={va_o:.4f} | test={te_o:.4f} "
            f"(manual={_fmt_opt(te_m)}, auto={_fmt_opt(te_a)})"
        )

    print("\n=== ABLATION STUDY ===")
    print(ablation_df.to_string(index=False))
    print(f"\nFinished in {results['runtime_seconds']:.1f}s. Artifacts saved in {out_dir}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())