export interface Size {
  readonly width: number;
  readonly height: number;
}

/** A place on the screen, measured from the middle of the viewer. */
export interface Point {
  readonly x: number;
  readonly y: number;
}

/** How a picture is shown: `scale` 1 shows all of it, and its middle is drawn at `x`, `y`. */
export interface View extends Point {
  readonly scale: number;
}

export const WHOLE: View = { scale: 1, x: 0, y: 0 };
const LEAST_MAXIMUM = 5;
const MOST_ENLARGED = 4; // screen pixels for each pixel of the picture

function clamp(value: number, limit: number): number {
  return Math.max(-limit, Math.min(limit, value));
}

/** Screen pixels for each pixel of the picture when all of it is shown; 0 while a size is not known. */
export function fitFactor(picture: Size, box: Size): number {
  if (!picture.width || !picture.height) return 0;
  return Math.min(box.width / picture.width, box.height / picture.height);
}

/** The scale that gives each pixel of the picture one pixel of the screen, or enlarges a small picture twice. */
export function detailScale(picture: Size, box: Size, density: number): number {
  const fit = fitFactor(picture, box);
  const full = fit ? 1 / (fit * density) : 0;
  return full > 1.2 ? full : 2;
}

export function maximumScale(picture: Size, box: Size, density: number): number {
  return Math.max(LEAST_MAXIMUM, MOST_ENLARGED * detailScale(picture, box, density));
}

/** Show the picture at another place, but never leave an empty edge that the picture could fill. */
export function moveTo(view: View, picture: Size, box: Size): View {
  const fit = fitFactor(picture, box);
  const spare = (length: number, room: number) => Math.max(0, (length * fit * view.scale - room) / 2);
  return { scale: view.scale, x: clamp(view.x, spare(picture.width, box.width)),
    y: clamp(view.y, spare(picture.height, box.height)) };
}

/** Change the scale, and keep what is drawn at `at` where it is. */
export function zoomTo(view: View, scale: number, at: Point, picture: Size, box: Size, density: number): View {
  const next = Math.max(1, Math.min(maximumScale(picture, box, density), scale));
  const grown = next / view.scale;
  return moveTo({ scale: next, x: at.x - (at.x - view.x) * grown, y: at.y - (at.y - view.y) * grown }, picture, box);
}

/** How much a turn of the wheel, or two fingers on a touchpad, changes the scale. */
export function wheelFactor(event: Pick<WheelEvent, 'deltaY' | 'deltaMode' | 'ctrlKey'>): number {
  const pixels = clamp(event.deltaMode === 1 ? event.deltaY * 33 : event.deltaY, 300); // 1: the wheel counts lines
  return Math.exp(-pixels * (event.ctrlKey ? 0.01 : 0.002)); // a pinch on a touchpad comes as small steps with Ctrl
}
