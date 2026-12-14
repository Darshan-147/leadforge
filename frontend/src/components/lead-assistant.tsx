"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertTriangle,
  Check,
  Maximize2,
  Minimize2,
  Minus,
  RotateCcw,
  Send,
  Sparkles,
  Trash2,
  X,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { Badge } from "@/components/ui/badge";
import { isSessionExpired } from "@/lib/auth-session";
import { createClient } from "@/lib/supabase/client";

const API = (
  process.env.NEXT_PUBLIC_API_BASE_URL || "http://127.0.0.1:8000"
).replace(/\/$/, "");

export const INTRO_MESSAGE =
  "Hi! I'm your LeadForge AI assistant. I can explain how LeadForge works, help you discover and manage leads, and perform actions on your behalf. What would you like to do?";

export const QUICK_ACTIONS = [
  "Explain how LeadForge works.",
  "Find my leads.",
  "Add a new lead.",
  "Validate a lead.",
  "Help me understand lead scoring.",
] as const;

export type ConfirmationPreview = {
  action_id: string;
  operation:
    | "create_lead"
    | "update_lead"
    | "delete_lead"
    | "bulk_delete_leads";
  preview: {
    action?: string;
    note?: string;
    warning?: string;
    duplicate_detected?: boolean;
    existing_status?: string | null;
    lead_label?: string;
    domain?: string;
    count?: number;
    lead?: {
      company_name?: string;
      domain?: string;
      website_url?: string;
      emails?: string[];
      phones?: string[];
      description?: string | null;
      status?: string;
      completeness_score?: number;
    };
    changes?: Array<{ field: string; from: unknown; to: unknown }>;
    record?: {
      id?: string;
      company_name?: string;
      domain?: string;
      emails?: string[];
      status?: string;
    };
    records?: Array<{
      id?: string;
      company_name?: string;
      domain?: string;
      emails?: string[];
      status?: string;
    }>;
  };
  expires_at: string;
  reversible: boolean;
  resolution?: "confirmed" | "cancelled" | "superseded";
  resolutionMessage?: string;
};

export type ChatMessage = {
  id: string;
  role: "user" | "assistant";
  content: string;
  confirmations?: ConfirmationPreview[];
};

export type DiscoveryResultsPayload = {
  search_params: {
    industry: string;
    location: string;
    keywords: string;
    country: string;
    limit: number;
  };
  candidates: Array<{
    title: string;
    url: string;
    domain: string;
    snippet: string;
  }>;
  count: number;
};

type LeadAssistantProps = {
  onLeadsMutated?: () => void | Promise<void>;
  onDiscoveryResults?: (payload: DiscoveryResultsPayload) => void;
  onSessionExpired?: () => void;
};

function makeMessageId(): string {
  return typeof crypto !== "undefined" &&
    typeof crypto.randomUUID === "function"
    ? crypto.randomUUID()
    : `${Date.now()}-${Math.random().toString(36).slice(2, 9)}`;
}

function initialMessages(): ChatMessage[] {
  return [
    {
      id: "intro",
      role: "assistant",
      content: INTRO_MESSAGE,
    },
  ];
}

function formatValue(val: unknown): string {
  if (val === null || val === undefined || val === "") return "—";
  if (Array.isArray(val)) return val.length ? val.join(", ") : "—";
  return String(val);
}

