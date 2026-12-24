import { useEffect, useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";
import {
  hasSeenRegisteredAccountLogin,
  rememberRegisteredAccountLogin,
} from "./accountStorage.js";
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
  const [menuOpen, setMenuOpen] = useState(false);
  const [accountLoginSeen, setAccountLoginSeen] = useState(hasSeenRegisteredAccountLogin);

  useEffect(() => {
    if (account) {
      rememberRegisteredAccountLogin();
      setAccountLoginSeen(true);
    }
  }, [account]);

  async function logout() {
    await logoutAccount();
    if (onChange) {
      onChange(null);
    }
    navigate(withLocale(locale, "/"));
  }

  return (
    <header className="top">
      <button
        type="button"
        className="nav-toggle"
        aria-expanded={menuOpen}
        aria-controls="account-navigation"
        onClick={() => setMenuOpen((open) => !open)}
      >
        <span aria-hidden="true">☰</span> {t("nav.menu")}
      </button>
      <nav id="account-navigation" className={menuOpen ? "is-open" : ""}>
        {bare === "/" ? null : (
          <LocaleLink to="/">{t("coaching.submit_video")}</LocaleLink>
        )}
        {account ? (
          <>
            <LocaleLink to="/coaching">{t("account.past_coaching")}</LocaleLink>
            {account.role === "admin" ? (
              <LocaleLink to="/admin" className="nav-quiet">Admin</LocaleLink>
            ) : null}
            <button type="button" className="linkish" onClick={logout}>
              {t("account.log_out")}
            </button>
          </>
        ) : (
          <>
            <LocaleLink to="/login">{t("common.log_in")}</LocaleLink>
            {!accountLoginSeen ? (
              <LocaleLink to="/register">{t("common.register")}</LocaleLink>
            ) : null}
          </>
        )}
      </nav>
    </header>
  );
}
