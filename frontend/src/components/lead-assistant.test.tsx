import React from "react";
import {
  act,
  fireEvent,
  render,
  screen,
  waitFor,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";

const { auth, createClient } = vi.hoisted(() => {
  const auth = {
    getSession: vi.fn(),
    signOut: vi.fn(),
    onAuthStateChange: vi.fn(),
  };
  return {
    auth,
    createClient: vi.fn(() => ({ auth })),
  };
});

vi.mock("@/lib/supabase/client", () => ({ createClient }));

import LeadAssistant, { INTRO_MESSAGE, QUICK_ACTIONS } from "./lead-assistant";

function sseResponse(events: unknown[]): Response {
  const encoder = new TextEncoder();
  const payload = events
    .map((ev) => `data: ${JSON.stringify(ev)}\n\n`)
    .join("");
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(payload));
      controller.close();
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream" },
  });
}

describe("LeadAssistant", () => {
  let authListener: ((event: string, session: unknown) => void) | null = null;

  beforeEach(() => {
    vi.clearAllMocks();
    authListener = null;
    auth.signOut.mockResolvedValue({ error: null });
    auth.onAuthStateChange.mockImplementation((cb) => {
      authListener = cb;
      return { data: { subscription: { unsubscribe: vi.fn() } } };
    });
    auth.getSession.mockResolvedValue({
      data: {
        session: {
          access_token: "valid-token",
          user: { last_sign_in_at: new Date().toISOString() },
        },
      },
    });
  });

  it("does not render when user is unauthenticated or session is expired", async () => {
    auth.getSession.mockResolvedValueOnce({ data: { session: null } });
    const { container } = render(<LeadAssistant />);
    await waitFor(() => {
      expect(auth.getSession).toHaveBeenCalled();
    });
    expect(container).toBeEmptyDOMElement();
  });

  it("opens chat window with intro message and quick actions for authenticated users", async () => {
    const user = userEvent.setup();
    render(<LeadAssistant />);

    const launcher = await screen.findByRole("button", {
      name: "Ask LeadForge AI",
    });
    expect(launcher.parentElement).toHaveClass("leadforge-neon-launcher");

    await user.click(launcher);
    expect(screen.getByText(INTRO_MESSAGE)).toBeInTheDocument();
    for (const action of QUICK_ACTIONS) {
      expect(screen.getByRole("button", { name: action })).toBeInTheDocument();
    }
  });

  it("streams assistant response and handles confirm/cancel write workflow", async () => {
    const user = userEvent.setup();
    const onLeadsMutated = vi.fn();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        sseResponse([
          { type: "delta", text: "Please confirm updating Acme Co." },
          {
            type: "confirmation",
            confirmation: {
              action_id: "act-123",
              operation: "update_lead",
              expires_at: new Date(Date.now() + 60_000).toISOString(),
              reversible: true,
              preview: {
                action: "Update Lead",
                lead_label: "Acme",
                domain: "acme.com",
                changes: [
                  { field: "company_name", from: "Acme", to: "Acme Corp" },
                ],
              },
            },
          },
          {
            type: "done",
            confirmations: [],
            tools_used: ["prepare_update_lead"],
          },
        ]),
      )
      .mockResolvedValueOnce(
        new Response(
          JSON.stringify({
            status: "executed",
            operation: "update_lead",
            message: "Updated company_name on 'Acme Corp'.",
            mutated: true,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
      );
    vi.stubGlobal("fetch", fetchMock);

    render(<LeadAssistant onLeadsMutated={onLeadsMutated} />);
    await user.click(
      await screen.findByRole("button", { name: "Ask LeadForge AI" }),
    );

    const input = screen.getByLabelText("Message LeadForge AI");
    await user.type(input, "Change Acme to Acme Corp");
    fireEvent.keyDown(input, { key: "Enter", shiftKey: false });

    expect(
      await screen.findByText("Please confirm updating Acme Co."),
    ).toBeInTheDocument();
    const confirmBtn = screen.getByRole("button", { name: "Confirm" });
    await user.click(confirmBtn);

    expect(
      await screen.findByText("Updated company_name on 'Acme Corp'."),
    ).toBeInTheDocument();
    expect(onLeadsMutated).toHaveBeenCalledTimes(1);
    expect(fetchMock).toHaveBeenCalledWith(
      expect.stringMatching(/\/api\/chat\/confirm$/),
      expect.objectContaining({
        method: "POST",
        headers: expect.objectContaining({
          Authorization: "Bearer valid-token",
        }),
      }),
    );
  });

  it("shows error with retry option and retries failed request", async () => {
    const user = userEvent.setup();
    const fetchMock = vi
      .fn()
      .mockResolvedValueOnce(
        new Response(JSON.stringify({ detail: "AI service busy." }), {
          status: 503,
          headers: { "Content-Type": "application/json" },
        }),
      )
      .mockResolvedValueOnce(
        sseResponse([
          { type: "delta", text: "Recovered response." },
          { type: "done", confirmations: [], tools_used: [] },
        ]),
      );
    vi.stubGlobal("fetch", fetchMock);

    render(<LeadAssistant />);
    await user.click(
      await screen.findByRole("button", { name: "Ask LeadForge AI" }),
    );
    await user.click(screen.getByRole("button", { name: "Find my leads." }));

    expect(await screen.findByRole("alert")).toHaveTextContent(
      "AI service busy.",
    );
    await user.click(screen.getByRole("button", { name: "Retry" }));
    expect(await screen.findByText("Recovered response.")).toBeInTheDocument();
  });

  it("hides and clears session on logout auth state change", async () => {
    const user = userEvent.setup();
    render(<LeadAssistant />);

    await user.click(
      await screen.findByRole("button", { name: "Ask LeadForge AI" }),
    );
    expect(screen.getByText(INTRO_MESSAGE)).toBeInTheDocument();

    act(() => {
      authListener?.("SIGNED_OUT", null);
    });

    await waitFor(() => {
      expect(
        screen.queryByRole("button", { name: "Ask LeadForge AI" }),
      ).not.toBeInTheDocument();
    });
  });
});
