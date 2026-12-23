import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test } from "vitest";
import { LoginPage } from "./Login.jsx";
import { CoachingPage } from "./Coaching.jsx";
import { renderApp, renderPage } from "../test/render.jsx";

describe("Authentication", () => {
  test("shows an authentication error for a wrong password", async () => {
    const user = userEvent.setup();
    renderPage(<LoginPage />, { route: "/en/login", path: "/:locale/login" });
    await user.type(screen.getByLabelText(/Email address/i), "player@example.com");
    await user.type(screen.getByLabelText(/Password/i), "wrong");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByText("Email or password is wrong.")).toBeInTheDocument();
  });

  test("logs in with the mock account", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/en/login" });
    await user.type(screen.getByLabelText(/Email address/i), "player@example.com");
    await user.type(screen.getByLabelText(/Password/i), "password");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    expect(await screen.findByRole("heading", { name: /Upload a Splatoon 3 match/i })).toBeInTheDocument();
  });

  test("asks a signed-out visitor to log in before coaching history", async () => {
    renderPage(<CoachingPage />, { route: "/en/coaching", path: "/:locale/coaching" });
    expect(await screen.findByText("Log in to see your coaching.")).toBeInTheDocument();
  });

  test("shows coaching history after login", async () => {
    const user = userEvent.setup();
    renderApp({ route: "/en/login" });
    await user.type(screen.getByLabelText(/Email address/i), "player@example.com");
    await user.type(screen.getByLabelText(/Password/i), "password");
    await user.click(screen.getByRole("button", { name: "Log in" }));
    await screen.findByRole("heading", { name: /Upload a Splatoon 3 match/i });
    await user.click(await screen.findByRole("link", { name: "Coaching History" }));
    expect(await screen.findByText("Splat Zones · Scorch Gorge")).toBeInTheDocument();
    expect(screen.getByText(/Match coaching report · Dec 20, 2026/)).toBeInTheDocument();
  });
});
