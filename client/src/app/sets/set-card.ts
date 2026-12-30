import { ChangeDetectionStrategy, Component, computed, DestroyRef, ElementRef, inject, input, linkedSignal, OnInit }
  from '@angular/core';
import { MatButton } from '@angular/material/button';
import { MatDialog } from '@angular/material/dialog';
import { DescribeSetPipe } from '../core/describe-set.pipe';
import { I18n, TranslatePipe } from '../core/i18n';
import { isActive, MergeStore, SetRow } from '../core/merge-store';
import { PictureQueue } from '../core/picture-queue';
import { CopyPath } from '../shared/copy-path';
import { IconButton } from '../shared/icon-button';
import { JobProgress } from '../shared/job-progress';
import { KeepFocusDirective } from '../shared/keep-focus.directive';
import { openViewer, Picture } from '../viewer/viewer';
import { framePicture, mergedPicture, previewPicture } from './set-picture';

/** One set: its merged photo, preview or first frame, and the button that merges it. */
@Component({
  selector: 'app-set-card',
  imports: [CopyPath, DescribeSetPipe, IconButton, JobProgress, KeepFocusDirective, MatButton, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: {
    role: 'article',
    class: 'flex flex-col overflow-hidden rounded-lg border border-(--mat-sys-outline-variant) bg-(--mat-sys-surface-container-low)',
    '[attr.aria-label]': 'set().name',
  },
  template: `
    <button type="button" class="grid h-44 place-items-center bg-black -outline-offset-2! not-disabled:cursor-zoom-in"
      [disabled]="!picture()" [attr.aria-label]="'card.enlarge' | translate: { name: set().name }" (click)="view()">
      @if (picture(); as picture) {
        <img loading="lazy" class="h-44 w-full object-contain" [src]="picture.src" [alt]="picture.alt()" (error)="lost.set(true)" />
      }
    </button>
    <div class="grid grid-cols-[1fr_auto] items-center gap-x-3 gap-y-1 p-3">
      <div class="min-w-0">
        <p class="font-medium wrap-anywhere">{{ set().name }}</p>
        <p class="text-sm text-(--mat-sys-on-surface-variant)">{{ set() | describeSet }}</p>
      </div>
      <div appKeepFocus class="flex h-10 items-center justify-end">
        @if (busy()) {
          <app-icon-button icon="stop" [tip]="'job.stop' | translate" [label]="'job.stop_named' | translate: { name: set().name }"
            (click)="store.stop(set().id)" />
        } @else {
          <button matButton="outlined" type="button" [attr.aria-label]="verb() + ': ' + set().name" (click)="store.merge(set().id)">
            {{ verb() }}
          </button>
        }
      </div>
      @if (busy() && job(); as job) {
        <app-job-progress class="col-span-2" [job]="job" />
      } @else if (note()) {
        <div class="col-span-2 flex items-center justify-between gap-x-1">
          <p class="text-sm wrap-anywhere" [class.text-(--mat-sys-error)]="problem()"
            [class.text-(--mat-sys-on-surface-variant)]="!problem()">{{ note() }}</p>
          @if (saved()) {
            <app-copy-path [path]="saved()" />
          }
        </div>
      }
    </div>
  `,
})
export class SetCard implements OnInit {
  readonly set = input.required<SetRow>();

  protected readonly store = inject(MergeStore);
  private readonly i18n = inject(I18n);
  private readonly dialog = inject(MatDialog);
  private readonly queue = inject(PictureQueue);
  private readonly element = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;

  protected readonly job = computed(() => this.store.jobById().get(this.set().id));
  protected readonly busy = computed(() => isActive(this.job()));
  protected readonly problem = computed(() => this.job()?.error ?? '');
  private readonly stopped = computed(() => this.job()?.state === 'stopped');
  protected readonly verb = computed(() => this.i18n.t(this.set().merged ? 'card.merge_again' : 'card.merge'));
  /** The copy of the merged photo may have been cleaned up. Another merge makes a new one. */
  protected readonly lost = linkedSignal({ source: () => this.set().merged, computation: () => false });
  /** Where the merged photo is, unless a later merge has something else to say. */
  protected readonly saved = computed(() => (this.problem() || this.stopped() ? '' : this.set().merged));
  protected readonly note = computed(() => {
    if (this.problem()) return this.problem();
    if (this.stopped()) return this.i18n.t('job.stopped');
    if (this.saved()) return this.i18n.t('card.merged');
    const reason = this.store.previews()[this.set().id];
    return reason ? this.i18n.t('card.no_preview', { reason }) : '';
  });
  protected readonly picture = computed<Picture | null>(() => {
    const set = this.set();
    if (set.merged && !this.lost()) return mergedPicture(this.i18n, set);
    if (this.store.previews()[set.id] === '') return previewPicture(this.i18n, set);
    return this.store.frames().has(set.id) ? framePicture(this.i18n, set) : null;
  }, { equal: (a, b) => a?.src === b?.src && a?.alt() === b?.alt() });

  constructor() {
    inject(DestroyRef).onDestroy(() => this.queue.forget(this.element));
  }

  ngOnInit(): void {
    this.queue.watch(this.element, this.set().id);
  }

  protected view(): void {
    const picture = this.picture();
    if (picture) openViewer(this.dialog, picture);
  }
}
