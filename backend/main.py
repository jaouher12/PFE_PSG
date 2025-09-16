from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
import requests
from jose import jwt
from datetime import datetime, timedelta
import secrets
from SQLagent import get_query_result
from fastapi.middleware.cors import CORSMiddleware
from memory_cache import add_to_cache
from auto_suggestion import suggest
from typing import Optional, List, Literal
import pandas as pd
from datetime import date
import asyncio
from ForecastingXGBOOST import get_or_train_model ,TimePoint,HistoryResponse,ForecastRequest,ForecastResponse,load_daily_series,create_features,train_xgb,forecast_days
app = FastAPI()

FIREBASE_API_KEY = "AIzaSyDsmzgdZ0gP2BpG5gc4JvTy3RKS3Kpx05E"  # à récupérer dans console Firebase > Project settings > Web API Key
SECRET_KEY = secrets.token_urlsafe(64)
ALGORITHM = "HS256"
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:4200"],  # autorise l'Angular dev server
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
class LoginRequest(BaseModel):
    email: str
    password: str

class ChatRequest(BaseModel):
    prompt: str

@app.post("/login")
def login(data: LoginRequest):
    # Appelle l'API REST Firebase Auth
    url = f"https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword?key={FIREBASE_API_KEY}"
    payload = {
        "email": data.email,
        "password": data.password,
        "returnSecureToken": True
    }
    resp = requests.post(url, json=payload)
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid credentials")
    user_data = resp.json()
    email = user_data['email']
    # Génère ton JWT custom
    expire = datetime.utcnow() + timedelta(hours=1)
    token = jwt.encode({"sub": email, "exp": expire}, SECRET_KEY, algorithm=ALGORITHM)
    return {"jwt": token}


@app.post("/search")
async def chatbot_api(data: ChatRequest):
    query_User = data.prompt
    try:
        columns, data = get_query_result(query_User)  # Si cette fonction est synchrone, c'est ok
        columns = list(columns)
        await add_to_cache(query_User)  # On attend vraiment, c'est propre
        return {"columns": columns, "rows": data}
    except Exception as e:
        return {"error": str(e)}

    
@app.get("/suggestion")
async def generate(word: str):
    return suggest(word)



@app.get("/timeseries/max-date")
def get_max_date():
    _, hist = get_or_train_model()
    return {"max_date": hist.index.max().date().isoformat()}

@app.get("/timeseries/history", response_model=HistoryResponse)
def get_history(
    frequency: Literal["D","MS"] = "D",
    start_date: Optional[date] = None,
    end_date: Optional[date] = None,
    
):
    # recharge si bornes données, sinon cache
    series = load_daily_series(start_date, end_date) if (start_date or end_date) else get_or_train_model()[1]
    max_date = series.index.max().date()
    ser = series["y"].resample("M").sum() if frequency=="MS" else series["y"]
    points = [TimePoint(date=d.date(), value=float(v)) for d,v in ser.items()]
    return HistoryResponse(points=points, max_date=max_date)

@app.post("/timeseries/forecast", response_model=ForecastResponse)
def make_forecast(req: ForecastRequest):
    model, history = get_or_train_model()
    hist_max = history.index.max()

    # calcule horizon
    if req.start_date and req.end_date:
        if pd.to_datetime(req.start_date) <= hist_max:
            raise HTTPException(400, "start_date doit être > max historique")
        horizon_days = (pd.to_datetime(req.end_date) - pd.to_datetime(req.start_date)).days + 1
    else:
        horizon_days = (req.horizon_days or (req.horizon_months or 3)*30)

    future_daily = forecast_days(model, history, n_days=int(horizon_days))
    if req.start_date and req.end_date:
        mask = (future_daily.index.date >= req.start_date) & (future_daily.index.date <= req.end_date)
        future_daily = future_daily.loc[mask]

    if req.frequency == "MS":
        hist_series = history["y"].resample("M").sum()
        fut_series  = future_daily["y"].resample("M").sum()
    else:
        hist_series = history["y"]
        fut_series  = future_daily["y"]

    history_points  = [TimePoint(date=d.date(), value=float(v)) for d,v in hist_series.items()]
    forecast_points = [TimePoint(date=d.date(), value=float(v)) for d,v in fut_series.items()]
    return ForecastResponse(history_points=history_points, forecast_points=forecast_points, history_max_date=hist_max.date())