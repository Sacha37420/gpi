import { Injectable } from '@angular/core';
import { Observable } from 'rxjs';
import { BackendRequestManager } from '../shared/backend-request-manager';
import { ApplicationConfigService } from '@cadriciel/core';

export interface AsyncTask {
  id: number;
  task_id: string;
  user_email: string;
  description: string;
  status: 'PENDING' | 'PROGRESS' | 'SUCCESS' | 'FAILURE';
  progress: number;
  created_at: string;
  updated_at: string;
  error: string;
}

@Injectable({ providedIn: 'root' })
export class AsyncTasksService {
  constructor(
    private backendRequestManager: BackendRequestManager,
    private appConfig: ApplicationConfigService
  ) {}

  getTasks(): Observable<AsyncTask[]> {
    return this.backendRequestManager.get<AsyncTask[]>(
      this.appConfig.getEndpointFor('/v1/async/tasks')
    );
  }
}
