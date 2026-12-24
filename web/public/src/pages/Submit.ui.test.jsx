import { fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, test, vi } from "vitest";
import { http, HttpResponse } from "msw";
import { SubmitPage } from "./Submit.jsx";
import { renderPage } from "../test/render.jsx";
import { server } from "../mocks/node.js";

function dropFile(file) {
  const zone = document.querySelector(".dropzone");
  fireEvent.drop(zone, { dataTransfer: { files: [file] } });
}

describe("Submit page", () => {
  test("renders the upload form after mock config loads", async () => {
    renderPage(<SubmitPage />);
    expect(await screen.findByRole("heading", { name: /Review your match/i })).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: /Upload your match/i })).toBeInTheDocument();
    expect((await screen.findAllByText(/Up to 750 MB/i)).length).toBeGreaterThan(0);
    expect(screen.getByRole("button", { name: /Start analysis/i })).toBeDisabled();
  });

  test("shows a validation error for an unsupported file", async () => {
    renderPage(<SubmitPage />);
    await screen.findAllByText(/Up to 750 MB/i);
    dropFile(new File(["not a video"], "notes.txt", { type: "text/plain" }));
    expect(await screen.findByText("Choose an MP4 or MOV video.")).toBeInTheDocument();
  });

  test("creates a mocked submission and starts checkout", async () => {
    const user = userEvent.setup();
    const assign = vi.fn();
    vi.stubGlobal("location", { ...window.location, assign });
    renderPage(<SubmitPage />);
    await screen.findAllByText(/Up to 750 MB/i);
    const input = document.getElementById("video-input");
    const file = new File(["video-bytes"], "match.mp4", { type: "video/mp4" });
    await user.upload(input, file);
    expect(await screen.findByText("match.mp4")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Start analysis/i }));
    await waitFor(() => {
      expect(assign).toHaveBeenCalledWith("https://checkout.stripe.test/session");
    });
  });

  test("keeps the upload control after a mocked create failure", async () => {
    const user = userEvent.setup();
    server.use(
      http.post("*/api/submissions", () => HttpResponse.json({ detail: "The submission was not accepted." }, { status: 400 })),
    );
    renderPage(<SubmitPage />);
    await screen.findAllByText(/Up to 750 MB/i);
    const input = document.getElementById("video-input");
    await user.upload(input, new File(["video-bytes"], "match.mp4", { type: "video/mp4" }));
    await user.click(screen.getByRole("button", { name: /Start analysis/i }));
    expect(await screen.findByText("The submission was not accepted.")).toBeInTheDocument();
  });
});
