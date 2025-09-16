import pandas as pd
import numpy as np
from datetime import timedelta
import matplotlib.pyplot as plt

from sklearn.metrics import mean_absolute_error, mean_squared_error
from sklearn.model_selection import TimeSeriesSplit

import xgboost as xgb
from sqlalchemy import create_engine






# >>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>
# RENSEIGNEZ CES PARAMÈTRES
SERVER   = "JAWHER"   # ex: "localhost\SQLEXPRESS" ou "10.0.0.10"
DATABASE = "DWH_PSG2"
USERNAME = ""              # ex: "sa" ou autre utilisateur
PASSWORD = "YOUR_PASSWORD"
DRIVER   = "ODBC Driver 17 for SQL Server"  # ou "ODBC Driver 18 for SQL Server"
# <<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<

# Chaîne SQLAlchemy (ODBC)
driver_enc = DRIVER.replace(" ", "+")
conn_str = f"mssql+pyodbc://{USERNAME}:{PASSWORD}@{SERVER}/{DATABASE}?driver={driver_enc}"

# Alternative DSN (si vous avez défini un DSN côté OS) :
# conn_str = "mssql+pyodbc://@NomDeVotreDSN"

engine = create_engine(conn_str, fast_executemany=True)
engine


# Adapter au nom réel de votre table de faits et des colonnes
         # <-- nom réel du type de mouvement

# =========================
# 1) EXTRACTION SQL
# =========================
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
df['Date'] = pd.to_datetime(df['Date'])
df = df.sort_values('Date')

# Sécurité : on enlève la colonne TypeMouvement (non utilisée)
df = df[['Date', 'Quantite']].copy()

print(df.head())
print(df.tail())
print("Shape:", df.shape)

# =========================
# 2) SÉRIE TEMPORELLE JOURNALIÈRE
# =========================
daily = (df.groupby('Date', as_index=True)['Quantite']
           .sum()
           .to_frame('y')
           .sort_index())

# Fréquence journalière continue
daily = daily.asfreq('D', fill_value=0.0)

# =========================
# 3) FEATURES TEMPORELLES
# =========================
def build_features(ts: pd.DataFrame) -> pd.DataFrame:
    df_feat = ts.copy()
    # Lags
    for lag in [1, 7, 14]:
        df_feat[f'lag_{lag}'] = df_feat['y'].shift(lag)
    # Moyennes mobiles (décalées d’1 jour pour éviter la fuite d’info)
    df_feat['roll_mean_7']  = df_feat['y'].rolling(window=7,  min_periods=1).mean().shift(1)
    df_feat['roll_mean_14'] = df_feat['y'].rolling(window=14, min_periods=1).mean().shift(1)
    # Calendrier
    df_feat['dow']   = df_feat.index.dayofweek  # 0 = Lundi
    df_feat['dom']   = df_feat.index.day
    df_feat['month'] = df_feat.index.month
    return df_feat

features = build_features(daily).dropna()

# =========================
# 4) SPLIT & ENTRAÎNEMENT
# =========================
# =========================
# TEST : hold-out des 3 derniers mois
# =========================

# 1) Découpage train/test par date
last_date  = daily.index.max()
test_start = (last_date - pd.DateOffset(months=6)) + pd.Timedelta(days=1)  # 3 mois pleins jusqu'à last_date
test_mask  = daily.index >= test_start
test_index = daily.index[test_mask]
train_series = daily.loc[~test_mask].copy()

if len(test_index) == 0:
    raise ValueError("Pas assez de données pour constituer une fenêtre de test de 3 mois.")

print(f"Train: {train_series.index.min().date()} → {train_series.index.max().date()}")
print(f"Test : {test_index.min().date()} → {test_index.max().date()} ({len(test_index)} jours)")

# 2) Features sur l'historique d'entraînement uniquement
features_train = build_features(train_series).dropna()
X_train = features_train.drop(columns=['y'])
y_train = features_train['y'].values

# 3) Modèle XGBoost
model = xgb.XGBRegressor(
    objective="reg:squarederror",
    n_estimators=500,
    learning_rate=0.05,
    max_depth=6,
    subsample=0.8,
    colsample_bytree=0.8,
    random_state=42,
)
model.fit(X_train, y_train)

