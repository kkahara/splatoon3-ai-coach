/** Locale-prefixed public paths. Admin stays unprefixed. */

import { DEFAULT_LOCALE, LOCALES, normalizeLocale } from "./translate.js";

const LOCALE_RE = new RegExp(`^/(${LOCALES.join("|")})(?=/|$)`);

/** True when ``value`` is a supported public display locale. */
export function isLocale(value) {
  return LOCALES.includes(value);
}

/**
 * Prefix a site path with ``locale``. Absolute admin paths and external URLs
 * are returned unchanged. ``path`` may be ``/review/…`` from the API.
 */
export function withLocale(locale, path = "/") {
  if (typeof path !== "string" || !path) {
    return `/${normalizeLocale(locale)}`;
  }
  if (/^https?:\/\//i.test(path) || path.startsWith("/admin")) {
    return path;
  }
  const clean = path.startsWith("/") ? path : `/${path}`;
  const stripped = stripLocale(clean);
  const code = normalizeLocale(locale);
  return stripped === "/" ? `/${code}` : `/${code}${stripped}`;
}

/** Remove a leading ``/en|/es|/fr|/ja`` segment when present. */
export function stripLocale(pathname) {
  if (typeof pathname !== "string" || !pathname) {
    return "/";
  }
  const match = pathname.match(LOCALE_RE);
  if (!match) {
    return pathname.startsWith("/") ? pathname : `/${pathname}`;
  }
  const rest = pathname.slice(match[0].length);
  return rest || "/";
}

/** Locale code from a pathname, or ``null`` when unprefixed / unknown. */
export function localeFromPath(pathname) {
  const match = String(pathname || "").match(LOCALE_RE);
  return match ? match[1] : null;
}

/** Redirect target for a bare ``/`` using stored preference or browser language. */
export function preferredLocalePath(storageKey = "s3-locale") {
  try {
    const saved = window.localStorage.getItem(storageKey);
    if (saved && isLocale(saved)) {
      return `/${saved}`;
    }
  } catch {
    // fall through
  }
  const tag = String(navigator.language || "").toLowerCase();
  if (tag.startsWith("ja")) return "/ja";
  if (tag.startsWith("fr")) return "/fr";
  if (tag.startsWith("es")) return "/es";
  return `/${DEFAULT_LOCALE}`;
}
