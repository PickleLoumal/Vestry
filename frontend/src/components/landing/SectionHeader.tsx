import { Badge } from '../common'

export interface SectionHeaderProps {
  badge?: string
  title: string
  desc: string
}

export function SectionHeader({ badge, title, desc }: SectionHeaderProps) {
  return (
    <div className="mb-20 max-w-3xl">
      {badge && (
        <div className="mb-6">
          <Badge>{badge}</Badge>
        </div>
      )}
      <h2 className="text-5xl md:text-6xl font-sans tracking-tight mb-6 text-brown-900">{title}</h2>
      <p className="text-xl text-brown-800/60 font-sans leading-relaxed max-w-2xl">{desc}</p>
    </div>
  )
}
