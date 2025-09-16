
import { Injectable } from '@angular/core';
import { HttpClient, HttpParams } from '@angular/common/http';

@Injectable({ providedIn: 'root' })
export class TimeseriesService {
  base = 'http://localhost:8000';
  constructor(private http: HttpClient) {}

  getMaxDate() {
    return this.http.get<{ max_date: string }>(`${this.base}/timeseries/max-date`);
  }

  getHistory(frequency: 'D'|'MS' = 'D') {
    const params = new HttpParams().set('frequency', frequency);
    return this.http.get<{ points: {date:string,value:number}[], max_date: string }>(
      `${this.base}/timeseries/history`, { params }
    );
  }

  forecast(body: {
    frequency: 'D'|'MS',
    start_date?: string,
    end_date?: string,
    horizon_days?: number,
    horizon_months?: number
  }) {
    return this.http.post<{
      history_points: {date:string,value:number}[],
      forecast_points: {date:string,value:number}[],
      history_max_date: string
    }>(`${this.base}/timeseries/forecast`, body);
  }
}
