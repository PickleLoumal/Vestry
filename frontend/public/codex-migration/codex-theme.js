/*
 * Recovered from app-initial-Biw83Aiz.js:
 * Pfi -> Ifi -> Rfi -> Ufi -> Hfi -> Mfi.
 * The Electron host normally runs this chain before the renderer mounts.
 */

const BLACK = { red: 0, green: 0, blue: 0 };
const WHITE = { red: 255, green: 255, blue: 255 };

const LIGHT_THEME = {
	accent: "#339cff",
	contrast: 45,
	ink: "#1a1c1f",
	semanticColors: {
		diffAdded: "#00a240",
		diffRemoved: "#ba2623",
		skill: "#924ff7",
	},
	surface: "#ffffff",
};

function parseHex(value) {
	const hex = value.slice(1);
	return {
		blue: Number.parseInt(hex.slice(4, 6), 16),
		green: Number.parseInt(hex.slice(2, 4), 16),
		red: Number.parseInt(hex.slice(0, 2), 16),
	};
}

function mixChannel(from, to, amount) {
	return Math.round(from + (to - from) * Math.min(1, Math.max(0, amount)));
}

function mix(from, to, amount) {
	return {
		blue: mixChannel(from.blue, to.blue, amount),
		green: mixChannel(from.green, to.green, amount),
		red: mixChannel(from.red, to.red, amount),
	};
}

function hexChannel(value) {
	return value.toString(16).padStart(2, "0");
}

function toHex(value) {
	return `#${hexChannel(value.red)}${hexChannel(value.green)}${hexChannel(value.blue)}`;
}

function toRgb(value) {
	return `rgb(${value.red}, ${value.green}, ${value.blue})`;
}

function alpha(value) {
	return Math.min(1, Math.max(0, value))
		.toFixed(3)
		.replace(/0+$/, "")
		.replace(/\.$/, "");
}

function toRgba(value, opacity) {
	return `rgba(${value.red}, ${value.green}, ${value.blue}, ${alpha(opacity)})`;
}

function luminance(value) {
	const linear = (channel) => {
		const normalized = channel / 255;
		return normalized <= 0.04045
			? normalized / 12.92
			: ((normalized + 0.055) / 1.055) ** 2.4;
	};
	return (
		linear(value.red) * 0.2126 +
		linear(value.green) * 0.7152 +
		linear(value.blue) * 0.0722
	);
}

function contrastValue(contrast) {
	const baseline = 45;
	const baselineRatio = baseline / 100;
	const interpolated =
		contrast / 100 + ((contrast - baseline) / 60) * 0.7;
	return contrast <= baseline
		? interpolated
		: baselineRatio + (interpolated - baselineRatio) * 2;
}

