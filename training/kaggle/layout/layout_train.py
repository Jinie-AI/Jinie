"""Train the Jinie layout recommender (Random Forest) on the RICO-derived dataset.

Splits are by APP (screens of one app never appear in both train and test).
Reports: majority baseline, Jinie's rule fallback, Random Forest (exported), LightGBM (comparison).
The exported pipeline (DictVectorizer -> RandomForest) is what backend/modules/engine/models.py loads.
"""
import argparse
import json
from collections import Counter
from pathlib import Path

import joblib
import numpy as np
import sklearn
from sklearn.ensemble import RandomForestClassifier
from sklearn.feature_extraction import DictVectorizer
from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
from sklearn.model_selection import GridSearchCV, GroupKFold, GroupShuffleSplit
from sklearn.pipeline import Pipeline

from layout_data import LAYOUTS

FEATURES = ["business", "page", "style", "density"]
RULES = {"minimal": "grid", "luxury": "editorial", "playful": "cards"}


def top2(model, X, y):
    probs = model.predict_proba(X)
    classes = list(model.classes_)
    best2 = np.argsort(probs, axis=1)[:, -2:]
    return float(np.mean([classes.index(t) in row for t, row in zip(y, best2)]))


def report(y, pred, model=None, X=None):
    out = {"accuracy": round(accuracy_score(y, pred), 4),
           "macro_f1": round(f1_score(y, pred, average="macro", labels=LAYOUTS, zero_division=0), 4),
           "confusion_matrix": confusion_matrix(y, pred, labels=LAYOUTS).tolist(), "labels": LAYOUTS,
           "per_class": classification_report(y, pred, labels=LAYOUTS, output_dict=True, zero_division=0)}
    if model is not None:
        out["top2_accuracy"] = round(top2(model, X, y), 4)
    return out


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--data", required=True)
    p.add_argument("--out", required=True)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()

    rows = [json.loads(l) for l in Path(args.data).read_text(encoding="utf-8").splitlines() if l.strip()]
    X = [{k: r[k] for k in FEATURES} for r in rows]
    y = np.array([r["layout"] for r in rows])
    groups = np.array([r["app"] for r in rows])

    outer = GroupShuffleSplit(n_splits=1, test_size=.2, random_state=args.seed)
    train_idx, hold_idx = next(outer.split(X, y, groups))
    inner = GroupShuffleSplit(n_splits=1, test_size=.5, random_state=args.seed)
    val_rel, test_rel = next(inner.split(hold_idx, y[hold_idx], groups[hold_idx]))
    val_idx, test_idx = hold_idx[val_rel], hold_idx[test_rel]
    pick = lambda idx: ([X[i] for i in idx], y[idx])  # noqa: E731
    (Xtr, ytr), (Xva, yva), (Xte, yte) = pick(train_idx), pick(val_idx), pick(test_idx)
    print({"train": len(ytr), "validation": len(yva), "test": len(yte)}, Counter(y))

    rf = Pipeline([("vec", DictVectorizer(sparse=False)),
                   ("forest", RandomForestClassifier(class_weight="balanced", random_state=args.seed, n_jobs=-1))])
    search = GridSearchCV(rf, {"forest__n_estimators": [200, 400], "forest__max_depth": [None, 8, 14],
                               "forest__min_samples_leaf": [1, 3, 10]},
                          scoring="f1_macro", cv=GroupKFold(n_splits=5), n_jobs=-1)
    search.fit(Xtr, ytr, groups=groups[train_idx])
    best = search.best_estimator_

    majority = Counter(ytr).most_common(1)[0][0]
    results = {
        "provenance": "RICO (66k real Android screens) + Enrico topics. Layout labels from screen geometry; inputs "
                      "from app metadata (business), screen text/components (page) and screenshot colours (style).",
        "caveats": ["Business is mapped from Play Store category + app-name keywords (some noise).",
                    "Style is a colour proxy: dark background=luxury, high colourfulness=playful, light+muted=minimal.",
                    "Layout labels are geometric heuristics; see layout_audit.png for a visual spot check."],
        "sklearn": sklearn.__version__, "seed": args.seed, "best_params": search.best_params_,
        "cv_macro_f1": round(search.best_score_, 4),
        "split_sizes": {"train": len(ytr), "validation": len(yva), "test": len(yte)},
        "label_distribution": dict(Counter(y)),
        "test": {
            "majority_baseline": report(yte, [majority] * len(yte)),
            "jinie_rules_baseline": report(yte, [RULES.get(x["style"], "grid") for x in Xte]),
            "random_forest": report(yte, best.predict(Xte), best, Xte),
        },
        "validation": {"random_forest": report(yva, best.predict(Xva), best, Xva)},
    }
    try:
        from lightgbm import LGBMClassifier
        lgbm = Pipeline([("vec", DictVectorizer(sparse=False)),
                         ("lgbm", LGBMClassifier(n_estimators=300, learning_rate=.05, num_leaves=31,
                                                 class_weight="balanced", random_state=args.seed, verbose=-1))])
        lgbm.fit(Xtr, ytr)
        results["test"]["lightgbm"] = report(yte, lgbm.predict(Xte), lgbm, Xte)
    except ImportError:
        results["test"]["lightgbm"] = "lightgbm not installed"

    # Refit the chosen configuration on train+validation for the exported model.
    final = search.best_estimator_.fit([X[i] for i in np.concatenate([train_idx, val_idx])],
                                       y[np.concatenate([train_idx, val_idx])])
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    joblib.dump(final, out / "layout.joblib")
    (out / "layout_metrics.json").write_text(json.dumps(results, indent=2, default=str))
    for name, res in results["test"].items():
        if isinstance(res, dict):
            print(f"{name:22s} acc={res['accuracy']:.3f} macroF1={res['macro_f1']:.3f} top2={res.get('top2_accuracy', '-')}")
    probe = {"business": "clothing", "page": "home", "style": "luxury", "density": "comfortable"}
    print("probe", probe, dict(zip(final.classes_, final.predict_proba([probe])[0].round(3))))


if __name__ == "__main__":
    main()
