/**
 * Design tokens for MEMORY LEAK.
 * Clean, high-contrast, white-background engineering aesthetic.
 */
export const tokens = {
  colors: {
    canvas: '#FFFFFF',
    card: '#FFFFFF',
    surface: '#F8FAFC',
    ink: '#0F172A',
    muted: '#475569',
    subtle: '#64748B',
    line: '#E2E8F0',
    lineStrong: '#CBD5E1',
    accent: '#A8402A',
    accentHover: '#8F3522',
    accentSurface: '#FEF2F2',
    accentBorder: '#FECACA',
    primary: '#0F172A',
    status: {
      running: {
        bg: '#EFF6FF',
        text: '#1D4ED8',
        border: '#BFDBFE',
      },
      succeeded: {
        bg: '#F0FDF4',
        text: '#15803D',
        border: '#BBF7D0',
      },
      failed: {
        bg: '#FEF2F2',
        text: '#A8402A',
        border: '#FECACA',
      },
      flagged: {
        bg: '#FFFBEB',
        text: '#B45309',
        border: '#FDE68A',
      },
    },
  },
  fonts: {
    display: '"Space Grotesk", system-ui, -apple-system, sans-serif',
    sans: '"Inter", system-ui, -apple-system, sans-serif',
    mono: '"JetBrains Mono", ui-monospace, SFMono-Regular, monospace',
  },
} as const;
