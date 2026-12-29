/**
 * Identifies one decision of the person, so that sending it again does not repeat it. It is not a
 * secret. `crypto.randomUUID` does not exist in the phone nor in a web page without HTTPS.
 */
export function newKey(): string {
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (letter) => {
    const digit = Math.floor(Math.random() * 16);
    return (letter === "x" ? digit : (digit % 4) + 8).toString(16);
  });
}
