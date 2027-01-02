import {
  ChangeDetectionStrategy,
  Component,
  DestroyRef,
  OnInit,
  computed,
  effect,
  inject,
  signal,
} from '@angular/core';
import { takeUntilDestroyed } from '@angular/core/rxjs-interop';
import { NavigationEnd, Router, RouterLink, RouterLinkActive, RouterOutlet } from '@angular/router';
import { filter, finalize } from 'rxjs';

import { AuthService } from './core/auth.service';
import { UnreadAlertsState } from './features/monitoring/monitoring-api.service';
import { BrandComponent } from './shared/brand.component';

@Component({
  selector: 'app-root',
  imports: [RouterLink, RouterLinkActive, RouterOutlet, BrandComponent],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './app.component.html',
  styleUrl: './app.component.css',
})
export class App implements OnInit {
  private readonly auth = inject(AuthService);
  private readonly router = inject(Router);
  private readonly unreadState = inject(UnreadAlertsState);
  private readonly destroyRef = inject(DestroyRef);

  protected readonly user = this.auth.user;
  protected readonly isAuthenticated = this.auth.isAuthenticated;
  protected readonly unreadAlerts = this.unreadState.count;
  protected readonly loggingOut = signal(false);
  protected readonly logoutError = signal<string | null>(null);
  protected readonly displayName = computed(
    () => this.user()?.displayName ?? this.user()?.email ?? '',
  );

  constructor() {
    // Track the user id, not just signed-in-ness: a cross-tab login as a
    // different user must clear the previous user's badge (invalidating
    // its in-flight fetch) before fetching the new user's count. The
    // fetch degrades gracefully inside UnreadAlertsState: a failed count
    // request never blocks the shell or logs the user out.
    let lastUserId: string | null | undefined;
    effect(() => {
      const userId = this.user()?.id ?? null;
      if (userId === lastUserId) {
        return;
      }
      lastUserId = userId;
      this.unreadState.clear();
      if (userId !== null) {
        this.unreadState.refresh();
      }
    });
  }

  ngOnInit(): void {
    this.router.events
      .pipe(
        filter((event) => event instanceof NavigationEnd),
        takeUntilDestroyed(this.destroyRef),
      )
      .subscribe(() => {
        if (this.isAuthenticated()) {
          this.unreadState.refresh();
        }
      });
  }

  protected logout(): void {
    if (this.loggingOut()) {
      return;
    }
    this.loggingOut.set(true);
    this.logoutError.set(null);
    this.auth
      .logout()
      .pipe(finalize(() => this.loggingOut.set(false)))
      .subscribe({
        next: () => {
          void this.router.navigate(['/login']);
        },
        // Stay signed in and say so: navigating to login would imply the
        // server session ended when it may still be valid.
        error: () => {
          this.logoutError.set('Could not log out. You are still signed in; try again.');
        },
      });
  }
}
