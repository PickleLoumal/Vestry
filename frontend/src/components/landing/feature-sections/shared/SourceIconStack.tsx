export function SourceIconStack({
  domains,
  count,
}: {
  domains: readonly string[]
  count: number
}) {
  return (
    <div className="flex items-center gap-2 text-[11px] tracking-tight text-subtle">
      <div className="flex items-center">
        {domains.map((domain, i) => (
          <span
            key={domain}
            title={domain}
            className={`inline-flex size-4 items-center justify-center overflow-hidden rounded-full bg-background ring-1 ring-foreground/10 ${
              i > 0 ? '-ml-1' : ''
            }`}
            style={{ zIndex: domains.length - i }}
          >
            <img
              src={`https://www.google.com/s2/favicons?sz=64&domain=${domain}`}
              alt=""
              className="size-full object-cover"
              loading="lazy"
              aria-hidden
            />
          </span>
        ))}
      </div>
      {count} sources
    </div>
  )
}
