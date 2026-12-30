import { LiveAnnouncer } from '@angular/cdk/a11y';
import { ChangeDetectionStrategy, Component, computed, effect, ElementRef, inject, signal, viewChild } from '@angular/core';
import { MatDialog } from '@angular/material/dialog';
import { MatIcon } from '@angular/material/icon';
import { DescribeSetPipe } from '../core/describe-set.pipe';
import { I18n, TranslatePipe } from '../core/i18n';
import { isActive, JobRow, MergeStore } from '../core/merge-store';
import { CopyPath } from '../shared/copy-path';
import { IconButton } from '../shared/icon-button';
import { JobProgress } from '../shared/job-progress';
import { KeepFocusDirective } from '../shared/keep-focus.directive';
import { mergedPicture } from '../sets/set-picture';
import { openViewer } from '../viewer/viewer';
import { jobResult, JobResultPipe } from './job-result.pipe';

/** The queue in the corner: the merge that runs, those that wait, and those that ended, newest first. */
@Component({
  selector: 'app-jobs-panel',
  imports: [CopyPath, DescribeSetPipe, IconButton, JobProgress, JobResultPipe, KeepFocusDirective, MatIcon, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    @if (rows().length) {
      <section [attr.aria-label]="'jobs.title' | translate" class="fixed right-4 bottom-4 z-20 w-[min(24rem,100vw-2rem)] overflow-hidden rounded-lg border
        border-(--mat-sys-outline) bg-(--mat-sys-surface-container) shadow-xl shadow-black/60">
        <div class="flex items-center">
          <button #toggle type="button" class="flex min-h-11 flex-1 cursor-pointer items-center gap-1 px-2 text-left
            -outline-offset-2! hover:bg-(--mat-sys-surface-container-highest)" [attr.aria-expanded]="open()" (click)="open.set(!open())">
            <mat-icon aria-hidden="true">{{ open() ? 'expand_more' : 'expand_less' }}</mat-icon>
            <span>{{ summary() }}</span>
          </button>
          @if (ended().length) {
            <app-icon-button class="mr-2" icon="clear_all" [tip]="'jobs.clear' | translate"
              [label]="'jobs.clear_long' | translate" (click)="forget(ended())" />
          }
        </div>
        @if (open()) {
          <ul class="max-h-[min(20rem,50vh)] divide-y divide-(--mat-sys-outline-variant) overflow-y-auto border-t
            border-(--mat-sys-outline-variant)">
            @for (row of rows(); track row.job.id) {
              @let job = row.job;
              <li class="grid grid-cols-[1fr_auto] items-center gap-x-2 py-2 pr-2 pl-3">
                <div class="min-w-0 wrap-anywhere">
                  <p>{{ job.name }}</p>
                  <p class="text-sm text-(--mat-sys-on-surface-variant)">{{ row.set | describeSet }}</p>
                  @if (row.active) {
                    <app-job-progress [job]="job" />
                  } @else {
                    <p class="text-sm" [class.text-(--mat-sys-error)]="job.error"
                      [class.text-(--mat-sys-on-surface-variant)]="!job.error">{{ job | jobResult }}</p>
                  }
                </div>
                <div appKeepFocus class="flex items-center">
                  @if (row.active) {
                    <app-icon-button icon="stop" [tip]="'job.stop' | translate" [label]="'job.stop_named' | translate: { name: job.name }"
                      (click)="store.stop(job.id)" />
                  } @else {
                    @if (job.state === 'done') {
                      <app-icon-button icon="visibility" [tip]="'jobs.view' | translate"
                        [label]="'jobs.view_named' | translate: { name: job.name }" (click)="view(job)" />
                      <app-copy-path [path]="job.result" />
                    }
                    <app-icon-button icon="close" [tip]="'jobs.remove' | translate"
                      [label]="'jobs.remove_named' | translate: { name: job.name }" (click)="forget([job])" />
                  }
                </div>
              </li>
            }
          </ul>
        }
      </section>
    }
  `,
})
export class JobsPanel {
  protected readonly store = inject(MergeStore);
  private readonly i18n = inject(I18n);
  private readonly dialog = inject(MatDialog);
  private readonly toggle = viewChild<ElementRef<HTMLButtonElement>>('toggle');

  protected readonly open = signal(true);
  protected readonly ended = computed(() => this.store.jobs().filter((job) => !isActive(job)).reverse());
  protected readonly rows = computed(() => [...this.inState('running'), ...this.inState('waiting'), ...this.ended()].map((job) =>
    ({ job, set: this.store.setById().get(job.id), active: isActive(job) })));
  protected readonly summary = computed(() => {
    const [running] = this.inState('running');
    const waiting = this.inState('waiting').length;
    const failed = this.inState('failed').length;
    return [running && this.i18n.t('jobs.running', { percent: Math.round(100 * running.share) }),
      waiting && this.i18n.t('jobs.waiting', { count: waiting }), failed && this.i18n.t('jobs.failed', { count: failed })]
      .filter(Boolean).join(' · ') || this.i18n.t('jobs.finished');
  });

  constructor() {
    const announcer = inject(LiveAnnouncer);
    let running = new Set<string>();
    effect(() => {
      const jobs = this.store.jobs();
      const ended = jobs.filter((job) => running.has(job.id) && !isActive(job));
      running = new Set(jobs.filter(isActive).map((job) => job.id));
      if (ended.length) void announcer.announce(ended.map((job) => `${job.name}: ${jobResult(this.i18n, job)}`).join('\n'));
    });
  }

  /** Take merges off the list. The button that was used goes with them, so the focus moves to the top of the list. */
  protected async forget(jobs: JobRow[]): Promise<void> {
    this.toggle()?.nativeElement.focus();
    await this.store.forget(jobs.map((job) => job.id));
  }

  protected view(job: JobRow): void {
    const set = this.store.setById().get(job.id);
    if (set) openViewer(this.dialog, mergedPicture(this.i18n, set, job.result));
  }

  private inState(state: JobRow['state']): JobRow[] {
    return this.store.jobs().filter((job) => job.state === state);
  }
}
