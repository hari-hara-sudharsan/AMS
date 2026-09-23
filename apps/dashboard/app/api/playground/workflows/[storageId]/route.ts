import { proxyFetch, serviceBase } from '../../../_proxy'

/** DELETE /api/playground/workflows/{storageId} — remove a saved workflow. */
export async function DELETE(
  _request: Request,
  { params }: { params: Promise<{ storageId: string }> },
) {
  const { storageId } = await params
  const url = new URL(
    `/playground/workflows/${encodeURIComponent(storageId)}`,
    serviceBase('CONTROL_PLANE_URL'),
  )
  return proxyFetch(url.toString(), { method: 'DELETE' })
}
