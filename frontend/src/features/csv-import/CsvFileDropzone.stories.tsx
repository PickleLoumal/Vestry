import type { Meta, StoryObj } from '@storybook/react-vite'
import { useState } from 'react'

import { CsvFileDropzone } from './CsvFileDropzone'

function makeFakeCsv(name: string, size: number): File {
  const file = new File(['date,description,amount\n'], name, { type: 'text/csv' })
  Object.defineProperty(file, 'size', { value: size })
  return file
}

const meta = {
  title: 'CSV import/FileDropzone',
  component: CsvFileDropzone,
  parameters: {
    layout: 'centered',
  },
  decorators: [
    (Story) => (
      <div className="w-[520px] max-w-full bg-white p-6">
        <Story />
      </div>
    ),
  ],
  argTypes: {
    file: { control: false },
    onFileChange: { control: false },
    disabled: { control: 'boolean' },
  },
} satisfies Meta<typeof CsvFileDropzone>

export default meta

type Story = StoryObj<typeof meta>

/** Interactive dropzone that keeps the selected file in local state. */
export const Empty: Story = {
  args: { file: null, disabled: false },
  render: (args) => {
    const [file, setFile] = useState<File | null>(args.file)
    return <CsvFileDropzone {...args} file={file} onFileChange={setFile} />
  },
}

/** A file has been selected — shows the replace / remove controls. */
export const FileSelected: Story = {
  args: { disabled: false },
  render: (args) => {
    const [file, setFile] = useState<File | null>(() =>
      makeFakeCsv('hsbc-statement-june.csv', 2_411_724)
    )
    return <CsvFileDropzone {...args} file={file} onFileChange={setFile} />
  },
}

/** Disabled while an upload is in flight. */
export const Disabled: Story = {
  args: { disabled: true },
  render: (args) => {
    const [file, setFile] = useState<File | null>(() =>
      makeFakeCsv('hsbc-statement-june.csv', 2_411_724)
    )
    return <CsvFileDropzone {...args} file={file} onFileChange={setFile} />
  },
}
