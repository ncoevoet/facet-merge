import { HttpErrorResponse, HttpRequest, HttpResponse, provideHttpClient, withInterceptors }
  from '@angular/common/http';
import { Clipboard } from '@angular/cdk/clipboard';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { of, Subject, switchMap, throwError } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { App } from './app';
import { signRequest } from './app.config';
import { JobRow, MergeStore, SetRow } from './core/merge-store';
import english from '../../../src/facet_merge/translations/en.json';
import french from '../../../src/facet_merge/translations/fr.json';

const makeSet = (id: string, more: Partial<SetRow> = {}): SetRow =>
  ({ id, name: `${id}.cr3`, folder: '/2025/08', kind: 'bracket', frames: 3, merged: '', ...more });
const makeJob = (id: string, more: Partial<JobRow> = {}): JobRow =>
  ({ id, name: `${id}.cr3`, state: 'running', step: 'Developing 1 of 3', share: 0.25, seconds: 4, error: '', result: '',
    format: 'jpeg', ...more });

/** Answers as facet-merge does, and writes down what it was asked. */
class FakeServer {
  sets: SetRow[] = [];
  state = { previews: {} as Record<string, string>, making: [] as string[], frames: [] as string[], jobs: [] as JobRow[] };
  posts: { url: string; body: unknown }[] = [];
  signed = true;
  failure: HttpErrorResponse | null = null;
  format = 'jpeg';
  held: Subject<HttpResponse<unknown>> | null = null; // when set, a POST is answered only when the test says so
  onPost: (what: string, ids: string[]) => void = () => undefined;
  setOf: Record<string, string> = {}; // the set of each photo that is in one
  onFind: () => void = () => undefined;
  readonly late: Record<string, Subject<void>> = {}; // what is asked for next is answered only when the test says so

  readonly answer = (request: HttpRequest<unknown>) => {
    this.signed &&= request.headers.get('X-Facet-Merge') === '1';
    if (this.failure) return throwError(() => this.failure);
    const what = request.url.replace('/api/', '');
    if (request.method === 'POST') {
      this.posts.push({ url: what, body: request.body });
      this.onPost(what, (request.body as { ids?: string[] }).ids ?? []);
      return this.held ?? of(new HttpResponse({ status: 204 }));
    }
    const language = request.params.get('lang') ?? document.cookie.match(/facet_lang=(\w+)/)?.[1] ?? 'en';
    if (what === 'set') this.onFind();
    const body = {
      sets: { sets: this.sets, format: this.format, save_to: '/merged' },
      i18n: { language, languages: [{ code: 'en', name: 'English' }, { code: 'fr', name: 'Français' }],
        texts: language === 'fr' ? french : english },
      state: { language, ...this.state },
      set: { id: this.setOf[request.params.get('path') ?? ''] ?? '' },
    }[what];
    const answer = of(new HttpResponse({ body: structuredClone(body) }));
    const late = this.late[what];
    if (!late) return answer;
    delete this.late[what];
    return late.pipe(switchMap(() => answer));
  };

  asked(what: string): unknown[] {
    return this.posts.filter((post) => post.url === what).map((post) => post.body);
  }
}

class FakeIntersectionObserver {
  static show: (cards: Element[], on: boolean) => void;
  constructor(look: IntersectionObserverCallback) {
    FakeIntersectionObserver.show = (cards, on) => look(
      cards.map((target) => ({ target, isIntersecting: on }) as unknown as IntersectionObserverEntry), this as never);
  }
  observe(): void { /* the test says what is on screen */ }
  unobserve(): void { /* nothing to give back */ }
  disconnect(): void { /* nothing to give back */ }
}

