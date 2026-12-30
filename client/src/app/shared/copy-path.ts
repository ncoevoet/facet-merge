import { LiveAnnouncer } from '@angular/cdk/a11y';
import { Clipboard } from '@angular/cdk/clipboard';
import { ChangeDetectionStrategy, Component, DestroyRef, inject, input, signal } from '@angular/core';
import { FileNamePipe } from '../core/file-name.pipe';
import { I18n, TranslatePipe } from '../core/i18n';
import { IconButton } from './icon-button';

const SHOWN_MS = 2000;

/** Copies the full path of a merged photo, and says for a moment whether that worked. */
@Component({
  selector: 'app-copy-path',
  imports: [FileNamePipe, IconButton, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'inline-block shrink-0' },
  template: `
    <app-icon-button [icon]="tip() === 'copy.done' ? 'check' : 'content_copy'" [tip]="tip() | translate"
      [label]="'copy.named' | translate: { name: path() | fileName }" (click)="copy()" />
  `,
})
export class CopyPath {
  readonly path = input.required<string>();

  private readonly i18n = inject(I18n);
  private readonly clipboard = inject(Clipboard);
  private readonly announcer = inject(LiveAnnouncer);
  protected readonly tip = signal<'copy.path' | 'copy.done' | 'copy.failed'>('copy.path');
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  protected copy(): void {
    const result = this.clipboard.copy(this.path()) ? 'copy.done' : 'copy.failed';
    this.tip.set(result);
    void this.announcer.announce(this.i18n.t(result));
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.tip.set('copy.path'), SHOWN_MS);
  }
}
