"use client";
// The public sandbox (lib/sandbox.ts): the note at the top of every page, and the guard that
// answers a press on anything that would change memory. lib/api.ts is what refuses the write;
// the guard only says so before the request is made, in one place, for every form.
import { useEffect, useState } from "react";
import { button } from "./ui";

export function SandboxBar({ quickstartUrl }: { quickstartUrl: string }) {
  return (
    <div className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-2 rounded-lg border border-border bg-surface px-4 py-3 text-[13px]">
      <div className="min-w-0 flex-1 basis-72">
        <p className="font-medium text-text">This is the Memvine sandbox</p>
        <p className="mt-0.5 text-text-2">
          It holds the sample that comes with Memvine: the memory of an invented team, written by hand. Look
          anywhere. It is read-only, so nothing you press changes it.
        </p>
      </div>
      <a href={quickstartUrl} className={button("secondary", "sm")}>Run your own</a>
    </div>
  );
}

/** A form that only navigates: a search or filter (GET). Every other form runs a server action. */
function onlyNavigates(form: HTMLFormElement, submitter: HTMLElement | null): boolean {
  const action = form.getAttribute("action") ?? "";
  const method = (form.getAttribute("method") ?? "get").toLowerCase();
  return method === "get" && !action.startsWith("javascript:") && !submitter?.hasAttribute("formaction");
}

/** Stops a form that would write before it is sent, and says why. Forms that only read (ask
 *  memory, switch project) carry data-sandbox-allow. */
export function SandboxGuard({ quickstartUrl }: { quickstartUrl: string }) {
  const [refusedAt, setRefusedAt] = useState<number | null>(null);

  useEffect(() => {
    const onSubmit = (event: SubmitEvent) => {
      const form = event.target;
      if (!(form instanceof HTMLFormElement) || form.hasAttribute("data-sandbox-allow")) return;
      if (onlyNavigates(form, event.submitter)) return;
      event.preventDefault();
      event.stopImmediatePropagation();
      setRefusedAt(Date.now());
    };
    // On the window, in the capture phase: before React's own listener sees the event.
    window.addEventListener("submit", onSubmit, true);
    return () => window.removeEventListener("submit", onSubmit, true);
  }, []);

  useEffect(() => {
    if (refusedAt === null) return;
    const timer = setTimeout(() => setRefusedAt(null), 6000);
    return () => clearTimeout(timer);
  }, [refusedAt]);

  return (
    <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-4 z-[60] flex justify-center px-4">
      {refusedAt !== null && (
        <p key={refusedAt} className="drawer-fade pointer-events-auto max-w-md rounded-lg border border-border-strong bg-surface px-4 py-2.5 text-[13px] text-text shadow-panel">
          The sandbox is read-only, so nothing changed.{" "}
          <a href={quickstartUrl} className="underline underline-offset-2 hover:text-text-2">Run your own Memvine</a>{" "}
          to keep, correct and forget memory.
        </p>
      )}
    </div>
  );
}
