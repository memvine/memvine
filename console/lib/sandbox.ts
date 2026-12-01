// The public sandbox: the console on its built-in sample data, open to anyone, with nothing to
// sign in to and nothing that can be changed. MEMVINE_SANDBOX=1 with MEMVINE_API_URL unset.
// A console with a server behind it is never a sandbox, whatever MEMVINE_SANDBOX says.
//
// Everyone who visits reads the same store, so the sandbox refuses every write (lib/api.ts names
// the reads it allows): nothing one visitor types can reach another.
export const isSandbox = !process.env.MEMVINE_API_URL && Boolean(process.env.MEMVINE_SANDBOX);

export const SANDBOX_READ_ONLY = "The sandbox is read-only, so nothing changed.";

/** Where the sandbox sends people who want to do what it cannot. */
export const QUICKSTART_URL = "https://github.com/memvine/memvine#quick-start";
