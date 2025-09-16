import secrets
from datetime import datetime, timedelta, date
from typing import Optional, List, Literal

import numpy as np
import pandas as pd

from sqlalchemy import create_engine, text
from urllib.parse import quote_plus
from pydantic import BaseModel
import xgboost as xgb
from sklearn.metrics import mean_absolute_error, mean_squared_error

# -----------------------------
# Config
# -----------------------------


SERVER   = r"JAWHER"
DATABASE = "DWH_PSG2"
params = {
    "DRIVER": "ODBC Driver 17 for SQL Server",
    "SERVER": SERVER,
    "DATABASE": DATABASE,
    "Trusted_Connection": "yes",
    "Encrypt": "no",
    "TrustServerCertificate": "yes",
}
odbc_str = ";".join(f"{k}={v}" for k, v in params.items())
engine = create_engine("mssql+pyodbc:///?odbc_connect=" + quote_plus(odbc_str))




# -----------------------------
# Auth minimal (JWT Bearer)
# -----------------------------


# -----------------------------
# Pydantic models
# -----------------------------
class TimePoint(BaseModel):
    date: date
    value: float

class HistoryResponse(BaseModel):
    points: List[TimePoint]
    max_date: date

class ForecastRequest(BaseModel):
    frequency: Literal["D", "MS"] = "D"           # quotidien ou mensuel (MS = début de mois)
    horizon_days: Optional[int] = None            # si frequency="D"
    horizon_months: Optional[int] = None          # si frequency="MS"
    start_date: Optional[date] = None             # optionnel: début spécifique (doit être > max historique)
    end_date: Optional[date] = None               # optionnel: fin spécifique

class ForecastResponse(BaseModel):
    history_points: List[TimePoint]   # renvoyés pour overlay simple côté front
    forecast_points: List[TimePoint]
    history_max_date: date

# -----------------------------
# Data & ML helpers
# -----------------------------
SQL_BASE = """
SELECT
    CAST(f.Date AS date) AS [Date],
    f.Quantite           AS Quantite,
    dms.TypeMouvement    AS TypeMouvement
FROM table_fait AS f
JOIN dim_MouvementStock AS dms
    ON dms.PK_MS = f.FK_MS
WHERE dms.TypeMouvement IN ('B2C','B2B','EXP')
"""

def load_daily_series(start: Optional[date] = None, end: Optional[date] = None) -> pd.DataFrame:
    clauses = []
    if start:
        clauses.append(f"CAST(f.Date AS date) >= '{start}'")
    if end:
        clauses.append(f"CAST(f.Date AS date) <= '{end}'")
    where_extra = ""
    if clauses:
        where_extra = " AND " + " AND ".join(clauses)
    sql = SQL_BASE + where_extra + ";"
    df = pd.read_sql(sql, con=engine)
    df["Date"] = pd.to_datetime(df["Date"])
    daily = (df.groupby("Date", as_index=True)["Quantite"]
               .sum()
               .to_frame("y")
               .asfreq("D", fill_value=0.0)
               .sort_index())
    return daily

def create_features(series: pd.Series) -> pd.DataFrame:
    X = pd.DataFrame(index=series.index)
    X["y"]          = series.values
    X["dayofyear"]  = X.index.dayofyear
    X["dayofweek"]  = X.index.dayofweek
    X["quarter"]    = X.index.quarter
    X["month"]      = X.index.month
    X["year"]       = X.index.year
    X["weekofyear"] = X.index.isocalendar().week.astype(int)
    return X

def train_xgb(
    daily_train: pd.DataFrame,
    daily_val: Optional[pd.DataFrame] = None,   # optionnel: série 'y' de validation
    val_days: int = 28,                         # sinon on prend les 28 derniers jours du train
    verbose: int = 100
) -> xgb.XGBRegressor:
    """
    Entraîne un XGBoost sur daily_train['y'].
    - Si daily_val est None, utilise les 'val_days' derniers jours du train comme validation (sans fuite future).
    - Sinon, utilise daily_val comme validation (à éviter pour un vrai test).
    """
    # ---- train features
    tr = create_features(daily_train["y"]).dropna()
    X_tr = tr.drop(columns=["y"])
    y_tr = tr["y"].values

    # ---- validation features
    if daily_val is None:
        # on prend une queue temporelle du train comme "val"
        cut = daily_train.index.max() - pd.Timedelta(days=val_days-1)
        val_series = daily_train.loc[daily_train.index >= cut]
    else:
        val_series = daily_val

    va = create_features(val_series["y"]).dropna()
    X_va = va.drop(columns=["y"])
    y_va = va["y"].values

    # (sécurité) aligne les colonnes si besoin
    X_va = X_va.reindex(columns=X_tr.columns, fill_value=0)

    # ---- modèle
    model = xgb.XGBRegressor(
        objective="count:poisson",
        max_delta_step=1,
        n_estimators=3000,
        learning_rate=0.03,
        max_depth=4,
        min_child_weight=5,
        subsample=0.8,
        colsample_bytree=0.8,
        random_state=42,
        eval_metric="rmse",
    )

    model.fit(
        X_tr, y_tr,
        eval_set=[(X_tr, y_tr), (X_va, y_va)],
        
        verbose=verbose,
    )
    return model


