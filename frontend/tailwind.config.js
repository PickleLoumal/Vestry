/** @type {import('tailwindcss').Config} */
export default {
  content: [
    "./index.html",
    "./src/**/*.{js,ts,jsx,tsx}",
  ],
  theme: {
    extend: {
      colors: {
        paper: '#EAE0D5',
        'paper-light': '#F5EFE6',
        brown: {
          900: '#261C19',
          800: '#4A3B32',
          600: '#8C6B50',
          400: '#C4B5A8',
          100: '#E6DDD3',
          50: '#F0EBE5',
          20: 'rgba(38, 28, 25, 0.05)',
        },
      },
      fontFamily: {
        mono: ['ui-monospace', '"SF Mono"', 'SFMono-Regular', '"JetBrains Mono"', 'Menlo', 'Monaco', 'Consolas', 'monospace'],
        sans: ['"Inter Variable"', '"Inter"', '"PingFang HK"', '"PingFang TC"', '"PingFang SC"', '"Hiragino Sans GB"', '"Noto Sans CJK TC"', '"Noto Sans CJK SC"', '"Noto Sans TC"', '"Noto Sans SC"', '"Microsoft JhengHei"', '"Microsoft YaHei"', 'ui-sans-serif', 'system-ui', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', '"Helvetica Neue"', 'Arial', 'sans-serif', '"Apple Color Emoji"', '"Segoe UI Emoji"', '"Segoe UI Symbol"', '"Noto Color Emoji"'],
        serif: ['"Inter Variable"', '"Inter"', '"PingFang HK"', '"PingFang TC"', '"PingFang SC"', '"Hiragino Sans GB"', '"Noto Sans CJK TC"', '"Noto Sans CJK SC"', '"Noto Sans TC"', '"Noto Sans SC"', '"Microsoft JhengHei"', '"Microsoft YaHei"', 'ui-sans-serif', 'system-ui', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', '"Helvetica Neue"', 'Arial', 'sans-serif', '"Apple Color Emoji"', '"Segoe UI Emoji"', '"Segoe UI Symbol"', '"Noto Color Emoji"'],
        tight: ['"Inter Variable"', '"Inter"', '"PingFang HK"', '"PingFang TC"', '"PingFang SC"', '"Hiragino Sans GB"', '"Noto Sans CJK TC"', '"Noto Sans CJK SC"', '"Noto Sans TC"', '"Noto Sans SC"', '"Microsoft JhengHei"', '"Microsoft YaHei"', 'ui-sans-serif', 'system-ui', '-apple-system', 'BlinkMacSystemFont', '"Segoe UI"', 'Roboto', '"Helvetica Neue"', 'Arial', 'sans-serif'],
      },
      backgroundImage: {
        'noise': "url('data:image/svg+xml,%3Csvg viewBox=%220 0 200 200%22 xmlns=%22http://www.w3.org/2000/svg%22%3E%3Cfilter id=%22noiseFilter%22%3E%3CfeTurbulence type=%22fractalNoise%22 baseFrequency=%220.8%22 numOctaves=%223%22 stitchTiles=%22stitch%22/%3E%3C/filter%3E%3Crect width=%22100%25%22 height=%22100%25%22 filter=%22url(%23noiseFilter)%22 opacity=%220.07%22/%3E%3C/svg%3E')",
      }
    }
  },
  plugins: [],
}

