import { NgModule } from '@angular/core';
import { CommonModule } from '@angular/common';
import { FormsModule ,ReactiveFormsModule} from '@angular/forms';
import { AppComponent } from './app.component';
import { SidebarComponent } from './sidebar/sidebar.component';
import { BrowserModule } from '@angular/platform-browser';
import { LoginComponent } from './login/login.component';
import { HomeComponent } from './home/home.component';
import {DataSearchComponent} from './data-search/data-search.component'
import {MaterialModule} from "./material.module";
import { SplitCamelCasePipePipe } from './split-camel-case-pipe.pipe';
import { AppRoutingModule } from './app-routing.module';

import { HttpClientModule } from '@angular/common/http';
import { provideAnimationsAsync } from '@angular/platform-browser/animations/async';
import { MatSidenavModule } from '@angular/material/sidenav';
import { MatListModule } from '@angular/material/list';
import { MatIconModule } from '@angular/material/icon';
import { MatButtonModule } from '@angular/material/button';

import { BaseChartDirective, provideCharts, withDefaultRegisterables } from 'ng2-charts';

@NgModule({
  declarations: [
    AppComponent,
    LoginComponent,
    HomeComponent,
    DataSearchComponent,
    SplitCamelCasePipePipe,
    SidebarComponent],
  imports: [
    FormsModule ,
    CommonModule,
    BrowserModule,
    AppRoutingModule,
    ReactiveFormsModule,
    HttpClientModule,
    MaterialModule,
    MatSidenavModule,
    MatListModule,
    MatIconModule,
    MatButtonModule,
    BaseChartDirective
    
  ],
    providers: [
    provideAnimationsAsync(),
    provideCharts(withDefaultRegisterables()),
  ],
    exports: [SplitCamelCasePipePipe],
    bootstrap: [AppComponent]
})
export class AppModule { }