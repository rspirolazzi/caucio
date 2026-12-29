/** What Metro gives for a sound: an address on the web, a number on a phone. */
declare module "*.mp3" {
  const source: string | number;
  export default source;
}
