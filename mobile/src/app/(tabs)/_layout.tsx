/**
 * Mobile-First Tab Layout — Liquid Obsidian Glass парящая капсула с пружинной
 * неоновой подложкой (Reanimated 4 withSpring), тактилкой Haptics и встроенным MiniPlayer.
 */

import * as Haptics from 'expo-haptics';
import { LinearGradient } from 'expo-linear-gradient';
import { Tabs, useRouter } from 'expo-router';
import {
  Disc3,
  LayoutGrid,
  MessageCircleHeart,
  Radio,
  SlidersHorizontal,
} from 'lucide-react-native';
import React, { useEffect, useState } from 'react';
import { Keyboard, PermissionsAndroid, Platform, Pressable, StyleSheet, Text, View } from 'react-native';
import Animated, { useAnimatedStyle, useSharedValue, withSpring } from 'react-native-reanimated';
import { useSafeAreaInsets } from 'react-native-safe-area-context';
import { MiniPlayer } from '../../components/music/MiniPlayer';
import { SakuraColors } from '../../constants/colors';
import { SakuraFonts } from '../../constants/fonts';
import { useWakeWordRunner } from '../../hooks/useWakeWord';
import { ACCENT_THEMES, usePhoneSettingsStore } from '../../stores/usePhoneSettingsStore';
import { setActiveTabRoute } from '../../utils/activeRoute';

const VISIBLE_TAB_NAMES = ['index', 'chat', 'widgets', 'music', 'settings'] as const;
const VISIBLE_TABS = new Set<string>(VISIBLE_TAB_NAMES);

function CustomTabBar({ state, descriptors, navigation, accent }: any) {
  const insets = useSafeAreaInsets();
  const router = useRouter();
  const hapticsEnabled = usePhoneSettingsStore((s) => s.hapticsEnabled);
  const [keyboardOpen, setKeyboardOpen] = useState(false);
  const [barWidth, setBarWidth] = useState(0);

  const visibleRoutes = state.routes.filter((r: any) => VISIBLE_TABS.has(r.name));
  const activeRouteName: string = state.routes[state.index]?.name || 'index';
  const activeVisibleIdx = Math.max(
    0,
    visibleRoutes.findIndex((r: any) => r.name === activeRouteName)
  );
  const isVisibleTabFocused = visibleRoutes.some((r: any) => r.name === activeRouteName);

  const pillX = useSharedValue(0);
  const slotWidth = barWidth > 0 ? (barWidth - 8) / visibleRoutes.length : 0;

  useEffect(() => {
    setActiveTabRoute(activeRouteName);
  }, [activeRouteName]);

  useEffect(() => {
    if (slotWidth <= 0) return;
    pillX.value = withSpring(activeVisibleIdx * slotWidth, {
      damping: 20,
      stiffness: 260,
      mass: 0.75,
    });
  }, [activeVisibleIdx, slotWidth, pillX]);

  useEffect(() => {
    const showEv = Platform.OS === 'ios' ? 'keyboardWillShow' : 'keyboardDidShow';
    const hideEv = Platform.OS === 'ios' ? 'keyboardWillHide' : 'keyboardDidHide';
    const s1 = Keyboard.addListener(showEv, () => setKeyboardOpen(true));
    const s2 = Keyboard.addListener(hideEv, () => setKeyboardOpen(false));
    return () => {
      s1.remove();
      s2.remove();
    };
  }, []);

  const sliderStyle = useAnimatedStyle(() => ({
    transform: [{ translateX: pillX.value }],
    opacity: isVisibleTabFocused && slotWidth > 0 ? 1 : 0,
  }));

  if (keyboardOpen) return null;

  return (
    <View style={[styles.tabDock, { paddingBottom: Math.max(insets.bottom, 8) }]}>
      {activeRouteName !== 'music' && <MiniPlayer />}

      <View
        style={styles.pillBar}
        onLayout={(ev) => setBarWidth(ev.nativeEvent.layout.width)}>
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(27, 19, 43, 0.94)', 'rgba(13, 9, 22, 0.97)', 'rgba(8, 5, 14, 0.99)']}
          start={{ x: 0.1, y: 0 }}
          end={{ x: 0.9, y: 1 }}
          style={StyleSheet.absoluteFill}
        />
        <LinearGradient
          pointerEvents="none"
          colors={['rgba(255,255,255,0)', 'rgba(255,244,250,0.18)', 'rgba(255,255,255,0)']}
          start={{ x: 0, y: 0 }}
          end={{ x: 1, y: 0 }}
          style={styles.topSpecular}
        />

        {slotWidth > 0 && (
          <Animated.View
            pointerEvents="none"
            style={[
              styles.activeSlider,
              {
                width: slotWidth,
                borderColor: accent + '55',
              },
              sliderStyle,
            ]}>
            <LinearGradient
              colors={[accent + '2E', accent + '12', 'rgba(197, 132, 255, 0.08)']}
              start={{ x: 0, y: 0 }}
              end={{ x: 1, y: 1 }}
              style={StyleSheet.absoluteFill}
            />
          </Animated.View>
        )}

        {visibleRoutes.map((route: any) => {
          const { options } = descriptors[route.key];
          const label = options.title ?? route.name;
          const isFocused = activeRouteName === route.name;
          const color = isFocused ? accent : SakuraColors.inkDim;

          const onPress = () => {
            if (hapticsEnabled) {
              try {
                void Haptics.selectionAsync();
              } catch {}
            }
            if (navigation?.emit && navigation?.navigate) {
              const event = navigation.emit({
                type: 'tabPress',
                target: route.key,
                canPreventDefault: true,
              });
              if (!isFocused && !event?.defaultPrevented) {
                navigation.navigate(route.name, route.params);
              }
              return;
            }
            if (!isFocused) {
              const target = route.name === 'index' ? '/(tabs)' : `/(tabs)/${route.name}`;
              router.navigate(target as any);
            }
          };

          return (
            <Pressable
              key={route.key}
              accessibilityRole="button"
              accessibilityState={isFocused ? { selected: true } : {}}
              onPress={onPress}
              style={({ pressed }) => [styles.tabItem, pressed && { opacity: 0.78 }]}>
              <View style={styles.iconWrap}>
                {options.tabBarIcon
                  ? options.tabBarIcon({ focused: isFocused, color, size: 21 })
                  : null}
              </View>
              <Text
                style={[
                  styles.tabLabel,
                  { color },
                  isFocused && styles.tabLabelActive,
                ]}
                numberOfLines={1}
                allowFontScaling={false}
                adjustsFontSizeToFit
                minimumFontScale={0.82}>
                {label}
              </Text>
            </Pressable>
          );
        })}
      </View>
    </View>
  );
}

