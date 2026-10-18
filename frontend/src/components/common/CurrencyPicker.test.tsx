import {
	cleanup,
	fireEvent,
	render,
	screen,
	waitFor,
} from "@testing-library/react";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { CurrencyPicker } from "./CurrencyPicker";

beforeEach(() => {
	vi.stubGlobal(
		"matchMedia",
		vi.fn((media: string) => ({
			media,
			matches: true,
			addListener: vi.fn(),
			removeListener: vi.fn(),
			addEventListener: vi.fn(),
			removeEventListener: vi.fn(),
		})),
	);
});
afterEach(() => {
	cleanup();
	vi.unstubAllGlobals();
});

it("lazily builds the same ordered, normalized currency menu and resets search after dismissal", async () => {
	const onValueChange = vi.fn();
	render(
		<CurrencyPicker
			id="test-currency"
			value="hkd"
			variant="pill"
			currencyCodes={["HKD", "USD", " usd ", "EUR", "CAD", ""]}
			userCurrencyCodes={["cad"]}
			onValueChange={onValueChange}
		/>,
	);
	const trigger = screen.getByRole("combobox");
	expect(trigger).toHaveTextContent("HKD");
	expect(document.querySelector("[data-currency-option]")).toBeNull();
	fireEvent.click(trigger);
	expect(
		Array.from(document.querySelectorAll("[data-currency-option]"), (node) =>
			node.getAttribute("aria-label"),
		),
	).toEqual(["CAD", "HKD", "USD", "EUR"]);
	fireEvent.change(screen.getByRole("textbox", { name: "Search currency" }), {
		target: { value: "US Dollar" },
	});
	fireEvent.click(screen.getByRole("button", { name: "USD" }));
	expect(onValueChange).toHaveBeenCalledWith("USD");
	await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
	fireEvent.click(trigger);
	expect(screen.getByRole("textbox", { name: "Search currency" })).toHaveValue(
		"",
	);
	fireEvent.change(screen.getByRole("textbox"), {
		target: { value: "does-not-exist" },
	});
	expect(screen.getByText("No matching ISO currency.")).toBeVisible();
	fireEvent.keyDown(screen.getByRole("textbox"), { key: "Escape" });
	await waitFor(() => expect(screen.queryByRole("textbox")).toBeNull());
	expect(onValueChange).toHaveBeenCalledTimes(1);
});

it("does not treat empty catalog entries as a selected currency", () => {
	render(
		<CurrencyPicker
			id="empty-currency"
			value=""
			variant="pill"
			currencyCodes={["", " ", "USD"]}
			onValueChange={vi.fn()}
		/>,
	);
	expect(screen.getByRole("combobox")).toHaveTextContent("Add currency");
});

it('reuses currency rows and cached search text while typing', () => {
  render(<CurrencyPicker id="cached-currency" value="HKD" variant="pill" currencyCodes={['USD','HKD','CAD']} onValueChange={vi.fn()} />)
  fireEvent.click(screen.getByRole('combobox'))
  const row=screen.getByRole('button',{name:'USD'})
  const input=screen.getByRole('textbox',{name:'Search currency'})
  const normalize=vi.spyOn(String.prototype,'toLocaleLowerCase')
  for(const value of ['u','us','usd']) fireEvent.change(input,{target:{value}})
  expect(normalize.mock.calls.length).toBe(3)
  expect(screen.getByRole('button',{name:'USD'})).toBe(row)
  normalize.mockRestore()
})
