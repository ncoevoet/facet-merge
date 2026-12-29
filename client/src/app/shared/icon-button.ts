import { ChangeDetectionStrategy, Component, input } from '@angular/core';
import { MatIconButton } from '@angular/material/button';
import { MatIcon } from '@angular/material/icon';
import { MatTooltip } from '@angular/material/tooltip';

/** An icon that says in a tooltip what it does. `label` is for screen readers, when the tip is not enough on its own. */
@Component({
  selector: 'app-icon-button',
  imports: [MatIcon, MatIconButton, MatTooltip],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'inline-block shrink-0' },
  template: `
    <button matIconButton type="button" [matTooltip]="tip()" [attr.aria-label]="label() || tip()" [attr.aria-pressed]="pressed()"
      [class.text-(--mat-sys-primary)!]="pressed()" [class.bg-(--mat-sys-surface-container-highest)!]="pressed()">
      <mat-icon aria-hidden="true">{{ icon() }}</mat-icon>
    </button>
  `,
})
export class IconButton {
  readonly icon = input.required<string>();
  readonly tip = input.required<string>();
  readonly label = input('');
  readonly pressed = input<boolean>();
}
