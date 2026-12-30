import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { computed, inject, Injectable, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import { dropFromAddress, inAddress } from './address';
import type { components } from './api/schema';
import { fileName } from './file-name.pipe';
import { I18n, TextKey } from './i18n';

export type SetRow = components['schemas']['SetRow'];
export type JobRow = components['schemas']['JobRow'];
export type Format = components['schemas']['Sets']['format'];
type Sets = components['schemas']['Sets'];
type State = components['schemas']['State'];
type Found = components['schemas']['Found'];

const BUSY_MS = 1000;
const IDLE_MS = 3000;
const NOTHING: State = { language: '', previews: {}, making: [], frames: [], jobs: [] };

export function isActive(job: JobRow | undefined): boolean {
  return job?.state === 'waiting' || job?.state === 'running';
}

/** The photo that Facet opened this page with. */
interface Opened {
  readonly name: string;
  /** "" when it is in no set, null until that is known. */
  readonly set: string | null;
}

/** What went wrong: a text of the page, or what the server said. */
interface Trouble {
  readonly key?: TextKey;
  readonly said?: string;
  readonly refusal?: boolean;
}

/** Whether the server refused one action only: it goes on answering the page. */
function isRefusal(error: unknown): boolean {
  return error instanceof HttpErrorResponse && error.status !== 0 && error.status !== 403;
}

/** The sets, their pictures and the merges, as the server tells them. */
@Injectable({ providedIn: 'root' })
export class MergeStore {
  private readonly http = inject(HttpClient);
  private readonly i18n = inject(I18n);
  private readonly state = signal<State>(NOTHING, { equal: (a, b) => JSON.stringify(a) === JSON.stringify(b) });
  /** The newest problem. A refused action stays until another one works, the rest until the server answers again. */
  private readonly trouble = signal<Trouble>({});
  private next: ReturnType<typeof setTimeout> | undefined;
  private reads = 0;
  private loads = 0;
  private newestLoad = 0;
  private done = '';

  readonly sets = signal<readonly SetRow[]>([]);
  readonly loaded = signal(false);
  readonly saveTo = signal('');
  /** While this is there, the page shows one set or none. */
  readonly opened = signal<Opened | null>(null);
  readonly format = signal<Format>('jpeg');
  readonly problem = computed(() => {
    const { key, said = '' } = this.trouble();
    return key ? this.i18n.t(key) : said;
  });
  readonly previews = computed(() => this.state().previews);
  readonly frames = computed(() => new Set(this.state().frames));
  readonly jobs = computed(() => this.state().jobs);
  readonly jobById = computed(() => new Map(this.jobs().map((job) => [job.id, job])));
  readonly setById = computed(() => new Map(this.sets().map((set) => [set.id, set])));

  /** Ask the server what is new, now and from then on. */
  async keepAsking(): Promise<void> {
    if (!document.hidden || !this.loaded()) {
      try {
        await this.read();
        if (!this.trouble().refusal) this.trouble.set({});
      } catch (error) {
        this.trouble.set(this.explain(error));
      }
    }
    this.askLater();
  }

  /** Find the set of the photo in the address of this page. Without an answer, all sets are shown. */
  async open(): Promise<void> {
    const path = inAddress('path');
    if (!path) return;
    const name = fileName(path);
    this.opened.set({ name, set: null });
    await this.attempt(() => this.find(path));
    if (this.opened()?.set === null) this.opened.set(null);
  }

  showAll(): void {
    this.opened.set(null);
    dropFromAddress('path');
  }

  refresh(): Promise<void> {
    return this.attempt(async () => {
      await this.post('refresh', {});
      await this.load();
      if (this.opened() && !this.setById().has(this.opened()?.set ?? '')) await this.find(inAddress('path'));
    });
  }

  merge(id: string): Promise<void> {
    return this.change('merge', { ids: [id], format: this.format() });
  }

  stop(id: string): Promise<void> {
    return this.change('stop', { ids: [id] });
  }

  /** Take merges that ended off the list. The merged photos stay. */
  forget(ids: string[]): Promise<void> {
    return this.change('forget', { ids });
  }

  /** Change the language of the page, and with it that of the server's messages. */
  speak(language: string): Promise<void> {
    this.i18n.choose(language);
    return this.attempt(() => this.read());
  }

  /** Have the pictures of these sets made next, instead of those asked for before. */
  async wantPictures(ids: string[]): Promise<void> {
    await this.post('pictures', { ids });
  }

  private async find(path: string): Promise<void> {
    const { id } = await firstValueFrom(this.http.get<Found>('/api/set', { params: { path } }));
    if (id && !this.setById().has(id)) await this.load(); // Facet found it since
    this.opened.update((opened) => opened && { ...opened, set: id }); // unless all sets were asked for meanwhile
  }

  private change(what: string, body: object): Promise<void> {
    return this.attempt(async () => {
      await this.post(what, body);
      await this.read();
      this.askLater();
    });
  }

  private async post(what: string, body: object): Promise<void> {
    await firstValueFrom(this.http.post(`/api/${what}`, body));
  }

  private async attempt(action: () => Promise<void>): Promise<void> {
    try {
      await action();
      this.trouble.set({});
    } catch (error) {
      this.trouble.set({ ...this.explain(error), refusal: isRefusal(error) });
    }
  }

  private explain(error: unknown): Trouble {
    if (!(error instanceof HttpErrorResponse)) return { said: String(error) };
    if (!error.status) return { key: 'trouble.away' };
    if (error.status === 403) return { key: 'trouble.restarted' };
    const detail: unknown = error.error?.detail;
    return typeof detail === 'string' ? { said: detail } : { key: 'trouble.refused' };
  }

  private async load(): Promise<void> {
    const load = ++this.loads;
    const answer = await firstValueFrom(this.http.get<Sets>('/api/sets'));
    if (load < this.newestLoad) return; // a newer answer is there
    this.newestLoad = load;
    this.sets.set(answer.sets);
    this.saveTo.set(answer.save_to);
    if (!this.loaded()) this.format.set(answer.format); // later it is what the user chose
    this.loaded.set(true);
  }

  private async read(): Promise<void> {
    const read = ++this.reads;
    const state = await firstValueFrom(this.http.get<State>('/api/state'));
    const done = state.jobs.filter((job) => job.state === 'done').map((job) => job.id + job.result).join();
    if (done !== this.done || !this.loaded()) {
      await this.load(); // the sets now say what they were merged into
      this.done = done;
    }
    if (state.language !== this.i18n.language()) await this.i18n.load(); // it was changed in Facet, or in another tab
    if (read === this.reads) this.state.set(state); // else a newer answer is there, or on its way
  }

  private askLater(): void {
    clearTimeout(this.next);
    const busy = this.jobs().some(isActive) || this.state().making.length > 0;
    this.next = setTimeout(() => void this.keepAsking(), busy ? BUSY_MS : IDLE_MS);
  }
}
