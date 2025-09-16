import { Component } from '@angular/core';
import { Router } from '@angular/router';
import { AuthService } from '../services/auth.service'; // adapte le chemin si besoin
import { SidebarService } from './sidebar.service';
@Component({
  selector: 'app-sidebar',
  templateUrl: './sidebar.component.html',
  styleUrls: ['./sidebar.component.scss']
})
export class SidebarComponent {

  constructor(private auth: AuthService, private router: Router,private sidebarservice:SidebarService ) {}

  logout() {
    this.auth.logout();
  }
    hasBackgroundImage() {
    return this.sidebarservice.hasBackgroundImage;
  }
}
