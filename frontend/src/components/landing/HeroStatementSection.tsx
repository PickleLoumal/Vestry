import { useLayoutEffect, useRef } from "react";
import { gsap } from "gsap";
import "@fontsource-variable/inter/index.css";
import "./hero-statement.css";

const STATEMENT_DOT_COLUMNS: {
	id: string;
	dots: { id: string; mobileOnly?: boolean }[];
}[] = [
	{
		id: "outer-left",
		dots: [
			{ id: "top" },
			{ id: "middle" },
			{ id: "bottom" },
			{ id: "mobile-bottom", mobileOnly: true },
		],
	},
	{
		id: "inner-left",
		dots: [{ id: "top" }, { id: "middle" }, { id: "bottom" }],
	},
	{ id: "center", dots: [{ id: "top" }, { id: "bottom" }] },
	{
		id: "inner-right",
		dots: [{ id: "top" }, { id: "middle" }, { id: "bottom" }],
	},
	{
		id: "outer-right",
		dots: [
			{ id: "top" },
			{ id: "middle" },
			{ id: "bottom" },
			{ id: "mobile-bottom", mobileOnly: true },
		],
	},
] as const;

const STATEMENT_LINES = [
	["Bridging", "generative", "AI"],
	["with", "your", "living", "financial", "context."],
] as const;

function StatementDots() {
	return (
		<div className="hero-statement-dots" aria-hidden="true">
			{STATEMENT_DOT_COLUMNS.map((column) => (
				<div className="hero-statement-dot-column" key={column.id}>
					{column.dots.map((dot) => (
						<span
							className={`hero-statement-dot${dot.mobileOnly ? " hero-statement-dot--mobile" : ""}`}
							key={`${column.id}-${dot.id}`}
						/>
					))}
				</div>
			))}
		</div>
	);
}

export function HeroStatementSection() {
	const sectionRef = useRef<HTMLElement>(null);
	useLayoutEffect(() => {
		const section = sectionRef.current;
		if (!section) return;
		const media = window.matchMedia("(prefers-reduced-motion: reduce)");
		let cleanup = setupStatementAnimation(section, media.matches);
		const reset = () => {
			cleanup();
			cleanup = setupStatementAnimation(section, media.matches);
		};
		media.addEventListener("change", reset);
		return () => {
			media.removeEventListener("change", reset);
			cleanup();
		};
	}, []);
	return (
		<section ref={sectionRef} className="hero-statement-section">
			<StatementDots />
			<div className="hero-statement-heading-wrap">
				<h2 className="hero-statement-heading">
					{STATEMENT_LINES.map((line, lineIndex) => (
						<span className="hero-statement-line" key={line.join("-")}>
							{line.map((word) => (
								<span className="hero-statement-word" key={word}>
									{word}
								</span>
							))}
							{lineIndex < STATEMENT_LINES.length - 1 ? <br /> : null}
						</span>
					))}
				</h2>
			</div>
		</section>
	);
}

function clamp(value: number, min = 0, max = 1) {
	return Math.min(max, Math.max(min, value));
}

function mapRange(
	inMin: number,
	inMax: number,
	value: number,
	outMin: number,
	outMax: number,
	clampValue = true,
) {
	const normalized = (value - inMin) / (inMax - inMin);
	const mapped = outMin + normalized * (outMax - outMin);
	return clampValue
		? clamp(mapped, Math.min(outMin, outMax), Math.max(outMin, outMax))
		: mapped;
}

function getTopCenterToBottomTopProgress(element: HTMLElement) {
	const rect = element.getBoundingClientRect();
	const start = window.innerHeight / 2;
	return clamp((start - rect.top) / (rect.height + start));
}

function getTopBottomToBottomTopProgress(element: HTMLElement) {
	const rect = element.getBoundingClientRect();
	const start = window.innerHeight;
	return clamp((start - rect.top) / (rect.height + start));
}

function getDesktopDots(column: HTMLElement) {
	return Array.from(
		column.querySelectorAll<HTMLElement>(
			".hero-statement-dot:not(.hero-statement-dot--mobile)",
		),
	);
}

