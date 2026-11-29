import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { LocaleLink as Link } from "../LocaleLink.jsx";
import { useLocale } from "../i18n/LocaleContext.jsx";
import { withLocale } from "../i18n/paths.js";
import { AccountBar } from "../AccountBar.jsx";
import { verifyAccount } from "../api.js";
import { useT } from "../i18n/LocaleContext.jsx";

export function VerifyPage() {
  const { token } = useParams();
  const navigate = useNavigate();
  const { locale } = useLocale();
  const t = useT();
  const [error, setError] = useState("");

  useEffect(() => {
    let stopped = false;
    verifyAccount(token)
      .then(() => {
        if (!stopped) {
          navigate(withLocale(locale, "/"));
        }
      })
      .catch((exc) => {
        if (!stopped) {
          setError(exc.message);
        }
      });
    return () => {
      stopped = true;
    };
  }, [token, navigate]);

  return (
    <main className="sheet">
      <AccountBar account={null} />
      <h1>{t("verify.title")}</h1>
      {error ? <p className="error">{error}</p> : <p>{t("verify.confirming")}</p>}
      {error ? (
        <p className="again">
          <Link to="/login">{t("common.log_in")}</Link>
        </p>
      ) : null}
    </main>
  );
}
