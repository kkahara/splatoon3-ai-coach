import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { ReviewPage } from "./Review.jsx";
import { renderPage } from "../test/render.jsx";
import { server } from "../mocks/node.js";
import {
  GUEST_TOKEN,
  MATCH_TOKEN,
  UNPAID_TOKEN,
  matchV2View,
  unpaidView,
} from "../mocks/fixtures.js";

describe("Review and payment", () => {
  test("renders unpaid payment state and checkout", async () => {
    const user = userEvent.setup();
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    renderPage(<ReviewPage />, { route: `/en/review/${UNPAID_TOKEN}`, path: "/:locale/review/:token" });
    expect(await screen.findByRole("heading", { name: /Payment required/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Continue to payment/i }));
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("https://checkout.stripe.test/session");
    });
  });

  test("reconciles checkout_created payment state once", async () => {
    let polls = 0;
    server.use(
      http.get("*/api/submissions/:token", () => {
        polls += 1;
        return HttpResponse.json({
          ...unpaidView,
          payment_state: "checkout_created",
        });
      }),
      http.post("*/api/submissions/:token/reconcile-payment", () => HttpResponse.json({
        ...unpaidView,
        payment_state: "paid",
        status: "queued",
        step: "queued",
      })),
    );
    renderPage(<ReviewPage />, { route: "/en/review/guest-checkout-token", path: "/:locale/review/:token" });
    expect(await screen.findByRole("heading", { name: /Your analysis is processing/i })).toBeInTheDocument();
    await waitFor(() => expect(polls).toBeGreaterThan(0));
  });

  test("renders a match_v2 report", async () => {
    renderPage(<ReviewPage />, { route: `/en/review/${MATCH_TOKEN}`, path: "/:locale/review/:token" });
    expect((await screen.findAllByText(matchV2View.match_report.match_summary)).length).toBeGreaterThan(0);
    expect(screen.getByText(/A death at 0:42 left the approach uncovered/i)).toBeInTheDocument();
    expect(screen.getByText(/You returned to mid after respawning/i)).toBeInTheDocument();
    expect(screen.getByText(/Take the next fight with a teammate nearby/i)).toBeInTheDocument();
    expect(screen.getByText(/Check the roster before pushing/i)).toBeInTheDocument();
  });

  test("renders a unit_v1 review", async () => {
    renderPage(<ReviewPage />, { route: `/en/review/${GUEST_TOKEN}`, path: "/:locale/review/:token" });
    expect(await screen.findByRole("heading", { name: /Your Coaching Review/i })).toBeInTheDocument();
  });

  test("stops polling after a terminal complete status", async () => {
    let polls = 0;
    server.use(
      http.get("*/api/submissions/:token", () => {
        polls += 1;
        return HttpResponse.json(matchV2View);
      }),
    );
    renderPage(<ReviewPage />, { route: `/en/review/${MATCH_TOKEN}`, path: "/:locale/review/:token" });
    await screen.findAllByText(matchV2View.match_report.match_summary);
    const afterLoad = polls;
    await new Promise((resolve) => setTimeout(resolve, 3200));
    expect(polls).toBe(afterLoad);
  }, 8000);

  test("shows Japanese match-report chrome", async () => {
    window.localStorage.setItem("s3-locale", "ja");
    renderPage(<ReviewPage />, { route: `/ja/review/${MATCH_TOKEN}`, path: "/:locale/review/:token" });
    expect((await screen.findAllByText(matchV2View.match_report.match_summary)).length).toBeGreaterThan(0);
    expect(screen.getByRole("heading", { name: "この試合のまとめ" })).toBeInTheDocument();
  });
});
