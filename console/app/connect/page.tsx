import { PlugZap } from "lucide-react";
import { CopyButton } from "@/components/client";
import { ButtonLink, Card, PageHeader } from "@/components/ui";
import { currentProject, isSandbox, listKeys, listProjects, publicApiUrl, viewerEmail } from "@/lib/api";
import { QUICKSTART_URL } from "@/lib/sandbox";
import { ConnectFlow } from "./ConnectFlow";

// "Connect your agent": pick the project, get your own key, paste the steps for your client,
// and watch for the first session. Written so a teammate can set up without help.
const RUN_YOUR_OWN = "git clone https://github.com/memvine/memvine && cd memvine\n./deploy/quickstart.sh";

/** In the sandbox there is no server for an agent to send to: say how to get one. */
function RunYourOwn() {
  return (
    <>
      <PageHeader
        icon={PlugZap}
        title="Connect your agent"
        description="The sandbox has no server behind it, so there is nothing here for an agent to connect to. Your own Memvine takes one command."
      />
      <Card className="max-w-2xl px-4 py-4 sm:px-5">
        <p className="text-[13.5px] text-text">With Docker running:</p>
        <div className="mt-2 flex items-start gap-2 rounded-lg border border-border bg-surface-2 px-3 py-2.5">
          <pre className="scroll-quiet min-w-0 flex-1 overflow-x-auto font-mono text-[12.5px] leading-relaxed text-text">{RUN_YOUR_OWN}</pre>
          <CopyButton value={RUN_YOUR_OWN} label="Copy commands" />
        </div>
        <p className="mt-3 text-[13px] text-text-2">
          It starts Memvine on your machine and prints the console&apos;s address, a key to sign in with, and the command
          that connects Claude Code with your project&apos;s key already in it.
        </p>
        <div className="mt-4"><ButtonLink href={QUICKSTART_URL} variant="primary">Quick start on GitHub</ButtonLink></div>
      </Card>
    </>
  );
}

export default async function ConnectPage() {
  if (isSandbox) return <RunYourOwn />;
  const [project, projects, email] = await Promise.all([currentProject(), listProjects(), viewerEmail()]);
  const keys = await listKeys(project.slug);
  const live = keys.filter((k) => !k.revokedAt);
  // Your key: the newest live key you created. Keys made before keys had creators (or by an
  // organization key) belong to nobody, so a teammate is offered a key of their own.
  const mine = live.find((k) => k.createdByEmail && k.createdByEmail.toLowerCase() === email.toLowerCase()) ?? null;

  return (
    <>
      <PageHeader
        icon={PlugZap}
        title="Connect your agent"
        description="Four steps, about two minutes. Your agent's sessions become shared memory for this project, and every new session starts briefed from it."
      />
      <ConnectFlow
        key={project.slug}
        project={{ slug: project.slug, name: project.name }}
        projects={projects.map((p) => ({ slug: p.slug, name: p.name }))}
        apiUrl={publicApiUrl()}
        email={email}
        mine={mine && { id: mine.id, name: mine.name, masked: mine.masked, createdAt: mine.createdAt }}
        otherKeys={live.length - (mine ? 1 : 0)}
      />
    </>
  );
}
