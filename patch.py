import re

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'r') as f:
    content = f.read()

# Remove the h-[90px] row
content = re.sub(
    r'<tr aria-hidden="true">\s*<td\s*colSpan=\{5\}\s*className="h-\[90px\] border-x-0 border-b-0 p-0 leading-none"\s*/>\s*</tr>',
    '',
    content
)

# Replace the footer
old_footer = """          <div className="mt-8 flex justify-end px-6 pb-2">
            <div className="flex flex-col items-end gap-2">
              <p className="text-[11px] font-medium text-zinc-500">
                Thank you for choosing Vestry
              </p>
              <svg
                width="140"
                height="46"
                viewBox="0 0 140 46"
                fill="none"
                xmlns="http://www.w3.org/2000/svg"
                className="h-10 w-auto text-zinc-900/80"
              >
                <path
                  d="M18.5 28.5C18.5 28.5 22 18 29.5 13.5C37 9 40 18 36.5 24.5C33 31 23.5 35 18.5 28.5ZM18.5 28.5C14.5 33.5 12 40.5 12 40.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M37.5 24.5C37.5 24.5 42 22 45 22C48 22 47 26 45 28C43 30 40.5 31.5 40.5 31.5C40.5 31.5 44 31.5 48 28.5C52 25.5 54 22 54 22"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M53.5 22.5C53.5 22.5 52 28.5 52 31.5C52 34.5 55.5 34.5 57.5 32.5C59.5 30.5 63 24.5 63 24.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M62.5 24.5C62.5 24.5 64.5 22 67.5 22C70.5 22 71.5 25 71.5 27.5C71.5 30 68.5 34.5 65.5 34.5C62.5 34.5 62 31.5 64 29.5C66 27.5 69.5 26.5 72.5 26.5C75.5 26.5 78.5 27.5 79.5 30.5C80.5 33.5 78.5 37 75.5 37C72.5 37 69.5 35 69.5 32.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M79.5 23.5C79.5 23.5 81 18.5 83.5 15.5C86 12.5 88 12.5 88 15.5C88 18.5 83.5 26.5 83.5 30.5C83.5 34.5 86 34.5 88.5 32.5C91 30.5 94.5 24.5 94.5 24.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M81 22.5H89"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M94.5 24.5C94.5 24.5 95.5 22 98.5 22C101.5 22 102.5 25 102.5 27.5C102.5 30 101.5 34.5 99.5 34.5C97.5 34.5 97.5 31.5 99.5 29.5C101.5 27.5 106 25.5 109 25.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
                <path
                  d="M109 25.5C109 25.5 106 32.5 105 36.5C104 40.5 103 44.5 100 44.5C97 44.5 95 41.5 97 37.5C99 33.5 106 26.5 111 23.5C116 20.5 120 18.5 124 18.5C128 18.5 129 21.5 127 25.5C125 29.5 119 34.5 119 34.5"
                  stroke="currentColor"
                  strokeWidth="1.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                />
              </svg>
            </div>
          </div>"""

new_footer = """          <div className="mt-8 flex justify-end px-6 pb-2">
            <div className="flex flex-col items-end text-right">
              <p className="text-[11px] font-semibold text-zinc-900 tracking-widest uppercase">
                THANK YOU
              </p>
              <p className="text-[11px] font-normal text-zinc-400 mt-0.5">
                For choosing Vestry
              </p>
              <div 
                className="mt-3 pr-2 text-3xl text-zinc-800/80" 
                style={{ 
                  fontFamily: '"Brush Script MT", "Lucida Handwriting", "Snell Roundhand", "Apple Chancery", cursive',
                  transform: 'rotate(-2deg)'
                }}
              >
                Vestry
              </div>
            </div>
          </div>"""

content = content.replace(old_footer, new_footer)

with open('frontend/src/pages/ChatPage/ToolPermissionCard.tsx', 'w') as f:
    f.write(content)
