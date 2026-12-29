import { HttpClient, HttpErrorResponse } from '@angular/common/http';
import { computed, inject, Injectable, signal } from '@angular/core';
import { firstValueFrom } from 'rxjs';
import type { components } from './api/schema';

export type SetRow = components['schemas']['SetRow'];
export type JobRow = components['schemas']['JobRow'];
export type Format = components['schemas']['Sets']['format'];
type Sets = components['schemas']['Sets'];
type State = components['schemas']['State'];

const BUSY_MS = 1000;
const IDLE_MS = 3000;
const NOTHING: State = { previews: {}, making: [], frames: [], jobs: [] };

export function isActive(job: JobRow | undefined): boolean {
  return job?.state === 'waiting' || job?.state === 'running';
}

function explain(error: unknown): string {
  if (!(error instanceof HttpErrorResponse)) return String(error);
  if (!error.status) return 'facet-merge does not answer. Is it still running?';
  if (error.status === 403) return 'facet-merge was started again. Open the address it printed.';
  const detail: unknown = error.error?.detail;
  return typeof detail === 'string' ? detail : 'facet-merge refused the request.';
}

/** Whether the server refused one action only: it goes on answering the page. */
function isRefusal(error: unknown): boolean {
  return error instanceof HttpErrorResponse && error.status !== 0 && error.status !== 403;
}

/** The sets, their pictures and the merges, as the server tells them. */
@Injectable({ providedIn: 'root' })
export class MergeStore {
  private readonly http = inject(HttpClient);
  private readonly state = signal<State>(NOTHING, { equal: (a, b) => JSON.stringify(a) === JSON.stringify(b) });
  /** The newest problem. A refused action stays until another one works, the rest until the server answers again. */
  private readonly trouble = signal({ text: '', refusal: false });
  private next: ReturnType<typeof setTimeout> | undefined;
  private done = '';

  readonly sets = signal<readonly SetRow[]>([]);
  readonly loaded = signal(false);
  readonly saveTo = signal('');
  readonly format = signal<Format>('jpeg');
  readonly problem = computed(() => this.trouble().text);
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
        if (!this.trouble().refusal) this.trouble.set({ text: '', refusal: false });
      } catch (error) {
        this.trouble.set({ text: explain(error), refusal: false });
      }
    }
    this.askLater();
  }

  refresh(): Promise<void> {
    return this.attempt(async () => {
      await this.post('refresh', {});
      await this.load();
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

  /** Have the pictures of these sets made next, instead of those asked for before. */
  async wantPictures(ids: string[]): Promise<void> {
    await this.post('pictures', { ids });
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
      this.trouble.set({ text: '', refusal: false });
    } catch (error) {
      this.trouble.set({ text: explain(error), refusal: isRefusal(error) });
    }
  }

  private async load(): Promise<void> {
    const answer = await firstValueFrom(this.http.get<Sets>('/api/sets'));
    this.sets.set(answer.sets);
    this.saveTo.set(answer.save_to);
    if (!this.loaded()) this.format.set(answer.format); // later it is what the user chose
    this.loaded.set(true);
  }

  private async read(): Promise<void> {
    const state = await firstValueFrom(this.http.get<State>('/api/state'));
    const done = state.jobs.filter((job) => job.state === 'done').map((job) => job.id + job.result).join();
    if (done !== this.done || !this.loaded()) {
      await this.load(); // the sets now say what they were merged into
      this.done = done;
    }
    this.state.set(state);
  }

  private askLater(): void {
    clearTimeout(this.next);
    const busy = this.jobs().some(isActive) || this.state().making.length > 0;
    this.next = setTimeout(() => void this.keepAsking(), busy ? BUSY_MS : IDLE_MS);
  }
}
