/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './app/**/*.{js,ts,jsx,tsx,mdx}',
    './components/**/*.{js,ts,jsx,tsx,mdx}',
    './features/**/*.{js,ts,jsx,tsx,mdx}',
    './lib/**/*.{js,ts,jsx,tsx}',
    './node_modules/@tremor/**/*.{js,ts,jsx,tsx}',
  ],
  theme: {
    extend: {
      fontFamily: {
        sans: ['Gellix', 'ui-sans-serif', 'system-ui', '-apple-system', 'sans-serif'],
      },
      colors: {
        canvas: {
          50: '#fafafa',
          100: '#f4f4f5',
          200: '#e8e8ec',
        },
        graphite: {
          50: '#f7f7f8',
          100: '#ececef',
          200: '#d8d8df',
          300: '#b8b8c4',
          400: '#8e8e9d',
          500: '#6b6b7a',
          600: '#52525f',
          700: '#3f3f4a',
          800: '#2a2a32',
          900: '#1a1a20',
          950: '#0d0d10',
        },
        accent: {
          50: '#f0f4ff',
          100: '#e0e7ff',
          500: '#4f46e5',
          600: '#4338ca',
          700: '#3730a3',
        },
        success: {
          50: '#f0fdf4',
          600: '#16a34a',
          700: '#15803d',
        },
        warning: {
          50: '#fffbeb',
          600: '#d97706',
          700: '#b45309',
        },
        danger: {
          50: '#fef2f2',
          200: '#fecaca',
          600: '#dc2626',
          700: '#b91c1c',
        },
      },
      fontSize: {
        'display': ['2.25rem', { lineHeight: '1.12', letterSpacing: '-0.03em', fontWeight: '600' }],
        'display-sm': ['1.75rem', { lineHeight: '1.15', letterSpacing: '-0.025em', fontWeight: '600' }],
        'title-sm': ['0.9375rem', { lineHeight: '1.35', letterSpacing: '-0.01em', fontWeight: '600' }],
        'body-md': ['0.875rem', { lineHeight: '1.55', fontWeight: '400' }],
        'body-sm': ['0.8125rem', { lineHeight: '1.5', fontWeight: '400' }],
        'metric': ['1.75rem', { lineHeight: '1.1', letterSpacing: '-0.02em', fontWeight: '600' }],
        'caption': ['0.75rem', { lineHeight: '1.45', fontWeight: '400' }],
      },
      boxShadow: {
        'ams-sm': '0 1px 2px rgba(13, 13, 16, 0.04), 0 1px 3px rgba(13, 13, 16, 0.06)',
        'ams-md': '0 4px 16px rgba(13, 13, 16, 0.06), 0 1px 3px rgba(13, 13, 16, 0.04)',
        'ams-nav': '1px 0 0 rgba(13, 13, 16, 0.06)',
      },
      transitionDuration: {
        DEFAULT: '200ms',
      },
      transitionTimingFunction: {
        DEFAULT: 'cubic-bezier(0.4, 0, 0.2, 1)',
      },
      maxWidth: {
        'content': '88rem',
      },
    },
  },
  plugins: [require('@tailwindcss/forms')],
}
