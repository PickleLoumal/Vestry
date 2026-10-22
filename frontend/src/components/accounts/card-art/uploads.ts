const PREFIX = 'vestry:uploaded-card-art:'
const ID_PREFIX = 'uploaded:'
const MAX_FILE_SIZE = 10 * 1024 * 1024
const MAX_IMAGE_LENGTH = 1024 * 1024

type UploadedCardArtwork = { id: string; name: string; image: string }
// At most eight image strings plus their parsed values. Compare the stored
// string on access so removals/edits in another window never leave stale art.
const parsedUploads = new Map<string, { raw: string; art: UploadedCardArtwork }>()

export function readUploadedCardArtwork(id: string): UploadedCardArtwork | undefined {
  if (!id.startsWith(ID_PREFIX)) return undefined
  try {
    const raw = localStorage.getItem(`${PREFIX}${id}`) ?? 'null'
    const cached = parsedUploads.get(id)
    parsedUploads.delete(id)
    if (cached?.raw === raw) {
      parsedUploads.set(id, cached)
      return cached.art
    }
    const art = JSON.parse(raw)
    if (
      art?.id === id &&
      typeof art.name === 'string' &&
      typeof art.image === 'string' &&
      art.image.startsWith('data:image/webp;base64,') &&
      art.image.length <= MAX_IMAGE_LENGTH
    ) {
      parsedUploads.set(id, { raw, art })
      if (parsedUploads.size > 8) {
        const oldest = parsedUploads.keys().next().value
        if (oldest !== undefined) parsedUploads.delete(oldest)
      }
      return art
    }
  } catch {
    // Missing or unreadable uploads use the same default face as stale catalogue IDs.
  }
  return undefined
}

export function removeUploadedCardArtwork(id: string) {
  localStorage.removeItem(`${PREFIX}${id}`)
  parsedUploads.delete(id)
}

export async function uploadCardArtwork(file: File): Promise<string> {
  if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type)) {
    throw new Error('Choose a PNG, JPG or WebP image.')
  }
  if (file.size > MAX_FILE_SIZE) throw new Error('Choose an image smaller than 10 MB.')

  const source = await new Promise<string>((resolve, reject) => {
    const reader = new FileReader()
    reader.onload = () => resolve(String(reader.result))
    reader.onerror = () => reject(new Error('Unable to read this image. Try another file.'))
    reader.readAsDataURL(file)
  })
  const image = await new Promise<HTMLImageElement>((resolve, reject) => {
    const image = new Image()
    image.onload = () => resolve(image)
    image.onerror = () => reject(new Error('Unable to open this image. Try another file.'))
    image.src = source
  })
  if (!image.naturalWidth || !image.naturalHeight) {
    throw new Error('Unable to open this image. Try another file.')
  }
  const scale = Math.min(1, 1600 / image.naturalWidth, 1000 / image.naturalHeight)
  const canvas = document.createElement('canvas')
  canvas.width = Math.max(1, Math.round(image.naturalWidth * scale))
  canvas.height = Math.max(1, Math.round(image.naturalHeight * scale))
  const context = canvas.getContext('2d')
  if (!context) throw new Error('Unable to prepare this image. Try again.')
  context.drawImage(image, 0, 0, canvas.width, canvas.height)
  const dataUrl = canvas.toDataURL('image/webp', 0.9)
  if (!dataUrl.startsWith('data:image/webp;base64,') || dataUrl.length > MAX_IMAGE_LENGTH) {
    throw new Error('This image is too large to save. Choose a smaller image.')
  }
  const art: UploadedCardArtwork = {
    id: `${ID_PREFIX}${crypto.randomUUID()}`,
    name: file.name.replace(/\.[^.]+$/, '') || 'Your card face',
    image: dataUrl,
  }
  try {
    localStorage.setItem(`${PREFIX}${art.id}`, JSON.stringify(art))
  } catch {
    throw new Error('Unable to save your card image on this device. Please try again.')
  }
  return art.id
}
