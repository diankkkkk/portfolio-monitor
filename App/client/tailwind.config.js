/** @type {import('tailwindcss').Config} */
export default {
  darkMode: 'class',
  content: ['./index.html', './src/**/*.{js,ts,jsx,tsx}'],
  theme: {
    extend: {
      colors: {
        // Tundora (dark gray text/bg)
        tundora: {
          50: '#f6f5f5',
          100: '#e7e6e6',
          200: '#d1d0d0',
          300: '#b1afaf',
          400: '#8a8787',
          500: '#6f6c6c',
          600: '#5e5b5b',
          700: '#4F4C4C',
          800: '#454343',
          900: '#3b3939',
          950: '#262525',
        },
        // Calypso (deep blue: primary)
        calypso: {
          50: '#f0f6fa',
          100: '#daeaf3',
          200: '#b9d7e9',
          300: '#98BCD6',
          400: '#5a9dc3',
          500: '#366A91',
          600: '#2d587a',
          700: '#274a65',
          800: '#243f55',
          900: '#223748',
          950: '#162430',
        },
        // Polo Blue (light blue: secondary/accents)
        polo: {
          50: '#f4f8fb',
          100: '#e6eff6',
          200: '#d3e3ef',
          300: '#98BCD6',
          400: '#7aaac8',
          500: '#5a93b8',
          600: '#477ba0',
          700: '#3b6584',
          800: '#34556d',
          900: '#2f485c',
          950: '#1f2f3d',
        },
        // Red (alerts and emphasis)
        signal: {
          50: '#fef2f3',
          100: '#fde3e6',
          200: '#fdcbd1',
          300: '#fba0ab',
          400: '#f66b7d',
          500: '#CE0E2D',
          600: '#b80a26',
          700: '#9a0920',
          800: '#800b1e',
          900: '#6e0d1e',
          950: '#3d020c',
        },
        // Surface colors: dark blue-gray (Calypso-tinted darks)
        surface: {
          0: '#0d1a24',
          1: '#11222f',
          2: '#182d3d',
          3: '#1f384c',
          4: '#26435b',
        },
        // accent is an alias of the signal red, used by the navigation
        accent: {
          50: '#fef2f3',
          100: '#fde3e6',
          200: '#fdcbd1',
          300: '#fba0ab',
          400: '#CE0E2D',
          500: '#b80a26',
          600: '#9a0920',
          700: '#800b1e',
          800: '#6e0d1e',
          900: '#3d020c',
        },
      },
      fontFamily: {
        sans: ['Inter', 'system-ui', 'sans-serif'],
        mono: ['JetBrains Mono', 'monospace'],
      },
      animation: {
        'pulse-slow': 'pulse 3s cubic-bezier(0.4, 0, 0.6, 1) infinite',
        'glow': 'glow 2s ease-in-out infinite alternate',
        'slide-in-right': 'slideInRight 0.3s ease-out',
        'fade-in': 'fadeIn 0.5s ease-out',
      },
      keyframes: {
        glow: {
          '0%': { boxShadow: '0 0 5px rgba(206, 14, 45, 0.2)' },
          '100%': { boxShadow: '0 0 20px rgba(206, 14, 45, 0.4)' },
        },
        slideInRight: {
          '0%': { transform: 'translateX(100%)', opacity: '0' },
          '100%': { transform: 'translateX(0)', opacity: '1' },
        },
        fadeIn: {
          '0%': { opacity: '0', transform: 'translateY(10px)' },
          '100%': { opacity: '1', transform: 'translateY(0)' },
        },
      },
    },
  },
  plugins: [require('tailwindcss-animate')],
}
