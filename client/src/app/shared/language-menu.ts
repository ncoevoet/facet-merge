import { ChangeDetectionStrategy, Component, inject } from '@angular/core';
import { MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatMenu, MatMenuItem, MatMenuTrigger } from '@angular/material/menu';
import { MatTooltip } from '@angular/material/tooltip';
import { I18n, TranslatePipe } from '../core/i18n';
import { MergeStore } from '../core/merge-store';

/** Chooses the language of the page. Facet's own page takes it too when it is loaded next under the same host name. */
@Component({
  selector: 'app-language-menu',
  imports: [MatIcon, MatIconButton, MatMenu, MatMenuItem, MatMenuTrigger, MatTooltip, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'inline-block shrink-0' },
  template: `
    <button matIconButton type="button" [matMenuTriggerFor]="menu" [matTooltip]="'filter.language' | translate"
      [attr.aria-label]="'filter.language' | translate">
      <mat-icon aria-hidden="true">translate</mat-icon>
    </button>
    <mat-menu #menu="matMenu">
      @for (one of i18n.languages(); track one.code) {
        <button mat-menu-item type="button" role="menuitemradio" [attr.aria-checked]="one.code === i18n.language()"
          [attr.lang]="one.code" (click)="store.speak(one.code)">
          <mat-icon aria-hidden="true" [class.invisible]="one.code !== i18n.language()">check</mat-icon>
          <span>{{ one.name }}</span>
        </button>
      }
    </mat-menu>
  `,
})
export class LanguageMenu {
  protected readonly i18n = inject(I18n);
  protected readonly store = inject(MergeStore);
}
