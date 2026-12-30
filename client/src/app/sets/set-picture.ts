import { computed } from '@angular/core';
import type { SetRow } from '../core/merge-store';
import type { Picture } from '../viewer/viewer';
import { describeSet } from '../core/describe-set.pipe';
import { fileName } from '../core/file-name.pipe';
import type { I18n } from '../core/i18n';

/** The merged photo. Another merge of the set has another path, and so another address here. */
export function mergedPicture(i18n: I18n, set: SetRow, path = set.merged): Picture {
  const version = encodeURIComponent(path);
  return { src: `/pictures/result/${set.id}.jpg?${version}`, large: `/pictures/large/${set.id}.jpg?${version}`,
    alt: computed(() => i18n.t('picture.merged', { name: set.name, set: describeSet(i18n, set), file: fileName(path) })) };
}

export function previewPicture(i18n: I18n, set: SetRow): Picture {
  return { src: `/pictures/preview/${set.id}.jpg?${set.frames}`,
    alt: computed(() => i18n.t('picture.preview', { name: set.name })) };
}

export function framePicture(i18n: I18n, set: SetRow): Picture {
  return { src: `/pictures/frame/${set.id}.jpg`, alt: computed(() => i18n.t('picture.frame', { name: set.name })) };
}
