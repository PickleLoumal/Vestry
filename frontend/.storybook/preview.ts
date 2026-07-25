import '@fontsource-variable/inter'
import '../src/index.css'

import type { Preview } from '@storybook/react-vite'
import { setActiveProfileTimezone } from '../src/shared/profileTimezone'

setActiveProfileTimezone('Asia/Hong_Kong')

const preview: Preview = {
  parameters: {
    controls: {
      expanded: true,
    },
  },
}

export default preview
