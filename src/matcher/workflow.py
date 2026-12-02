"""Memory-bounded feature export and explicit label schema conversion for M3."""
from pathlib import Path
import shutil
import tempfile

import pandas as pd
import pyarrow.dataset as ds
from src.matcher.pairs import iter_pairs
from src.matcher.features import build_features


def normalize_labels(paths, output):
    """Merge manual/auto sheets, rejecting inconsistent duplicate query labels."""
    frames = []
    for path in paths:
        frame = pd.read_csv(path, dtype=str, keep_default_na=False)
        frame = frame.rename(columns={"ref_arxiv_id": "groundtruth_arxiv_id", "source": "label_source"})
        required = ["arxiv_id", "citation_key", "groundtruth_arxiv_id"]
        if not set(required) <= set(frame.columns):
            raise ValueError(f"{path}: missing label columns")
        for name in required:
            frame[name] = frame[name].str.strip()
        frame = frame[frame.groundtruth_arxiv_id.ne("")]
        frames.append(frame)
    merged = pd.concat(frames, ignore_index=True)
    keys = ["arxiv_id", "citation_key"]
    if merged.groupby(keys).groundtruth_arxiv_id.nunique().gt(1).any():
        raise ValueError("Conflicting labels for the same publication/citation")
    merged = merged.drop_duplicates(keys).sort_values(keys)
    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    merged.to_csv(temporary, index=False)
    temporary.replace(output)
    return merged


def export_features(bibtex, references, selection, output):
    """Filter Parquet per publication and write one feature shard at a time.

    Memory is bounded by the largest publication's cross product, not the corpus.
    Publish the directory only after every paper succeeds; refuse stale outputs.
    """
    output = Path(output)
    if output.exists():
        raise FileExistsError(f"{output}: choose a fresh feature directory")
    selected = pd.read_csv(selection, dtype=str, keep_default_na=False)
    papers = sorted(set(selected.loc[selected.partition.isin(["train", "valid", "test"]), "arxiv_id"]))
    bib = ds.dataset(bibtex, format="parquet")
    refs = ds.dataset(references, format="parquet")
    output.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".features-", dir=output.parent))
    count = 0
    try:
        for index, paper in enumerate(papers):
            predicate = ds.field("arxiv_id") == paper
            entries = bib.to_table(filter=predicate).to_pandas()
            candidates = refs.to_table(filter=predicate).to_pandas()
            for pairs in iter_pairs(entries, candidates, papers=[paper]):
                features = build_features(pairs)
                if len(features):
                    features.to_parquet(stage / f"part-{index:05d}.parquet", index=False)
                    count += len(features)
        if not count:
            raise ValueError("No candidate pairs for the selected publications")
        stage.rename(output)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    return count
