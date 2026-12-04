import { Link, NavLink } from "react-router-dom";
import { useLocale } from "./i18n/LocaleContext.jsx";
import { withLocale } from "./i18n/paths.js";

/** ``Link`` that prefixes public paths with the active display locale. */
export function LocaleLink({ to, ...props }) {
  const { locale } = useLocale();
  return <Link to={typeof to === "string" ? withLocale(locale, to) : to} {...props} />;
}

/** ``NavLink`` variant of ``LocaleLink`` (unused by admin). */
export function LocaleNavLink({ to, ...props }) {
  const { locale } = useLocale();
  return <NavLink to={typeof to === "string" ? withLocale(locale, to) : to} {...props} />;
}
