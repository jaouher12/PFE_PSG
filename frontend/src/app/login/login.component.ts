import { Component } from '@angular/core';
import { AuthService } from '../services/auth.service';
import { Router } from '@angular/router';

@Component({
  selector: 'app-login',
  templateUrl: './login.component.html',
  styleUrls: ['./login.component.css']
})
export class LoginComponent {
  email = '';
  password = '';
  error = '';

  constructor(private auth: AuthService, private router: Router) {}


  ngOnInit(): void {
  }


 onLogin() {
  if (this.email === '') {
    this.error = 'Veuillez entrer votre email.';
    return;
  }
  if (this.password === '') {
    this.error = 'Veuillez entrer votre mot de passe.';
    return;
  }
  this.auth.login(this.email, this.password).subscribe({
    next: res => {
      this.auth.setToken(res.jwt);
      
      this.router.navigate(['/home']);
      this.email = '';
      this.password = '';
      this.error = '';
    },
     error: err => {
      // Affiche TOUJOURS ce message en cas d’erreur d’authentification
      this.error = 'Email ou mot de passe invalide';
    }
  });
}

}
