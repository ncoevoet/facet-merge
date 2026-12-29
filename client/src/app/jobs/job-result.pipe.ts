import { Pipe, PipeTransform } from '@angular/core';
import { duration } from '../core/duration.pipe';
import type { JobRow } from '../core/merge-store';

/** How a merge ended. One that is done may still have something to say. */
export function jobResult(job: JobRow): string {
  if (job.state === 'done') return [`Merged in ${duration(job.seconds)}`, job.error].filter(Boolean).join('. ');
  return job.state === 'failed' ? job.error : 'Stopped';
}

@Pipe({ name: 'jobResult' })
export class JobResultPipe implements PipeTransform {
  readonly transform = jobResult;
}