function createStatementDotsTimeline(columns: HTMLElement[]) {
	const [outerLeft, innerLeft, center, innerRight, outerRight] = columns;
	const timeline = gsap.timeline({ paused: true });

	const outerLeftDots = getDesktopDots(outerLeft);
	const innerLeftDots = getDesktopDots(innerLeft);
	const centerDots = getDesktopDots(center);
	const innerRightDots = getDesktopDots(innerRight);
	const outerRightDots = getDesktopDots(outerRight);
	const mobileOnlyDots = Array.from(
		columns
			.flatMap((column) =>
				Array.from(
					column.querySelectorAll<HTMLElement>(".hero-statement-dot--mobile"),
				),
			)
			.values(),
	);

	outerLeftDots.forEach((dot, index) => {
		timeline.fromTo(
			dot,
			{ x: -300 },
			{ x: 0, duration: index === 1 ? 2 : 2.6, ease: "power2.out" },
			0,
		);
	});
	innerLeftDots.forEach((dot, index) => {
		timeline.fromTo(
			dot,
			{ x: -300 },
			{ x: 0, duration: index === 1 ? 1.3 : 1.69, ease: "power2.out" },
			0,
		);
	});
	centerDots.forEach((dot, index) => {
		timeline.fromTo(
			dot,
			{ y: index === 0 ? -100 : 100 },
			{ y: 0, duration: 2, ease: "power2.out" },
			0,
		);
	});
	innerRightDots.forEach((dot, index) => {
		timeline.fromTo(
			dot,
			{ x: 300 },
			{ x: 0, duration: index === 1 ? 1.3 : 1.69, ease: "power2.out" },
			0,
		);
	});
	outerRightDots.forEach((dot, index) => {
		timeline.fromTo(
			dot,
			{ x: 300 },
			{ x: 0, duration: index === 1 ? 2 : 2.6, ease: "power2.out" },
			0,
		);
	});
	mobileOnlyDots.forEach((dot, index) => {
		timeline.fromTo(
			dot,
			{ x: index === 0 ? -300 : 300 },
			{ x: 0, duration: 2.6, ease: "power2.out" },
			0,
		);
	});

	return timeline;
}

function createStatementWordsTimeline(words: HTMLElement[]) {
	return gsap.fromTo(
		words,
		{ opacity: 0.2 },
		{
			opacity: 1,
			delay: 0.3,
			duration: 1,
			ease: "power2.out",
			paused: true,
			stagger: { amount: 1 },
		},
	);
}

function setupStatementAnimation(statement: HTMLElement, reduced: boolean) {
	const headingWrap = statement.querySelector<HTMLElement>(
		".hero-statement-heading-wrap",
	)!;
	const words = Array.from(
		statement.querySelectorAll<HTMLElement>(".hero-statement-word"),
	);
	const columns = Array.from(
		statement.querySelectorAll<HTMLElement>(".hero-statement-dot-column"),
	);
	const dotsTimeline = createStatementDotsTimeline(columns);
	const wordsTimeline = createStatementWordsTimeline(words);
	const mobile = window.matchMedia("(max-width: 767px)");
	const update = () => {
		dotsTimeline.progress(
			reduced
				? 1
				: mapRange(
						0,
						mobile.matches ? 0.3 : 0.8,
						getTopCenterToBottomTopProgress(statement),
						0,
						1,
					),
		);
		wordsTimeline.progress(
			reduced
				? 1
				: mapRange(
						0,
						mobile.matches ? 1 : 0.8,
						getTopBottomToBottomTopProgress(headingWrap),
						0,
						1,
					),
		);
	};
	window.addEventListener("scroll", update, { passive: true });
	window.addEventListener("resize", update);
	update();
	return () => {
		window.removeEventListener("scroll", update);
		window.removeEventListener("resize", update);
		dotsTimeline.kill();
		wordsTimeline.kill();
		gsap.set(words, { clearProps: "opacity" });
		gsap.set(
			columns.flatMap((column) => Array.from(column.children)),
			{ clearProps: "transform" },
		);
	};
}
