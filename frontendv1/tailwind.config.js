/** @type {import('tailwindcss').Config} */
export default {
  // `dark:` must follow the app's own data-theme switch (ThemeContext), not the
  // OS setting -- 'system' is already resolved to light/midnight there.
  darkMode: ['selector', ':root[data-theme="midnight"]'],
  content: ['./src/**/*.{js,jsx,ts,tsx}'],
  // JS like `if (!input)` is picked up by Tailwind's scanner as the
  // "important" utility `!input`, which mangles the .input rules in
  // globals.css ("Invalid empty selector"). None of these are real utilities.
  blocklist: ['!input', '!btn', '!card', '!chip', '!surface', '!glass', '!page-wrap', '!option-btn'],
  theme: {
    extend: {
      colors: {
        space: {
          950: '#020617',
          900: '#0b1120',
          850: '#0f172a',
          800: '#1e293b',
          700: '#334155',
        },
        // Indigo accent (replaces the old cyan/sky blue). 600 is used for
        // text/buttons on light backgrounds, 300-500 on dark.
        accent: {
          300: '#c7d2fe',
          400: '#a5b4fc',
          500: '#818cf8',
          600: '#4f46e5',
        },
        glow: {
          violet: '#a78bfa',
          pink: '#f0abfc',
          mint: '#6ee7b7',
        },
      },
      fontFamily: {
        // --font-inter / --font-jakarta are set by next/font/google in
        // src/app/layout.tsx (classes on <html>). Reference the CSS vars,
        // not the literal family names -- next/font hashes the real family.
        sans: ['var(--font-inter)', 'system-ui', 'sans-serif'],
        head: ['var(--font-jakarta)', 'var(--font-inter)', 'system-ui', 'sans-serif'],
      },
      boxShadow: {
        glass: '0 8px 32px -8px rgba(0,0,0,0.5)',
        'glass-lg': '0 24px 64px -12px rgba(0,0,0,0.6)',
        glow: '0 0 32px -6px rgba(129,140,248,0.50)',
        'glow-violet': '0 0 32px -6px rgba(167,139,250,0.45)',
        'inner-glass': 'inset 0 1px 0 0 rgba(255,255,255,0.08)',
      },
      borderRadius: {
        '2xl': '1.25rem',
        '3xl': '1.75rem',
        '4xl': '2.25rem',
        '5xl': '3rem',
      },
      backdropBlur: {
        xs: '2px',
        '3xl': '48px',
      },
      keyframes: {
        fadeUp: {
          '0%': { opacity: 0, transform: 'translateY(14px)' },
          '100%': { opacity: 1, transform: 'translateY(0)' },
        },
        float: {
          '0%, 100%': { transform: 'translateY(0px)' },
          '50%': { transform: 'translateY(-8px)' },
        },
        pulseGlow: {
          '0%, 100%': { opacity: 0.6 },
          '50%': { opacity: 1 },
        },
      },
      animation: {
        'fade-up': 'fadeUp 0.6s cubic-bezier(0.16,1,0.3,1) both',
        float: 'float 6s ease-in-out infinite',
        'pulse-glow': 'pulseGlow 2s ease-in-out infinite',
      },
    },
  },
  plugins: [],
}
