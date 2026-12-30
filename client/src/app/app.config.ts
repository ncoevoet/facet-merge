import { HttpInterceptorFn, provideHttpClient, withInterceptors } from '@angular/common/http';
import { ApplicationConfig, inject, provideAppInitializer, provideBrowserGlobalErrorListeners } from '@angular/core';
import { I18n } from './core/i18n';

/** The server takes no request without it: a page of another site cannot send this header. */
export const signRequest: HttpInterceptorFn = (request, next) =>
  next(request.clone({ setHeaders: { 'X-Facet-Merge': '1' } }));

export const appConfig: ApplicationConfig = {
  providers: [provideBrowserGlobalErrorListeners(), provideHttpClient(withInterceptors([signRequest])),
    provideAppInitializer(() => inject(I18n).load())],
};