function ConfirmationCard({
  confirmation,
  busy,
  onConfirm,
  onCancel,
}: {
  confirmation: ConfirmationPreview;
  busy: boolean;
  onConfirm: (actionId: string) => void;
  onCancel: (actionId: string) => void;
}) {
  const { preview, operation, reversible, resolution, resolutionMessage } =
    confirmation;
  const isDestructive =
    operation === "delete_lead" || operation === "bulk_delete_leads";

  return (
    <div
      className={`mt-2.5 rounded-xl border p-3 text-xs ${
        isDestructive
          ? "border-rose-200 bg-rose-50/70 text-slate-800"
          : "border-indigo-200 bg-indigo-50/60 text-slate-800"
      }`}
      data-testid={`confirmation-card-${confirmation.action_id}`}
    >
      <div className="flex items-center justify-between gap-2">
        <span className="font-semibold text-slate-900">
          {preview.action || "Confirm Action"}
        </span>
        <Badge
          variant="outline"
          className={
            isDestructive
              ? "border-rose-300 bg-white text-rose-700"
              : "border-indigo-300 bg-white text-indigo-700"
          }
        >
          {reversible ? "Confirmation required" : "Permanent"}
        </Badge>
      </div>

      {preview.lead && (
        <dl className="mt-2 space-y-1 text-[11px] text-slate-700">
          <div>
            <span className="font-medium">Company:</span>{" "}
            {preview.lead.company_name || preview.lead.domain}
          </div>
          <div>
            <span className="font-medium">Website:</span>{" "}
            {preview.lead.website_url}
          </div>
          {preview.lead.emails && preview.lead.emails.length > 0 && (
            <div>
              <span className="font-medium">Emails:</span>{" "}
              {preview.lead.emails.join(", ")}
            </div>
          )}
          {preview.lead.phones && preview.lead.phones.length > 0 && (
            <div>
              <span className="font-medium">Phones:</span>{" "}
              {preview.lead.phones.join(", ")}
            </div>
          )}
          <div>
            <span className="font-medium">Status:</span>{" "}
            {preview.lead.status || "new"} · Score:{" "}
            {preview.lead.completeness_score ?? 0}/100
          </div>
        </dl>
      )}

      {preview.changes && preview.changes.length > 0 && (
        <div className="mt-2 space-y-1 text-[11px] text-slate-700">
          <div className="font-medium text-slate-900">
            {preview.lead_label} ({preview.domain})
          </div>
          {preview.changes.map((change) => (
            <div key={change.field} className="rounded bg-white/80 px-2 py-1">
              <span className="font-medium">{change.field}:</span>{" "}
              <span className="text-slate-500">{formatValue(change.from)}</span>{" "}
              {"->"}{" "}
              <span className="font-semibold text-slate-900">
                {formatValue(change.to)}
              </span>
            </div>
          ))}
        </div>
      )}

      {preview.record && (
        <div className="mt-2 rounded bg-white/80 px-2 py-1.5 text-[11px] text-slate-700">
          <span className="font-semibold text-slate-900">
            {preview.record.company_name || preview.record.domain}
          </span>{" "}
          ({preview.record.domain})
          {preview.record.emails && preview.record.emails.length > 0 && (
            <div className="text-slate-500">
              {preview.record.emails.join(", ")}
            </div>
          )}
        </div>
      )}

      {preview.records && preview.records.length > 0 && (
        <ul className="mt-2 max-h-28 space-y-1 overflow-y-auto text-[11px] text-slate-700">
          {preview.records.map((rec, idx) => (
            <li key={rec.id || idx} className="rounded bg-white/80 px-2 py-1">
              <span className="font-medium">
                {rec.company_name || rec.domain}
              </span>{" "}
              ({rec.domain})
            </li>
          ))}
        </ul>
      )}

      {(preview.warning || preview.note) && (
        <p className="mt-2 flex items-start gap-1.5 text-[11px] text-slate-600">
          {isDestructive && (
            <AlertTriangle className="mt-0.5 size-3.5 shrink-0 text-rose-600" />
          )}
          <span>{preview.warning || preview.note}</span>
        </p>
      )}

      {resolution ? (
        <div className="mt-2.5 text-[11px] font-medium text-slate-700">
          {resolution === "confirmed" && "Confirmed: "}
          {resolution === "cancelled" && "Cancelled: "}
          {resolution === "superseded" && "Updated: "}
          {resolutionMessage}
        </div>
      ) : (
        <div className="mt-3 flex items-center gap-2">
          <Button
            type="button"
            size="sm"
            variant={isDestructive ? "destructive" : "default"}
            disabled={busy}
            onClick={() => onConfirm(confirmation.action_id)}
            className="h-7 cursor-pointer px-3 text-xs"
          >
            <Check className="mr-1 size-3.5" />
            Confirm
          </Button>
          <Button
            type="button"
            size="sm"
            variant="outline"
            disabled={busy}
            onClick={() => onCancel(confirmation.action_id)}
            className="h-7 cursor-pointer bg-white px-3 text-xs"
          >
            Cancel
          </Button>
        </div>
      )}
    </div>
  );
}

