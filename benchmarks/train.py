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
    return GradientBoostingClassifier(n_estimators=150, max_depth=4, learning_rate=0.05, subsample=0.7, max_features=0.5,
                                      min_samples_leaf=max(4, n // 120), random_state=0)  # fmt: skip


def pack(g: GradientBoostingClassifier, a: float, b: float, mid: np.ndarray) -> dict:
    trees = []
    for (t,) in g.estimators_:
        q = t.tree_
        trees.append({"f": [int(v) if left >= 0 else -1 for v, left in zip(q.feature, q.children_left, strict=True)],
                      "t": [round(float(v), 5) for v in q.threshold], "l": q.children_left.tolist(), "r": q.children_right.tolist(),
                      "v": [round(float(v) * g.learning_rate, 5) for v in q.value[:, 0, 0]]})  # fmt: skip
    prior = float(g.init_.class_prior_[1])
    return {"base": float(np.log(prior / (1 - prior))), "a": a, "b": b, "mid": [round(float(v), 5) for v in mid], "trees": trees}


GRID = [round(float(x), 2) for x in np.arange(0.5, 0.85, 0.05)]  # a mistake must be the likelier answer


def score(rows: list[dict], kind: str, hi: float) -> tuple[int, int]:
    """Found mistakes and false alarms of one type at one threshold."""
    for r in rows:
        for f in r["found"]:
            f["verdict"] = "mistake" if f["kind"] == kind and f["p"] >= hi else "style"
    t = tally(rows)
    return sum(v[0] for v in t["per"].values()), t["false"]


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
            m = (s == G) & (Y == 0)
            if m.sum() > 25:
                w[m] = 25 / m.sum()
        z = np.zeros(len(Y))
        for tr, te in GroupKFold(13).split(X, Y, G):
            z[te] = fresh(len(tr)).fit(X[tr], Y[tr], sample_weight=w[tr]).decision_function(X[te])
        cal = LogisticRegression(C=10).fit(z[:, None], Y)  # unweighted, so that the number means what it says
        a, b = float(cal.coef_[0, 0]), float(cal.intercept_[0])
        p = 1 / (1 + np.exp(-(a * z + b)))
        for f, q in zip(where, p, strict=True):
            f["p"] = float(q)
        full = fresh(len(Y)).fit(X, Y, sample_weight=w)
        m = pack(full, a, b, np.median(X, 0))
        model[kind] = m
        top = sorted(zip(full.feature_importances_, ns, strict=True), reverse=True)[:7]
        print(f"{kind:8s} n={len(Y):5d} mistakes={Y.sum():4d}  " + ", ".join(f"{n} {v:.2f}" for v, n in top))
    # Thresholds: one per type, all at the same exchange rate between a found mistake and a false alarm.
    both = rows + extra
    count = {k: {h: score(both, k, h) for h in GRID} for k in RAW}
    chosen: dict[str, float] = {}
    for rate in np.arange(0.2, 4, 0.1):
        pick = {k: max(GRID, key=lambda h, k=k: count[k][h][0] - rate * count[k][h][1]) for k in RAW}
        hits, false = (sum(count[k][pick[k]][i] for k in RAW) for i in (0, 1))
        if hits / max(1, hits + false) >= 0.90:
            chosen = pick
            break
    for k, m in model.items():
        m["hi"], m["lo"] = chosen[k], round(chosen[k] * 0.4, 3)
    print("thresholds", chosen)
    for name, part in (("dev", rows), ("dev and extra", both)):
        for r in part:
            for f in r["found"]:
                m = model[f["kind"]]
                f["verdict"] = "mistake" if f["p"] >= m["hi"] else "style" if f["p"] <= m["lo"] else "unsure"
        t = tally(part)
        print(f"{name}: recall {t['recall']:.3f} precision {t['precision']:.3f} unsure {sum(f['verdict'] == 'unsure' for r in part for f in r['found'])} {t['per']}")
    ps = np.array([f["p"] for r in both for f in r["found"]])
    ys = np.array([assign(r["events"], f["kind"], f["start"], f["end"]) == "mistake" for r in both for f in r["found"]])
    for low in np.arange(0, 1, 0.2):
        m = (ps >= low) & (ps < low + 0.2)
        print(f"P {low:.1f} to {low + 0.2:.1f}: {m.sum()} cases, said {ps[m].mean():.2f}, true {ys[m].mean():.2f}")
    if "--dry" not in sys.argv:
        (ROOT / "src" / "glitchlens" / "model.json").write_text(json.dumps(model, separators=(",", ":")), "utf8")


if __name__ == "__main__":
    main()
