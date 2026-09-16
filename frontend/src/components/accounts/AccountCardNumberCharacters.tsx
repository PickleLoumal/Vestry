import { motion } from 'framer-motion'
const EASE = [0.22, 1, 0.36, 1] as const

export function AccountCardNumberCharacters({ value }: { value: string }) {
  return (
    <>
      {value.split('').map((char, index) => {
        const dim = char === '•'
        if (dim) {
          return (
            <span
              key={`${index}-${char}`}
              className="inline-block min-w-[1ch] text-center opacity-40"
            >
              {char}
            </span>
          )
        }

        return (
          <motion.span
            key={`${index}-${char}`}
            className="inline-block min-w-[1ch] text-center"
            initial={{ opacity: 0, y: '0.3em', scale: 0.9, filter: 'blur(2px)' }}
            animate={{ opacity: 1, y: 0, scale: 1, filter: 'blur(0px)' }}
            transition={{ duration: 0.24, ease: EASE }}
          >
            {char === ' ' ? ' ' : char}
          </motion.span>
        )
      })}
    </>
  )
}
