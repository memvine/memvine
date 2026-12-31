import Link from "next/link";
import { MessageCircleQuestion, Plus } from "lucide-react";
import { NoModelNotice, WriteMemory } from "@/components/NoModel";
import { PasteBox } from "@/components/PasteBox";
import { LoadSampleButton } from "@/components/SampleData";
import { cx, PageHeader } from "@/components/ui";
import { currentProject, isLive, isSandbox, modelState } from "@/lib/api";
import { RecallForm } from "./RecallForm";

/** Ask memory a question, or Add to it by hand: the paste box the empty home opens on. */
export default async function PlaygroundPage({ searchParams }: { searchParams: Promise<{ tab?: string }> }) {
  const [project, model] = await Promise.all([currentProject(), modelState()]);
  // Adding is a write, and the sandbox has no model to read what is pasted: it only asks.
  const add = !isSandbox && (await searchParams).tab === "add";
  const empty = Boolean(project.slug) && project.memoryCount === 0 && project.sourceCount === 0;
  // The example questions are about the sample memory: they mean nothing to a project without it.
  const sample = isSandbox || !isLive || (project.sampleSourceCount ?? 0) > 0;
  return (
    <>
      <PageHeader
        icon={add ? Plus : MessageCircleQuestion}
        title={add ? "Add to memory" : "Ask memory"}
        description={isSandbox
          ? "Ask a question and see the briefing an agent would receive for it: the memories in it, the pages of work around them and the standing instructions."
          : !model.ready
          ? add ? "Save something your agents should know." : "Ask a question and see the memories an agent would be given for it."
          : add
          ? "Paste what was said and see what memory keeps from it, fact by fact, with the edges to what it already knew."
          : "Ask a question and read the answer, written only from this project's memory. Underneath is what it was based on: the briefing an agent would receive for the same question, the memories in it and the standing instructions."}
      />
      {isSandbox && (
        <p className="mb-6 max-w-3xl rounded-lg border border-border bg-surface px-4 py-3 text-[13px] text-text-2">
          In the sandbox, recall matches a question to memories by the words they share, and no answer is written.
          A Memvine server finds the memories closest in meaning, then a small model picks the ones the question needs.
        </p>
      )}
      {!isSandbox && (
        <nav aria-label="Ask or add" className="mb-6 inline-flex rounded-lg border border-border p-0.5">
          {([["Ask", "/playground", !add, MessageCircleQuestion], ["Add", "/playground?tab=add", add, Plus]] as const).map(([label, href, on, Icon]) => (
            <Link key={label} href={href} aria-current={on ? "page" : undefined}
                  className={cx("inline-flex h-7 items-center gap-1.5 rounded-md px-3 text-[12.5px] font-medium transition-colors",
                    on ? "bg-surface-3 text-text" : "text-text-3 hover:text-text")}>
              <Icon className="size-3.5" aria-hidden /> {label}
            </Link>
          ))}
        </nav>
      )}
      {!model.ready && <div className="max-w-4xl"><NoModelNotice step={model.step} /></div>}
      {add ? (
        <div className="max-w-4xl">{model.ready ? <PasteBox mode="add" /> : <WriteMemory />}</div>
      ) : (
        <>
          {empty && (
            <div className="mb-6 flex flex-wrap items-center gap-x-4 gap-y-3 rounded-lg border border-border bg-surface px-4 py-3 text-[13px]">
              <div className="min-w-0 flex-1">
                <p className="font-medium text-text">This project has no memory yet</p>
                <p className="mt-0.5 text-text-2">
                  Load the sample to have questions to try: a moved launch date, a dropped class, and two people
                  disagreeing about weekend escalations. Or <Link href="/playground?tab=add" className="underline underline-offset-2 hover:text-text">add</Link> something of your own.
                </p>
              </div>
              <LoadSampleButton variant="secondary" />
            </div>
          )}
          <RecallForm sample={sample} />
        </>
      )}
    </>
  );
}
