"""Check whether extracted features separate your theme labels, and label new levels.

Usage:
  .venv/bin/python cluster_themes.py            # evaluate on labeled seed levels
  .venv/bin/python cluster_themes.py --predict  # also label unlabeled (scraped) levels

Reads features/features.jsonl and features/id_hist.json (from extract_features.py).
Seed labels = folder_theme (the hand-picked set). Writes features/theme_predictions.jsonl
with --predict.
"""
import argparse
import json
from pathlib import Path

import numpy as np
from sklearn.cluster import KMeans
from sklearn.feature_extraction import DictVectorizer
from sklearn.feature_extraction.text import TfidfTransformer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import adjusted_rand_score, confusion_matrix
from sklearn.model_selection import LeaveOneOut, cross_val_predict
from sklearn.preprocessing import normalize

HERE = Path(__file__).resolve().parent
FEATS = HERE / "features"
HUES = ["red", "orange", "yellow", "lime", "green", "teal", "cyan", "azure", "blue",
        "purple", "magenta", "pink"]
MODES = ["cube", "ship", "ball", "ufo", "wave", "robot", "spider", "swing"]


def key(r):
    return str(r.get("level_id") or r["path"])


def hue_matrix(rows):
    def vec(d):
        v = np.array([d.get(h, 0) for h in HUES], float)
        return v / v.sum() if v.sum() else v
    return np.array([np.concatenate([vec(r["color_trigger_hues"]), vec(r["header_hues"])])
                     for r in rows])


def gameplay_matrix(rows):
    return np.array([[r["gamemode_fraction"].get(m, 0) for m in MODES]
                     + [min(r["trigger_ratio"], 1.0), min(r["speed_changes"] / 20, 1.0)]
                     for r in rows])


def build(rows, hists, vec=None, tfidf=None):
    """Return dict of feature blocks. Fit vectorizers on first call, reuse after."""
    docs = [{k: np.log1p(v) for k, v in hists[key(r)].items()} for r in rows]
    if vec is None:
        vec = DictVectorizer()
        counts = vec.fit_transform(docs)
        tfidf = TfidfTransformer(sublinear_tf=False).fit(counts)
    else:
        counts = vec.transform(docs)
    ids = tfidf.transform(counts).toarray()
    return {"ids": ids, "hues": hue_matrix(rows), "gameplay": gameplay_matrix(rows)}, vec, tfidf


def combine(blocks, names, weights=None):
    parts = []
    for n in names:
        b = normalize(blocks[n]) if n != "hues" else blocks[n]
        parts.append(b * (weights or {}).get(n, 1.0))
    return np.hstack(parts)


def evaluate(X, y, name):
    clf = LogisticRegression(max_iter=2000, C=5.0)
    pred = cross_val_predict(clf, X, y, cv=LeaveOneOut())
    acc = (pred == y).mean()
    print(f"{name:22} leave-one-out accuracy: {acc:.2f}")
    return pred, acc


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--predict", action="store_true")
    a = ap.parse_args()

    rows = [json.loads(l) for l in (FEATS / "features.jsonl").open()]
    hists = json.loads((FEATS / "id_hist.json").read_text())
    seed = [r for r in rows if r.get("folder_theme")]
    other = [r for r in rows if not r.get("folder_theme")]
    y = np.array([r["folder_theme"] for r in seed])
    print(f"{len(seed)} labeled seed levels, {len(other)} unlabeled\n")
    print("class counts:", {str(c): int((y == c).sum()) for c in sorted(set(y))}, "\n")

    blocks, vec, tfidf = build(seed, hists)

    # 1. Which feature sets carry theme signal? (leave-one-out, so no train/test leakage)
    best = (None, -1, None)
    for names in (["ids"], ["hues"], ["gameplay"], ["ids", "hues"], ["ids", "hues", "gameplay"]):
        pred, acc = evaluate(combine(blocks, names), y, "+".join(names))
        if acc > best[1]:
            best = (names, acc, pred)
    names, acc, pred = best
    print(f"\nbest: {'+'.join(names)} ({acc:.2f})")
    labels = [str(c) for c in sorted(set(y))]
    print("confusion (rows=true, cols=pred):", labels)
    print(confusion_matrix(y, pred, labels=labels))
    print("\nmisclassified:")
    for r, p in zip(seed, pred):
        if p != r["folder_theme"]:
            print(f"  {r['name']:26} true={r['folder_theme']:13} pred={p}")

    # 2. Unsupervised: do clusters line up with the labels at all?
    X = combine(blocks, names)
    km = KMeans(n_clusters=len(labels), n_init=20, random_state=0).fit(X)
    print(f"\nKMeans(k={len(labels)}) adjusted Rand vs. labels: {adjusted_rand_score(y, km.labels_):.2f}"
          "  (0 = random, 1 = perfect)")

    # 3. Most theme-defining object IDs (mean tf-idf lift vs. other themes)
    idsX = blocks["ids"]
    feat_names = np.array(vec.get_feature_names_out())
    print("\nmost distinctive object IDs per theme:")
    for c in labels:
        lift = idsX[y == c].mean(0) - idsX[y != c].mean(0)
        top = np.argsort(-lift)[:10]
        print(f"  {c:13}", ", ".join(feat_names[top]))

    # 4. Label unlabeled levels
    if a.predict and other:
        full, _, _ = build(other, hists, vec, tfidf)
        clf = LogisticRegression(max_iter=2000, C=5.0).fit(X, y)
        Xo = combine(full, names)
        proba = clf.predict_proba(Xo)
        out = FEATS / "theme_predictions.jsonl"
        with out.open("w") as fh:
            for r, p in zip(other, proba):
                i = int(p.argmax())
                fh.write(json.dumps({"level_id": r.get("level_id"), "name": r.get("name"),
                                     "theme": clf.classes_[i], "confidence": round(float(p[i]), 3),
                                     "probs": {c: round(float(v), 3) for c, v in zip(clf.classes_, p)}}) + "\n")
        print(f"\nlabeled {len(other)} levels -> {out}")
        print("note: only 3 seed themes exist, so every level gets forced into one of them;"
              " use confidence to filter.")


if __name__ == "__main__":
    main()
