import { timingSafeEqual } from "node:crypto";
import { readFileSync, rmSync } from "node:fs";
import { NextResponse, type NextRequest } from "next/server";

export const dynamic = "force-dynamic";

// Signs in the person who runs Memvine on their own machine, without a key to paste. `npx memvine`
// starts this console with MEMVINE_LOCAL_SIGNIN naming a file only that person can read; to open
// the console it writes a one-use code and the organization key there, and opens this address
// with the code. A match within the time given sets the same cookie the sign-in form sets, and the
// file is removed. Nothing else sets that variable, so everywhere else this address only leads to
// the sign-in page. The redirects are relative for the reason given in /logout.
export async function GET(request: NextRequest) {
  const to = (path: string) => new NextResponse(null, { status: 303, headers: { Location: path, "Referrer-Policy": "no-referrer" } });
  const file = process.env.MEMVINE_LOCAL_SIGNIN;
  const code = request.nextUrl.searchParams.get("code") ?? "";
  if (!file || !code) return to("/login");
  let saved: { code?: unknown; key?: unknown; expires?: unknown; project?: unknown };
  try {
    saved = JSON.parse(readFileSync(file, "utf8"));
  } catch {
    return to("/login");  // no link is waiting, or it was used
  }
  const given = Buffer.from(code);
  const wanted = Buffer.from(typeof saved.code === "string" ? saved.code : "");
  const fresh = typeof saved.expires === "number" && Date.now() < saved.expires;
  if (!fresh) rmSync(file, { force: true });
  // A wrong code leaves the file: another page guessing must not use up the person's link.
  if (!fresh || wanted.length < 32 || given.length !== wanted.length || !timingSafeEqual(given, wanted)
      || typeof saved.key !== "string" || !saved.key.startsWith("mv_mk_")) return to("/login");
  rmSync(file, { force: true });
  const response = to("/");
  response.cookies.set("mv_key", saved.key, {
    httpOnly: true, sameSite: "lax", path: "/", maxAge: 60 * 60 * 24 * 30,
    secure: process.env.NODE_ENV === "production" && !process.env.MEMVINE_INSECURE_COOKIES,
  });
  // The project to open on, when the link names one (the person's own, the first time); otherwise
  // the browser keeps the project it last had open. A name the organization does not have is
  // ignored by the console, which then opens the first project.
  if (typeof saved.project === "string" && /^[a-z0-9-]{1,60}$/.test(saved.project)) {
    response.cookies.set("mv_project", saved.project, { path: "/", sameSite: "lax" });
  }
  return response;
}
