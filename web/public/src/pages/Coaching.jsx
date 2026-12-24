import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { LocaleLink } from "../LocaleLink.jsx";
import { AccountBar } from "../AccountBar.jsx";
import { loadAccount, loadHistory, saveNoticePreference } from "../api.js";
import { useLocale, useT } from "../i18n/LocaleContext.jsx";
import { historyCard } from "./historyCard.js";
import { stageThumbnail } from "../stageThumbnails.js";

export function CoachingPage() {
  const t = useT();
  const { locale } = useLocale();
  const [account, setAccount] = useState(null);
  const [items, setItems] = useState(null);
  const [error, setError] = useState("");
  const [needsLogin, setNeedsLogin] = useState(false);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("all");
  const [status, setStatus] = useState("all");
  const [period, setPeriod] = useState("all");
  const [sort, setSort] = useState("newest");

  useEffect(() => {
    let stopped = false;
    loadAccount()
      .then(async (next) => {
        if (stopped) {
          return;
        }
        setAccount(next);
        if (!next) {
          setNeedsLogin(true);
          setItems([]);
          return;
        }
        const history = await loadHistory();
        if (!stopped) {
          setItems(history);
        }
      })
      .catch((exc) => {
        if (!stopped) {
          setError(exc.message);
          setItems([]);
        }
      });
    return () => {
      stopped = true;
    };
  }, []);

  const message = needsLogin ? t("coaching.login_needed") : error;

  const modes = useMemo(() => {
    const ids = [...new Set((items || []).map((item) => item.battle_mode_id).filter(Boolean))];
    return ids.map((id) => {
      const key = `match.mode.${id}`;
      const translated = t(key);
      return { id, label: translated === key ? id : translated };
    });
  }, [items, t]);
  const completedCount = (items || []).filter((item) => item.status === "complete").length;
  const activeCount = (items || []).filter((item) =>
    ["recording", "awaiting_recording", "awaiting_analysis", "analyzing"].includes(item.status),
  ).length;
  const coachedCount = completedCount + activeCount;
  const visibleItems = useMemo(() => {
    const cutoff = period === "all" ? null : Date.now() - Number(period) * 86400000;
    const needle = query.trim().toLocaleLowerCase(locale);
    return (items || [])
      .filter((item) => mode === "all" || item.battle_mode_id === mode)
      .filter((item) => status === "all" || item.display_status === status)
      .filter((item) => !cutoff || new Date(item.created_at).getTime() >= cutoff)
      .filter((item) => {
        if (!needle) return true;
        const card = historyCard(item, t, locale);
        return `${card.title} ${card.meta} ${card.status}`.toLocaleLowerCase(locale).includes(needle);
      })
      .sort((a, b) => {
        const difference = new Date(a.created_at).getTime() - new Date(b.created_at).getTime();
        return sort === "newest" ? -difference : difference;
      });
  }, [items, mode, status, period, query, sort, locale, t]);

  async function onPreference(enabled) {
    setError("");
    try {
      const saved = await saveNoticePreference(enabled);
      setAccount((current) =>
        current ? { ...current, notify_by_email: saved.notify_by_email } : current,
      );
    } catch (exc) {
      setError(exc.message);
    }
  }

  return (
    <main className="sheet coaching-dashboard">
      <AccountBar account={account} onChange={setAccount} />
      <div className="dashboard-heading">
        <div>
          <p className="eyebrow">{t("coaching.eyebrow")}</p>
          <h1>{t("coaching.title")}</h1>
          <p className="dashboard-lede">{t("coaching.subtitle")}</p>
        </div>
        <LocaleLink className="dashboard-cta" to="/">{t("coaching.submit_video")}</LocaleLink>
      </div>
      {items?.length ? (
        <section className="dashboard-stats" aria-label={t("coaching.overview_label")}>
          <div><strong>{coachedCount}</strong><span>{t("coaching.stat.matches")}</span></div>
          <div><strong>{completedCount}</strong><span>{t("coaching.stat.completed")}</span></div>
          <div><strong>{activeCount}</strong><span>{t("coaching.stat.active")}</span></div>
        </section>
      ) : null}
      {account ? (
        <label className="check">
          <input
            type="checkbox"
            checked={Boolean(account.notify_by_email)}
            onChange={(event) => onPreference(event.target.checked)}
          />
          {t("coaching.notice_default")}
        </label>
      ) : null}
      {message ? <p className="error">{message}</p> : null}
      {items === null ? (
        <div className="history-skeletons" role="status" aria-label={t("coaching.loading")}>
          <i /><i /><i />
        </div>
      ) : null}
      {items?.length === 0 && !message ? <p>{t("coaching.empty")}</p> : null}
      {items?.length ? (
        <section className="history-browser" aria-label={t("coaching.filters_label")}>
          <div className="history-tools">
            <label className="history-search">
              <span>{t("coaching.search")}</span>
              <input
                type="search"
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("coaching.search_placeholder")}
              />
            </label>
            <label>
              <span>{t("coaching.filter.mode")}</span>
              <select value={mode} onChange={(event) => setMode(event.target.value)}>
                <option value="all">{t("coaching.filter.all")}</option>
                {modes.map((entry) => <option key={entry.id} value={entry.id}>{entry.label}</option>)}
              </select>
            </label>
            <label>
              <span>{t("coaching.filter.status")}</span>
              <select value={status} onChange={(event) => setStatus(event.target.value)}>
                <option value="all">{t("coaching.filter.all")}</option>
                {[...new Set(items.map((item) => item.display_status).filter(Boolean))].map((value) => (
                  <option key={value} value={value}>{t(`coaching.status.${value}`)}</option>
                ))}
              </select>
            </label>
            <label>
              <span>{t("coaching.filter.date")}</span>
              <select value={period} onChange={(event) => setPeriod(event.target.value)}>
                <option value="all">{t("coaching.filter.any_date")}</option>
                {[7, 30, 90].map((days) => (
                  <option key={days} value={days}>{t("coaching.filter.days", { count: days })}</option>
                ))}
              </select>
            </label>
            <label>
              <span>{t("coaching.filter.sort")}</span>
              <select value={sort} onChange={(event) => setSort(event.target.value)}>
                <option value="newest">{t("coaching.filter.newest")}</option>
                <option value="oldest">{t("coaching.filter.oldest")}</option>
              </select>
            </label>
          </div>
          {visibleItems.length === 0 ? <p className="empty-filter">{t("coaching.no_matches")}</p> : null}
        </section>
      ) : null}
      <ul className="history">
        {visibleItems.map((item) => {
          const card = historyCard(item, t, locale);
          const thumbnail = stageThumbnail(item.stage_id);
          return (
            <li key={item.id}>
              <Link to={card.href}>
                <span className={`history-card-layout ${thumbnail ? "" : "no-thumbnail"}`}>
                  {thumbnail ? (
                    <img className="history-stage-thumbnail" src={thumbnail} alt="" loading="lazy" decoding="async" />
                  ) : null}
                  <span className="history-card-copy">
                    <span className="history-row">
                      <span className="history-title-wrap">
                        <strong>{card.title}</strong>
                        <span className={`history-status ${item.status === "complete" ? "is-complete" : ""} ${["failed", "expired", "cancelled"].includes(item.status) ? "is-failed" : ""}`}>
                          {card.status}
                        </span>
                      </span>
                      <span className="history-chevron" aria-hidden="true">›</span>
                    </span>
                    <span className="history-row">
                      <span className="muted">{card.meta}</span>
                      <span className="history-open-label">{t("coaching.open_report")}</span>
                    </span>
                  </span>
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </main>
  );
}
