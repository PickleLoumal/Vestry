import { ACCOUNT_CARD_COLORS, type AccountCardColor } from './accountCardColor'
import './account-card-dialog.css'

export function AccountCardColorPicker({
  value,
  onChange,
}: {
  value: AccountCardColor
  onChange: (color: AccountCardColor) => void
}) {
  return (
    <fieldset className="my-3 flex justify-center gap-1 border-0 p-0" aria-label="Card color">
      {ACCOUNT_CARD_COLORS.map((color) => (
        <button
          key={color.id}
          type="button"
          aria-label={color.label}
          aria-pressed={value === color.id}
          onClick={() => onChange(color.id)}
          className="account-card-color-choice size-8 rounded-full"
          style={{ backgroundColor: color.value }}
        />
      ))}
    </fieldset>
  )
}