def forecast_days(model, history_daily: pd.DataFrame, n_days: int) -> pd.DataFrame:
    """
    Prévision récursive quotidienne n_days après la dernière date.
    IMPORTANT : calcule les features POUR next_date (pas pour le dernier jour connu).
    """
    hist = history_daily.copy()
    preds = []

    for _ in range(n_days):
        next_date = hist.index[-1] + pd.Timedelta(days=1)

        # Construire les features pour next_date
        tmp = hist.copy()
        tmp.loc[next_date, "y"] = np.nan  # placeholder pour générer les features à la bonne date
        feat = create_features(tmp["y"]).iloc[[-1]]
        x_next = feat.drop(columns=["y"])

        pred = float(model.predict(x_next)[0])
        hist.loc[next_date, "y"] = pred
        preds.append((next_date, pred))

    return pd.DataFrame(preds, columns=["Date", "y"]).set_index("Date")

_MODEL = None
_HISTORY = None
def get_or_train_model():
    global _MODEL, _HISTORY
    if _MODEL is None or _HISTORY is None:
        _HISTORY = load_daily_series()
        _MODEL = train_xgb(_HISTORY)
    return _MODEL, _HISTORY

"""
import matplotlib.pyplot as plt

daily = load_daily_series()

# 1) Fenêtre de test = 3 derniers mois
last_date  = daily.index.max()
test_start = (last_date - pd.DateOffset(months=3)) + pd.Timedelta(days=1)

if (daily.index >= test_start).sum() == 0:
    raise ValueError("Pas assez de données pour une fenêtre test de 3 mois.")

train_series = daily.loc[: test_start - pd.Timedelta(days=1)].copy()
test_series  = daily.loc[test_start :].copy()
test_index   = test_series.index

print(f"Train: {train_series.index.min().date()} → {train_series.index.max().date()}")
print(f"Test : {test_series.index.min().date()} → {test_series.index.max().date()} "
      f"({len(test_series)} jours)")

# 2) Entraîner le XGBoost (Poisson) SUR LE TRAIN UNIQUEMENT
model = train_xgb(train_series)

# 3) Prévoir récursivement EXACTEMENT la longueur du test (sans fuite d’info)
pred_test_df = forecast_days(model, train_series, n_days=len(test_series))
# Aligner l’index des prédictions sur les dates du test
pred_test_df.index = test_index
pred_test_df.rename(columns={"y": "y_pred"}, inplace=True)

# 4) Métriques sur la fenêtre test
y_test = test_series["y"].values
y_pred = pred_test_df["y_pred"].values

mae  = mean_absolute_error(y_test, y_pred)
try:
    rmse = mean_squared_error(y_test, y_pred, squared=False)
except TypeError:
    rmse = np.sqrt(mean_squared_error(y_test, y_pred))

print(f"MAE test (3 mois):  {mae:,.2f}")
print(f"RMSE test (3 mois): {rmse:,.2f}")

# 5) Assembler un DataFrame complet pour le tracé
full = daily.copy()                          # colonnes: 'y'
full["prediction"] = np.nan
full.loc[test_index, "prediction"] = y_pred  # on ne remplit que la fenêtre test

# ===============================
# 6) Plot quotidien : vérité + prédiction (overlay)
# ===============================
plt.figure(figsize=(15,5))
plt.plot(full.index, full["y"], label="Truth Data", linewidth=1.5)
plt.plot(full.index, full["prediction"], label="Predictions", linewidth=1.5)
plt.axvline(test_index.min(), linestyle=":", alpha=0.8, label="Début test")
plt.title("Quantité quotidienne — Vérité vs Prédiction (B2C+B2B+EXP)")
plt.xlabel("Date"); plt.ylabel("Quantité"); plt.legend(); plt.tight_layout(); plt.show()

# ===============================
# 7) Plot mensuel (lignes) : historique + vérité test + prédiction test
# ===============================
monthly_hist = full["y"].resample("MS").sum()
monthly_pred = full["prediction"].resample("MS").sum()

test_start_month = test_index.min().to_period("M").to_timestamp()  # 1er jour du mois du début test
hist_before_test = monthly_hist.loc[monthly_hist.index < test_start_month]

plt.figure(figsize=(14,5))
plt.plot(hist_before_test.index, hist_before_test.values,
         label="Historique (mensuel)", linewidth=1.5)

# vérité mensuelle pendant la fenêtre test
true_monthly = full.loc[test_index, "y"].resample("MS").sum()
plt.plot(true_monthly.index, true_monthly.values,
         label="Vérité (test, mensuel)", linewidth=2.0)

# prediction mensuelle pendant la fenêtre test
pred_monthly = full.loc[test_index, "prediction"].resample("MS").sum()
plt.plot(pred_monthly.dropna().index, pred_monthly.dropna().values,
         linestyle="--", label="Prédiction (test, mensuel)")

plt.axvline(test_start_month, linestyle=":", alpha=0.8, label="Début test (mois)")
plt.title("Quantité par mois — Historique vs Prédiction (B2C+B2B+EXP)")
plt.xlabel("Mois"); plt.ylabel("Quantité (somme mensuelle)"); plt.legend(); plt.tight_layout(); plt.show()
"""