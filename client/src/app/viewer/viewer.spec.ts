import { signal } from '@angular/core';
import { ComponentFixture, TestBed } from '@angular/core/testing';
import { MAT_DIALOG_DATA } from '@angular/material/dialog';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Viewer } from './viewer';

describe('Viewer', () => {
  let viewer: ComponentFixture<Viewer>;
  let stage: HTMLElement;

  beforeEach(async () => {
    vi.stubGlobal('ResizeObserver', class {
      constructor(private readonly tell: (entries: unknown[]) => void) {}
      observe(): void { this.tell([{ contentRect: { width: 1000, height: 800 } }]); }
      disconnect(): void { /* nothing to give back */ }
    });
    TestBed.configureTestingModule({
      providers: [{ provide: MAT_DIALOG_DATA, useValue: { src: 'small.jpg', large: 'large.jpg', alt: signal('A panorama') } }],
    });
    viewer = TestBed.createComponent(Viewer);
    await viewer.whenStable();
    stage = viewer.nativeElement.querySelector('[data-stage]');
    stage.getBoundingClientRect = () => ({ left: 0, top: 0, width: 1000, height: 800 }) as DOMRect;
    stage.setPointerCapture = () => undefined;
    await loaded(0, 2400, 600);
  });

  afterEach(() => vi.unstubAllGlobals());

  const images = () => [...stage.querySelectorAll('img')];
  const percent = () => viewer.nativeElement.querySelector('[aria-live]').textContent.trim();
  const drawn = () => (stage.firstElementChild as HTMLElement).style.transform;

  async function loaded(index: number, naturalWidth: number, naturalHeight: number): Promise<void> {
    const image = images()[index];
    if (!image) throw new Error('No image');
    Object.defineProperties(image, { naturalWidth: { value: naturalWidth }, naturalHeight: { value: naturalHeight } });
    await send(image, new Event('load'));
  }

  async function send(target: EventTarget, event: Event): Promise<void> {
    target.dispatchEvent(event);
    await viewer.whenStable();
  }

  const pointer = (type: string, pointerId: number, clientX: number, clientY = 400) =>
    send(stage, Object.assign(new MouseEvent(type, { clientX, clientY, bubbles: true }), { pointerId }));
  const key = (name: string) => send(stage, new KeyboardEvent('keydown', { key: name, bubbles: true }));

  it('counts in pixels of the large picture as soon as that is there', async () => {
    expect(percent()).toBe('42%');
    await loaded(1, 8000, 2000);
    expect(percent()).toBe('13%');
    expect(viewer.nativeElement.querySelector('mat-progress-bar')).toBeNull();
  });

  it('keeps the small picture when there is no large one', async () => {
    await send(images()[1] as HTMLImageElement, new Event('error'));
    expect(images().map((image) => image.getAttribute('src'))).toEqual(['small.jpg']);
    expect(viewer.nativeElement.querySelector('mat-progress-bar')).toBeNull();
  });

  it('zooms with the wheel, and does not scroll the page', async () => {
    const event = new WheelEvent('wheel', { deltaY: -200, clientX: 500, clientY: 400, cancelable: true });
    await send(stage, event);
    expect(event.defaultPrevented).toBe(true);
    expect(drawn()).toBe(`translate(0px, 0px) scale(${Math.exp(0.4)})`);
  });

  it('moves the picture with the pointer, and only while it is pressed', async () => {
    await key('1');
    await pointer('pointermove', 1, 700);
    expect(drawn()).toBe('translate(0px, 0px) scale(2.4)');
    await pointer('pointerdown', 1, 500);
    await pointer('pointermove', 1, 600);
    await pointer('pointerup', 1, 600);
    await pointer('pointermove', 1, 900);
    expect(drawn()).toBe('translate(100px, 0px) scale(2.4)');
  });

  it('zooms with two fingers', async () => {
    await pointer('pointerdown', 1, 400);
    await pointer('pointerdown', 2, 600);
    await pointer('pointermove', 2, 800);
    expect(drawn()).toContain('scale(2)');
  });

  it('goes to each pixel and back with a double-click', async () => {
    const twice = () => send(stage, new MouseEvent('dblclick', { clientX: 500, clientY: 400 }));
    await twice();
    expect(percent()).toBe('100%');
    await twice();
    expect(drawn()).toBe('translate(0px, 0px) scale(1)');
  });

  it('works from the keyboard', async () => {
    await key('1');
    expect(percent()).toBe('100%');
    await key('ArrowRight');
    expect(drawn()).toBe('translate(-80px, 0px) scale(2.4)');
    await key('-');
    expect(percent()).toBe('71%');
    await key('0');
    expect(drawn()).toBe('translate(0px, 0px) scale(1)');
  });
});
