
from pathlib import Path
from functools import lru_cache
import warnings
import math

from fastapi import HTTPException
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[3]

CATS = [
    "state_code",
    "dist_code",
    "court_no",
    "type_name"
]

NUMS = ["filing_year", "filing_month"]

FEATURES = CATS + NUMS

LIMITATION = (
    "Historical estimate of total case duration. "
    "Not a guaranteed disposal date or remaining duration. "
    "Historical cases may not represent current court conditions."
)


class DurationRequest(BaseModel):

    state_code: str = Field(min_length=1)
    dist_code: str = Field(min_length=1)
    court_no: str = Field(min_length=1)
    type_name: str = Field(min_length=1)
    filing_year: int = Field(ge=1900, le=2100)
    filing_month: int = Field(ge=1, le=12)


def prepare(df):

    x = df[FEATURES].copy()

    for col in CATS:
        x[col] = x[col].fillna("Unknown").astype(str)

    for col in NUMS:
        x[col] = x[col].fillna(0)

    return x


@lru_cache(maxsize=1)
def load_bundle():

    import pandas as pd
    import numpy as np
    import joblib
    import sklearn

    from sklearn.exceptions import InconsistentVersionWarning
    from sklearn.ensemble import RandomForestRegressor

    from sklearn.metrics import (
        mean_absolute_error,
        mean_squared_error,
        r2_score
    )

    with warnings.catch_warnings():

        warnings.simplefilter("error", InconsistentVersionWarning)

        model = joblib.load(
            ROOT / "models/case_duration_model.pkl"
        )

    if list(model.feature_names_in_) != FEATURES:
        raise ValueError("Model feature mismatch.")

    if not isinstance(
        model.named_steps["regressor"], RandomForestRegressor
    ):
        raise ValueError("Unexpected regression model.")

    train = pd.read_csv(
        ROOT / "dataset/processed/training_data.csv"
    )

    test = pd.read_csv(
        ROOT / "dataset/processed/testing_data.csv"
    )

    x_train = prepare(train)
    x_test = prepare(test)

    encoder = (
        model.named_steps["preprocessor"]
        .named_transformers_["categorical"]
    )

    for i, col in enumerate(CATS):

        if set(x_train[col]) != set(map(str, encoder.categories_[i])):

            raise ValueError(
                "Training categories differ from model: " + col
            )

    valid = x_train.copy()

    for col in CATS:

        valid = valid[
            ~valid[col].str.strip().str.lower().isin(["", "unknown"])
        ]

    for col in NUMS:
        valid[col] = pd.to_numeric(valid[col], errors="coerce")

    valid = valid[
        valid.filing_year.between(1900, 2100)
        & valid.filing_month.between(1, 12)
        & (valid.filing_year % 1 == 0)
        & (valid.filing_month % 1 == 0)
    ]

    if valid.empty:
        raise ValueError("No valid training records.")

    combos = sorted(
        set(valid[CATS].itertuples(index=False, name=None))
    )

    years = sorted(set(valid.filing_year.astype(int)))
    months = sorted(set(valid.filing_month.astype(int)))

    row = valid.iloc[0]

    sample = {c: str(row[c]) for c in CATS}

    sample.update({
        c: int(row[c]) for c in NUMS
    })

    print(
        "Evaluating saved model on testing dataset...",
        flush=True
    )

    actual = pd.to_numeric(
        test["duration_days"], errors="raise"
    )

    if (
        len(test) < 2
        or not np.isfinite(actual).all()
        or (actual < 0).any()
    ):
        raise ValueError("Invalid testing targets.")

    predicted = model.predict(x_test)

    if not np.isfinite(predicted).all():
        raise ValueError("Invalid test predictions.")

    overlap = None

    if "ddl_case_id" in train and "ddl_case_id" in test:

        overlap = len(
            set(train.ddl_case_id.dropna().astype(str))
            &
            set(test.ddl_case_id.dropna().astype(str))
        )

    evaluation = {
        "training_records": len(train),
        "testing_records": len(test),

        "mae_days": round(
            float(mean_absolute_error(actual, predicted)), 2
        ),

        "rmse_days": round(
            math.sqrt(float(mean_squared_error(actual, predicted))),
            2
        ),

        "r2": round(
            float(r2_score(actual, predicted)), 4
        ),

        "shared_case_ids": overlap,

        "note": (
            "Evaluation on the saved test split. "
            "Current-year generalization is not established."
        )
    }

    return {
        "model": model,
        "combos": combos,
        "years": years,
        "months": months,
        "example": sample,
        "evaluation": evaluation,
        "sklearn_version": sklearn.__version__
    }


def predict(data):

    import pandas as pd

    bundle = load_bundle()

    combo = tuple(data[c] for c in CATS)

    if combo not in bundle["combos"]:

        raise ValueError(
            "Unknown court and case category combination."
        )

    if data["filing_year"] not in bundle["years"]:

        raise ValueError(
            "Filing year outside historical training range."
        )

    if data["filing_month"] not in bundle["months"]:

        raise ValueError(
            "Filing month not observed in training data."
        )

    frame = pd.DataFrame([data], columns=FEATURES)

    days = float(bundle["model"].predict(frame)[0])

    if not math.isfinite(days) or days < 0:
        raise ValueError("Invalid prediction.")

    return {"quality_status": "research_only", "quality_warning": 'Experimental historical estimate. Training excluded cases without decision dates, which can bias duration estimates. Not validated for current or pending cases.', 
        "status": "historical_estimate",
        "estimated_total_duration_days": round(days, 1),
        "inputs": data,
        "evaluation": bundle["evaluation"],
        "limitation": LIMITATION
    }


def register_duration_prediction(app):

    def require_model():

        try:
            return load_bundle()

        except Exception as error:

            raise HTTPException(
                503,
                "Duration model unavailable: " + type(error).__name__
            )

    @app.get(
        "/duration/health",
        tags=["ML Duration Prediction"]
    )
    def health():

        b = require_model()

        return {"quality_status": "research_only", "quality_warning": 'Experimental historical estimate. Training excluded cases without decision dates, which can bias duration estimates. Not validated for current or pending cases.', 
            "status": "ok",
            "model": "RandomForestRegressor",
            "sklearn_version": b["sklearn_version"],
            "features": FEATURES,
            "filing_years": b["years"],
            "evaluation": b["evaluation"],
            "limitation": LIMITATION
        }

    @app.get(
        "/duration/options",
        tags=["ML Duration Prediction"]
    )
    def options(
        state_code: str = None,
        dist_code: str = None,
        court_no: str = None
    ):

        b = require_model()
        combos = b["combos"]

        filtered = [
            x for x in combos
            if (state_code is None or x[0] == state_code)
            and (dist_code is None or x[1] == dist_code)
            and (court_no is None or x[2] == court_no)
        ]

        return {

            "state_codes": sorted({x[0] for x in combos}),

            "district_codes": (
                sorted({x[1] for x in filtered})
                if state_code else []
            ),

            "court_numbers": (
                sorted({x[2] for x in filtered})
                if state_code and dist_code else []
            ),

            "case_types": (
                sorted({x[3] for x in filtered})
                if state_code and dist_code and court_no else []
            ),

            "filing_years": b["years"],
            "filing_months": b["months"],
            "example_input": b["example"]
        }

    @app.post(
        "/predict-duration",
        tags=["ML Duration Prediction"]
    )
    def prediction(request: DurationRequest):

        require_model()

        try:
            return predict(request.model_dump())

        except ValueError as error:
            raise HTTPException(422, str(error))
