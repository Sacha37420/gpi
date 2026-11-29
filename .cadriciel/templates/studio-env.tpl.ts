export const environment = {
  production: false,
  name: '{{{name}}}',
  version: '{{{version}}}',
  settings: {{{ settings }}},
clientId: '{{{clientId}}}',
  orionUrl: '{{{url.orion}}}/realms/{{{realm}}}',
    redirectUri: '{{{url.app}}}/login',
      allowedUrls: ['{{{url.api}}}/api/', '{{{url.api}}}/api-open/'],
        serverApiUrl: '{{{url.api}}}/api',
          deconnexionUri: '{{{url.app}}}/deconnexion',
};
