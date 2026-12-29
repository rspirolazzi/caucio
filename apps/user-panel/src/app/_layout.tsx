import { Inter_400Regular } from "@expo-google-fonts/inter/400Regular";
import { Inter_600SemiBold } from "@expo-google-fonts/inter/600SemiBold";
import { JetBrainsMono_400Regular } from "@expo-google-fonts/jetbrains-mono/400Regular";
import { SpaceGrotesk_700Bold } from "@expo-google-fonts/space-grotesk/700Bold";
import { useFonts } from "expo-font";
import { Stack } from "expo-router";
import { StatusBar } from "react-native";
import { colors } from "@/components/theme";

export default function RootLayout() {
  const [loaded, failed] = useFonts({
    Inter_400Regular,
    Inter_600SemiBold,
    JetBrainsMono_400Regular,
    SpaceGrotesk_700Bold,
  });
  // Without its fonts it is less pretty, but orders can still be served.
  if (!loaded && !failed) return null;
  return (
    <>
      <StatusBar barStyle="dark-content" />
      <Stack
        screenOptions={{
          headerShown: false,
          title: "Caucio",
          contentStyle: { backgroundColor: colors.neutral50 },
        }}
      />
    </>
  );
}
