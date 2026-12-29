import type { SetRow } from '../core/merge-store';
import type { Picture } from '../viewer/viewer';
import { describeSet } from '../core/describe-set.pipe';
import { fileName } from '../core/file-name.pipe';

/** The merged photo. Another merge of the set has another path, and so another address here. */
export function mergedPicture(set: SetRow, path = set.merged): Picture {
  const version = encodeURIComponent(path);
  return { src: `/pictures/result/${set.id}.jpg?${version}`, large: `/pictures/large/${set.id}.jpg?${version}`,
    alt: `${set.name}: ${describeSet(set)}, merged into ${fileName(path)}` };
}

export function previewPicture(set: SetRow): Picture {
  return { src: `/pictures/preview/${set.id}.jpg?${set.frames}`, alt: `Preview of ${set.name}` };
}

export function framePicture(set: SetRow): Picture {
  return { src: `/pictures/frame/${set.id}.jpg`, alt: `One frame of ${set.name}` };
}
