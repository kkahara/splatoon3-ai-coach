import { useState } from "react";
import { useNavigate } from "react-router-dom";
import { LocaleLink as Link } from "../LocaleLink.jsx";
import { useLocale } from "../i18n/LocaleContext.jsx";
import { withLocale } from "../i18n/paths.js";
import { AccountBar } from "../AccountBar.jsx";
import { rememberRegisteredAccountLogin } from "../accountStorage.js";
import { loginAccount } from "../api.js";
import { useT } from "../i18n/LocaleContext.jsx";

export function LoginPage() {
  const navigate = useNavigate();
  const { locale } = useLocale();
  const t = useT();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function onSubmit(event) {
    event.preventDefault();
    setError("");
    setBusy(true);
    try {
      await loginAccount({ email, password });
      rememberRegisteredAccountLogin();
      navigate(withLocale(locale, "/"));
    } catch (exc) {
      setError(exc.message);
      setBusy(false);
    }
  }

  return (
    <main className="sheet">
      <AccountBar account={null} />
      <h1>{t("login.title")}</h1>
      <form onSubmit={onSubmit}>
        <label>
          {t("common.email")}
          <input
            type="email"
            value={email}
            onChange={(event) => setEmail(event.target.value)}
            required
          />
        </label>
        <label>
          {t("common.password")}
          <input
            type="password"
            value={password}
            onChange={(event) => setPassword(event.target.value)}
            required
          />
        </label>
        {error ? <p className="error">{error}</p> : null}
        <button type="submit" disabled={busy}>
          {busy ? t("login.logging_in") : t("common.log_in")}
        </button>
      </form>
      <p className="again">
        <Link to="/forgot">{t("login.reset")}</Link>
        {" · "}
        <Link to="/register">{t("login.create")}</Link>
      </p>
      <p className="login-history-note">{t("login.history_note")}</p>
    </main>
  );
}