export default function LeadAssistant({
  onLeadsMutated,
  onDiscoveryResults,
  onSessionExpired,
}: LeadAssistantProps) {
  const [isAuthenticated, setIsAuthenticated] = useState(false);
  const [isOpen, setIsOpen] = useState(false);
  const [isMinimized, setIsMinimized] = useState(false);
  const [isMaximized, setIsMaximized] = useState(false);
  const [messages, setMessages] = useState<ChatMessage[]>(initialMessages);
  const [input, setInput] = useState("");
  const [isSending, setIsSending] = useState(false);
  const [toolStatus, setToolStatus] = useState<string | null>(null);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [lastFailedPrompt, setLastFailedPrompt] = useState<string | null>(null);
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);

  const messagesEndRef = useRef<HTMLDivElement | null>(null);
  const inputRef = useRef<HTMLTextAreaElement | null>(null);

  const resetSessionState = useCallback(() => {
    setMessages(initialMessages());
    setInput("");
    setErrorText(null);
    setLastFailedPrompt(null);
    setToolStatus(null);
    setIsSending(false);
    setIsOpen(false);
    setIsMinimized(false);
    setIsMaximized(false);
    setActionBusyId(null);
  }, []);

  const handleExpiredSession = useCallback(async () => {
    setIsAuthenticated(false);
    resetSessionState();
    await createClient()
      .auth.signOut()
      .catch(() => {});
    if (onSessionExpired) {
      onSessionExpired();
    } else if (typeof window !== "undefined") {
      window.location.assign("/login?reason=session_expired");
    }
  }, [onSessionExpired, resetSessionState]);

  useEffect(() => {
    const supabase = createClient();
    let active = true;

    void supabase.auth
      .getSession()
      .then(({ data: { session } }) => {
        if (!active) return;
        if (
          session?.access_token &&
          !isSessionExpired(session.user?.last_sign_in_at)
        ) {
          setIsAuthenticated(true);
        } else {
          setIsAuthenticated(false);
          resetSessionState();
        }
      })
      .catch(() => {
        if (active) setIsAuthenticated(false);
      });

    const subscription = supabase.auth.onAuthStateChange?.((event, session) => {
      if (!active) return;
      if (
        event === "SIGNED_OUT" ||
        !session?.access_token ||
        isSessionExpired(session.user?.last_sign_in_at)
      ) {
        setIsAuthenticated(false);
        resetSessionState();
      } else {
        setIsAuthenticated(true);
      }
    })?.data?.subscription;

    return () => {
      active = false;
      subscription?.unsubscribe();
    };
  }, [resetSessionState]);

  useEffect(() => {
    if (isOpen && !isMinimized) {
      messagesEndRef.current?.scrollIntoView?.({ behavior: "smooth" });
    }
  }, [messages, isSending, isOpen, isMinimized]);

  const getValidTokenOrExpire = useCallback(async (): Promise<
    string | null
  > => {
    const {
      data: { session },
    } = await createClient().auth.getSession();
    if (
      !session?.access_token ||
      isSessionExpired(session.user?.last_sign_in_at)
    ) {
      await handleExpiredSession();
      return null;
    }
    return session.access_token;
  }, [handleExpiredSession]);

  const sendMessage = useCallback(
    async (rawText: string, isRetry = false) => {
      const trimmed = rawText.trim();
      if (!trimmed || isSending) return;

      const token = await getValidTokenOrExpire();
      if (!token) return;

      setErrorText(null);
      setLastFailedPrompt(null);
      setIsSending(true);
      setToolStatus(null);

      const historyPayload = messages
        .filter((m) => m.id !== "intro" && m.content.trim().length > 0)
        .slice(-20)
        .map((m) => ({ role: m.role, content: m.content }));

      const assistantMsgId = makeMessageId();
      if (!isRetry) {
        const userMsg: ChatMessage = {
          id: makeMessageId(),
          role: "user",
          content: trimmed,
        };
        setMessages((prev) => [
          ...prev,
          userMsg,
          { id: assistantMsgId, role: "assistant", content: "" },
        ]);
        setInput("");
      } else {
        setMessages((prev) => [
          ...prev,
          { id: assistantMsgId, role: "assistant", content: "" },
        ]);
      }

      try {
        const response = await fetch(`${API}/api/chat/stream`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            message: trimmed,
            history: historyPayload,
          }),
        });

        if (response.status === 401) {
          await handleExpiredSession();
          return;
        }

        if (!response.ok) {
          const errBody = await response.json().catch(() => ({}));
          const detail =
            typeof errBody?.detail === "string"
              ? errBody.detail
              : "Unable to reach LeadForge AI right now.";
          throw new Error(detail);
        }

        const contentType = response.headers.get("content-type") || "";
        if (contentType.includes("text/event-stream") && response.body) {
          const reader = response.body.getReader();
          const decoder = new TextDecoder();
          let buffer = "";

          while (true) {
            const { value, done } = await reader.read();
            if (done) break;
            buffer += decoder.decode(value, { stream: true });
            const frames = buffer.split("\n\n");
            buffer = frames.pop() ?? "";

            for (const frame of frames) {
              const dataLine = frame
                .split("\n")
                .find((line) => line.startsWith("data: "));
              if (!dataLine) continue;
              const event = JSON.parse(dataLine.slice(6)) as {
                type?: string;
                text?: string;
                tool?: string;
                message?: string;
                confirmation?: ConfirmationPreview;
                confirmations?: ConfirmationPreview[];
                search_params?: DiscoveryResultsPayload["search_params"];
                candidates?: DiscoveryResultsPayload["candidates"];
                count?: number;
              };

              if (event.type === "delta" && event.text) {
                setToolStatus(null);
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? { ...m, content: m.content + event.text }
                      : m,
                  ),
                );
              } else if (event.type === "tool_status" && event.tool) {
                setToolStatus(`Running ${event.tool.replace(/_/g, " ")}...`);
              } else if (
                event.type === "discovery_results" &&
                event.candidates &&
                event.search_params
              ) {
                onDiscoveryResults?.({
                  search_params: event.search_params,
                  candidates: event.candidates,
                  count: event.count ?? event.candidates.length,
                });
              } else if (event.type === "confirmation" && event.confirmation) {
                setMessages((prev) =>
                  prev.map((m) =>
                    m.id === assistantMsgId
                      ? {
                          ...m,
                          confirmations: [
                            ...(m.confirmations ?? []),
                            event.confirmation!,
                          ],
                        }
                      : m,
                  ),
                );
              } else if (event.type === "error") {
                throw new Error(event.message || "AI assistant error.");
              }
            }
          }
        } else {
          const data = (await response.json()) as {
            reply?: string;
            confirmations?: ConfirmationPreview[];
          };
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? {
                    ...m,
                    content: data.reply || "",
                    confirmations: data.confirmations,
                  }
                : m,
            ),
          );
        }
      } catch (err) {
        const message =
          err instanceof Error ? err.message : "Failed to get a response.";
        setErrorText(message);
        setLastFailedPrompt(trimmed);
        setMessages((prev) =>
          prev.filter(
            (m) =>
              !(
                m.id === assistantMsgId &&
                !m.content &&
                !m.confirmations?.length
              ),
          ),
        );
      } finally {
        setIsSending(false);
        setToolStatus(null);
      }
    },
    [getValidTokenOrExpire, handleExpiredSession, isSending, messages],
  );

  const handleConfirmAction = useCallback(
    async (actionId: string) => {
      if (actionBusyId) return;
      const token = await getValidTokenOrExpire();
      if (!token) return;

      setActionBusyId(actionId);
      setErrorText(null);
      try {
        const response = await fetch(`${API}/api/chat/confirm`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ action_id: actionId }),
        });

        if (response.status === 401) {
          await handleExpiredSession();
          return;
        }

        const data = (await response.json().catch(() => ({}))) as {
          status?: string;
          message?: string;
          detail?: string;
          mutated?: boolean;
          confirmation?: ConfirmationPreview;
        };

        if (!response.ok) {
          throw new Error(data.detail || "Could not confirm this action.");
        }

        if (data.status === "preview_updated" && data.confirmation) {
          const nextConfirmation = data.confirmation;
          setMessages((prev) => [
            ...prev.map((m) => ({
              ...m,
              confirmations: m.confirmations?.map((c) =>
                c.action_id === actionId
                  ? {
                      ...c,
                      resolution: "superseded" as const,
                      resolutionMessage: data.message,
                    }
                  : c,
              ),
            })),
            {
              id: makeMessageId(),
              role: "assistant",
              content:
                data.message ||
                "The record changed. Please review the updated preview.",
              confirmations: [nextConfirmation],
            },
          ]);
          return;
        }

        setMessages((prev) => [
          ...prev.map((m) => ({
            ...m,
            confirmations: m.confirmations?.map((c) =>
              c.action_id === actionId
                ? {
                    ...c,
                    resolution: "confirmed" as const,
                    resolutionMessage: data.message,
                  }
                : c,
            ),
          })),
          {
            id: makeMessageId(),
            role: "assistant",
            content: data.message || "Action completed.",
          },
        ]);

        if (data.mutated && onLeadsMutated) {
          await onLeadsMutated();
        }
      } catch (err) {
        setErrorText(
          err instanceof Error ? err.message : "Confirmation failed.",
        );
      } finally {
        setActionBusyId(null);
      }
    },
    [actionBusyId, getValidTokenOrExpire, handleExpiredSession, onLeadsMutated],
  );

  const handleCancelAction = useCallback(
    async (actionId: string) => {
      if (actionBusyId) return;
      const token = await getValidTokenOrExpire();
      if (!token) return;

      setActionBusyId(actionId);
      setErrorText(null);
      try {
        const response = await fetch(`${API}/api/chat/cancel`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({ action_id: actionId }),
        });

        if (response.status === 401) {
          await handleExpiredSession();
          return;
        }

        const data = (await response.json().catch(() => ({}))) as {
          message?: string;
          detail?: string;
        };

        if (!response.ok) {
          throw new Error(data.detail || "Could not cancel this action.");
        }

        setMessages((prev) =>
          prev.map((m) => ({
            ...m,
            confirmations: m.confirmations?.map((c) =>
              c.action_id === actionId
                ? {
                    ...c,
                    resolution: "cancelled" as const,
                    resolutionMessage: data.message || "Cancelled.",
                  }
                : c,
            ),
          })),
        );
      } catch (err) {
        setErrorText(err instanceof Error ? err.message : "Cancel failed.");
      } finally {
        setActionBusyId(null);
      }
    },
    [actionBusyId, getValidTokenOrExpire, handleExpiredSession],
  );

  if (!isAuthenticated) {
    return null;
  }

  const showQuickActions = messages.length === 1 && !isSending;

  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col items-end sm:bottom-5 sm:right-5">
      {isOpen && (
        <section
          aria-label="LeadForge AI Assistant"
          className={`mb-3 flex flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-2xl transition-all ${
            isMinimized
              ? "h-auto w-[calc(100vw-2rem)] sm:w-[360px]"
              : isMaximized
                ? "h-[min(82vh,700px)] w-[calc(100vw-2rem)] sm:w-[min(640px,calc(100vw-2.5rem))]"
                : "h-[min(74vh,560px)] w-[calc(100vw-2rem)] sm:w-[400px]"
          }`}
        >
          <header className="flex items-center justify-between border-b border-slate-200 bg-slate-900 px-4 py-3 text-white">
            <div className="flex items-center gap-2.5">
              <div className="flex size-8 items-center justify-center rounded-lg bg-indigo-600 text-white">
                <Sparkles className="size-4" aria-hidden="true" />
              </div>
              <div>
                <h2 className="text-sm font-semibold leading-tight">
                  LeadForge AI
                </h2>
                <p className="text-[11px] text-slate-300">
                  Product guide & lead assistant
                </p>
              </div>
            </div>

            <div className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => {
                  setMessages(initialMessages());
                  setErrorText(null);
                  setLastFailedPrompt(null);
                }}
                aria-label="Clear conversation"
                title="Clear conversation"
                className="cursor-pointer rounded-md p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
              >
                <Trash2 className="size-4" />
              </button>
              <button
                type="button"
                onClick={() => setIsMinimized((prev) => !prev)}
                aria-label={isMinimized ? "Expand chat" : "Minimize chat"}
                title={isMinimized ? "Expand" : "Minimize"}
                className="cursor-pointer rounded-md p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
              >
                <Minus className="size-4" />
              </button>
              {!isMinimized && (
                <button
                  type="button"
                  onClick={() => setIsMaximized((prev) => !prev)}
                  aria-label={
                    isMaximized ? "Restore chat size" : "Maximize chat"
                  }
                  title={isMaximized ? "Restore" : "Maximize"}
                  className="hidden cursor-pointer rounded-md p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white sm:inline-flex"
                >
                  {isMaximized ? (
                    <Minimize2 className="size-4" />
                  ) : (
                    <Maximize2 className="size-4" />
                  )}
                </button>
              )}
              <button
                type="button"
                onClick={() => setIsOpen(false)}
                aria-label="Close chat"
                title="Close"
                className="cursor-pointer rounded-md p-1.5 text-slate-300 hover:bg-slate-800 hover:text-white"
              >
                <X className="size-4" />
              </button>
            </div>
          </header>

          {!isMinimized && (
            <>
              <div className="flex-1 space-y-3 overflow-y-auto bg-slate-50/60 p-4">
                {messages.map((msg) => (
                  <div
                    key={msg.id}
                    className={`flex flex-col ${
                      msg.role === "user" ? "items-end" : "items-start"
                    }`}
                  >
                    <div
                      className={`max-w-[88%] whitespace-pre-wrap rounded-2xl px-3.5 py-2.5 text-sm leading-relaxed ${
                        msg.role === "user"
                          ? "rounded-br-sm bg-indigo-600 text-white"
                          : "rounded-bl-sm border border-slate-200 bg-white text-slate-800 shadow-xs"
                      }`}
                    >
                      {msg.content ||
                        (isSending && msg.role === "assistant" ? "..." : "")}
                      {msg.confirmations?.map((conf) => (
                        <ConfirmationCard
                          key={conf.action_id}
                          confirmation={conf}
                          busy={actionBusyId === conf.action_id}
                          onConfirm={(id) => void handleConfirmAction(id)}
                          onCancel={(id) => void handleCancelAction(id)}
                        />
                      ))}
                    </div>
                  </div>
                ))}

                {isSending && (
                  <div
                    className="flex items-center gap-2 text-xs text-slate-500"
                    aria-live="polite"
                    data-testid="typing-indicator"
                  >
                    <span className="inline-flex gap-1">
                      <span className="size-1.5 animate-bounce rounded-full bg-indigo-500 [animation-delay:-0.2s]" />
                      <span className="size-1.5 animate-bounce rounded-full bg-indigo-500 [animation-delay:-0.1s]" />
                      <span className="size-1.5 animate-bounce rounded-full bg-indigo-500" />
                    </span>
                    <span>{toolStatus || "LeadForge AI is thinking..."}</span>
                  </div>
                )}

                {showQuickActions && (
                  <div className="pt-1">
                    <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-slate-500">
                      Suggested actions
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {QUICK_ACTIONS.map((action) => (
                        <button
                          key={action}
                          type="button"
                          onClick={() => void sendMessage(action)}
                          className="cursor-pointer rounded-full border border-indigo-200 bg-white px-3 py-1.5 text-left text-xs font-medium text-indigo-700 transition hover:border-indigo-300 hover:bg-indigo-50"
                        >
                          {action}
                        </button>
                      ))}
                    </div>
                  </div>
                )}

                {errorText && (
                  <div
                    role="alert"
                    className="flex items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700"
                  >
                    <span>{errorText}</span>
                    {lastFailedPrompt && (
                      <Button
                        type="button"
                        size="sm"
                        variant="outline"
                        onClick={() => void sendMessage(lastFailedPrompt, true)}
                        className="h-7 shrink-0 cursor-pointer border-rose-200 bg-white px-2.5 text-xs text-rose-700 hover:bg-rose-100"
                      >
                        <RotateCcw className="mr-1 size-3" />
                        Retry
                      </Button>
                    )}
                  </div>
                )}

                <div ref={messagesEndRef} />
              </div>

              <form
                onSubmit={(e) => {
                  e.preventDefault();
                  void sendMessage(input);
                }}
                className="border-t border-slate-200 bg-white p-3"
              >
                <div className="flex items-end gap-2">
                  <textarea
                    ref={inputRef}
                    rows={1}
                    value={input}
                    onChange={(e) => setInput(e.target.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        void sendMessage(input);
                      }
                    }}
                    placeholder="Ask about LeadForge or manage leads..."
                    aria-label="Message LeadForge AI"
                    disabled={isSending}
                    className="max-h-28 min-h-[38px] flex-1 resize-none rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:bg-white focus:outline-none disabled:opacity-60"
                  />
                  <Button
                    type="submit"
                    disabled={isSending || !input.trim()}
                    aria-label="Send message"
                    className="h-[38px] shrink-0 cursor-pointer rounded-xl bg-indigo-600 px-3 text-white hover:bg-indigo-700"
                  >
                    <Send className="size-4" />
                  </Button>
                </div>
                <p className="mt-1.5 text-[10px] text-slate-400">
                  Press Enter to send, Shift+Enter for a new line.
                </p>
              </form>
            </>
          )}
        </section>
      )}

      <div className="group relative">
        {!isOpen && (
          <span
            role="tooltip"
            className="pointer-events-none absolute right-full top-1/2 mr-3 -translate-y-1/2 whitespace-nowrap rounded-lg bg-slate-900 px-2.5 py-1 text-xs font-medium text-white opacity-0 shadow-md transition-opacity group-hover:opacity-100 group-focus-within:opacity-100"
          >
            Ask LeadForge AI
          </span>
        )}
        <div className="leadforge-neon-launcher">
          <button
            type="button"
            onClick={() => {
              setIsOpen((prev) => !prev);
              setIsMinimized(false);
            }}
            aria-label={isOpen ? "Close LeadForge AI" : "Ask LeadForge AI"}
            aria-expanded={isOpen}
            title="Ask LeadForge AI"
            className="flex size-13 cursor-pointer items-center justify-center rounded-full bg-slate-950 text-white transition hover:bg-slate-900 focus:outline-none focus:ring-2 focus:ring-indigo-400 focus:ring-offset-2"
          >
            {isOpen ? (
              <X className="size-5" aria-hidden="true" />
            ) : (
              <Sparkles className="size-5 text-cyan-300" aria-hidden="true" />
            )}
          </button>
        </div>
      </div>
    </div>
  );
}
