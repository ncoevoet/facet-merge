import { inject, Pipe, PipeTransform } from '@angular/core';
import { duration } from '../core/duration.pipe';
import { I18n } from '../core/i18n';
import type { JobRow } from '../core/merge-store';

/** How a merge ended. One that is done may still have something to say. */
export function jobResult(i18n: I18n, job: JobRow): string {
  if (job.state === 'failed') return job.error;
  if (job.state !== 'done') return i18n.t('job.stopped');
  const merged = i18n.t('job.merged_in', { time: duration(i18n, job.seconds) });
  return job.error ? i18n.t('join.sentences', { first: merged, second: job.error }) : merged;
}

@Pipe({ name: 'jobResult', pure: false })
export class JobResultPipe implements PipeTransform {
  private readonly i18n = inject(I18n);

  transform(job: JobRow): string {
    return jobResult(this.i18n, job);
  }
}
