/** For a button that cannot be used now: it says why, does nothing, and keeps the focus. */
export const blocked = (reasonId: string | undefined, onClick: () => void) => ({
  "aria-disabled": reasonId ? true : undefined,
  "aria-describedby": reasonId,
  onClick: () => {
    if (!reasonId) onClick();
  },
});
