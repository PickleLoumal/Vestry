import { useEffect, useState } from 'react'

import type { ChatImageAttachment } from '@/components/chat/chatTurnQueue'
import { customFetchBlob } from '@/shared/api/fetcher'

export function useChatAttachmentImageUrl(image: ChatImageAttachment): string | null {
  const [url, setUrl] = useState<string | null>(image.previewUrl ?? null)

  useEffect(() => {
    if (image.previewUrl) {
      setUrl(image.previewUrl)
      return
    }
    const controller = new AbortController()
    let objectUrl: string | null = null
    void customFetchBlob(
      image.contentHref,
      { sha256: image.sha256, byteLength: image.byteLength },
      {},
      controller.signal
    )
      .then((blob) => {
        if (controller.signal.aborted) return
        objectUrl = URL.createObjectURL(blob)
        setUrl(objectUrl)
      })
      .catch(() => {
        if (!controller.signal.aborted) setUrl(null)
      })
    return () => {
      controller.abort()
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [image.byteLength, image.contentHref, image.previewUrl, image.sha256])

  return url
}
