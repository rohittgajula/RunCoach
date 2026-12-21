import { apiBlob } from './auth'

/**
 * Fetch an authenticated file and hand it to the phone: the share sheet where the
 * browser can share files (save to Files, send to a chat app or an AI app), else a
 * normal download. Returns how it went out.
 */
export async function downloadFile(path: string, filename: string, type: string): Promise<'shared' | 'downloaded' | 'cancelled'> {
  const blob = await apiBlob(path)
  const file = new File([blob], filename, { type })
  const nav = navigator as Navigator & { canShare?: (d: ShareData) => boolean }
  const touch = typeof window !== 'undefined' && window.matchMedia?.('(pointer: coarse)').matches
  if (touch && nav.share && nav.canShare?.({ files: [file] })) {
    try {
      await nav.share({ files: [file], title: filename })
      return 'shared'
    } catch (e) {
      if ((e as Error)?.name === 'AbortError') return 'cancelled'
      // Some browsers refuse a type they can't share: fall through to a download.
    }
  }
  const url = URL.createObjectURL(file)
  const a = document.createElement('a')
  a.href = url
  a.download = filename
  document.body.appendChild(a)
  a.click()
  a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 10_000)
  return 'downloaded'
}
