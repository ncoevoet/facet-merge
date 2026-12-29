import { afterEveryRender, Directive, ElementRef, inject } from '@angular/core';

/** When the focused button in here is replaced, as Merge is by Stop, the one that took its place gets the focus. */
@Directive({ selector: '[appKeepFocus]', host: { '(focusin)': 'enter($event)', '(focusout)': 'leave()' } })
export class KeepFocusDirective {
  private readonly host = inject<ElementRef<HTMLElement>>(ElementRef).nativeElement;
  private focused: HTMLElement | null = null;

  constructor() {
    afterEveryRender(() => {
      if (!this.focused || this.focused.isConnected) return;
      this.focused = null;
      if (document.activeElement === document.body) this.host.querySelector('button')?.focus();
    });
  }

  protected enter(event: FocusEvent): void {
    this.focused = event.target as HTMLElement;
  }

  protected leave(): void {
    const left = this.focused;
    queueMicrotask(() => { // a removed button is out of the page by then; one that is still there was left by the user
      if (left?.isConnected && this.focused === left) this.focused = null;
    });
  }
}
