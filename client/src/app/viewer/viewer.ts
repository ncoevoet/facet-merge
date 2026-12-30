import { afterNextRender, ChangeDetectionStrategy, Component, computed, DestroyRef, ElementRef, inject, Signal, signal,
  viewChild } from '@angular/core';
import { MAT_DIALOG_DATA, MatDialog, MatDialogClose } from '@angular/material/dialog';
import { MatProgressBar } from '@angular/material/progress-bar';
import { TranslatePipe } from '../core/i18n';
import { IconButton } from '../shared/icon-button';
import { detailScale, fitFactor, moveTo, Point, Size, View, wheelFactor, WHOLE, zoomTo } from './zoom';

export interface Picture {
  readonly src: string;
  readonly alt: Signal<string>; // in the language of the page, also when that changes
  /** The same picture with more pixels, for a closer look. */
  readonly large?: string;
}

const KEY_STEP = 80;
const ZOOM_STEP = 1.4;
const MIDDLE: Point = { x: 0, y: 0 };
const NAME_ID = 'picture-name';

export function openViewer(dialog: MatDialog, picture: Picture): void {
  dialog.open(Viewer, { data: picture, ariaLabelledBy: NAME_ID, width: '100vw', height: '100dvh', maxWidth: '100vw',
    maxHeight: '100dvh', autoFocus: '[data-stage]' });
}

/** A picture over the whole window. The wheel or two fingers zoom, dragging moves, a double-click shows each pixel. */
@Component({
  selector: 'app-viewer',
  imports: [IconButton, MatDialogClose, MatProgressBar, TranslatePipe],
  changeDetection: ChangeDetectionStrategy.OnPush,
  host: { class: 'relative block h-full overflow-hidden bg-black', '(keydown)': 'useKey($event)' },
  template: `
    <div #stage data-stage tabindex="0" role="group" class="absolute inset-0 touch-none select-none overflow-hidden -outline-offset-2!"
      [attr.aria-label]="'viewer.help' | translate"
      [class.cursor-zoom-in]="view().scale === 1" [class.cursor-grab]="view().scale > 1 && !dragging()"
      [class.cursor-grabbing]="view().scale > 1 && dragging()"
      (wheel)="turnWheel($event)" (dblclick)="toggleDetail($event)" (pointerdown)="press($event)" (pointermove)="drag($event)"
      (pointerup)="release($event)" (pointercancel)="release($event)">
      <div class="absolute inset-0" [style.transform]="transform()">
        <img #small [src]="picture.src" [alt]="picture.alt()" draggable="false" class="absolute size-full object-contain"
          (load)="measure(small)" />
        @if (picture.large && large() !== 'missing') {
          <img #full [src]="picture.large" alt="" draggable="false" decoding="async" class="absolute size-full object-contain"
            (load)="large.set('shown'); measure(full)" (error)="large.set('missing')" />
        }
      </div>
    </div>
    @if (picture.large && large() === 'loading') {
      <mat-progress-bar class="absolute! inset-x-0 top-0" mode="indeterminate" [attr.aria-label]="'viewer.loading' | translate" />
    }
    <div class="pointer-events-none absolute inset-x-0 top-0 flex items-start gap-2 bg-linear-to-b from-black/80 to-transparent p-2 pb-6">
      <p [id]="nameId" class="min-w-0 flex-1 px-2 py-2 wrap-anywhere max-sm:text-sm">{{ picture.alt() }}</p>
      <div class="pointer-events-auto flex shrink-0 items-center rounded bg-black/60">
        <app-icon-button class="max-sm:hidden" icon="zoom_out" [tip]="'viewer.zoom_out' | translate" (click)="zoom(1 / step)" />
        <span class="w-12 text-center tabular-nums max-sm:hidden" aria-live="polite">{{ 'viewer.percent' | translate: { percent: percent() } }}</span>
        <app-icon-button class="max-sm:hidden" icon="zoom_in" [tip]="'viewer.zoom_in' | translate" (click)="zoom(step)" />
        <app-icon-button icon="fit_screen" [tip]="'viewer.whole' | translate" (click)="view.set(whole)" />
        <app-icon-button matDialogClose icon="close" [tip]="'viewer.close' | translate" />
      </div>
    </div>
  `,
})
export class Viewer {
  protected readonly picture = inject<Picture>(MAT_DIALOG_DATA);
  protected readonly nameId = NAME_ID;
  protected readonly step = ZOOM_STEP;
  protected readonly whole = WHOLE;
  protected readonly view = signal<View>(WHOLE);
  protected readonly dragging = signal(false);
  protected readonly large = signal<'loading' | 'shown' | 'missing'>('loading');
  protected readonly transform = computed(() => {
    const { x, y, scale } = this.view();
    return `translate(${x}px, ${y}px) scale(${scale})`;
  });
  protected readonly percent = computed(() =>
    Math.round(100 * this.view().scale * fitFactor(this.pixels(), this.box()) * devicePixelRatio));

