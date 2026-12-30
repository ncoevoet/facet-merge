import { ChangeDetectionStrategy, Component, computed, inject, linkedSignal, signal, untracked } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { MatButton } from '@angular/material/button';
import { MatCheckbox } from '@angular/material/checkbox';
import { MatFormField, MatPrefix } from '@angular/material/form-field';
import { MatIcon } from '@angular/material/icon';
import { MatInput } from '@angular/material/input';
import { MatOption, MatSelect } from '@angular/material/select';
import { TextKey, TranslatePipe } from './core/i18n';
import { MergeStore, SetRow } from './core/merge-store';
import { JobsPanel } from './jobs/jobs-panel';
import { SetCard } from './sets/set-card';
import { IconButton } from './shared/icon-button';
import { LanguageMenu } from './shared/language-menu';

interface Folder {
  readonly name: string;
  readonly sets: SetRow[];
}

const KINDS: { kind: string; name: TextKey; icon: string }[] = [
  { kind: '', name: 'kind.all', icon: 'apps' }, // the others look as they do in Facet
  { kind: 'panorama', name: 'kind.panoramas', icon: 'panorama_photosphere' },
  { kind: 'hdr_panorama', name: 'kind.hdr_panoramas', icon: 'vrpano' },
  { kind: 'bracket', name: 'kind.brackets', icon: 'hdr_on' },
];

@Component({
  selector: 'app-root',
  imports: [FormsModule, IconButton, JobsPanel, LanguageMenu, MatButton, MatCheckbox, MatFormField, MatIcon, MatInput, MatOption,
    MatPrefix, MatSelect, SetCard, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  templateUrl: './app.html',
})
export class App {
  protected readonly store = inject(MergeStore);
  protected readonly kinds = KINDS;
  protected readonly kind = signal('');
  protected readonly search = signal('');
  protected readonly hideMerged = signal(false);
  protected readonly refreshing = signal(false);

  /** A set that is merged now stays, with its result, until the filters change. */
  private readonly hidden = linkedSignal<boolean, ReadonlySet<string>>({
    source: () => (this.kind(), this.search(), this.store.loaded(), this.hideMerged()),
    computation: (hide) => new Set(hide ? untracked(() => this.merged()) : []),
  });
  protected readonly folders = computed<Folder[]>(() => {
    const text = this.search().trim().toLowerCase();
    const opened = this.store.opened();
    const folders = new Map<string, SetRow[]>();
    for (const set of this.store.sets()) {
      if (opened && set.id !== opened.set) continue;
      if (this.kind() && set.kind !== this.kind()) continue;
      if (this.hidden().has(set.id) || !`${set.folder}/${set.name}`.toLowerCase().includes(text)) continue;
      const sets = folders.get(set.folder);
      if (sets) sets.push(set);
      else folders.set(set.folder, [set]);
    }
    return [...folders].map(([name, sets]) => ({ name, sets }));
  });

  constructor() {
    void this.store.open();
    void this.store.keepAsking();
  }

  protected async refresh(): Promise<void> {
    this.refreshing.set(true);
    await this.store.refresh();
    this.refreshing.set(false);
  }

  private merged(): string[] {
    return this.store.sets().filter((set) => set.merged).map((set) => set.id);
  }
}
