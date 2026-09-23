import { proxyFetchSafe, serviceBase } from '../_proxy'

export const dynamic = 'force-dynamic'

/**
 * BFF proxy for the AIE's gateway-derived model registry
 * (`GET /models/registry`): model→tier map, tier ladder and per-1M pricing.
 * The AIE holds the gateway credentials and fails open to its static tables,
 * so this route never needs LITELLM_MASTER_KEY. Safe variant: returns 200
 * with null body when the AIE is down — the dashboard then keeps using the
 * static pricing table in lib/modelPricing.ts.
 */
export async function GET() {
  return proxyFetchSafe(new URL('/models/registry', serviceBase('AIE_SERVICE_URL')).toString())
}