describe('App', () => {
  let server: FakeServer;
  let page: ComponentFixture<App>;
  let root: HTMLElement;

  async function open(): Promise<void> {
    page = TestBed.createComponent(App);
    root = page.nativeElement;
    document.body.append(root);
    await page.whenStable();
  }

  const cards = () => [...root.querySelectorAll('app-set-card')];
  const names = () => cards().map((card) => card.getAttribute('aria-label'));
  const button = (label: string, within: ParentNode = document) =>
    within.querySelector<HTMLButtonElement>(`button[aria-label="${label}"]`);
  const said = () => [...root.querySelectorAll('main [role=status]')].map((one) => one.textContent?.trim()).join('');
  const picture = (index = 0) => cards()[index]?.querySelector('img')?.getAttribute('src') ?? '';

  async function press(label: string): Promise<void> {
    const found = button(label);
    if (!found) throw new Error(`No button: ${label}`);
    found.focus();
    found.click();
    await page.whenStable();
  }

  async function type(text: string): Promise<void> {
    const field = root.querySelector<HTMLInputElement>('input[type=search]');
    if (!field) throw new Error('No search field');
    field.value = text;
    field.dispatchEvent(new Event('input'));
    await page.whenStable();
  }

  beforeEach(() => {
    vi.stubGlobal('IntersectionObserver', FakeIntersectionObserver);
    vi.stubGlobal('ResizeObserver', class { observe(): void { /* no layout here */ } disconnect(): void { /* same */ } });
    server = new FakeServer();
    server.sets = [
      makeSet('a'),
      makeSet('b', { kind: 'panorama', frames: 9, merged: '/merged/b_pano.jpg' }),
      makeSet('c', { folder: '/2024/01' }),
    ];
    TestBed.configureTestingModule({ providers: [provideHttpClient(withInterceptors([signRequest, server.answer]))] });
  });

  afterEach(() => {
    root.remove();
    history.replaceState(null, '', '/');
    document.cookie = 'facet_lang=;max-age=0;path=/';
    vi.unstubAllGlobals();
  });

  it('groups the sets by folder, and says where merged photos go', async () => {
    await open();
    expect([...root.querySelectorAll('h2')].map((title) => title.textContent)).toEqual(['/2025/08', '/2024/01']);
    expect(cards()[1]?.textContent).toContain('Panorama, 9 frames');
    expect(root.querySelector('header')?.textContent).toContain('in /merged');
    expect(server.signed).toBe(true);
  });

  it('shows a folder once, also when its sets do not follow each other', async () => {
    server.sets.push(makeSet('d'));
    await open();
    expect([...root.querySelectorAll('h2')].map((title) => title.textContent)).toEqual(['/2025/08', '/2024/01']);
    expect(names()).toEqual(['a.cr3', 'b.cr3', 'd.cr3', 'c.cr3']);
  });

  it('loads the sets as soon as the server answers', async () => {
    server.failure = new HttpErrorResponse({ status: 0 });
    server.format = 'tiff';
    await open();
    expect(root.querySelector('[role=alert]')?.textContent).toContain('does not answer');
    server.failure = null;
    await vi.waitFor(() => expect(names()).toEqual(['a.cr3', 'b.cr3', 'c.cr3']), { timeout: 5000 });
    expect(root.querySelector('[role=alert]')?.textContent?.trim()).toBe('');
    await press('Merge: a.cr3');
    expect(server.asked('merge')).toEqual([{ ids: ['a'], format: 'tiff' }]);
  }, 8000);

  it('asks Facet for its sets again, and keeps the chosen format', async () => {
    await open();
    root.querySelector<HTMLElement>('.mat-mdc-select-trigger')?.click();
    await page.whenStable();
    [...document.querySelectorAll<HTMLElement>('mat-option')].find((one) => one.textContent?.includes('TIFF'))?.click();
    await page.whenStable();
    server.sets = [makeSet('n')];
    await press('Ask Facet for its sets again');
    expect(server.asked('refresh')).toEqual([{}]);
    expect(names()).toEqual(['n.cr3']);
    await press('Merge: n.cr3');
    expect(server.asked('merge')).toEqual([{ ids: ['n'], format: 'tiff' }]);
  });

  it('shows the merged photo, else the preview, else one frame', async () => {
    server.state.previews = { a: '', b: '', c: 'Too few points' };
    server.state.frames = ['a', 'c'];
    await open();
    expect(picture(0)).toBe('/pictures/preview/a.jpg?3');
    expect(picture(1)).toBe('/pictures/result/b.jpg?%2Fmerged%2Fb_pano.jpg');
    expect(picture(2)).toBe('/pictures/frame/c.jpg');
    expect(cards()[2]?.textContent).toContain('No preview: Too few points');
    cards()[1]?.querySelector('img')?.dispatchEvent(new Event('error')); // the copy was cleaned up
    await page.whenStable();
    expect(picture(1)).toBe('/pictures/preview/b.jpg?9');
  });

  it('filters by kind and by name', async () => {
    await open();
    await press('Panoramas');
    expect(names()).toEqual(['b.cr3']);
    expect(button('Panoramas')?.getAttribute('aria-pressed')).toBe('true');
    await press('All');
    await type('2024');
    expect(names()).toEqual(['c.cr3']);
    await type('nothing like it');
    expect(said()).toBe('No set matches.');
  });

  it('hides merged sets, but not one that is merged meanwhile', async () => {
    await open();
    root.querySelector<HTMLInputElement>('input[type=checkbox]')?.click();
    await page.whenStable();
    expect(names()).toEqual(['a.cr3', 'c.cr3']);
    server.onPost = () => {
      server.sets = [makeSet('a', { merged: '/merged/a_hdr.jpg' }), ...server.sets.slice(1)];
      server.state.jobs = [makeJob('a', { state: 'done', result: '/merged/a_hdr.jpg' })];
    };
    await press('Merge: a.cr3');
    expect(names()).toEqual(['a.cr3', 'c.cr3']);
    expect(cards()[0]?.querySelector('[aria-label="Copy the path of a_hdr.jpg"]')).toBeTruthy();
    await type('cr3');
    expect(names()).toEqual(['c.cr3']);
  });

  it('merges and stops at the same place, and keeps the focus there', async () => {
    await open();
    server.onPost = (what, ids) => {
      server.state.jobs = ids.map((id) => makeJob(id, what === 'merge' ? {} : { state: 'stopped' }));
    };
    await press('Merge: a.cr3');
    expect(server.asked('merge')).toEqual([{ ids: ['a'], format: 'jpeg' }]);
    expect(cards()[0]?.textContent).toContain('Developing 1 of 3, 4 s');
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Stop the merge of a.cr3');
    await press('Stop the merge of a.cr3');
    expect(server.asked('stop')).toEqual([{ ids: ['a'] }]);
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Merge: a.cr3');
  });

  it('lists the merge that runs first, then those that wait, then those that ended', async () => {
    server.state.jobs = [makeJob('b', { state: 'done', result: '/merged/b_pano.jpg', seconds: 80 }),
      makeJob('x', { state: 'failed', error: 'A frame is missing' }), makeJob('a'), makeJob('c', { state: 'waiting' })];
    await open();
    const panel = root.querySelector('app-jobs-panel');
    expect(panel?.querySelector('button')?.textContent).toContain('Merging, 25% · 1 waiting · 1 failed');
    const rows = [...(panel?.querySelectorAll('li') ?? [])].map((row) => row.textContent);
    expect(rows.map((row) => row?.match(/\w\.cr3/)?.[0])).toEqual(['a.cr3', 'c.cr3', 'x.cr3', 'b.cr3']);
    expect(rows[1]).toContain('Waiting for its turn');
    expect(rows[2]).toContain('A frame is missing');
    expect(rows[3]).toContain('Merged in 1 min 20 s');
    await press('Clear finished merges from the list');
    expect(server.asked('forget')).toEqual([{ ids: ['x', 'b'] }]);
  });

  it('says when a merge ends, and what went wrong after it was saved', async () => {
    const warning = 'The merge could not be noted';
    server.state.jobs = [makeJob('a')];
    await open();
    server.state.jobs = [makeJob('a', { state: 'done', result: '/merged/a_hdr.jpg', error: warning })];
    await vi.waitFor(() => expect(root.querySelector('app-jobs-panel li')?.textContent).toContain(`Merged in 4 s. ${warning}`),
      { timeout: 3000 });
    expect(cards()[0]?.textContent).toContain(warning);
    await vi.waitFor(() => expect(document.querySelector('.cdk-live-announcer-element')?.textContent)
      .toBe(`a.cr3: Merged in 4 s. ${warning}`));
  });

  it('opens the merged photo from the list, and closes it with the button', async () => {
    server.state.jobs = [makeJob('b', { state: 'done', result: '/merged/b_pano-2.jpg' })];
    await open();
    await press('View b.cr3');
    const shown = [...document.querySelectorAll('app-viewer img')].map((image) => image.getAttribute('src'));
    expect(shown).toEqual(['/pictures/result/b.jpg?%2Fmerged%2Fb_pano-2.jpg', '/pictures/large/b.jpg?%2Fmerged%2Fb_pano-2.jpg']);
    await press('Close');
    await vi.waitFor(() => expect(document.querySelector('app-viewer')).toBeNull());
  });

  it('copies the full path of a merged photo, from its card and from the list', async () => {
    const path = '\\\\nas\\merged\\a_hdr.jpg';
    const copy = vi.spyOn(TestBed.inject(Clipboard), 'copy').mockReturnValueOnce(true).mockReturnValueOnce(false);
    server.sets = [makeSet('a', { merged: path })];
    server.state.jobs = [makeJob('a', { state: 'done', result: path })];
    await open();
    const buttons = [...root.querySelectorAll<HTMLButtonElement>('[aria-label="Copy the path of a_hdr.jpg"]')];
    expect(buttons.map((button) => !!button.closest('app-jobs-panel'))).toEqual([false, true]);
    for (const button of buttons) button.click();
    await page.whenStable();
    expect(copy.mock.calls).toEqual([[path], [path]]);
    expect(buttons.map((button) => button.textContent?.trim())).toEqual(['check', 'content_copy']);
    await vi.waitFor(() => expect(document.querySelector('.cdk-live-announcer-element')?.textContent).toBe('Could not copy'));
  });

  it('asks for the pictures of the sets on screen that have none', async () => {
    server.state.previews = { c: '' };
    await open();
    expect(server.asked('pictures')).toEqual([]);
    FakeIntersectionObserver.show(cards(), true);
    await page.whenStable();
    FakeIntersectionObserver.show(cards().slice(0, 1), false);
    await page.whenStable();
    expect(server.asked('pictures')).toEqual([{ ids: ['a', 'b'] }, { ids: ['b'] }]);
  });

  it('asks for one list of pictures at a time, the newest last', async () => {
    await open();
    const held = server.held = new Subject<HttpResponse<unknown>>();
    for (const count of [1, 2, 3]) {
      FakeIntersectionObserver.show(cards().slice(0, count), true);
      TestBed.tick(); // the page is not stable while an answer is missing
    }
    expect(server.asked('pictures')).toEqual([{ ids: ['a'] }]);
    server.held = null;
    held.next(new HttpResponse({ status: 204 }));
    held.complete();
    await vi.waitFor(() => expect(server.asked('pictures')).toEqual([{ ids: ['a'] }, { ids: ['a', 'b', 'c'] }]));
  });

  it('gives pictures that failed another chance when the sets are asked for again', async () => {
    server.state.previews = { a: 'Too few points' };
    await open();
    FakeIntersectionObserver.show(cards().slice(0, 1), true);
    await page.whenStable();
    await press('Ask Facet for its sets again');
    expect(server.asked('pictures')).toEqual([{ ids: ['a'] }, { ids: ['a'] }]);
  });

  it('shows the result when a merge ends', async () => {
    server.state.jobs = [makeJob('a')];
    await open();
    server.sets = [makeSet('a', { merged: '/merged/a_hdr.jpg' })];
    server.state.jobs = [makeJob('a', { state: 'done', result: '/merged/a_hdr.jpg' })];
    await vi.waitFor(() => expect(picture()).toBe('/pictures/result/a.jpg?%2Fmerged%2Fa_hdr.jpg'), { timeout: 3000 });
  });

  it.each([
    [0, null, 'facet-merge does not answer. Is it still running?'],
    [403, null, 'facet-merge was started again. Open the address it printed.'],
    [502, { detail: 'Facet does not answer' }, 'Facet does not answer'],
    [422, { detail: [{ msg: 'x' }] }, 'facet-merge refused the request.'],
  ])('says what went wrong: %s', async (status, error, message) => {
    await open();
    server.failure = new HttpErrorResponse({ status, error });
    await press('Merge: a.cr3');
    expect(root.querySelector('[role=alert]')?.textContent?.trim()).toBe(message);
    server.failure = null;
    await press('Merge: a.cr3');
    expect(root.querySelector('[role=alert]')?.textContent?.trim()).toBe('');
  });

  it('shows the newest problem, and only while it lasts', async () => {
    const message = () => root.querySelector('[role=alert]')?.textContent?.trim();
    await open();
    server.failure = new HttpErrorResponse({ status: 0 });
    await press('Merge: a.cr3');
    expect(message()).toContain('does not answer');
    server.failure = new HttpErrorResponse({ status: 403 });
    await vi.waitFor(() => expect(message()).toContain('was started again'), { timeout: 5000 });
    server.failure = null;
    await vi.waitFor(() => expect(message()).toBe(''), { timeout: 5000 });
  }, 12000);

  it('follows the language chosen in Facet, while it is open', async () => {
    server.state.jobs = [makeJob('b', { state: 'done', result: '/merged/b_pano.jpg', seconds: 80 })];
    await open();
    expect(cards()[1]?.textContent).toContain('Panorama, 9 frames');
    document.cookie = 'facet_lang=fr;path=/'; // as Facet does
    await vi.waitFor(() => expect(cards()[1]?.textContent).toContain('Panorama, 9 images'), { timeout: 5000 });
    expect(root.querySelector('app-jobs-panel li')?.textContent).toContain('Fusionné en 1 min 20 s');
    expect(button('Panoramas HDR')).toBeTruthy();
    expect(document.documentElement.lang).toBe('fr');
  }, 8000);

  it('changes the language of the page and of Facet', async () => {
    await open();
    await press('Switch language');
    const choices = () => [...document.querySelectorAll('[role=menuitemradio]')];
    expect(choices().map((one) => [one.getAttribute('lang'), one.getAttribute('aria-checked')]))
      .toEqual([['en', 'true'], ['fr', 'false']]);
    (choices()[1] as HTMLElement).click();
    await page.whenStable();
    expect(document.cookie).toContain('facet_lang=fr');
    expect(button('Changer de langue')).toBeTruthy();
    expect(cards()[0]?.textContent).toContain('Fusionner');
  });

  /** What Facet's "Open in…" does. */
  const fromFacet = (path: string, lang = 'en') =>
    history.replaceState(null, '', `/?path=${encodeURIComponent(path)}&lang=${lang}`);
  const showAll = () => [...root.querySelectorAll('main button')].find((one) => one.textContent?.trim() === 'Show all sets');

  it('shows only the set of the photo that Facet opened it with, and merges nothing by itself', async () => {
    const photo = '\\\\Nas\\Photos\\a & b#1.cr3';
    server.setOf[photo] = 'c';
    fromFacet(photo);
    await open();
    expect(names()).toEqual(['c.cr3']);
    expect(said()).toBe('Only the set of a & b#1.cr3 is shown.');
    expect(server.posts).toEqual([]);
    (showAll() as HTMLElement).click();
    await page.whenStable();
    expect(names()).toEqual(['a.cr3', 'b.cr3', 'c.cr3']);
    expect([said(), showAll()]).toEqual(['', undefined]);
    expect(location.search).toBe('?lang=en'); // loading the page again shows all sets too
    expect(document.activeElement).toBe(root.querySelector('main'));
  });

  it('shows the set of the photo also when Facet found it since', async () => {
    server.setOf['/new/n.cr3'] = 'n';
    server.onFind = () => server.sets.push(makeSet('n'));
    fromFacet('/new/n.cr3');
    await open();
    expect(names()).toEqual(['n.cr3']);
  });

  it('shows all sets on request while the set of the photo is looked for', async () => {
    const answered = server.late['set'] = new Subject<void>();
    server.setOf['/2025/08/a.cr3'] = 'a';
    fromFacet('/2025/08/a.cr3');
    void open();
    await vi.waitFor(() => expect(showAll()).toBeTruthy());
    expect([names(), said()]).toEqual([[], '']);
    (showAll() as HTMLElement).click();
    answered.next();
    answered.complete();
    await page.whenStable();
    expect(names()).toEqual(['a.cr3', 'b.cr3', 'c.cr3']);
    expect(said()).toBe('');
  });

  it('looks for the set again after asking Facet again', async () => {
    fromFacet('/new/n.cr3');
    await open();
    server.sets.push(makeSet('n'));
    server.setOf['/new/n.cr3'] = 'n';
    await press('Ask Facet for its sets again');
    expect(names()).toEqual(['n.cr3']);
    expect(said()).toBe('Only the set of n.cr3 is shown.');
    server.sets.pop();
    server.setOf = {};
    await press('Ask Facet for its sets again');
    expect(said()).toBe('Facet found no set that n.cr3 belongs to.');
  });

  it('keeps the newer list of sets when an older one arrives after it', async () => {
    const answered = server.late['sets'] = new Subject<void>();
    server.setOf['/new/n.cr3'] = 'n';
    fromFacet('/new/n.cr3');
    const found = server.late['set'] = new Subject<void>();
    void open();
    await vi.waitFor(() => expect(server.late['sets']).toBeUndefined()); // the first list is on its way, without the set
    server.sets.push(makeSet('n'));
    found.next();
    found.complete();
    await vi.waitFor(() => expect(names()).toEqual(['n.cr3']));
    answered.next();
    answered.complete();
    await page.whenStable();
    expect(names()).toEqual(['n.cr3']);
  });

  it('says that the photo is in no set', async () => {
    fromFacet('/2024/x.jpg');
    await open();
    expect(names()).toEqual([]);
    expect(said()).toBe('Facet found no set that x.jpg belongs to.');
    (showAll() as HTMLElement).click();
    await page.whenStable();
    expect(names()).toEqual(['a.cr3', 'b.cr3', 'c.cr3']);
  });

  it('shows all sets when the set of the photo could not be found out', async () => {
    fromFacet('/2025/08/a.cr3');
    server.onFind = () => { throw new HttpErrorResponse({ status: 502, error: { detail: 'Facet does not answer' } }); };
    await open();
    expect(names()).toEqual(['a.cr3', 'b.cr3', 'c.cr3']);
    expect(root.querySelector('[role=alert]')?.textContent?.trim()).toBe('Facet does not answer');
  });

  it('speaks the language Facet opened it in, and does not tell Facet to change', async () => {
    fromFacet('/x.jpg', 'fr');
    await open();
    expect(button('Changer de langue')).toBeTruthy();
    expect(document.cookie).not.toContain('facet_lang');
    await press('Changer de langue');
    document.querySelector<HTMLElement>('[role=menuitemradio][lang=en]')?.click();
    await page.whenStable();
    expect(button('Switch language')).toBeTruthy();
    expect(document.cookie).toContain('facet_lang=en');
    expect(location.search).toBe('?path=%2Fx.jpg');
  });

  it('follows a language chosen in Facet after Facet opened it', async () => {
    fromFacet('/x.jpg', 'en');
    await open();
    document.cookie = 'facet_lang=fr;path=/'; // as Facet does
    await vi.waitFor(() => expect(button('Changer de langue')).toBeTruthy(), { timeout: 5000 });
  }, 8000);

  it('says what is on screen already in the new language, without waiting', async () => {
    server.state.previews = { a: 'The small pictures could not be joined' };
    await open();
    await press('Enlarge the picture of b.cr3');
    const large = document.querySelector('mat-dialog-container');
    const heading = () => document.getElementById(large?.getAttribute('aria-labelledby') ?? '')?.textContent;
    expect(heading()).toBe('b.cr3: Panorama, 9 frames, merged into b_pano.jpg');
    server.state.previews = { a: "Les petites images n'ont pas pu être assemblées" };
    await TestBed.inject(MergeStore).speak('fr');
    await page.whenStable();
    expect(heading()).toContain('Panorama, 9 images, fusionné dans b_pano.jpg');
    expect(cards()[0]?.textContent).toContain("Les petites images n'ont pas pu être assemblées");
  });

  it('says a problem in the language chosen in Facet since', async () => {
    const message = () => root.querySelector('[role=alert]')?.textContent?.trim();
    await open();
    server.failure = new HttpErrorResponse({ status: 422 });
    await press('Merge: a.cr3');
    expect(message()).toBe('facet-merge refused the request.');
    server.failure = null;
    document.cookie = 'facet_lang=fr;path=/'; // as Facet does
    await vi.waitFor(() => expect(message()).toBe('facet-merge a refusé la demande.'), { timeout: 5000 });
  }, 8000);

  it('tells how Facet finds sets when it has none', async () => {
    server.sets = [];
    await open();
    expect(root.querySelector('main')?.textContent).toContain('facet.py --detect-brackets');
  });
});
