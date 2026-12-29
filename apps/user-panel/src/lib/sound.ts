import { type AudioPlayer, createAudioPlayer } from "expo-audio";
import source from "../../assets/notice.mp3";

let player: AudioPlayer | undefined;

/** A browser can forbid it until the person touches the page. The notice is also seen, so it is not told. */
export async function playNotice(): Promise<void> {
  try {
    player ??= createAudioPlayer(source);
    // It stays at the end after each time.
    await player.seekTo(0);
    player.play();
  } catch {
    // Without a device to sound.
  }
}
