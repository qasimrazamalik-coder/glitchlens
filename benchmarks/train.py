"""Train the intent model on the development split and write src/glitchlens/model.json.

Cross-validation is grouped by source, so no video helps to judge itself. The probabilities are
calibrated on those held-out predictions, and the two verdict thresholds are chosen there too.
"""

from __future__ import annotations

import json
import sys
import warnings

import numpy as np
from common import ROOT, assign, tally
from sklearn.ensemble import GradientBoostingClassifier
from sklearn.linear_model import LogisticRegression
from sklearn.model_selection import GroupKFold

from glitchlens.judge import RAW, names

warnings.filterwarnings("ignore")


def fresh(n: int) -> GradientBoostingClassifier:
    return GradientBoostingClassifier(n_estimators=90, max_depth=3, learning_rate=0.08, subsample=0.7, max_features=0.5,
                                      min_samples_leaf=max(4, n // 80), random_state=0)  # fmt: skip


def pack(g: GradientBoostingClassifier, a: float, b: float, mid: np.ndarray) -> dict:
    trees = []
    for (t,) in g.estimators_:
        q = t.tree_
        trees.append({"f": [int(v) if left >= 0 else -1 for v, left in zip(q.feature, q.children_left, strict=True)],
                      "t": [round(float(v), 5) for v in q.threshold], "l": q.children_left.tolist(), "r": q.children_right.tolist(),
                      "v": [round(float(v) * g.learning_rate, 5) for v in q.value[:, 0, 0]]})  # fmt: skip
    prior = float(g.init_.class_prior_[1])
    return {"base": float(np.log(prior / (1 - prior))), "a": a, "b": b, "mid": [round(float(v), 5) for v in mid], "trees": trees}


def main() -> None:
    rows = json.loads((ROOT / "logs" / "rows_dev.json").read_text("utf8"))
    more = ROOT / "logs" / "rows_extra.json"
    extra = json.loads(more.read_text("utf8")) if more.exists() and "--no-extra" not in sys.argv else []
    model = {}
    for kind in RAW:
        ns = names(kind)
        x, y, g, where = [], [], [], []
        for r in rows + extra:
            for f in r["found"]:
                if f["kind"] != kind:
                    continue
                x.append([f["features"][n] for n in ns])
                y.append(assign(r["events"], kind, f["start"], f["end"]) == "mistake")
                g.append(r["source"])
                where.append(f)
        X, Y, G = np.array(x), np.array(y, int), np.array(g)
        w = np.ones(len(Y))
        # one busy video must not dominate: cap the total weight of its style examples
        for s in set(g):
            m = (G == s) & (Y == 0)
            if m.sum() > 25:
                w[m] = 25 / m.sum()
        z = np.zeros(len(Y))
        for tr, te in GroupKFold(8).split(X, Y, G):
            z[te] = fresh(len(tr)).fit(X[tr], Y[tr], sample_weight=w[tr]).decision_function(X[te])
        cal = LogisticRegression(C=10).fit(z[:, None], Y, sample_weight=w)
        a, b = float(cal.coef_[0, 0]), float(cal.intercept_[0])
        p = 1 / (1 + np.exp(-(a * z + b)))
        for f, q in zip(where, p, strict=True):
            f["p"] = float(q)
        full = fresh(len(Y)).fit(X, Y, sample_weight=w)
        m = pack(full, a, b, np.median(X, 0))
        model[kind] = m
        top = sorted(zip(full.feature_importances_, ns, strict=True), reverse=True)[:7]
        print(f"{kind:8s} n={len(Y):5d} mistakes={Y.sum():4d}  " + ", ".join(f"{n} {v:.2f}" for v, n in top))
    best = None
    for hi in (0.3, 0.35, 0.4, 0.45, 0.5, 0.55, 0.6, 0.65, 0.7):
        for r in rows:
            for f in r["found"]:
                f["verdict"] = "mistake" if f["p"] >= hi else "style" if f["p"] <= hi / 3 else "unsure"
        t = tally(rows)
        n_uns = sum(f["verdict"] == "unsure" for r in rows for f in r["found"])
        print(f"hi {hi:.2f}: recall {t['recall']:.3f} precision {t['precision']:.3f} unsure {n_uns}  {t['per']}")
        gap = max(0, 0.95 - t["recall"]) + max(0, 0.90 - t["precision"])
        if best is None or gap < best[0] - 1e-9:
            best = (gap, hi)
    for m in model.values():
        m["hi"], m["lo"] = best[1], round(best[1] / 3, 3)
    print("chosen threshold", best[1])
    if "--dry" not in sys.argv:
        (ROOT / "src" / "glitchlens" / "model.json").write_text(json.dumps(model, separators=(",", ":")), "utf8")


if __name__ == "__main__":
    main()
