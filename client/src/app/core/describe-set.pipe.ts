import { Pipe, PipeTransform } from '@angular/core';
import type { SetRow } from './merge-store';

/** "HDR panorama, 12 frames" */
export function describeSet(set: SetRow | undefined): string {
  return set ? `${set.kind_name}, ${set.frames} frames` : '';
}

@Pipe({ name: 'describeSet' })
export class DescribeSetPipe implements PipeTransform {
  readonly transform = describeSet;
}
