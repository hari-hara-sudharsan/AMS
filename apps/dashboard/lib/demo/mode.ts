/** Client-only preview / synthetic portfolio mode (never enabled in production by default). */
export function isAmsPreviewMode(): boolean {
  return process.env.NEXT_PUBLIC_AMS_DEMO_MODE === 'true'
}