export default function TabLayout() {
  const accentId = usePhoneSettingsStore((s) => s.accentTheme);
  const loadSettings = usePhoneSettingsStore((s) => s.load);
  const accent = ACCENT_THEMES[accentId].accent;

  useWakeWordRunner();

  useEffect(() => {
    void loadSettings();
    if (Platform.OS === 'android' && Number(Platform.Version) >= 33) {
      void PermissionsAndroid.request(PermissionsAndroid.PERMISSIONS.POST_NOTIFICATIONS).catch(() => {});
    }
  }, [loadSettings]);

  return (
    <Tabs
      tabBar={(props) => <CustomTabBar {...props} accent={accent} />}
      screenOptions={{ headerShown: false, lazy: true, freezeOnBlur: false }}>
      <Tabs.Screen
        name="index"
        options={{
          title: 'Ядро',
          tabBarIcon: ({ color, size }) => <Radio size={size - 2} color={color} />,
        }}
      />
      <Tabs.Screen
        name="chat"
        options={{
          title: 'Чат',
          tabBarIcon: ({ color, size }) => <MessageCircleHeart size={size - 2} color={color} />,
        }}
      />
      <Tabs.Screen
        name="widgets"
        options={{
          title: 'Пульт',
          tabBarIcon: ({ color, size }) => <LayoutGrid size={size - 2} color={color} />,
        }}
      />
      <Tabs.Screen
        name="music"
        options={{
          title: 'Музыка',
          tabBarIcon: ({ color, size }) => <Disc3 size={size - 2} color={color} />,
        }}
      />
      <Tabs.Screen
        name="settings"
        options={{
          title: 'Настройки',
          tabBarIcon: ({ color, size }) => <SlidersHorizontal size={size - 2} color={color} />,
        }}
      />

      {/* Скрытые экраны (доступны по переходу из виджетов) */}
      <Tabs.Screen name="memory" options={{ href: null }} />
      <Tabs.Screen name="devices" options={{ href: null }} />
      <Tabs.Screen name="scenarios" options={{ href: null }} />
    </Tabs>
  );
}

const styles = StyleSheet.create({
  tabDock: {
    backgroundColor: 'transparent',
    paddingTop: 2,
  },
  pillBar: {
    position: 'relative',
    flexDirection: 'row',
    marginHorizontal: 10,
    paddingHorizontal: 4,
    paddingVertical: 6,
    borderRadius: 24,
    borderWidth: 1,
    borderColor: SakuraColors.lineStrong,
    overflow: 'hidden',
    elevation: 12,
  },
  topSpecular: {
    position: 'absolute',
    top: 0,
    left: 20,
    right: 20,
    height: 1,
  },
  activeSlider: {
    position: 'absolute',
    top: 5,
    bottom: 5,
    left: 4,
    borderRadius: 18,
    borderWidth: 1,
    overflow: 'hidden',
  },
  tabItem: {
    flex: 1,
    minWidth: 0,
    alignItems: 'center',
    justifyContent: 'center',
    gap: 2,
    paddingHorizontal: 1,
    paddingVertical: 5,
    zIndex: 2,
  },
  iconWrap: {
    height: 21,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tabLabel: {
    fontFamily: SakuraFonts.sansMedium,
    fontSize: 9.8,
    letterSpacing: -0.1,
    includeFontPadding: false,
    textAlign: 'center',
  },
  tabLabelActive: {
    fontFamily: SakuraFonts.sansBold,
  },
});
