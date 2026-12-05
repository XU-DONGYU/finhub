import type { Config } from 'tailwindcss';

const config: Config = {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{ts,tsx}'],
  theme: {
    extend: {
      colors: {
        canvas: 'var(--bg)',
        surface: 'var(--surface)',
        'surface-2': 'var(--surface-2)',
        'surface-3': 'var(--surface-3)',
        border: 'var(--border)',
        'border-strong': 'var(--border-strong)',
        ink: 'var(--text)',
        'ink-2': 'var(--text-2)',
        'ink-3': 'var(--text-3)',
        accent: {
          DEFAULT: 'var(--accent)',
          hover: 'var(--accent-2)',
          soft: 'var(--accent-soft)',
          line: 'var(--accent-line)',
        },
        up: {
          DEFAULT: 'var(--up)',
          soft: 'var(--up-soft)',
        },
        down: {
          DEFAULT: 'var(--down)',
          soft: 'var(--down-soft)',
        },
        warn: {
          DEFAULT: 'var(--warn)',
          soft: 'var(--warn-soft)',
        },
        good: {
          DEFAULT: 'var(--good)',
          soft: 'var(--good-soft)',
        },
        danger: {
          DEFAULT: 'var(--danger)',
          soft: 'var(--danger-soft)',
        },
      },
      fontFamily: {
        sans: ['var(--font-sans)'],
        mono: ['var(--font-mono)'],
      },
      borderRadius: {
        card: '10px',
        control: '6px',
      },
      boxShadow: {
        card: 'var(--shadow-sm)',
        drawer: 'var(--shadow-md)',
      },
    },
  },
  plugins: [],
};

export default config;
