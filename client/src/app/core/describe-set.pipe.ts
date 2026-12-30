import { inject, Pipe, PipeTransform } from '@angular/core';
import { I18n, TextKey } from './i18n';
import type { SetRow } from './merge-store';

const KINDS: Readonly<Record<string, TextKey>> =
  { bracket: 'kind.bracket', panorama: 'kind.panorama', hdr_panorama: 'kind.hdr_panorama' };

/** "HDR panorama, 12 frames" */
export function describeSet(i18n: I18n, set: SetRow): string {
  const kind = KINDS[set.kind];
  return i18n.t('kind.frames', { kind: kind ? i18n.t(kind) : set.kind, count: set.frames });
}

@Pipe({ name: 'describeSet', pure: false })
export class DescribeSetPipe implements PipeTransform {
  private readonly i18n = inject(I18n);

  transform(set: SetRow | undefined): string {
    return set ? describeSet(this.i18n, set) : '';
  }
}
