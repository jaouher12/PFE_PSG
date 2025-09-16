import pandas as pd
import numpy as np
import matplotlib.pyplot as plt

from sqlalchemy import create_engine
from urllib.parse import quote_plus

import xgboost as xgb
from sklearn.metrics import mean_absolute_error, mean_squared_error

# ===============================
# 0) Connexion SQL Server (ODBC)
# ===============================
SERVER   = r"JAWHER"          # ex: r"MONPC\SQLEXPRESS" ou "192.168.1.10,1433"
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

# ===============================
# 1) Extraction SQL (B2C/B2B/EXP)
# ===============================
SQL = """
SELECT
    CAST(f.Date AS date) AS [Date],
    f.Quantite           AS Quantite,
    dms.TypeMouvement    AS TypeMouvement
FROM table_fait AS f
JOIN dim_MouvementStock AS dms
    ON dms.PK_MS = f.FK_MS
WHERE dms.TypeMouvement IN ('B2C','B2B','EXP');
"""
print(SQL)

df = pd.read_sql(SQL, con=engine)
df["Date"] = pd.to_datetime(df["Date"])
df = df.sort_values("Date")

# On ignore TypeMouvement (juste filtre). Construction série quotidienne:
daily = (
    df.groupby("Date", as_index=True)["Quantite"]
      .sum()
      .to_frame("totals")
      .asfreq("D", fill_value=0.0)
)

# ===============================
# 2) Features calendrier
# ===============================
def create_features(series: pd.Series) -> pd.DataFrame:
    X = pd.DataFrame(index=series.index)
    X["totals"]     = series.values
    X["dayofyear"]  = X.index.dayofyear
    X["dayofweek"]  = X.index.dayofweek
    X["quarter"]    = X.index.quarter
    X["month"]      = X.index.month
    X["year"]       = X.index.year
    X["weekofyear"] = X.index.isocalendar().week.astype(int)
    return X

data = create_features(daily["totals"])

# ===============================
# 3) Split : 3 derniers mois = test
# ===============================
last_date  = data.index.max()
test_start = (last_date - pd.DateOffset(months=3)) + pd.Timedelta(days=1)

train = data.loc[data.index <  test_start].copy()
test  = data.loc[data.index >= test_start].copy()

if train.empty or test.empty:
    raise ValueError("Jeu train/test vide : vérifie qu'il y a >3 mois d'historique.")

FEATURES = ["dayofyear","dayofweek","quarter","month","year","weekofyear"]
TARGET   = "totals"

X_train, y_train = train[FEATURES], train[TARGET]
X_test,  y_test  = test[FEATURES],  test[TARGET]

# ===============================
# 4) Modèle XGBoost
"""reg = xgb.XGBRegressor(
    objective="reg:squarederror",
    n_estimators=3000,        # grand
    learning_rate=0.03,       # ou 0.02
    max_depth=4,              # un peu + que 3, moins que 6
    min_child_weight=5,       # stabilise
    subsample=0.8,
    colsample_bytree=0.8,
    reg_lambda=1.0,
    random_state=42,
    eval_metric="rmse",
)"""
reg.fit(X_train, y_train, eval_set=[(X_test, y_test)], early_stopping_rounds=200, verbose=100)

# ===============================
reg = xgb.XGBRegressor(
    objective="count:poisson",
    max_delta_step=1,  # stabilise Poisson
    n_estimators=3000, learning_rate=0.03,
    max_depth=4, min_child_weight=5,
    subsample=0.8, colsample_bytree=0.8,
    random_state=42, eval_metric="rmse",
)


reg.fit(
    X_train, y_train,
    eval_set=[(X_train, y_train), (X_test, y_test)],
    verbose=100,
    
)

# Importances (si tu veux tracer, décommente)
# fi = pd.DataFrame({'importance': reg.feature_importances_}, index=reg.feature_names_in_)
# fi.sort_values('importance').plot(kind='barh', title='Feature Importance'); plt.show()

# ===============================
# 5) Prédictions & métriques test
# ===============================
test["prediction"] = reg.predict(X_test)
full = daily.join(test[["prediction"]], how="left")  # aligne sur toutes les dates

mae = mean_absolute_error(y_test, test["prediction"])
try:
    rmse = mean_squared_error(y_test, test["prediction"], squared=False)
except TypeError:
    rmse = np.sqrt(mean_squared_error(y_test, test["prediction"]))
print(f"MAE test (3 mois):  {mae:,.2f}")
print(f"RMSE test (3 mois): {rmse:,.2f}")

# ===============================
# 6) Plot quotidien : vérité + prédiction
# ===============================
plt.figure(figsize=(15,5))
plt.plot(full.index, full["totals"], label="Truth Data", linewidth=1.5)
plt.plot(full.index, full["prediction"], label="Predictions", linewidth=1.5)
plt.axvline(test.index.min(), linestyle=":", alpha=0.8, label="Début test")
plt.title("Quantité quotidienne — Vérité vs Prédiction (B2C+B2B+EXP)")
plt.xlabel("Date"); plt.ylabel("Quantité"); plt.legend(); plt.tight_layout(); plt.show()

# ===============================
# 7) Plot mensuel (lignes)
# ===============================
monthly_hist = full["totals"].resample("MS").sum()
monthly_pred = full["prediction"].resample("MS").sum()

test_start_month = test.index.min().to_period("M").to_timestamp()  # 1er jour du mois de début test
hist_before_test = monthly_hist.loc[monthly_hist.index < test_start_month]

plt.figure(figsize=(14,5))
plt.plot(hist_before_test.index, hist_before_test.values, label="Historique (mensuel)", linewidth=1.5)
plt.plot(monthly_hist.loc[monthly_hist.index >= test_start_month].index,
         monthly_hist.loc[monthly_hist.index >= test_start_month].values,
         label="Vérité (test, mensuel)", linewidth=2.0)
plt.plot(monthly_pred.dropna().index, monthly_pred.dropna().values, linestyle="--",
         label="Prédiction (mensuel)")
plt.axvline(test_start_month, linestyle=":", alpha=0.8, label="Début test (mois)")
plt.title("Quantité par mois — Historique vs Prédiction (B2C+B2B+EXP)")
plt.xlabel("Mois"); plt.ylabel("Quantité (somme mensuelle)"); plt.legend(); plt.tight_layout(); plt.show()
