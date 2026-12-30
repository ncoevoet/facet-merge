import { TestBed } from '@angular/core/testing';
import { duration } from './duration.pipe';
import { I18n } from './i18n';

describe('duration', () => {
  it.each([[0, '0 s'], [59, '59 s'], [60, '1 min 0 s'], [284, '4 min 44 s'], [3599, '59 min 59 s'], [3600, '1 h 0 min'],
    [3960, '1 h 6 min']])('shows %i seconds as %s', (seconds, text) => {
    expect(duration(TestBed.inject(I18n), seconds)).toBe(text);
  });
});
