import { useEffect } from "react";
import { Navigate, Outlet, Route, Routes, useLocation, useParams } from "react-router-dom";
import { LanguageSwitch } from "./LanguageSwitch.jsx";
import { LocaleLink } from "./LocaleLink.jsx";
import { useLocale, useT } from "./i18n/LocaleContext.jsx";
import {
  isLocale,
  preferredLocalePath,
  stripLocale,
  withLocale,
} from "./i18n/paths.js";
import { AdminCoachingPage } from "./pages/AdminCoaching.jsx";
import { AdminLayout } from "./pages/AdminLayout.jsx";
import { AdminLlmPage } from "./pages/AdminLlm.jsx";
import { AdminPipelinePage } from "./pages/AdminPipeline.jsx";
import { AdminVersionsPage } from "./pages/AdminVersions.jsx";
import { AdminOverviewPage } from "./pages/AdminOverview.jsx";
import { AdminSettingsPage } from "./pages/AdminSettings.jsx";
import { AdminRequestDetailPage } from "./pages/AdminRequestDetail.jsx";
import { AdminRecordingsPage } from "./pages/AdminRecordings.jsx";
import { AdminRequestsPage } from "./pages/AdminRequests.jsx";
import { AdminUserDetailPage } from "./pages/AdminUserDetail.jsx";
import { AdminUsersPage } from "./pages/AdminUsers.jsx";
import { AboutPage } from "./pages/About.jsx";
import { CoachingPage } from "./pages/Coaching.jsx";
import { ContactPage } from "./pages/Contact.jsx";
import { ConfirmNoticesPage } from "./pages/ConfirmNotices.jsx";
import { ForgotPage } from "./pages/Forgot.jsx";
import { LoginPage } from "./pages/Login.jsx";
import { RegisterPage } from "./pages/Register.jsx";
import { ResetPage } from "./pages/Reset.jsx";
import { ReviewPage } from "./pages/Review.jsx";
import { SubmitPage } from "./pages/Submit.jsx";
import { VerifyPage } from "./pages/Verify.jsx";

export function App() {
  return (
    <>
      <LanguageSwitch />
      <AppRoutes />
      <SiteFooter />
    </>
  );
}

function SiteFooter() {
  const t = useT();
  return (
    <footer className="site-footer">
      <nav>
        <LocaleLink to="/about">{t("nav.about")}</LocaleLink>
        <LocaleLink to="/contact">{t("nav.contact")}</LocaleLink>
      </nav>
      <p>{t("legal.trademark")}</p>
    </footer>
  );
}

function AppRoutes() {
  return (
    <Routes>
      <Route path="/admin" element={<AdminLayout />}>
        <Route index element={<AdminOverviewPage />} />
        <Route path="price" element={<Navigate to="/admin/settings" replace />} />
        <Route path="settings" element={<AdminSettingsPage />} />
        <Route path="pipeline" element={<AdminPipelinePage />} />
        <Route path="coaching" element={<AdminCoachingPage />} />
        <Route path="versions" element={<AdminVersionsPage />} />
        <Route path="llm" element={<AdminLlmPage />} />
        <Route path="product" element={<Navigate to="/admin" replace />} />
        <Route path="failures" element={<Navigate to="/admin/pipeline" replace />} />
        <Route path="recordings" element={<AdminRecordingsPage />} />
        <Route path="requests" element={<AdminRequestsPage />} />
        <Route path="requests/:id" element={<AdminRequestDetailPage />} />
        <Route path="users" element={<AdminUsersPage />} />
        <Route path="users/:id" element={<AdminUserDetailPage />} />
      </Route>
      <Route path="/" element={<RootRedirect />} />
      <Route path="/:locale" element={<LocaleGate />}>
        <Route index element={<SubmitPage />} />
        <Route path="about" element={<AboutPage />} />
        <Route path="contact" element={<ContactPage />} />
        <Route path="register" element={<RegisterPage />} />
        <Route path="login" element={<LoginPage />} />
        <Route path="forgot" element={<ForgotPage />} />
        <Route path="reset/:token" element={<ResetPage />} />
        <Route path="verify/:token" element={<VerifyPage />} />
        <Route path="confirm-notices/:token" element={<ConfirmNoticesPage />} />
        <Route path="coaching" element={<CoachingPage />} />
        <Route path="coaching/:id" element={<ReviewPage />} />
        <Route path="review/:token" element={<ReviewPage />} />
      </Route>
      <Route path="*" element={<LegacyPublicRedirect />} />
    </Routes>
  );
}

function RootRedirect() {
  return <Navigate to={preferredLocalePath()} replace />;
}

function LocaleGate() {
  const { locale: param } = useParams();
  const location = useLocation();
  const { locale, setLocale } = useLocale();

  useEffect(() => {
    if (isLocale(param) && param !== locale) {
      setLocale(param);
    }
  }, [param, locale, setLocale]);

  if (!isLocale(param)) {
    // Unprefixed public URL captured as /:locale (e.g. /review/:token, /about).
    const target = `${withLocale(locale, location.pathname)}${location.search}${location.hash}`;
    return <Navigate to={target} replace />;
  }
  return <Outlet />;
}

/** Fallback for paths that matched neither admin nor /:locale. */
function LegacyPublicRedirect() {
  const location = useLocation();
  const { locale } = useLocale();
  const target = `${withLocale(locale, stripLocale(location.pathname))}${location.search}${location.hash}`;
  return <Navigate to={target} replace />;
}
