import { Link } from "react-router";

export function loader() {
  throw new Response("Not found", { status: 404 });
}

export function meta() {
  return [{ title: "Page not found — Vestry Docs" }];
}

export default function NotFound() {
  return (
    <main
      className="relative grid min-h-dvh place-items-center overflow-hidden bg-[#FBFBFC] px-6 py-12 font-sans text-zinc-950 antialiased"
      data-testid="docs-not-found"
    >
      <section className="relative flex w-full max-w-[320px] flex-col items-center text-center">
        <div
          className="text-[32px] font-medium leading-none tracking-[-0.04em] text-zinc-400"
          aria-hidden="true"
        >
          404
        </div>
        <h1 className="mt-3 text-balance text-[20px] font-medium tracking-[-0.02em] text-zinc-900">
          Page not found
        </h1>
        <p className="mt-3 text-[13px] leading-5 tracking-tight text-zinc-500">
          The page you’re looking for may have moved or no longer exists.
        </p>
        <Link
          className="mt-6 inline-flex h-8 min-w-28 items-center justify-center rounded-full bg-zinc-900 px-4 text-[13px] font-medium tracking-tight text-white transition-colors hover:bg-zinc-800 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-zinc-900/10 focus-visible:ring-offset-2 focus-visible:ring-offset-[#FBFBFC]"
          to="/docs"
        >
          Back to home
        </Link>
      </section>
    </main>
  );
}
