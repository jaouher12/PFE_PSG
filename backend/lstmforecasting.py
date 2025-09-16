
import warnings
warnings.filterwarnings("ignore")

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
from datetime import timedelta

from sqlalchemy import create_engine
from urllib.parse import quote_plus

from sklearn.preprocessing import MinMaxScaler
from sklearn.metrics import mean_absolute_error, mean_squared_error

import tensorflow as tf
from tensorflow.keras.models import Sequential
from tensorflow.keras.layers import LSTM, Dense, Input
from tensorflow.keras.callbacks import EarlyStopping



# B) Windows Auth (Trusted_Connection)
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

# ------------------------------
# 1) Extraction SQL (filtre B2B/B2C/EXP)
# ------------------------------
SQL = (
    "SELECT\n"
    "    CAST(f.Date AS date) AS [Date],\n"
    "    f.Quantite           AS Quantite,\n"
    "    dms.TypeMouvement    AS TypeMouvement\n"
    "FROM table_fait AS f\n"
    "JOIN dim_MouvementStock AS dms\n"
    "    ON dms.PK_MS = f.FK_MS\n"
    "WHERE dms.TypeMouvement IN ('B2C','B2B','EXP');"
)
print(SQL)

df = pd.read_sql(SQL, con=engine)
df["Date"] = pd.to_datetime(df["Date"])
df = df.sort_values("Date")

# On n'utilise pas TypeMouvement comme feature
df = df[["Date", "Quantite"]].copy()

# Série journalière agrégée (somme)
daily = (
    df.groupby("Date", as_index=True)["Quantite"]
      .sum()
      .to_frame("y")
      .sort_index()
)
daily = daily.asfreq("D", fill_value=0.0)

# ------------------------------
# 2) Split temporel : 3 derniers mois = test
# ------------------------------
last_date  = daily.index.max()
test_start = (last_date - pd.DateOffset(months=6)) + pd.Timedelta(days=1)
if (daily.index >= test_start).sum() == 0:
    raise ValueError("Pas assez de données pour 3 mois de test.")

print(f"Train: {daily.index.min().date()} → {(test_start - pd.Timedelta(days=1)).date()}")
print(f"Test : {test_start.date()} → {last_date.date()}")

# ------------------------------
# 3) Préparation LSTM (univariée)
# ------------------------------
# Normalisation 0-1
scaler = MinMaxScaler()
y_scaled = scaler.fit_transform(daily[["y"]].values)  # shape (T, 1)

# Crée des séquences glissantes (lookback jours -> prédiction du jour t)
def make_sequences(series_1d, dates_index, lookback=28):
    """
    series_1d: np.array shape (T, 1)
    dates_index: DatetimeIndex de longueur T
    return X (N, lookback, 1), y (N, 1), target_dates (N,)
    """
    X, y, dts = [], [], []
    for i in range(lookback, len(series_1d)):
        X.append(series_1d[i - lookback:i])
        y.append(series_1d[i])
        dts.append(dates_index[i])
    return np.array(X), np.array(y), np.array(dts)

LOOKBACK = 28
X_all, y_all, target_dates = make_sequences(y_scaled, daily.index, lookback=LOOKBACK)

# Mask train/test basé sur date de la cible
train_mask = target_dates < np.datetime64(test_start)
test_mask  = target_dates >= np.datetime64(test_start)

X_train, y_train = X_all[train_mask], y_all[train_mask]
X_test,  y_test  = X_all[test_mask],  y_all[test_mask]
dates_test = target_dates[test_mask]

if len(y_train) == 0 or len(y_test) == 0:
    raise ValueError("Fenêtre de train/test vide. Ajustez LOOKBACK ou la période test.")

print(f"Train samples: {len(y_train)}, Test samples: {len(y_test)}")

# ------------------------------
# 4) Modèle LSTM
# ------------------------------
tf.random.set_seed(42)
np.random.seed(42)

model = Sequential([
    Input(shape=(LOOKBACK, 1)),
    LSTM(64, return_sequences=False),
    Dense(1)
])
model.compile(optimizer="adam", loss="mse")

es = EarlyStopping(monitor="val_loss", patience=10, restore_best_weights=True)
hist = model.fit(
    X_train, y_train,
    validation_split=0.1,
    epochs=200,
    batch_size=32,
    callbacks=[es],
    verbose=0
)
print("Best val_loss:", min(hist.history["val_loss"]))

# ------------------------------
# 5) Évaluation sur la fenêtre test
# ------------------------------
y_pred_test_scaled = model.predict(X_test, verbose=0)
y_pred_test = scaler.inverse_transform(y_pred_test_scaled).ravel()
y_test_inv  = scaler.inverse_transform(y_test).ravel()

# Métriques
mae = mean_absolute_error(y_test_inv, y_pred_test)
try:
    rmse = mean_squared_error(y_test_inv, y_pred_test, squared=False)
except TypeError:
    rmse = np.sqrt(mean_squared_error(y_test_inv, y_pred_test))
