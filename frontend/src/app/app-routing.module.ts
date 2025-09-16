import { NgModule } from '@angular/core';
import { RouterModule, Routes } from '@angular/router';
import { LoginComponent } from './login/login.component';
import { HomeComponent } from './home/home.component'; // créer ce composant si besoin
import { AuthGuard } from './auth.guard';
import {DataSearchComponent} from './data-search/data-search.component'
import {SidebarComponent} from './sidebar/sidebar.component'
export const routes: Routes = [
  { path: '', redirectTo: "login", pathMatch: "full"},
  { path: 'login', component: LoginComponent},
  { path: 'home', component: HomeComponent,canActivate: [AuthGuard] },
  { path: 'data-search', component: DataSearchComponent,canActivate: [AuthGuard] },
  { path: '**', redirectTo: "login"},
];

@NgModule({
  imports: [RouterModule.forRoot(routes)],
  exports: [RouterModule]
})
export class AppRoutingModule { }
