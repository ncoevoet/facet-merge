import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { MatProgressBar } from '@angular/material/progress-bar';
import { DurationPipe } from '../core/duration.pipe';
import { TranslatePipe } from '../core/i18n';
import type { JobRow } from '../core/merge-store';

@Component({
  selector: 'app-job-progress',
  imports: [DurationPipe, MatProgressBar, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'block' },
  template: `
    @if (job().state === 'running') {
      <mat-progress-bar [value]="100 * job().share" [attr.aria-label]="'job.named' | translate: { name: job().name }" />
    }
    <p class="mt-1 text-sm text-(--mat-sys-on-surface-variant)">
      @if (job().state === 'running') {
        {{ 'job.progress' | translate: { step: job().step || ('job.starting' | translate), time: job().seconds | duration } }}
      } @else {
        {{ 'job.queued' | translate }}
      }
    </p>
  `,
})
export class JobProgress {
  readonly job = input.required<JobRow>();
}
