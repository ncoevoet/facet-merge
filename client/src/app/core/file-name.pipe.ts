import { Pipe, PipeTransform } from '@angular/core';

/** The last part of a path of Linux, macOS or Windows. */
export function fileName(path: string): string {
  return path.slice(Math.max(path.lastIndexOf('/'), path.lastIndexOf('\\')) + 1);
}

@Pipe({ name: 'fileName' })
export class FileNamePipe implements PipeTransform {
  readonly transform = fileName;
}
