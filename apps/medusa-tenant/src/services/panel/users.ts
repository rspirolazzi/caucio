import type { Pool } from "pg"
import { type PanelAction, recordActivity } from "../../lib/panel-activity"
import type { PanelContext } from "../../lib/panel-routes"
import type { PanelSession } from "../../lib/panel-session"
import { type MerchantAuthor, PanelUserError } from "../../lib/panel-users"

/**
 * Makes a change of the team. The change records itself in its transaction, and here is
 * recorded the one that was not accepted, which has none.
 */
export async function asMerchant<T>(
  { pool, session, reference }: Pick<PanelContext, "reference"> & { pool: Pool; session: PanelSession },
  { action, target }: { action: PanelAction; target?: string },
  change: (author: MerchantAuthor) => Promise<T>
): Promise<T> {
  const author = { id: session.user.id, reference }
  try {
    return await change(author)
  } catch (error) {
    if (error instanceof PanelUserError) {
      const entry = { actorId: author.id, action, target, reference } as const
      await recordActivity(pool, { ...entry, result: "rejected", errorCode: error.code })
    }
    throw error
  }
}
