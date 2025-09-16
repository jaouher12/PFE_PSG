
import { Component, OnInit } from '@angular/core';
import { ChartConfiguration } from 'chart.js';
import { TimeseriesService } from '../services/timeseries.service';

@Component({
 selector: 'app-home',
  templateUrl: './home.component.html'
})
export class HomeComponent implements OnInit {
  frequency: 'D'|'MS' = 'D';
  maxDate = '';
  startDate = '';
  endDate = '';

  lineData: ChartConfiguration<'line'>['data'] = { labels: [], datasets: [] };
  lineOpts: ChartConfiguration<'line'>['options'] = {
    responsive: true, maintainAspectRatio: false,
    plugins: { legend: { position: 'top' }, tooltip: { mode: 'index', intersect: false } },
    scales: { x: {}, y: {} }
  };

  constructor(private api: TimeseriesService) {}

  ngOnInit(): void {
    this.api.getHistory(this.frequency).subscribe(res => {
      this.maxDate = res.max_date;
      this.plotHistory(res.points);
      // Par défaut, prépare une période APRES maxDate
      const max = new Date(this.maxDate);
      const s = new Date(max); if (this.frequency==='D') s.setDate(s.getDate()+1); else s.setMonth(s.getMonth()+1);
      const e = new Date(s);
      if (this.frequency==='D') e.setDate(e.getDate()+30); else e.setMonth(e.getMonth()+3);
      this.startDate = s.toISOString().slice(0,10);
      this.endDate   = e.toISOString().slice(0,10);
    });
  }

  plotHistory(points: {date:string,value:number}[]) {
    const labels = points.map(p => p.date);
    const data   = points.map(p => p.value);
    this.lineData = { labels, datasets: [{ data, label: 'Historique', pointRadius: 0, borderWidth: 2, fill: false }] };
  }

  onFrequencyChange() {
    this.api.getHistory(this.frequency).subscribe(res => {
      this.maxDate = res.max_date;
      this.plotHistory(res.points);
    });
  }

  predict() {
    if (!this.startDate || !this.endDate) return;
    if (this.startDate <= this.maxDate) {
      alert(`La date de début doit être > ${this.maxDate}`); return;
    }
    this.api.forecast({ frequency: this.frequency, start_date: this.startDate, end_date: this.endDate })
      .subscribe(res => {
        const histL = res.history_points.map(p=>p.date);
        const histV = res.history_points.map(p=>p.value);
        const fcL   = res.forecast_points.map(p=>p.date);
        const fcV   = res.forecast_points.map(p=>p.value);
        const labels = Array.from(new Set([...histL, ...fcL])).sort();
        const mapH = new Map(histL.map((d,i)=>[d,histV[i]]));
        const mapF = new Map(fcL.map((d,i)=>[d,fcV[i]]));
        const seriesH = labels.map(d=>mapH.get(d) ?? null);
        const seriesF = labels.map(d=>mapF.get(d) ?? null);

        this.lineData = {
          labels,
          datasets: [
            { data: seriesH, label: 'Historique', pointRadius: 0, borderWidth: 2, fill: false },
            { data: seriesF, label: 'Prévision', pointRadius: 0, borderDash: [6,6], borderWidth: 2, fill: false }
          ]
        };
      });
  }
}
