import { LiveAnnouncer } from '@angular/cdk/a11y';
import { Clipboard } from '@angular/cdk/clipboard';
import { ChangeDetectionStrategy, Component, DestroyRef, inject, input, signal } from '@angular/core';
import { FileNamePipe } from '../core/file-name.pipe';
import { IconButton } from './icon-button';

const SHOWN_MS = 2000;

/** Copies the full path of a merged photo, and says for a moment whether that worked. */
@Component({
  selector: 'app-copy-path',
  imports: [FileNamePipe, IconButton],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'inline-block shrink-0' },
  template: `
    <app-icon-button [icon]="result() === 'Copied' ? 'check' : 'content_copy'" [tip]="result() || 'Copy path'"
      [label]="'Copy the path of ' + (path() | fileName)" (click)="copy()" />
  `,
})
export class CopyPath {
  readonly path = input.required<string>();

  private readonly clipboard = inject(Clipboard);
  private readonly announcer = inject(LiveAnnouncer);
  protected readonly result = signal<'' | 'Copied' | 'Could not copy'>('');
  private timer: ReturnType<typeof setTimeout> | undefined;

  constructor() {
    inject(DestroyRef).onDestroy(() => clearTimeout(this.timer));
  }

  protected copy(): void {
    const result = this.clipboard.copy(this.path()) ? 'Copied' : 'Could not copy';
    this.result.set(result);
    void this.announcer.announce(result);
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.result.set(''), SHOWN_MS);
  }
}
