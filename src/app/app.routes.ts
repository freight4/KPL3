import { Routes } from '@angular/router';
import { DraftComponent } from './Draft/draft.component';
import { FreeAgentsComponent } from './Free_Agency/free-agents.component';
import { TeamBuilderComponent } from './Team_Builder/team-builder.component';
import { ScheduleComponent } from './Schedule/schedule.component';
import { ProfileComponent } from './Profile/profile.component';
import { LoginComponent } from './Login/login.component';
import { CreateTeamComponent } from './create-team/create-team.component';
import { StandingsComponent } from './Standings/standings.component';
import { AdminComponent } from './Admin/admin.component';

export const routes: Routes = [
  { path: 'login', component: LoginComponent },
  { path: '', redirectTo: '/login', pathMatch: 'full' },
  { path: 'draft', component: DraftComponent },
  { path: 'free-agents', component: FreeAgentsComponent },
  { path: 'team-builder', component: TeamBuilderComponent },
  { path: 'schedule', component: ScheduleComponent },
  { path: 'standings', component: StandingsComponent },
  { path: 'admin', component: AdminComponent },
  { path: 'profile', component:ProfileComponent},
  { path: 'create-team', component:CreateTeamComponent}
];
