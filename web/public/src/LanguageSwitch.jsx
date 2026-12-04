import { useLocation, useNavigate } from "react-router-dom";
import { useLocale, useT } from "./i18n/LocaleContext.jsx";
import { stripLocale, withLocale } from "./i18n/paths.js";

const CHOICES = [
  ["en", "English"],
  ["es", "Español"],
  ["fr", "Français"],
  ["ja", "日本語"],
];

export function LanguageSwitch() {
  const { locale, setLocale } = useLocale();
  const t = useT();
  const location = useLocation();
  const navigate = useNavigate();

  return (
    <nav className="lang-switch" aria-label={t("nav.site_language")} title={t("nav.site_language")}>
      {CHOICES.map(([value, label], index) => (
        <span key={value}>
          {index > 0 ? <span className="lang-sep"> | </span> : null}
          <button
            type="button"
            className={value === locale ? "linkish lang-current" : "linkish"}
            aria-pressed={value === locale}
            lang={value}
            onClick={() => {
              setLocale(value);
              const rest = stripLocale(location.pathname);
              navigate(`${withLocale(value, rest)}${location.search}${location.hash}`);
            }}
          >
            {label}
          </button>
        </span>
      ))}
    </nav>
  );
}
