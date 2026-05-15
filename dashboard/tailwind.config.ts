import type { Config } from 'tailwindcss'

const config: Config = {
  content: ['./src/**/*.{js,ts,jsx,tsx,mdx}'],
  theme: {
    extend: {
      colors: {
        primary: {
          50: '#ecf8fb',
          100: '#d1edf4',
          200: '#a6dce9',
          300: '#74c4d8',
          400: '#4aa5c2',
          500: '#1f7a8c',
          600: '#1d6877',
          700: '#1d5461',
          800: '#1f4752',
          900: '#203d46',
          950: '#102830',
        },
        surface: {
          50: '#f5f8fc',
          100: '#e8eef6',
          200: '#d4dfed',
          300: '#b7c8de',
          700: '#334862',
          800: '#1d2a3f',
          900: '#151f33',
          950: '#0b1220',
        },
      },
      fontFamily: {
        mono: ['JetBrains Mono', 'Fira Code', 'monospace'],
        sans: ['Inter', 'system-ui', 'sans-serif'],
      },
      animation: {
        'pulse-glow': 'pulse-glow 2s ease-in-out infinite',
        'slide-up': 'slide-up 0.3s ease-out',
        'fade-in': 'fade-in 0.2s ease-out',
      },
      keyframes: {
        'pulse-glow': {
          '0%, 100%': { boxShadow: '0 0 20px rgba(31, 122, 140, 0.3)' },
          '50%': { boxShadow: '0 0 40px rgba(31, 122, 140, 0.6)' },
        },
        'slide-up': {
          from: { transform: 'translateY(10px)', opacity: '0' },
          to: { transform: 'translateY(0)', opacity: '1' },
        },
        'fade-in': {
          from: { opacity: '0' },
          to: { opacity: '1' },
        },
      },
    },
  },
  plugins: [],
}
export default config