function createLightThemeVariables() {
	const theme = LIGHT_THEME;
	const contrast = contrastValue(theme.contrast);
	const accent = parseHex(theme.accent);
	const ink = parseHex(theme.ink);
	const surface = parseHex(theme.surface);
	const control = mix(surface, WHITE, 0.09 + contrast * 0.04);
	const elevatedSecondary = mix(surface, WHITE, 0.08 + contrast * 0.08);
	const elevatedPrimary = mix(surface, WHITE, 0.16 + contrast * 0.12);
	const surfaceUnder = toHex(
		mix(surface, ink, 0.04 + (theme.contrast - 45) * 0.0012),
	);
	const panel = toHex(mix(surface, WHITE, 0.18 + contrast * 0.008));

	return {
		"--codex-base-accent": theme.accent,
		"--codex-base-contrast": String(theme.contrast),
		"--codex-base-ink": theme.ink,
		"--codex-base-surface": theme.surface,
		"--color-accent-blue": theme.accent,
		"--color-accent-purple": theme.semanticColors.skill,
		"--color-background-accent": toHex(
			mix(surface, accent, 0.11 + contrast * 0.04),
		),
		"--color-background-accent-active": toHex(
			mix(surface, accent, 0.13 + contrast * 0.05),
		),
		"--color-background-accent-hover": toHex(
			mix(surface, accent, 0.12 + contrast * 0.045),
		),
		"--color-background-application-menu": toHex(
			mix(surface, ink, 0.02 + contrast * 0.02),
		),
		"--color-background-button-primary": theme.ink,
		"--color-background-button-primary-active": toRgba(
			ink,
			0.1 + contrast * 0.12,
		),
		"--color-background-button-primary-hover": toRgba(
			ink,
			0.05 + contrast * 0.06,
		),
		"--color-background-button-primary-inactive": toRgba(
			ink,
			0.18 + contrast * 0.14,
		),
		"--color-background-button-secondary": toRgba(
			ink,
			0.04 + contrast * 0.02,
		),
		"--color-background-button-secondary-active": toRgba(
			ink,
			0.03 + contrast * 0.02,
		),
		"--color-background-button-secondary-hover": toRgba(
			ink,
			0.04 + contrast * 0.03,
		),
		"--color-background-button-secondary-inactive": toRgba(
			ink,
			0.01 + contrast * 0.02,
		),
		"--color-background-button-tertiary": toRgba(ink, 0),
		"--color-background-button-tertiary-active": toRgba(
			ink,
			0.16 + contrast * 0.08,
		),
		"--color-background-button-tertiary-hover": toRgba(
			ink,
			0.08 + contrast * 0.04,
		),
		"--color-background-control": toRgba(control, 0.96),
		"--color-background-control-opaque": toRgb(control),
		"--color-background-editor-opaque": toRgb(mix(surface, WHITE, 0.12)),
		"--color-background-elevated-primary": toRgba(elevatedPrimary, 0.96),
		"--color-background-elevated-primary-opaque": toRgb(elevatedPrimary),
		"--color-background-elevated-secondary": toRgba(
			elevatedSecondary,
			0.96,
		),
		"--color-background-elevated-secondary-opaque": toRgb(
			elevatedSecondary,
		),
		"--color-background-panel": panel,
		"--color-background-surface": theme.surface,
		"--color-background-surface-under": surfaceUnder,
		"--color-border": toRgba(ink, 0.06 + contrast * 0.04),
		"--color-border-application-menu-separator": toRgba(
			ink,
			0.09 + contrast * 0.06,
		),
		"--color-border-focus": theme.accent,
		"--color-border-heavy": toRgba(ink, 0.09 + contrast * 0.06),
		"--color-border-light": toRgba(ink, 0.04 + contrast * 0.02),
		"--color-decoration-added": theme.semanticColors.diffAdded,
		"--color-decoration-deleted": theme.semanticColors.diffRemoved,
		"--color-editor-added": toRgba(parseHex(theme.semanticColors.diffAdded), 0.15),
		"--color-editor-deleted": toRgba(
			parseHex(theme.semanticColors.diffRemoved),
			0.15,
		),
		"--color-icon-accent": theme.accent,
		"--color-icon-primary": theme.ink,
		"--color-icon-secondary": toRgba(ink, 0.65 + contrast * 0.1),
		"--color-icon-tertiary": toRgba(ink, 0.45 + contrast * 0.1),
		"--color-simple-scrim": toRgba(BLACK, 0.08 + contrast * 0.04),
		"--color-text-accent": theme.accent,
		"--color-text-on-accent": luminance(accent) > 0.179 ? "#000000" : "#ffffff",
		"--color-text-button-primary": theme.surface,
		"--color-text-button-secondary": theme.ink,
		"--color-text-button-tertiary": toRgba(ink, 0.45 + contrast * 0.1),
		"--color-foreground-application-menu": theme.ink,
		"--color-text-foreground": theme.ink,
		"--color-text-foreground-secondary": toRgba(
			ink,
			0.65 + contrast * 0.1,
		),
		"--color-text-foreground-tertiary": toRgba(
			ink,
			0.45 + contrast * 0.1,
		),
	};
}

export function applyRecoveredCodexLightTheme(element) {
	for (const [name, value] of Object.entries(createLightThemeVariables())) {
		element.style.setProperty(name, value);
	}
}
