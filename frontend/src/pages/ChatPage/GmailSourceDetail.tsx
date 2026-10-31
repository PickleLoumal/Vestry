import { GmailAttachmentButton } from './GmailAttachmentButton'
import { PluginLogo } from '@/components/plugins/PluginLogo'
import { AnswerMarkdown } from '@/components/widgets/AnswerMarkdownView'
import { answerPresentation } from '@/components/widgets/answerPresentation'
import { GMAIL_PRESENTATION } from '@/lib/pluginPresentation'
import { gmailPreview, type GmailPreview } from '@/lib/gmailPreview'
import { useUserAuth } from '@/contexts/UserAuthContext'
import { previewMessagePluginsGmailMessagesMessageIdGet } from '@/shared/api/generated/endpoints/gmail-connection/gmail-connection'
import { useQuery } from '@tanstack/react-query'
import { useMemo, useState } from 'react'
import { VestryIcon } from '@/components/icons/VestryIcon'

function mailDocumentHead(loadRemote: boolean) {
  return `<!doctype html><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; img-src ${loadRemote ? 'https: http: data:' : 'data:'}; style-src 'unsafe-inline'; font-src data:; base-uri 'none'; form-action 'none'">
<meta name="referrer" content="no-referrer"><base target="_blank">
<style>html{color-scheme:light}body{margin:0;padding:12px;overflow-wrap:anywhere}img{max-width:100%;height:auto}table{max-width:100%}${loadRemote ? '' : 'img:not([src^="data:"]){display:none!important}'}</style>`
}

function containsRemoteImages(part: GmailPreview['body'][number]): boolean {
  if (!part.html) return /!\[/.test(part.text)
  // Template content is inert: inspecting it must not start image requests.
  const template = document.createElement('template')
  template.innerHTML = part.text
  return [...template.content.querySelectorAll('img, source, [background], [style], style')].some(element => {
    if (['src', 'srcset', 'background'].some(name => {
      const source = element.getAttribute(name)?.trim()
      return source && !source.startsWith('data:')
    })) return true
    const css = element.tagName === 'STYLE' ? element.textContent || '' : element.getAttribute('style') || ''
    return [...css.matchAll(/url\(\s*(['"]?)(.*?)\1\s*\)/gi)]
      .some(([, , source]) => !source.trim().startsWith('data:'))
  })
}

function MailBody({ parts }: { parts: GmailPreview['body'] }) {
  const [loadRemote, setLoadRemote] = useState(false)
  const hasRemoteImages = useMemo(() => parts.some(containsRemoteImages), [parts])
  return <>
    {hasRemoteImages && !loadRemote && <div className="mb-4 flex flex-wrap items-center gap-x-3 gap-y-1 rounded-full bg-surface-soft px-4 py-1.5" role="note">
      <VestryIcon name="cloud" size={18} className="shrink-0 text-primary-ink" />
      <span className="min-w-0 flex-1">This message contains remote content.</span>
      <button type="button" className="shrink-0 rounded-full bg-primary/10 px-2.5 py-0.5 text-sm font-medium text-primary-ink transition-colors hover:bg-primary/15 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        onClick={() => setLoadRemote(true)}>Load Remote Content</button>
    </div>}
    {parts.map((part, index) => part.html ? (
    <iframe
      key={index}
      title="Email content"
      className="h-[70vh] min-h-80 w-full border-0 bg-white"
      sandbox="allow-popups allow-popups-to-escape-sandbox"
      referrerPolicy="no-referrer"
      srcDoc={mailDocumentHead(loadRemote) + part.text}
    />
  ) : (
    <div key={index} className="vestry-chat-markdown min-w-0">
      <div className={`${answerPresentation.article} break-words [overflow-wrap:anywhere] [&_p]:whitespace-pre-line [&_li]:whitespace-pre-line [&_table]:block [&_table]:overflow-x-auto`}>
        <AnswerMarkdown math={false} components={{
          img: ({ src, alt }) => loadRemote || src?.startsWith('data:')
            ? <img src={src} alt={alt ?? ''} loading="lazy" referrerPolicy="no-referrer" className="my-3 h-auto max-w-full" />
            : null,
        }}>{part.text}</AnswerMarkdown>
      </div>
    </div>
  ))}</>
}

export function GmailSourceDetail({ mail: snapshot }: { mail: GmailPreview }) {
  const { me } = useUserAuth()
  const preview = useQuery({
    queryKey: ['gmail-message', me?.id, snapshot.url ?? snapshot.id],
    queryFn: ({ signal }) => previewMessagePluginsGmailMessagesMessageIdGet(snapshot.id, { signal }),
    enabled: Boolean(me?.id && snapshot.body.length === 0),
    retry: false,
    staleTime: 5 * 60 * 1000,
    refetchOnWindowFocus: false,
  })
  const fetched = useMemo(() => preview.data ? gmailPreview({ ...preview.data }) : null, [preview.data])
  const mail = snapshot.body.length > 0 ? snapshot : fetched ?? snapshot
  const body = mail.body.length > 0
  const date = new Date(mail.date)
  const metadata = [
    ['From', mail.from], ['To', mail.to], ['Cc', mail.cc],
    ['Date', Number.isNaN(date.getTime()) ? mail.date : date.toLocaleString()],
  ].filter(([, value]) => Boolean(value))
  return (
    <div className="space-y-5 text-sm">
      <header className="space-y-3">
        <div className="flex items-center gap-2 text-subtle">
          <PluginLogo plugin={GMAIL_PRESENTATION} size="mention" decorative />
          <span>Gmail</span>
          {mail.url && <a className="ml-auto hover:underline" href={mail.url} target="_blank" rel="noopener noreferrer">Open in Gmail</a>}
        </div>
        <h2 className="break-words text-base font-medium text-strong">{mail.subject}</h2>
        <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-3 gap-y-1">
          {metadata.map(([name, value]) => <div key={name} className="contents">
            <dt className="text-subtle">{name}</dt>
            <dd className="break-words [overflow-wrap:anywhere]">{value}</dd>
          </div>)}
        </dl>
      </header>
      <section aria-label={body ? 'Email body' : 'Email preview'} className="border-t border-border pt-4">
        {!body && preview.isFetching && <p role="status" className="mb-3 text-subtle">Loading email…</p>}
        {!body && preview.isError && <div role="alert" className="mb-3 space-y-2 text-subtle">
          <p>Could not load this email. {preview.error.message}</p>
          <button type="button" className="underline underline-offset-4" onClick={() => void preview.refetch()}>Retry</button>
        </div>}
        {!body && !preview.isFetching && !preview.isError && preview.isSuccess && <p className="mb-3 text-subtle">This email has no text body.</p>}
        {body ? <MailBody key={mail.url ?? mail.id} parts={mail.body} /> : mail.snippet && <p className="whitespace-pre-wrap break-words">{mail.snippet}</p>}
      </section>
      {mail.attachments.length > 0 && <ul aria-label="Attachments" className="space-y-2 border-t border-border pt-4">
        {mail.attachments.map((file, index) => {
          return <li key={`${file.name}:${index}`} className="flex min-w-0 items-center gap-[3px]">
            <GmailAttachmentButton attachment={{ ...file, messageId: mail.id }} />
          </li>
        })}
      </ul>}
    </div>
  )
}
