"use client";
// A server with no model yet (npx memvine lets a person choose none): search works, learning and
// written answers wait. Said before they try either, with a memory they can write themselves.
import Link from "next/link";
import { useActionState } from "react";
import { writeMemory, type WriteState } from "@/app/actions";
import { button, ButtonLink, Card, FormError, inputClass } from "./ui";
import { Receipt } from "./Receipt";

export function NoModelNotice({ step }: { step: string | null }) {
  return (
    <div className="mb-6 rounded-lg border border-border bg-surface px-4 py-3 text-[13px]">
      <p className="font-medium text-text">Search only: no model chosen yet</p>
      <p className="mt-0.5 text-text-2">
        The memory you have is searched and given to your agents. New sessions are kept, and turn into memory once there is a model.
        {step && ` ${step[0].toUpperCase()}${step.slice(1)}.`}
      </p>
    </div>
  );
}

/** Two steps that work without a model: save a memory, then ask about it. */
export function WriteMemory() {
  const [state, action, pending] = useActionState<WriteState, FormData>(writeMemory, {});
  return (
    <Card>
      <form action={action} className="px-4 py-4 sm:px-5">
        <label htmlFor="statement" className="block text-[14px] font-medium text-text">Write a memory yourself</label>
        <p className="mt-1 text-[12.5px] text-text-3">One thing an agent could not find in your code. It is saved as you write it, with no model.</p>
        <textarea id="statement" name="statement" rows={3} defaultValue={state.statement} key={state.memory?.id ?? "new"}
                  placeholder="We deploy with make deploy, never with kubectl, because the script also runs the migrations."
                  className={`${inputClass} mt-3 resize-y leading-relaxed`} />
        <div className="mt-3 flex items-center gap-3">
          <button type="submit" disabled={pending} className={button("primary")}>{pending ? "Saving…" : "Save memory"}</button>
          {state.error && !pending && <FormError>{state.error}</FormError>}
        </div>
      </form>
      {state.memory && !pending && (
        <div className="border-t border-border px-4 py-3 sm:px-5" aria-live="polite">
          <Receipt m={state.memory} showCategory />
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <ButtonLink href="/playground" variant="secondary">Ask about it</ButtonLink>
            <Link href="/connect" className="text-[12.5px] text-text-3 underline underline-offset-2 hover:text-text">or connect an agent, which will be given it</Link>
          </div>
        </div>
      )}
    </Card>
  );
}
