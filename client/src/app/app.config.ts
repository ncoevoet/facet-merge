import { HttpInterceptorFn, provideHttpClient, withInterceptors } from '@angular/common/http';
import { ApplicationConfig, inject, provideAppInitializer, provideBrowserGlobalErrorListeners } from '@angular/core';
import { I18n } from './core/i18n';

/** The server takes no request without the header: a page of another site cannot send it. */
export const signRequest: HttpInterceptorFn = (request, next) => {
  const lang = inject(I18n).opened();
  return next(request.clone({ setHeaders: { 'X-Facet-Merge': '1' }, setParams: lang ? { lang } : {} }));
};

export const appConfig: ApplicationConfig = {
  providers: [provideBrowserGlobalErrorListeners(), provideHttpClient(withInterceptors([signRequest])),
    provideAppInitializer(() => inject(I18n).load())],
};
