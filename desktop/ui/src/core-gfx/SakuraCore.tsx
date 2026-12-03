// Обёртка ядра Сакуры: сохраняет прежний props-контракт для LeftColumn.tsx и Stage.tsx,
// делегируя рендер нативному 3D Neural Swarm Орбу (SakuraNeuralOrb.tsx).
import { DEFAULT_ORB_FPS, SakuraNeuralOrb } from "./SakuraNeuralOrb";
import { VIEWBOX, type CoreVisualState, type MergePreset, type Mobility } from "./coreFrame";

interface Props {
  state: CoreVisualState;
  /** Уровень звука 0..1; читается каждый кадр. */
  level: () => number;
  preset?: MergePreset;
  mobility?: Mobility;
  /** Частота кадров; по умолчанию зависит от состояния (DEFAULT_FPS). */
  fps?: number;
  /** Ширина и высота холста в px. */
  size?: number;
  /** Показывать 3D-лепестки вокруг сферы (по умолчанию true при size >= 120). */
  showPetals?: boolean;
  className?: string;
}

export const DEFAULT_FPS: Record<CoreVisualState, number> = DEFAULT_ORB_FPS;

export function SakuraCore({
  state,
  level,
  preset = "soft",
  mobility = "normal",
  fps,
  size = VIEWBOX.w,
  showPetals,
  className,
}: Props) {
  return (
    <SakuraNeuralOrb
      state={state}
      level={level}
      preset={preset}
      mobility={mobility}
      fps={fps}
      size={size}
      showPetals={showPetals ?? size >= 120}
      className={className}
    />
  );
}
