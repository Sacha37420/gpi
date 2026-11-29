import { Component, OnInit, OnDestroy } from '@angular/core';
import { CommonModule } from '@angular/common';
import { AsyncTasksService, AsyncTask } from '../../../services/async_tasks_service';

@Component({
  standalone: true,
  imports: [CommonModule],
  templateUrl: './async-tasks.component.html',
  styleUrls: ['./async-tasks.component.scss'],
})
export class AsyncTasksComponent implements OnInit, OnDestroy {
  tasks: AsyncTask[] = [];
  loading = false;
  private refreshInterval: ReturnType<typeof setInterval> | null = null;

  constructor(private asyncTasksService: AsyncTasksService) {}

  ngOnInit() {
    this.load();
    this.scheduleAutoRefresh();
  }

  ngOnDestroy() {
    this.stopAutoRefresh();
  }

  load() {
    this.loading = true;
    this.asyncTasksService.getTasks().subscribe({
      next: (tasks) => {
        this.tasks = tasks;
        this.loading = false;
        this.scheduleAutoRefresh();
      },
      error: () => { this.loading = false; },
    });
  }

  private scheduleAutoRefresh() {
    this.stopAutoRefresh();
    const hasRunning = this.tasks.some(t => t.status === 'PENDING' || t.status === 'PROGRESS');
    if (hasRunning) {
      this.refreshInterval = setInterval(() => this.load(), 3000);
    }
  }

  private stopAutoRefresh() {
    if (this.refreshInterval !== null) {
      clearInterval(this.refreshInterval);
      this.refreshInterval = null;
    }
  }

  get hasRunningTasks(): boolean {
    return this.tasks.some(t => t.status === 'PENDING' || t.status === 'PROGRESS');
  }

  statusLabel(status: string): string {
    const labels: Record<string, string> = {
      PENDING: 'En attente',
      PROGRESS: 'En cours',
      SUCCESS: 'Terminé',
      FAILURE: 'Échec',
    };
    return labels[status] ?? status;
  }

  formatDate(iso: string): string {
    if (!iso) return '—';
    try {
      return new Date(iso).toLocaleString('fr-FR', {
        day: '2-digit', month: '2-digit', year: 'numeric',
        hour: '2-digit', minute: '2-digit', second: '2-digit',
      });
    } catch {
      return iso;
    }
  }
}
