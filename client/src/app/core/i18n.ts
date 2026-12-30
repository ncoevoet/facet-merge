import { HttpClient } from '@angular/common/http';
import { inject, Injectable, Pipe, PipeTransform, signal } from '@angular/core';
import { firstValueFrom, timeout } from 'rxjs';
import english from '../../../../src/facet_merge/translations/en.json';
import { dropFromAddress, inAddress } from './address';
import type { components } from './api/schema';

export type TextKey = keyof typeof english;
type Values = Readonly<Record<string, string | number>>;
type Texts = components['schemas']['Texts'];

const COOKIE = 'facet_lang'; // Facet's page reads and writes it too, when both are open under the same host name
const YEAR_S = 365 * 24 * 60 * 60;
const PATIENCE_MS = 5000; // the page opens in English when the server takes longer

function chosen(): string {
  return new RegExp(`(?:^|; )${COOKIE}=([^;]*)`).exec(document.cookie)?.[1] ?? '';
}

/** The texts of the page, in the language that was chosen here or in Facet. */
@Injectable({ providedIn: 'root' })
export class I18n {
  private readonly http = inject(HttpClient);
  private readonly texts = signal<Readonly<Record<string, string>>>(english);
  private loads = 0;
  private fromFacet = inAddress('lang');
  private readonly chosenBefore = chosen();

  readonly language = signal(''); // of the texts the server gave
  readonly languages = signal<Texts['languages']>([]);

  /** The language Facet opened this page in, until another one is chosen here or, under the same host name, in Facet. */
  opened(): string {
    if (this.fromFacet && chosen() !== this.chosenBefore) this.forgetOpened();
    return this.fromFacet;
  }

  /** Ask the server for the texts. It takes the language Facet opened the page in, else the cookie, else the browser's. */
  async load(): Promise<void> {
    const load = ++this.loads;
    try {
      const answer = await firstValueFrom(this.http.get<Texts>('/api/i18n').pipe(timeout(PATIENCE_MS)));
      if (load !== this.loads) return; // the language was changed since
      this.texts.set(answer.texts);
      this.languages.set(answer.languages);
      this.language.set(answer.language);
      document.documentElement.lang = answer.language;
    } catch {
      // The texts stay as they are. The store sees that the language differs, and asks again.
    }
  }

  /** Remember the language for the next requests. */
  choose(language: string): void {
    document.cookie = `${COOKIE}=${language};max-age=${YEAR_S};SameSite=Lax;path=/`;
    this.forgetOpened();
  }

  private forgetOpened(): void {
    this.fromFacet = '';
    dropFromAddress('lang');
  }

  t(key: TextKey, values: Values = {}): string {
    return (this.texts()[key] ?? english[key]).replace(/\{(\w+)\}/g, (gap, name: string) => String(values[name] ?? gap));
  }
}

@Pipe({ name: 'translate', pure: false })
export class TranslatePipe implements PipeTransform {
  private readonly i18n = inject(I18n);

  transform(key: TextKey, values?: Values): string {
    return this.i18n.t(key, values);
  }
}