  private readonly stage = viewChild.required<ElementRef<HTMLElement>>('stage');
  private readonly box = signal<Size>({ width: 0, height: 0 });
  private readonly pointers = new Map<number, Point>();
  private readonly pixels = signal<Size>({ width: 0, height: 0 });

  constructor() {
    const watcher = new ResizeObserver(([entry]) => {
      if (!entry) return;
      this.box.set({ width: entry.contentRect.width, height: entry.contentRect.height });
      this.view.update((view) => moveTo(view, this.pixels(), this.box()));
    });
    afterNextRender(() => watcher.observe(this.stage().nativeElement));
    inject(DestroyRef).onDestroy(() => watcher.disconnect());
  }

  protected measure({ naturalWidth: width, naturalHeight: height }: HTMLImageElement): void {
    this.pixels.update((pixels) => width > pixels.width ? { width, height } : pixels);
  }

  protected zoom(factor: number, at = MIDDLE): void {
    this.view.update((view) => zoomTo(view, view.scale * factor, at, this.pixels(), this.box(), devicePixelRatio));
  }

  protected turnWheel(event: WheelEvent): void {
    event.preventDefault();
    this.zoom(wheelFactor(event), this.place(event));
  }

  protected toggleDetail(event: MouseEvent): void {
    if (this.view().scale > 1) this.view.set(WHOLE);
    else this.showDetail(this.place(event));
  }

  protected press(event: PointerEvent): void {
    if (event.button) return;
    this.stage().nativeElement.setPointerCapture(event.pointerId);
    this.pointers.set(event.pointerId, this.place(event));
    this.dragging.set(true);
  }

  protected drag(event: PointerEvent): void {
    const before = this.pointers.get(event.pointerId);
    if (!before) return;
    const now = this.place(event);
    this.pointers.set(event.pointerId, now);
    const other = [...this.pointers].find(([id]) => id !== event.pointerId)?.[1];
    if (!other) {
      this.move(now.x - before.x, now.y - before.y);
      return;
    }
    const distance = (point: Point) => Math.hypot(point.x - other.x, point.y - other.y);
    this.move((now.x - before.x) / 2, (now.y - before.y) / 2); // the middle of two fingers moves half as far as one
    if (distance(before)) this.zoom(distance(now) / distance(before), { x: (now.x + other.x) / 2, y: (now.y + other.y) / 2 });
  }

  protected release(event: PointerEvent): void {
    this.pointers.delete(event.pointerId);
    this.dragging.set(this.pointers.size > 0);
  }

  protected useKey(event: KeyboardEvent): void {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const action = this.keys[event.key];
    if (!action) return;
    event.preventDefault();
    action();
  }

  private readonly keys: Record<string, () => void> = {
    '+': () => this.zoom(ZOOM_STEP),
    '=': () => this.zoom(ZOOM_STEP),
    '-': () => this.zoom(1 / ZOOM_STEP),
    '0': () => this.view.set(WHOLE),
    '1': () => this.showDetail(MIDDLE),
    ArrowLeft: () => this.move(KEY_STEP, 0),
    ArrowRight: () => this.move(-KEY_STEP, 0),
    ArrowUp: () => this.move(0, KEY_STEP),
    ArrowDown: () => this.move(0, -KEY_STEP),
  };

  private showDetail(at: Point): void {
    this.zoom(detailScale(this.pixels(), this.box(), devicePixelRatio) / this.view().scale, at);
  }

  private move(x: number, y: number): void {
    this.view.update((view) => moveTo({ scale: view.scale, x: view.x + x, y: view.y + y }, this.pixels(), this.box()));
  }

  private place(event: MouseEvent): Point {
    const box = this.stage().nativeElement.getBoundingClientRect();
    return { x: event.clientX - box.left - box.width / 2, y: event.clientY - box.top - box.height / 2 };
  }
}
