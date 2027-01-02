"""Model ranking by ROC-AUC and keeping rows of one patient/user together when testing."""

from __future__ import annotations

import numpy as np
import pandas as pd
import pytest

from sie.workspace.modeling import ModelSpec, parse_model_request
from sie.workspace.session import start_session
from sie.workspace.view import session_view


def _patients(n_patients: int = 80, visits: int = 10) -> bytes:
    """Each patient has a fixed 'fingerprint' column and a label unrelated to it: a model can only
    look right on a random split by recognising patients it has already seen."""
    rng = np.random.RandomState(3)
    rows = []
    for p in range(n_patients):
        fingerprint, label = rng.normal() * 5, int(rng.rand() < 0.5)
        for v in range(visits):
            rows.append(
                {
                    "patient_id": 1000 + p,
                    "visit": v,
                    "fingerprint": fingerprint + rng.normal() * 0.01,
                    "noise": rng.normal(),
                    "outcome": label,
                }
            )
    return pd.DataFrame(rows).sample(frac=1, random_state=0).to_csv(index=False).encode()


def _model(data: bytes, request: str) -> dict:
    session = start_session(data, "p.csv")
    session.ask(request)
    return session_view(session)["models"][-1]


def _best_auc(m: dict) -> float:
    columns = m["table"]["columns"]
    row = next(r for r in m["table"]["rows"] if "(best)" in r[0])
    return float(row[columns.index("ROC-AUC")])


def test_a_random_split_flatters_a_model_that_recognises_patients_and_a_group_split_does_not():
    data = _patients()
    random_split = _model(data, "Predict outcome")
    grouped = _model(data, "Predict outcome keeping patient_id together")
    assert random_split["evaluation"]["method"] == "holdout"
    assert grouped["evaluation"]["method"] == "group_holdout"
    assert _best_auc(random_split) > _best_auc(grouped) + 0.2
    assert _best_auc(grouped) < 0.75  # the label is unrelated to the columns: near chance


def test_no_patient_is_on_both_sides_of_the_split():
    ev = _model(_patients(), "Predict outcome keeping patient_id together")["evaluation"]
    assert (
        ev["train_groups"] + ev["test_groups"] == 80
    )  # disjoint sets that together cover all patients
    assert ev["group_column"] == "patient_id"


def test_the_group_column_is_not_used_as_a_predictor():
    m = _model(_patients(), "Predict outcome keeping patient_id together")
    left_out = {c["column"]: c["reason"] for c in m["excluded"]}
    assert "patient_id" in left_out and "together" in left_out["patient_id"]


def test_models_are_ranked_by_roc_auc_and_a_signal_free_file_is_called_a_coin_flip():
    rng = np.random.RandomState(0)
    n = 600
    df = pd.DataFrame({"a": rng.normal(size=n), "b": rng.normal(size=n), "y": rng.randint(0, 2, n)})
    m = _model(df.to_csv(index=False).encode(), "Predict y")
    assert m["evaluation"]["selection_metric"] == "ROC-AUC"
    assert any("coin flip" in w or "baseline" in w for w in m["warnings"])


def test_a_regression_is_still_ranked_by_rmse():
    rng = np.random.RandomState(0)
    df = pd.DataFrame({"a": rng.normal(size=200)})
    df["y"] = df["a"] * 2 + rng.normal(size=200) * 0.5  # clear of the 0.999 "derived" threshold
    m = _model(df.to_csv(index=False).encode(), "Predict y")
    assert m["evaluation"]["selection_metric"].startswith("RMSE")


def test_request_grammar_and_refusals():
    cols = ["patient_id", "visit", "outcome"]
    assert parse_model_request("Predict outcome keeping patient_id together", cols) == ModelSpec(
        "outcome", group_column="patient_id"
    )
    assert isinstance(parse_model_request("Predict outcome keeping nobody together", cols), str)
    assert isinstance(parse_model_request("Predict outcome keeping outcome together", cols), str)
    both = parse_model_request(
        "Predict outcome over time keeping patient_id together", cols, ["visit"]
    )
    assert isinstance(both, str) and "choose one" in both


def test_too_few_groups_are_refused_in_plain_words():
    df = pd.DataFrame({"g": ["a", "b", "c"] * 40, "x": range(120), "y": [0, 1] * 60})
    session = start_session(df.to_csv(index=False).encode(), "g.csv")
    step = session.ask("Predict y keeping g together")
    assert step.model is None and "at least 10" in step.message


def test_server_refuses_both_ways_to_test_at_once():
    import json
    import threading
    import urllib.request

    from sie.workspace_server import make_server

    server = make_server(0)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        port = server.server_address[1]
        body = json.dumps({"target": "outcome", "time": "visit", "group": "patient_id"}).encode()
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/model",
            data=body,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with pytest.raises(urllib.error.HTTPError) as info:
            urllib.request.urlopen(req)
        assert info.value.code in (400, 404)
    finally:
        server.shutdown()
        server.server_close()
