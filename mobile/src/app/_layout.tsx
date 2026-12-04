/**
 * Root Layout for Sakura Mobile — GestureHandlerRootView, неблокирующая загрузка Orbitron + Inter,
 * привязка keepScreenAwake и ErrorBoundary.
 */

import {
  Inter_400Regular,
  Inter_500Medium,
  Inter_600SemiBold,
  Inter_700Bold,
} from '@expo-google-fonts/inter';
import {
  Orbitron_500Medium,
  Orbitron_600SemiBold,
  Orbitron_700Bold,
  Orbitron_800ExtraBold,
} from '@expo-google-fonts/orbitron';
import { useFonts } from 'expo-font';
import { DarkTheme, Stack, ThemeProvider } from 'expo-router';
import * as SplashScreen from 'expo-splash-screen';
import { StatusBar } from 'expo-status-bar';
import React, { Component, useEffect } from 'react';
import { Platform, ScrollView, StyleSheet, Text, View } from 'react-native';
import { GestureHandlerRootView } from 'react-native-gesture-handler';
import { setKeepScreenAwake } from '../../modules/sakura-wake';
import { AppShell } from '../components/ui/AppShell';
import { SakuraColors } from '../constants/colors';
import { SakuraFonts } from '../constants/fonts';
import { startWatchBridge, stopWatchBridge } from '../services/watchBridge';
import { usePhoneSettingsStore } from '../stores/usePhoneSettingsStore';

class AppErrorBoundary extends Component<
  { children: React.ReactNode },
  { error: Error | null }
> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  render() {
    if (this.state.error) {
      return (
        <View style={errStyles.box}>
          <Text style={errStyles.title}>Ошибка интерфейса Сакуры</Text>
          <ScrollView>
            <Text style={errStyles.msg}>{this.state.error.message}</Text>
            <Text style={errStyles.stack}>{this.state.error.stack}</Text>
          </ScrollView>
        </View>
      );
    }
    return this.props.children;
  }
}

export default function RootLayout() {
  const [fontsLoaded, fontError] = useFonts({
    Orbitron_500Medium,
    Orbitron_600SemiBold,
    Orbitron_700Bold,
    Orbitron_800ExtraBold,
    Inter_400Regular,
    Inter_500Medium,
    Inter_600SemiBold,
    Inter_700Bold,
  });
  const fontsReady = fontsLoaded || Boolean(fontError);

  const keepScreenAwake = usePhoneSettingsStore((s) => s.keepScreenAwake);

  useEffect(() => {
    console.log('[SakuraMobile] RootLayout mounted');
    startWatchBridge();
    return () => stopWatchBridge();
  }, []);

  useEffect(() => {
    if (fontsReady) {
      void SplashScreen.hideAsync().catch(() => {});
    }
  }, [fontsReady]);

  useEffect(() => {
    if (Platform.OS === 'android') {
      setKeepScreenAwake(keepScreenAwake);
    }
  }, [keepScreenAwake]);

  if (!fontsReady) {
    return (
      <View style={errStyles.root}>
        <StatusBar style="light" />
      </View>
    );
  }

  return (
    <GestureHandlerRootView style={errStyles.root}>
      <AppErrorBoundary>
        <ThemeProvider value={DarkTheme}>
          <StatusBar style="light" />
          <AppShell>
            <Stack
              screenOptions={{
                headerShown: false,
                contentStyle: { backgroundColor: 'transparent' },
              }}>
              <Stack.Screen name="(tabs)" options={{ headerShown: false }} />
            </Stack>
          </AppShell>
        </ThemeProvider>
      </AppErrorBoundary>
    </GestureHandlerRootView>
  );
}

const errStyles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: SakuraColors.bg,
  },
  box: {
    flex: 1,
    backgroundColor: SakuraColors.bg,
    padding: 24,
    paddingTop: 60,
  },
  title: {
    fontFamily: SakuraFonts.sansBold,
    color: SakuraColors.error,
    fontSize: 18,
    marginBottom: 12,
  },
  msg: {
    fontFamily: SakuraFonts.sans,
    color: SakuraColors.ink,
    fontSize: 14,
    marginBottom: 12,
  },
  stack: {
    fontFamily: SakuraFonts.sans,
    color: SakuraColors.inkDim,
    fontSize: 11,
  },
});
