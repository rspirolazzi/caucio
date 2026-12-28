import { randomBytes, scrypt, timingSafeEqual } from "node:crypto"

// Each hash takes 32 MB, so that several at once fit in the memory of the container.
const N = 2 ** 15
const R = 8
const P = 3
const KEY_LENGTH = 32

const MIN_LENGTH = 12
const MAX_LENGTH = 128

function derive(password: string, salt: Buffer, n: number, r: number, p: number): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    scrypt(password, salt, KEY_LENGTH, { N: n, r, p, maxmem: 2 ** 26 }, (error, key) =>
      error ? reject(error) : resolve(key)
    )
  })
}

const encode = (salt: Buffer, key: Buffer) =>
  ["scrypt", N, R, P, salt.toString("base64"), key.toString("base64")].join("$")

/** Costs the same as a real one and no password matches it. */
export const UNKNOWN_USER_HASH = encode(Buffer.alloc(16), Buffer.alloc(KEY_LENGTH))

export async function hashPassword(password: string): Promise<string> {
  const salt = randomBytes(16)
  return encode(salt, await derive(password, salt, N, R, P))
}

export async function verifyPassword(password: string, stored: string): Promise<boolean> {
  // The hashes of older versions belong to passwords that nobody received.
  const known = stored.startsWith("scrypt$")
  const [, n, r, p, salt, key] = (known ? stored : UNKNOWN_USER_HASH).split("$")
  const derived = await derive(password, Buffer.from(salt, "base64"), Number(n), Number(r), Number(p))
  return timingSafeEqual(derived, Buffer.from(key, "base64")) && known
}

export function isAcceptablePassword(value: unknown): value is string {
  return typeof value === "string" && value.length >= MIN_LENGTH && value.length <= MAX_LENGTH
}
