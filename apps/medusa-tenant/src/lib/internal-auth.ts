import type { MedusaRequest, MedusaResponse } from "@medusajs/framework/http"

export function authorizeInternal(
  req: MedusaRequest,
  res: MedusaResponse
): boolean {
  const expected = process.env.MEDUSA_INTERNAL_TOKEN
  const provided = req.headers["x-internal-token"]
  if (!expected || provided !== expected) {
    res.status(401).json({
      code: "UNAUTHORIZED",
      message: "Invalid internal token",
    })
    return false
  }
  return true
}
