import { inject, Pipe, PipeTransform } from '@angular/core';
import { I18n } from './i18n';

/** "44 s", "4 min 44 s" or "1 h 5 min", from whole seconds. */
export function duration(i18n: I18n, seconds: number): string {
  if (seconds < 60) return i18n.t('duration.seconds', { seconds });
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? i18n.t('duration.minutes', { minutes, seconds: seconds % 60 })
    : i18n.t('duration.hours', { hours: Math.floor(minutes / 60), minutes: minutes % 60 });
}

@Pipe({ name: 'duration', pure: false })
export class DurationPipe implements PipeTransform {
  private readonly i18n = inject(I18n);

  transform(seconds: number): string {
    return duration(this.i18n, seconds);
  }
}
