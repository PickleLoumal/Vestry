/** Frame schedules shared by the picture and audio exporter. */
export function revealCount(
	length: number,
	frame: number,
	at: number,
	duration: number,
) {
	const x = Math.max(0, Math.min(1, (frame - at) / duration));
	const stops = [0, 0.18, 0.78, 1],
		values = [0, 0.06, 0.9, 1];
	let i = 0;
	while (i < 2 && x > stops[i + 1]) i++;
	const u = (x - stops[i]) / (stops[i + 1] - stops[i]);
	const eased = u < 0.5 ? 2 * u * u : 1 - (-2 * u + 2) ** 2 / 2;
	return Math.floor(length * (values[i] + (values[i + 1] - values[i]) * eased));
}
export function titleSchedule(text: string, introduction = false) {
	const prefix = introduction
		? "Introducing"
		: text.split("\n")[0].split(" ")[0];
	const count = text.length - prefix.length;
	return {
		prefix,
		births: Array.from(
			{ length: count },
			(_, i) =>
				(introduction ? 17 : 5) +
				Math.round((i * (introduction ? 16 : 27)) / Math.max(1, count - 1)),
		),
	};
}

/** Restored full-screen reasoning cadence from the earlier film. */
export const reasoningLabels = {
	single: ["Thinking", "Finding the account", "Preparing your entry"],
	batch: ["Matching the accounts", "Preparing three entries"],
	analysis: ["Comparing assumptions", "Calculating scenarios"],
};
export function reasoningDuration(kind: keyof typeof reasoningLabels) {
	return Math.ceil(reasoningLabels[kind].length * 1.48 * 30);
}
