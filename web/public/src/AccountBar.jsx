import { useLocation, useNavigate } from "react-router-dom";
import { logoutAccount } from "./api.js";
import { LocaleLink } from "./LocaleLink.jsx";
import { useLocale, useT } from "./i18n/LocaleContext.jsx";
import { stripLocale, withLocale } from "./i18n/paths.js";

export function AccountBar({ account, onChange }) {
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const { locale } = useLocale();
  const t = useT();
  const bare = stripLocale(pathname);

  async function logout() {
    await logoutAccount();
    if (onChange) {
      onChange(null);
    }
    navigate(withLocale(locale, "/"));
  }

  return (
    <header className="top">
      <nav>
        {bare === "/" ? null : (
          <LocaleLink to="/">{t("coaching.submit_video")}</LocaleLink>
        )}
        <LocaleLink to="/about">{t("nav.about")}</LocaleLink>
        {account ? (
          <>
            <LocaleLink to="/coaching">{t("account.past_coaching")}</LocaleLink>
            <LocaleLink to="/contact">{t("nav.contact")}</LocaleLink>
            {account.role === "admin" ? (
              <LocaleLink to="/admin" className="nav-quiet">Admin</LocaleLink>
            ) : null}
            <button type="button" className="linkish" onClick={logout}>
              {t("account.log_out")}
            </button>
          </>
        ) : (
          <LocaleLink to="/login">{t("common.log_in")}</LocaleLink>
        )}
      </nav>
    </header>
  );
}
