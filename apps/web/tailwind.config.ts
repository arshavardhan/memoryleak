import type { Config } from 'tailwindcss';

const config: Config = {
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: '#FFFFFF',
        card: '#FFFFFF',
        surface: '#F8FAFC',
        ink: '#0F172A',
        muted: '#475569',
        subtle: '#64748B',
        line: '#E2E8F0',
        'line-strong': '#CBD5E1',
        accent: '#A8402A',
        'accent-hover': '#8F3522',
        'accent-surface': '#FEF2F2',
        'accent-border': '#FECACA',
      },
      fontFamily: {
        display: ['"Space Grotesk"', 'system-ui', 'sans-serif'],
        sans: ['"Inter"', 'system-ui', 'sans-serif'],
        mono: ['"JetBrains Mono"', 'ui-monospace', 'monospace'],
      },
    },
  },
  plugins: [],
};

export default config;
