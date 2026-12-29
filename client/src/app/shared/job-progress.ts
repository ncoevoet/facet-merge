import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { MatProgressBar } from '@angular/material/progress-bar';
import { DurationPipe } from '../core/duration.pipe';
import type { JobRow } from '../core/merge-store';

@Component({
  selector: 'app-job-progress',
  imports: [DurationPipe, MatProgressBar],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'block' },
  template: `
    @if (job().state === 'running') {
      <mat-progress-bar [value]="100 * job().share" [attr.aria-label]="'Merge of ' + job().name" />
    }
    <p class="mt-1 text-sm text-(--mat-sys-on-surface-variant)">
      @if (job().state === 'running') { {{ job().step || 'Starting' }}, {{ job().seconds | duration }} } @else { Waiting for its turn }
    </p>
  `,
})
export class JobProgress {
  readonly job = input.required<JobRow>();
}
