import { Asset } from 'expo-asset';
import { useFocusEffect } from 'expo-router';
import React, { memo, useCallback, useEffect, useRef, useState } from 'react';
import { AppState, StyleSheet, Text, View } from 'react-native';
import { WebView, type DomWebViewRef } from '@expo/dom-webview';
import type { SakuraState } from '../../api/types';
import orbHtml from '../../../assets/sakura_orb_reference.html';

export type CoreVisualState = SakuraState | 'offline';

interface SakuraCoreProps {
  state: CoreVisualState;
  audioLevel?: number;
  size?: number;
}

interface VisualUpdate {
  state: CoreVisualState;
  audioLevel: number;
}

const SakuraCoreBase: React.FC<SakuraCoreProps> = ({ state, audioLevel = 0, size = 128 }) => {
  const [isFocused, setIsFocused] = useState(false);
  const [appActive, setAppActive] = useState(AppState.currentState === 'active');
  const [htmlUri, setHtmlUri] = useState<string | null>(null);
  const [assetError, setAssetError] = useState<string | null>(null);
  const webViewRef = useRef<DomWebViewRef>(null);
  const webViewReady = useRef(false);
  const latestUpdate = useRef<VisualUpdate>({ state, audioLevel });

  useFocusEffect(
    useCallback(() => {
      setIsFocused(true);
      return () => setIsFocused(false);
    }, [])
  );

  useEffect(() => {
    const subscription = AppState.addEventListener('change', (nextState) => {
      setAppActive(nextState === 'active');
    });
    return () => subscription.remove();
  }, []);

  useEffect(() => {
    let cancelled = false;
    const asset = Asset.fromModule(orbHtml);
    void asset.downloadAsync().then(() => {
      if (!asset.localUri) throw new Error('The embedded Sakura HTML asset has no local URI');
      if (!cancelled) setHtmlUri(`${asset.localUri}?embed=1`);
    }).catch((error: unknown) => {
      console.error('[SakuraCore] Failed to load the embedded orb renderer', error);
      if (!cancelled) setAssetError(error instanceof Error ? error.message : String(error));
    });
    return () => {
      cancelled = true;
    };
  }, []);

  const sendVisualUpdate = useCallback((update: VisualUpdate) => {
    const stateName = update.state === 'offline' ? 'idle' : update.state;
    const level = Number.isFinite(update.audioLevel)
      ? Math.max(0, Math.min(1, update.audioLevel))
      : 0;
    webViewRef.current?.injectJavaScript(
      `window.setSakuraState(${JSON.stringify(stateName)},${level});true;`
    );
  }, []);

  const handleMessage = useCallback((event: { nativeEvent: { data: string } }) => {
    if (event.nativeEvent.data !== 'sakura-ready') return;
    webViewReady.current = true;
    sendVisualUpdate(latestUpdate.current);
  }, [sendVisualUpdate]);

  const active = isFocused && appActive;
  useEffect(() => {
    if (!active) webViewReady.current = false;
  }, [active]);

  useEffect(() => {
    latestUpdate.current = { state, audioLevel };
    if (active && webViewReady.current) sendVisualUpdate({ state, audioLevel });
  }, [active, audioLevel, sendVisualUpdate, state]);

  if (assetError) {
    return (
      <View style={[styles.error, { width: size, height: size }]}>
        <Text style={styles.errorText}>Не удалось загрузить орб</Text>
      </View>
    );
  }

  return (
    <View style={[styles.wrap, { width: size, height: size }]}>
      {active && htmlUri ? (
        <WebView
          ref={webViewRef}
          source={{ uri: htmlUri }}
          style={styles.webView}
          containerStyle={styles.webViewContainer}
          onMessage={handleMessage}
          onRenderProcessGone={({ nativeEvent }) => {
            const error = new Error(
              `Embedded orb renderer process ${nativeEvent.didCrash ? 'crashed' : 'was terminated'}`
            );
            console.error('[SakuraCore] Embedded renderer stopped', error);
            setAssetError(error.message);
          }}
          scrollEnabled={false}
          showsHorizontalScrollIndicator={false}
          showsVerticalScrollIndicator={false}
          originWhitelist={['file://*']}
        />
      ) : assetError ? (
        <Text style={styles.errorText}>Не удалось загрузить орб</Text>
      ) : null}
    </View>
  );
};

export const SakuraCore = memo(SakuraCoreBase);

const styles = StyleSheet.create({
  wrap: {
    alignItems: 'center',
    justifyContent: 'center',
    overflow: 'hidden',
    backgroundColor: '#000000',
  },
  webViewContainer: {
    width: '100%',
    height: '100%',
    backgroundColor: '#000000',
  },
  webView: {
    width: '100%',
    height: '100%',
    backgroundColor: '#000000',
  },
  error: {
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: '#000000',
  },
  errorText: {
    color: '#FFF4FA',
    fontSize: 10,
    textAlign: 'center',
  },
});
