import { computed, DestroyRef, effect, inject, Injectable, signal, untracked } from '@angular/core';
import { MergeStore } from './merge-store';

const RETRY_MS = 3000;

/** Asks the server for the pictures of the sets on screen that have none yet. */
@Injectable({ providedIn: 'root' })
export class PictureQueue {
  private readonly store = inject(MergeStore);
  private readonly ids = new WeakMap<Element, string>();
  private readonly seen = signal<ReadonlySet<string>>(new Set());
  private readonly watcher = new IntersectionObserver((entries) => this.look(entries), { rootMargin: '200px' });
  private readonly missing = computed(() => this.store.sets().map((set) => set.id).filter((id) => this.isMissing(id)).join());

  private next: string[] | null = null;
  private asking = false;

  constructor() {
    let first = true;
    effect(() => {
      this.store.sets(); // a new list also gives pictures that failed another chance
      const ids = this.missing().split(',').filter(Boolean);
      if (first && !ids.length) return;
      first = false; // from now on an empty list matters too: it takes back what was asked
      untracked(() => void this.ask(ids));
    });
    inject(DestroyRef).onDestroy(() => this.watcher.disconnect());
  }

  watch(card: Element, id: string): void {
    this.ids.set(card, id);
    this.watcher.observe(card);
  }

  forget(card: Element): void {
    this.watcher.unobserve(card);
    const id = this.ids.get(card);
    if (id !== undefined && this.seen().has(id)) {
      this.seen.update((seen) => new Set([...seen].filter((one) => one !== id)));
    }
  }

  /** One request at a time: the server works on the last list it gets, and two could overtake each other. */
  private async ask(ids: string[]): Promise<void> {
    this.next = ids;
    if (this.asking) return;
    this.asking = true;
    while (this.next) {
      const now: string[] = this.next;
      this.next = null;
      try {
        await this.store.wantPictures(now);
      } catch {
        await new Promise((resolve) => setTimeout(resolve, RETRY_MS));
        this.next ??= now;
      }
    }
    this.asking = false;
  }

  private isMissing(id: string): boolean {
    if (!this.seen().has(id)) return false;
    const preview = this.store.previews()[id];
    return preview === undefined || (preview !== '' && !this.store.frames().has(id));
  }

  private look(entries: IntersectionObserverEntry[]): void {
    this.seen.update((before) => {
      const seen = new Set(before);
      for (const entry of entries) {
        const id = this.ids.get(entry.target) ?? '';
        if (entry.isIntersecting) seen.add(id);
        else seen.delete(id);
      }
      return seen;
    });
  }
}
