import { Routes } from '@angular/router';

import { authGuard, guestGuard } from './core/auth.guards';
import { unsavedSubmissionGuard } from './core/unsaved-submission.guard';

export const routes: Routes = [
  { path: '', pathMatch: 'full', redirectTo: 'dashboard' },
  {
    path: 'login',
    canActivate: [guestGuard],
    loadComponent: () =>
      import('./features/auth/login.component').then((module) => module.LoginComponent),
    title: 'Log in | HeatScope',
  },
  {
    path: 'register',
    canActivate: [guestGuard],
    loadComponent: () =>
      import('./features/auth/register.component').then((module) => module.RegisterComponent),
    title: 'Create account | HeatScope',
  },
  {
    path: 'terms',
    loadComponent: () =>
      import('./features/legal/terms.component').then((module) => module.TermsComponent),
    title: 'Terms of use | HeatScope',
  },
  {
    path: 'privacy',
    loadComponent: () =>
      import('./features/legal/privacy.component').then((module) => module.PrivacyComponent),
    title: 'Privacy policy | HeatScope',
  },
  {
    path: 'dashboard',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/dashboard/dashboard.component').then(
        (module) => module.DashboardComponent,
      ),
    title: 'Dashboard | HeatScope',
  },
  {
    path: 'areas',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/areas/area-list.component').then((module) => module.AreaListComponent),
    title: 'Areas | HeatScope',
  },
  {
    path: 'areas/new',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/areas/area-form.component').then((module) => module.AreaFormComponent),
    title: 'Create area | HeatScope',
  },
  {
    path: 'areas/:areaId/edit',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/areas/area-form.component').then((module) => module.AreaFormComponent),
    title: 'Edit area | HeatScope',
  },
  {
    path: 'analyses',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/analyses/analysis-list.component').then(
        (module) => module.AnalysisListComponent,
      ),
    title: 'Analyses | HeatScope',
  },
  {
    path: 'analyses/new',
    canActivate: [authGuard],
    canDeactivate: [unsavedSubmissionGuard],
    loadComponent: () =>
      import('./features/analyses/analysis-submit.component').then(
        (module) => module.AnalysisSubmitComponent,
      ),
    title: 'New analysis | HeatScope',
  },
  {
    path: 'analyses/:analysisId',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/analyses/analysis-detail.component').then(
        (module) => module.AnalysisDetailComponent,
      ),
    title: 'Analysis | HeatScope',
  },
  {
    path: 'monitoring',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/monitoring/monitoring.component').then(
        (module) => module.MonitoringComponent,
      ),
    title: 'Monitoring | HeatScope',
  },
  {
    path: 'monitoring/new',
    canActivate: [authGuard],
    canDeactivate: [unsavedSubmissionGuard],
    loadComponent: () =>
      import('./features/monitoring/monitoring-rule-form.component').then(
        (module) => module.MonitoringRuleFormComponent,
      ),
    title: 'New monitoring rule | HeatScope',
  },
  {
    path: 'monitoring/:ruleId/edit',
    canActivate: [authGuard],
    canDeactivate: [unsavedSubmissionGuard],
    loadComponent: () =>
      import('./features/monitoring/monitoring-rule-form.component').then(
        (module) => module.MonitoringRuleFormComponent,
      ),
    title: 'Edit monitoring rule | HeatScope',
  },
  {
    path: 'settings/api-keys',
    canActivate: [authGuard],
    loadComponent: () =>
      import('./features/settings/api-keys.component').then((module) => module.ApiKeysComponent),
    title: 'API keys | HeatScope',
  },
  { path: '**', redirectTo: 'dashboard' },
];
