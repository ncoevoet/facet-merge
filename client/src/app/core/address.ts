/** What Facet's "Open in…" adds to the address of this page. */
type FromFacet = 'path' | 'lang';

export function inAddress(name: FromFacet): string {
  return new URLSearchParams(location.search).get(name) ?? '';
}

/** Take it out of the address, so that loading the page again does not bring it back. */
export function dropFromAddress(name: FromFacet): void {
  const address = new URL(location.href);
  address.searchParams.delete(name);
  history.replaceState(history.state, '', address);
}
