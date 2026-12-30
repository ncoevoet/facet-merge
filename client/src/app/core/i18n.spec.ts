import { HttpResponse, provideHttpClient, withInterceptors } from '@angular/common/http';
import { TestBed } from '@angular/core/testing';
import { Subject } from 'rxjs';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { I18n } from './i18n';

describe('I18n', () => {
  let i18n: I18n;
  let asked: Subject<HttpResponse<unknown>>[];

  beforeEach(() => {
    asked = [];
    TestBed.configureTestingModule({
      providers: [provideHttpClient(withInterceptors([() => {
        const answer = new Subject<HttpResponse<unknown>>();
        asked.push(answer);
        return answer;
      }]))],
    });
    i18n = TestBed.inject(I18n);
  });

  afterEach(() => vi.useRealTimers());

  function answer(number: number, language: string, merge: string): void {
    asked[number]?.next(new HttpResponse({ body: { language, languages: [], texts: { 'card.merge': merge } } }));
    asked[number]?.complete();
  }

  it('keeps the language that was asked for last, also when it is answered first', async () => {
    const loads = [i18n.load(), i18n.load()];
    answer(1, 'de', 'Zusammenfügen');
    answer(0, 'fr', 'Fusionner');
    await Promise.all(loads);
    expect([i18n.language(), i18n.t('card.merge'), document.documentElement.lang]).toEqual(['de', 'Zusammenfügen', 'de']);
  });

  it('does not wait for a server that never answers', async () => {
    vi.useFakeTimers();
    const load = i18n.load();
    await vi.advanceTimersByTimeAsync(5000);
    await load;
    expect([i18n.language(), i18n.t('card.merge')]).toEqual(['', 'Merge']);
  });
});
