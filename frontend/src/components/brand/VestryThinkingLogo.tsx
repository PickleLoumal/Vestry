import { cn } from '@/lib/utils'

export function VestryThinkingLogo({
  className,
  ariaLabel = 'Vestry work',
}: {
  className?: string
  ariaLabel?: string
}) {
  return (
    <svg
      width="348"
      height="417"
      viewBox="0 0 348 417"
      fill="none"
      xmlns="http://www.w3.org/2000/svg"
      className={cn('size-7 overflow-visible text-disabled', className)}
      role="img"
      aria-label={ariaLabel}
    >
      <style>
        {`
          .vestry-thinking-mark {
            filter: drop-shadow(0 2px 3px rgb(0 0 0 / 0.06));
            transform-box: fill-box;
            transform-origin: center;
            animation: vestry-thinking-presence 1800ms cubic-bezier(0.22, 1, 0.36, 1) infinite;
          }

          .vestry-thinking-part {
            transform-box: fill-box;
            transform-origin: center;
            will-change: opacity, transform;
          }

          .vestry-thinking-top {
            animation: vestry-thinking-top 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
          }

          .vestry-thinking-inner {
            animation: vestry-thinking-inner 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
          }

          .vestry-thinking-left {
            animation: vestry-thinking-left 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
          }

          .vestry-thinking-right {
            animation: vestry-thinking-right 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
          }

          .vestry-thinking-ridge {
            animation: vestry-thinking-ridge 1800ms cubic-bezier(0.18, 0.9, 0.2, 1) infinite;
          }

          @keyframes vestry-thinking-presence {
            0%, 100% { opacity: 0.5; transform: translateY(1px) scale(0.96); }
            42%, 72% { opacity: 0.82; transform: translateY(0) scale(1); }
          }

          @keyframes vestry-thinking-top {
            0%, 100% { opacity: 0.32; transform: translate(-20px, -12px) rotate(-5deg) scale(0.94); }
            38%, 76% { opacity: 1; transform: translate(0, 0) rotate(0deg) scale(1); }
          }

          @keyframes vestry-thinking-inner {
            0%, 14%, 100% { opacity: 0.28; transform: translate(14px, -10px) rotate(4deg) scale(0.92); }
            46%, 78% { opacity: 0.96; transform: translate(0, 0) rotate(0deg) scale(1); }
          }

          @keyframes vestry-thinking-left {
            0%, 24%, 100% { opacity: 0.28; transform: translate(-28px, 10px) rotate(-4deg) scale(0.91); }
            56%, 82% { opacity: 0.95; transform: translate(0, 0) rotate(0deg) scale(1); }
          }

          @keyframes vestry-thinking-right {
            0%, 28%, 100% { opacity: 0.28; transform: translate(28px, 10px) rotate(4deg) scale(0.91); }
            58%, 82% { opacity: 0.95; transform: translate(0, 0) rotate(0deg) scale(1); }
          }

          @keyframes vestry-thinking-ridge {
            0%, 34%, 100% { opacity: 0.28; transform: translate(16px, 4px) rotate(3deg) scale(0.93); }
            64%, 84% { opacity: 0.94; transform: translate(0, 0) rotate(0deg) scale(1); }
          }

          @media (prefers-reduced-motion: reduce) {
            .vestry-thinking-mark,
            .vestry-thinking-part {
              animation: none;
              opacity: 0.66;
              transform: none;
            }
          }
        `}
      </style>
      <g className="vestry-thinking-mark" fill="currentColor">
        <path
          className="vestry-thinking-part vestry-thinking-left"
          d="M74.6995 116.022C76.999 117.308 84.886 119.541 88.0285 120.604C95.6417 123.18 103.877 126.004 111.399 128.616C116.355 130.338 131.789 134.782 135.379 136.939C136.547 137.641 142.523 158.623 143.391 161.4L158.701 210.797C163.113 224.37 167.394 237.987 171.541 251.645C173.326 257.527 175.174 263.39 177.085 269.232C178.095 272.352 180.512 278.812 180.748 281.847C182.297 301.727 180.432 321.862 181.152 341.802C178.005 340.792 173.746 338.98 170.6 337.717L151.125 329.765L99.967 308.8C91.7747 305.447 82.3007 301.305 74.1552 298.285C74.0167 297.762 73.9165 297.232 73.8552 296.697C73.7032 295.397 73.698 293.945 73.7007 292.632C73.7255 279.897 73.451 267.127 73.8877 254.402C73.9427 252.797 74.009 251.255 74.0155 249.648L74.011 148.894C74.0085 140.078 73.8312 125.809 74.221 116.624C74.4082 116.389 74.5675 116.188 74.6995 116.022Z"
        />
        <path
          className="vestry-thinking-part vestry-thinking-right"
          d="M297.87 119.167C298.065 119.773 297.668 141.853 297.675 144.683L297.613 217.5C297.785 243.179 297.74 268.86 297.473 294.54C297.453 295.753 297.39 297.222 296.983 298.362C293.445 300.13 289.153 301.522 285.403 303.08C256.75 314.98 228.103 326.857 199.287 338.362C196.389 339.52 193.536 340.962 190.59 341.9C190.29 340.897 190.318 331.155 190.316 329.503C190.234 318.705 190.352 307.907 190.672 297.115C190.794 292.982 190.79 288.222 191.157 284.142C194.975 282.035 218.223 273.707 219.526 271.622C225.297 262.387 231.241 249.708 236.262 239.782L267.958 177.314L287.673 138.97C291.16 132.218 294.578 126.084 297.87 119.167Z"
        />
        <path
          className="vestry-thinking-part vestry-thinking-ridge"
          d="M199.157 140.944C200.601 136.743 206.429 126.226 208.67 121.71L219.023 100.54C220.035 98.4515 224.727 87.916 226.153 87.093C228.556 87.45 238.952 91.2698 241.744 92.2335L277.2 104.5C280.742 105.711 289.205 108.886 292.38 109.691C291.342 112.883 287.245 119.614 285.44 123.101L269.315 154.413L242.012 207.87C237.438 217.135 232.796 226.367 228.089 235.565C226.911 237.819 216.883 257.318 216.388 257.57C215.589 255.995 215.784 254.173 215.525 252.483C215.688 249.363 215.467 243.971 215.459 240.639L215.351 212.307L215.352 183.207C215.371 176.578 215.55 168.82 215.129 162.282C215.056 161.638 214.985 160.75 214.856 160.138C212.226 156.976 200.392 143.595 199.157 140.944Z"
        />
        <path
          className="vestry-thinking-part vestry-thinking-top"
          d="M184.879 73.5227C188.076 73.2632 208.466 81.6902 214.005 82.6902C208.774 86.392 201.041 90.6442 195.314 94.0872L157.807 116.361C153.966 118.629 150.151 120.941 146.363 123.295C144.077 124.713 141.092 126.731 138.671 127.749C131.861 125.682 125.113 123.416 118.435 120.957C115.167 119.874 82.7585 109.012 82.5505 108.799C82.979 108.269 84.0352 107.742 84.6825 107.554C90.9587 105.728 97.1042 103.523 103.276 101.393L184.879 73.5227Z"
        />
        <path
          className="vestry-thinking-part vestry-thinking-inner"
          d="M211.054 95.2441C211.198 95.3826 211.169 95.4719 211.236 95.7331C206.722 104.558 202.295 113.428 197.955 122.34C196.002 126.382 192.266 135.999 189.75 138.974C188.086 140.941 157.485 159.685 154.045 161.112C152.943 160.41 152.101 156.96 151.659 155.562C149.486 148.087 147.432 143.035 145.56 134.9C149.831 131.944 156.546 128.323 161.187 125.533L194.999 105.223C199.791 102.343 206.705 98.4366 211.054 95.2441Z"
        />
      </g>
    </svg>
  )
}