print(f"MAE (test 3 mois):  {mae:,.2f}")
print(f"RMSE (test 3 mois): {rmse:,.2f}")

# ------------------------------
# 6) Prévision future (récursive) sur N_FUTURE jours
# ------------------------------
N_FUTURE = 14

def forecast_future_lstm(model, series_scaled, lookback, n_days, scaler):
    """
    series_scaled: np.array shape (T, 1)
    """
    buf = series_scaled.copy().astype(np.float32)
    preds = []
    for _ in range(n_days):
        window = buf[-lookback:].reshape(1, lookback, 1)
        p = model.predict(window, verbose=0)  # scaled
        preds.append(p[0, 0])
        buf = np.vstack([buf, p])  # append scaled pred
    preds = np.array(preds).reshape(-1, 1)
    return scaler.inverse_transform(preds).ravel()

future_vals = forecast_future_lstm(model, y_scaled, LOOKBACK, N_FUTURE, scaler)
future_index = pd.date_range(start=last_date + pd.Timedelta(days=1), periods=N_FUTURE, freq="D")
future_df = pd.DataFrame({"y_pred": future_vals}, index=future_index)

# ------------------------------
# 7) PLOTS
# ------------------------------
# A) Plot quotidien (historique, vérité test, prédiction test, prévision future)
plt.figure(figsize=(14,5))
plt.plot(daily.index, daily["y"], label="Historique (Quantité)", linewidth=1.5)
# vérité test (épais)
plt.plot(dates_test, y_test_inv, label="Vérité (3 derniers mois)", linewidth=2.0)
# prédiction test (pointillé)
plt.plot(dates_test, y_pred_test, linestyle="--", label="Prédiction (3 derniers mois)")
# future (pointillé fin)
plt.plot(future_df.index, future_df["y_pred"], linestyle="--", alpha=0.8, label=f"Prévision +{N_FUTURE}j")
# ligne verticale au début du test
plt.axvline(pd.to_datetime(dates_test.min()), linestyle=":", alpha=0.8, label="Début fenêtre test")
plt.title("LSTM — Historique, Test et Prévision (B2C+B2B+EXP)")
plt.xlabel("Date"); plt.ylabel("Quantité"); plt.legend(); plt.tight_layout(); plt.show()

# Séries quotidiennes vérité & prédiction sur la fenêtre test
true_daily_test = pd.Series(y_test_inv, index=pd.to_datetime(dates_test))
pred_daily_test = pd.Series(y_pred_test, index=pd.to_datetime(dates_test))

# 1) Agrégations mensuelles
monthly_hist = daily['y'].resample('MS').sum()              # historique complet (mensuel)
true_monthly = true_daily_test.resample('MS').sum()         # vérité (mensuel) sur la fenêtre test
pred_monthly = pred_daily_test.resample('MS').sum()         # prédiction (mensuel) sur la fenêtre test

# 2) Pour éviter de tracer deux fois les mêmes mois, on coupe l'historique avant le mois de début du test
test_start_month = pd.to_datetime(dates_test.min()).to_period('M').to_timestamp()  # 1er jour du mois de début test
hist_before_test = monthly_hist.loc[monthly_hist.index < test_start_month]

# 3) Plot unique (lignes)
plt.figure(figsize=(14,5))
plt.plot(hist_before_test.index, hist_before_test.values, label="Historique (mensuel)", linewidth=1.5)
plt.plot(true_monthly.index, true_monthly.values, label="Vérité (test, mensuel)", linewidth=2.0)
plt.plot(pred_monthly.index, pred_monthly.values, linestyle="--", label="Prédiction (test, mensuel)")

# Ligne verticale au début du mois de test
plt.axvline(test_start_month, linestyle=":", alpha=0.8, label="Début fenêtre test (mois)")

plt.title("LSTM — Quantité par mois : Historique vs Prédiction sur la fenêtre test (B2C+B2B+EXP)")
plt.xlabel("Mois")
plt.ylabel("Quantité (somme mensuelle)")
plt.legend()
plt.tight_layout()
plt.show()

# 4) Métriques mensuelles sur la fenêtre test
months = true_monthly.index.union(pred_monthly.index)
y_true_m = true_monthly.reindex(months, fill_value=0.0).values
y_pred_m = pred_monthly.reindex(months, fill_value=0.0).values

mae_m = mean_absolute_error(y_true_m, y_pred_m)
try:
    rmse_m = mean_squared_error(y_true_m, y_pred_m, squared=False)
except TypeError:
    rmse_m = np.sqrt(mean_squared_error(y_true_m, y_pred_m))


# ------------------------------
# 8) Exports CSV
# ------------------------------
daily.reset_index().rename(columns={"index":"Date", "y":"Quantite"}).to_csv("daily_quantities.csv", index=False)
future_df.reset_index().rename(columns={"index":"Date"}).to_csv("lstm_forecast_next_days.csv", index=False)

