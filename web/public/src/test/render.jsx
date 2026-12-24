import { render } from "@testing-library/react";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { App } from "../App.jsx";
import { LocaleProvider } from "../i18n/LocaleContext.jsx";

export function renderPage(ui, { route = "/en", path = "/:locale" } = {}) {
  return render(
    <LocaleProvider>
      <MemoryRouter initialEntries={[route]}>
        <Routes>
          <Route path={path} element={ui} />
        </Routes>
      </MemoryRouter>
    </LocaleProvider>,
  );
}

export function renderApp({ route = "/en" } = {}) {
  return render(
    <LocaleProvider>
      <MemoryRouter initialEntries={[route]}>
        <App />
      </MemoryRouter>
    </LocaleProvider>,
  );
}
