import { Pipe, PipeTransform } from '@angular/core';

/** "44 s", "4 min 44 s" or "1 h 5 min", from whole seconds. */
export function duration(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  return minutes < 60 ? `${minutes} min ${seconds % 60} s` : `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

@Pipe({ name: 'duration' })
export class DurationPipe implements PipeTransform {
  readonly transform = duration;
}