# 4) Prévision récursive exactement sur la longueur de la fenêtre test
def forecast_recursive(model, history_df: pd.DataFrame, n_days: int = 14) -> pd.DataFrame:
    """
    Prévision récursive sur n_days à partir de l'historique 'history_df' (colonne 'y').
    """
    hist = history_df.copy()
    preds = []
    current_end = hist.index.max()

    for i in range(1, n_days + 1):
        tmp = hist.copy()
        # injecter les prédictions déjà faites pour construire les lags
        for j, p in enumerate(preds, start=1):
            tmp.loc[current_end + pd.Timedelta(days=j), 'y'] = p

        tmp = tmp.asfreq('D', fill_value=0.0)
        tmp_feat = build_features(tmp).iloc[-1:].drop(columns=['y'], errors='ignore')
        pred = float(model.predict(tmp_feat)[0])
        preds.append(pred)

    future_index = pd.date_range(start=current_end + pd.Timedelta(days=1), periods=n_days, freq='D')
    return pd.DataFrame({'y_pred': preds}, index=future_index)

pred_test_df = forecast_recursive(model, train_series, n_days=len(test_index))

# 5) Alignement indices (sécurité) + métriques
pred_test_df.index = test_index  # aligne sur les dates du test
y_test = daily.loc[test_index, 'y'].values
y_pred = pred_test_df['y_pred'].values

mae = mean_absolute_error(y_test, y_pred)
try:
    # versions récentes de scikit-learn
    rmse = mean_squared_error(y_test, y_pred, squared=False)
except TypeError:
    # compatibilité anciennes versions
    rmse = np.sqrt(mean_squared_error(y_test, y_pred))

print(f"MAE 3 mois:  {mae:,.2f}")
print(f"RMSE 3 mois: {rmse:,.2f}")

# 6) Plot unique : historique complet + vérité test + prédiction test
plt.figure(figsize=(14,5))
# historique complet
plt.plot(daily.index, daily['y'], label="Historique (Quantité)", linewidth=1.5)
# vérité terrain sur la fenêtre test (souligne)
plt.plot(test_index, daily.loc[test_index, 'y'], label="Vérité (3 derniers mois)", linewidth=2.0)
# prédiction sur la fenêtre test (pointillée)
plt.plot(test_index, y_pred, linestyle="--", label="Prédiction (3 derniers mois)")
# ligne de séparation
plt.axvline(test_index.min(), linestyle=":", alpha=0.8, label="Début fenêtre test")
plt.title("Comparaison — Historique vs Prédiction sur les 3 derniers mois (B2C+B2B+EXP)")
plt.xlabel("Date"); plt.ylabel("Quantité"); plt.legend(); plt.tight_layout(); plt.show()





# 1) Agrégations mensuelles
monthly_hist = daily['y'].resample('MS').sum()                 # historique (tous les mois)
true_monthly = daily.loc[test_index, 'y'].resample('MS').sum() # vérité sur la fenêtre test (quotidien -> mensuel)
pred_monthly = pred_test_df['y_pred'].resample('MS').sum()     # prédiction sur la fenêtre test (quotidien -> mensuel)

# 2) Pour ne pas tracer 2x les mêmes mois en "historique", on coupe l'historique avant le mois du début de test
test_start_month = test_index.min().to_period('M').to_timestamp()  # 1er jour du mois de début de test
hist_before_test = monthly_hist.loc[monthly_hist.index < test_start_month]

# 3) Plot
plt.figure(figsize=(14,5))
plt.plot(hist_before_test.index, hist_before_test.values, label="Historique (mensuel)", linewidth=1.5)
plt.plot(true_monthly.index, true_monthly.values, label="Vérité (3 derniers mois, mensuel)", linewidth=2.0)
plt.plot(pred_monthly.index, pred_monthly.values, linestyle="--", label="Prédiction (3 derniers mois, mensuel)")

# Ligne verticale au début du mois de test
plt.axvline(test_start_month, linestyle=":", alpha=0.8, label="Début fenêtre test (mois)")

plt.title("Quantité par mois — Historique vs Prédiction (B2C+B2B+EXP)")
plt.xlabel("Mois")
plt.ylabel("Quantité (somme mensuelle)")
plt.legend()
plt.tight_layout()
plt.show()

# (Optionnel) Métriques mensuelles sur la fenêtre test
months = true_monthly.index.union(pred_monthly.index)
y_true_m = true_monthly.reindex(months, fill_value=0.0).values
y_pred_m = pred_monthly.reindex(months, fill_value=0.0).values

mae_m = mean_absolute_error(y_true_m, y_pred_m)
try:
    rmse_m = mean_squared_error(y_true_m, y_pred_m, squared=False)
except TypeError:
    rmse_m = np.sqrt(mean_squared_error(y_true_m, y_pred_m))

print(f"MAE mensuel (fenêtre test) :  {mae_m:,.2f}")
print(f"RMSE mensuel (fenêtre test) : {rmse_m:,.2f}")