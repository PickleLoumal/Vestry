import React, {
	useEffect,
	useLayoutEffect,
	useMemo,
	useRef,
	useState,
} from "react";
import {
	AbsoluteFill,
	Audio,
	Sequence,
	Easing,
	interpolate,
	spring,
	useCurrentFrame,
	useVideoConfig,
	staticFile,
	delayRender,
	continueRender,
	cancelRender,
} from "remotion";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "framer-motion";
import { TranscriptRow } from "../../../../frontend/src/pages/ChatPage/TranscriptRow";
import composerInk from "../../research/composer-ink-track.json";
import opticalZoom from "../../research/optical-flow-zoom.json";
import { ChatInput } from "../../../../frontend/src/pages/ChatPage/ChatInput";
import { VestryDataTable } from "../../../../frontend/src/components/ui/VestryDataTable";
import { AttributedAnswerRenderer } from "../../../../frontend/src/components/widgets/AttributedAnswerRenderer";
import { createAttributedDemoAnswer } from "../../../../frontend/src/components/landing/feature-sections/demo-data/attributedDemoAnswer";
import { VestryLogo } from "../../../../frontend/src/components/brand/VestryLogo";
import {
	revealCount,
	titleSchedule,
	reasoningLabels,
	reasoningDuration,
} from "./introducingMotion";
import tracks from "../../research/motion-tracks.json";
import {
	Coffee,
	ArrowDownLeft,
	Check,
	LoaderCircle,
	Utensils,
	Landmark,
} from "../../../../frontend/src/components/icons/AppIcons";
import "@fontsource-variable/inter/index.css";
import "../vestryRemotion.css";

// Film-only deterministic fixtures. Every action handler below is intentionally inert.
const client = new QueryClient({
	defaultOptions: {
		queries: { retry: false, staleTime: Infinity, refetchOnWindowFocus: false },
	},
});
client.setQueryData(["/provider-credentials"], {
	configured: { zhipu: true, deepseek: true },
});
const noop = () => undefined;
// Same typography scope as ChatPage.tsx and its max-w-3xl transcript/composer.
function NativeUI({ children }: { children: React.ReactNode }) {
	return (
		<div
			data-native-ui
			className="vestry-compact-typography vestry-chat-typography vestry-text-primary w-full max-w-3xl bg-white [font-family:var(--font-family-sans)]"
			style={{ width: 768 }}
		>
			{children}
		</div>
	);
}
const clamp = { extrapolateLeft: "clamp", extrapolateRight: "clamp" } as const;
const ramp = (t: number, at: number, d = 0.65) =>
	interpolate(t, [at, at + d], [0, 1], {
		...clamp,
		easing: Easing.bezier(0.16, 1, 0.3, 1),
	});
const seconds = () => useCurrentFrame() / useVideoConfig().fps;
// Content reveal and geometry are separate tracks. Source: primary 15.93–19.13.
const typed = (text: string, t: number, at = 0.35, speed = 62) =>
	text.slice(
		0,
		revealCount(text.length, t * 30, at * 30, (text.length / speed) * 30),
	);
const sampled = (values: number[], f: number) =>
	interpolate(
		f,
		values.map((_, i) => i),
		values,
		clamp,
	);
const center: React.CSSProperties = {
	alignItems: "center",
	justifyContent: "center",
};

function Fonts({ children }: { children: React.ReactNode }) {
	const [ready, setReady] = useState(false);
	const [handle] = useState(() =>
		delayRender("Introducing Vestry local fonts"),
	);
	useEffect(() => {
		Promise.all(
			[
				["Launch Sans", "inter.woff2", "400"],
				["Launch Sans", "inter.woff2", "500"],
				["Launch Serif", "caslon.ttf", "400"],
			].map(async ([name, file, weight]) => {
				const f = await new FontFace(
					name,
					`url(${staticFile("introducing-vestry/" + file)})`,
					{ weight },
				).load();
				document.fonts.add(f);
			}),
		)
			.then(() => {
				setReady(true);
				continueRender(handle);
			})
			.catch(cancelRender);
	}, [handle]);
	return ready ? <>{children}</> : null;
}

// Measured title: primary f174–228. First word exists on the cut;
// suffix reveals while the whole line moves to its FINAL left alignment.
function Title({
	text,
	introduction = false,
}: { text: string; introduction?: boolean }) {
	const frame = useCurrentFrame();
	const metrics = useMemo(() => {
		const ctx = document.createElement("canvas").getContext("2d")!;
		ctx.font = "500 112px 'Launch Sans'";
		const width = (v: string) =>
			ctx.measureText(v).width - Math.max(0, v.length - 1) * 2.8;
		return { width, lines: text.split("\n") };
	}, [text]);
	const { prefix, births } = titleSchedule(text, introduction);
	const count = prefix.length + births.filter((f) => frame >= f).length;
	const visible = text.slice(0, count).split("\n");
	const firstWidth = metrics.width(prefix),
		finalWidth = metrics.width(metrics.lines[0]);
	const startLeft = 960 - firstWidth / 2,
		finalLeft = 960 - finalWidth / 2;
	const sourceX =
		frame < 17
			? sampled(tracks.title.initialX, frame)
			: sampled(tracks.title.suffixX, frame - 17);
	const progress = (459 - sourceX) / (459 - 349);
	const general = frame < 5 ? 0 : 1 - Math.exp(-(frame - 4) * 0.2032524);
	const x = introduction
		? startLeft + (finalLeft - startLeft) * progress
		: startLeft + (finalLeft - startLeft) * general;
	return (
		<AbsoluteFill style={center}>
			<div
				style={{
					position: "absolute",
					left: x,
					top: 540 - (metrics.lines.length * 116) / 2,
					fontSize: 112,
					fontWeight: 500,
					letterSpacing: -2.8,
					lineHeight: "116px",
					whiteSpace: "pre",
					color: "#0b0b0b",
				}}
			>
				{visible.map((line, i) => (
					<div
						key={i}
						style={{
							height: 116,
							position: "relative",
							left: i ? (finalWidth - metrics.width(metrics.lines[i])) / 2 : 0,
						}}
					>
						{line}
					</div>
				))}
			</div>
		</AbsoluteFill>
	);
}
function Menu() {
	const t = seconds();
	const expand = ramp(t, 0.8, 0.7);
	const close = ramp(t, 3.25, 0.35);
	const labels = [
		"Record a payment",
		"Categorize expenses",
		"Review transactions",
		"Track commitments",
		"Understand cash flow",
		"Compare scenarios",
		"Plan your next move",
	];
	const h = 112 + 520 * expand * (1 - close);
	return (
		<AbsoluteFill style={center}>
			<div
				style={{
					width: 510,
					height: h,
					border: "1px solid #e7e7e7",
					borderRadius: 26,
					boxShadow: "0 4px 12px #0000000c",
					overflow: "hidden",
					padding: "22px 30px",
					position: "relative",
				}}
			>
				<div style={{ opacity: 1 - close }}>
					{labels.map((s, i) => (
						<div key={s} style={{ height: 78, fontSize: 23 }}>
							{s}
							<div style={{ fontSize: 17, color: "#999", marginTop: 3 }}>
								Your financial workspace
							</div>
						</div>
					))}
				</div>
				<div
					style={{
						position: "absolute",
						inset: "22px 30px",
						opacity: close,
						fontSize: 25,
					}}
				>
					Vestry{" "}
					<span style={{ float: "right", opacity: ramp(t, 3.7) }}>✓</span>
					<div style={{ fontSize: 18, color: "#999", marginTop: 3 }}>
						One agent. All of it.
					</div>
				</div>
			</div>
		</AbsoluteFill>
	);
}
function composerCount(text: string, frame: number, inputFrames: number) {
	const sourceFrame = Math.max(
		0,
		Math.min(95, (frame / (inputFrames - 1)) * 95),
	);
	const p = sampled(composerInk.progress, sourceFrame);
	return Math.floor(text.length * p);
}
// Keep Lexical, its wrapping, toolbar and the native border. The film only
// schedules input and places the complete component within the camera.
function ComposerField({
	prompt,
	frame,
	inputFrames,
}: { prompt: string; frame: number; inputFrames: number }) {
	const text = prompt.slice(0, composerCount(prompt, frame, inputFrames));
	return (
		<div className="film-composer">
			<NativeUI>
				<ChatInput
					input={text}
					setInput={noop}
					mentions={[]}
					isProcessing={false}
					handleSend={noop}
					model="glm-5.2"
					onModelChange={noop}
					dropUp
					composerPlaceholderVariant="followUp"
				/>
			</NativeUI>
			<style>{`.film-composer [contenteditable] p:last-child::after{content:'';display:inline-block;width:1px;height:1em;background:#171717;vertical-align:-.12em;opacity:${frame % 30 < 21 ? 1 : 0}}`}</style>
		</div>
	);
}
function GeneratedText({
	text,
	frame,
	id,
}: { text: string; frame: number; id: string }) {
	// Token-sized additions in the actual renderer. Immediate reveal avoids a
	// second wall-clock typewriter fighting Remotion's deterministic frame clock.
	const words = text.split(/(?<=\s)/);
	let visible = words.slice(0, Math.max(0, Math.floor(frame / 2))).join("");
	if ((visible.match(/\*\*/g)?.length ?? 0) % 2)
		visible = visible.trimEnd() + "**";
	return (
		<AttributedAnswerRenderer
			source={{
				kind: "preview",
				itemId: id,
				revealOrigin: "immediate",
				markdown: visible,
				liveEvidence: [],
			}}
		/>
	);
}
// Restored from the earlier full-screen Thought composition: same 99px type,
// 1.48s phrases, 0.95s sweep and opposing 0.32s horizontal masks.
function Thought({ labels }: { labels: string[] }) {
	const t = seconds();
	const length = 1.48;
	const i = Math.min(labels.length - 1, Math.floor(t / length));
	const local = t - i * length;
	const sweep = (local / 0.95) * 190 - 45;
	return (
		<AbsoluteFill style={{ ...center, background: "white" }}>
			<div
				style={{
					fontSize: 99,
					fontWeight: 500,
					letterSpacing: -4,
					position: "relative",
				}}
			>
				{i > 0 && local < 0.32 && (
					<div
						style={{
							position: "absolute",
							left: "50%",
							whiteSpace: "nowrap",
							transform: "translateX(-50%)",
							opacity: 1 - ramp(local, 0, 0.32),
							maskImage: `linear-gradient(90deg,transparent ${local * 400}%,black ${local * 400 + 30}%)`,
							color: "#aaa",
						}}
					>
						{labels[i - 1]}
					</div>
				)}
				<div
					style={{
						whiteSpace: "nowrap",
						opacity: ramp(local, 0, 0.16),
						maskImage:
							i === 0
								? "none"
								: `linear-gradient(90deg,black ${local * 400}%,transparent ${local * 400 + 28}%)`,
						backgroundImage: `linear-gradient(100deg,#b7b7b7 ${sweep - 35}%,#707070 ${sweep}%,#eee ${sweep + 25}%,#aaa ${sweep + 55}%)`,
						backgroundClip: "text",
						WebkitBackgroundClip: "text",
						color: "transparent",
					}}
				>
					{labels[i]}
				</div>
			</div>
		</AbsoluteFill>
	);
}

// Entire interaction: third reference 20.8–30.5, with the primary composer's
// measured cadence. Full-screen masked reasoning interrupts the product clock;
// the same sent message and result resume when the processing interlude finishes.
function Conversation({
	kind,
	prompt,
	inputFrames,
}: {
	kind: "single" | "batch" | "analysis";
	prompt: string;
	inputFrames: number;
}) {
	const rawFrame = useCurrentFrame();
	const processingStart = inputFrames + 24;
	const processingFrames = reasoningDuration(kind);
	const processingEnd = processingStart + processingFrames;
	const frame = rawFrame - (rawFrame >= processingEnd ? processingFrames : 0);
	if (rawFrame >= processingStart && rawFrame < processingEnd) {
		return (
			<Sequence from={processingStart} durationInFrames={processingFrames}>
				<Thought labels={reasoningLabels[kind]} />
			</Sequence>
		);
	}
	const sent = frame >= inputFrames;
	const after = frame - inputFrames;
	const outputAt = inputFrames + 50;

	const move = spring({
		frame: after,
		fps: 30,
		config: { damping: 26, stiffness: 190 },
		durationInFrames: 24,
	});
	const scroll =
		kind === "analysis" ? ramp(frame / 30, outputAt / 30, 0.9) * 500 : 0;
	const reply =
		kind === "single"
			? "I found HSBC Premier. Review this entry before I record it."
			: kind === "batch"
				? "Three entries, with their accounts and categories matched. Ready for your review."
				: "I'll compare your cash runway under three scenarios, keeping the purchase reserve separate.";
	if (!sent)
		return (
			<AbsoluteFill style={center}>
				<div style={{ transform: "scale(1.6)" }}>
					<ComposerField
						prompt={prompt}
						frame={frame}
						inputFrames={inputFrames}
					/>
				</div>
			</AbsoluteFill>
		);
	const focus =
		kind === "analysis" ? 0 : ramp(frame / 30, (outputAt + 18) / 30, 0.85);
	const codeAt = outputAt + 96,
		resultAt = codeAt + 70;
	return (
		<AbsoluteFill
			style={{
				overflow: "hidden",
				transform: `translateY(${-100 * focus}px) scale(${1 + 0.4 * focus})`,
				transformOrigin: "50% 650px",
			}}
		>
			{(kind !== "analysis" || frame < codeAt) && (
				<>
					<div
						style={{
							position: "absolute",
							left: 346,
							top: 475 - 215 * move - scroll,
							width: 768,
							transform: "scale(1.6)",
							transformOrigin: "0 0",
						}}
					>
						<NativeUI>
							<TranscriptRow
								msg={{
									id: kind === "single" ? 1 : kind === "batch" ? 2 : 3,
									role: "user",
									content: prompt,
									timestamp: "2026-09-09T00:00:00Z",
								}}
							/>
						</NativeUI>
					</div>
					{after >= 24 && (
						<div
							style={{
								position: "absolute",
								left: 346,
								top: 415 - scroll,
								width: 768,
								transform: "scale(1.6)",
								transformOrigin: "0 0",
							}}
						>
							<NativeUI>
								<GeneratedText
									text={reply}
									frame={after - 24}
									id={`film-${kind}-preview`}
								/>
							</NativeUI>
						</div>
					)}
				</>
			)}
			{kind !== "analysis" && frame >= outputAt && (
				<Sequence from={outputAt + processingFrames}>
					<AbsoluteFill style={{ transform: "translateY(110px)" }}>
						<TransactionObjects batch={kind === "batch"} />
					</AbsoluteFill>
				</Sequence>
			)}
			{kind === "analysis" && frame >= outputAt && frame < codeAt && (
				<Sequence from={outputAt + processingFrames} durationInFrames={96}>
					<AbsoluteFill style={{ transform: `translateY(${550 - scroll}px)` }}>
						<Assumptions />
					</AbsoluteFill>
				</Sequence>
			)}
			{kind === "analysis" && frame >= codeAt && frame < resultAt && (
				<Sequence from={codeAt + processingFrames} durationInFrames={70}>
					<CalculationCode />
				</Sequence>
			)}
			{kind === "analysis" && frame >= resultAt && (
				<Sequence from={resultAt + processingFrames}>
					<Results />
				</Sequence>
			)}
		</AbsoluteFill>
	);
}

// Third reference 10.5–12.5: one object, expanding list, staggered status completion.
// Financial entries replace connected accounts; approval remains explicit.
function TransactionObjects({ batch = false }: { batch?: boolean }) {
	const f = useCurrentFrame();
	const expand = spring({
		frame: f - 15,
		fps: 30,
		config: { damping: 24, stiffness: 180 },
		durationInFrames: 22,
	});
	const approveAt = batch ? 62 : 61;
	const done = f >= approveAt;
	const entries = batch
		? [
				{
					name: "Fund distribution",
					amount: "+48,000",
					meta: "Investment income · HSBC Premier",
					icon: ArrowDownLeft,
				},
				{
					name: "Tax reserve",
					amount: "−92,000",
					meta: "Tax payment · HSBC Premier",
					icon: Landmark,
				},
				{
					name: "Advisory lunch",
					amount: "−880",
					meta: "Food & drink · HSBC Premier",
					icon: Utensils,
				},
			]
		: [
				{
					name: "Morning coffee",
					amount: "−48",
					meta: "Food & drink · HSBC Premier",
					icon: Coffee,
				},
			];
	const height = 94 + (batch ? 188 : 36) * expand;
	return (
		<AbsoluteFill style={center}>
			<div
				style={{
					width: 650,
					fontFamily: "'Inter Variable',sans-serif",
					position: "relative",
				}}
			>
				<div
					style={{
						fontSize: 15,
						color: "#8c9298",
						display: "flex",
						alignItems: "center",
						gap: 8,
						marginBottom: 18,
						opacity: f >= 18 ? 0 : 1,
					}}
				>
					<LoaderCircle
						size={15}
						style={{ transform: `rotate(${f * 18}deg)` }}
					/>
					Preparing {batch ? "entries" : "entry"}
				</div>
				<div
					style={{
						height,
						border: "1px solid #e7e8e9",
						borderRadius: 22,
						overflow: "hidden",
						background: "white",
						boxShadow: "0 2px 5px #00000006",
					}}
				>
					{entries.map((entry, i) => {
						const reveal = spring({
							frame: f - (i ? 16 + i * 3 : 0),
							fps: 30,
							config: { damping: 26, stiffness: 220 },
						});
						const finished = f >= approveAt + i * 4;
						const Icon = entry.icon;
						return (
							<div
								key={entry.name}
								style={{
									height: batch ? 94 : 130,
									display: "flex",
									alignItems: "center",
									gap: 16,
									padding: "18px 24px",
									opacity: i ? reveal : 1,
									transform: `translateY(${i ? 28 * (1 - reveal) : 0}px)`,
								}}
							>
								<div
									style={{
										width: 40,
										height: 40,
										borderRadius: 12,
										background: "#f4f5f6",
										display: "grid",
										placeItems: "center",
										color: "#566773",
									}}
								>
									<Icon size={21} strokeWidth={1.6} />
								</div>
								<div style={{ flex: 1 }}>
									<div style={{ fontSize: 21, letterSpacing: -0.5 }}>
										{entry.name}
									</div>
									<div
										style={{
											fontSize: 13,
											color: "#989da2",
											marginTop: 6,
											opacity: expand,
										}}
									>
										{entry.meta}
									</div>
								</div>
								<div
									style={{
										textAlign: "right",
										fontSize: 21,
										fontVariantNumeric: "tabular-nums",
										letterSpacing: -0.6,
									}}
								>
									{entry.amount}
									<div
										style={{
											fontSize: 11,
											color: "#a3a7ab",
											marginTop: 5,
											letterSpacing: 0,
										}}
									>
										HKD
									</div>
								</div>
								<div
									style={{
										width: 18,
										marginLeft: 10,
										color: finished ? "#528471" : "#a3a7ab",
									}}
								>
									{finished ? (
										<Check size={18} />
									) : (
										<LoaderCircle
											size={16}
											style={{ transform: `rotate(${f * 18 + i * 35}deg)` }}
										/>
									)}
								</div>
							</div>
						);
					})}
				</div>
				<div
					style={{
						height: 52,
						marginTop: 18,
						display: "flex",
						alignItems: "center",
						justifyContent: "flex-end",
						opacity: Math.min(1, Math.max(0, (f - 34) / 5)),
					}}
				>
					{done ? (
						<span style={{ fontSize: 14, color: "#69766e" }}>Recorded</span>
					) : (
						<div
							style={{
								fontSize: 14,
								padding: "10px 18px",
								borderRadius: 99,
								background: "#171717",
								color: "white",
							}}
						>
							{batch ? "Approve all" : "Approve entry"}
						</div>
					)}
				</div>
				{f >= 42 && f < approveAt + 8 && (
					<Pointer
						x={600 + 95 * (1 - ramp(f / 30, 42 / 30, 0.5))}
						y={height + 70 + 65 * (1 - ramp(f / 30, 42 / 30, 0.5))}
						press={f >= approveAt - 2 && f <= approveAt + 2}
					/>
				)}
			</div>
		</AbsoluteFill>
	);
}

const monthlySpend = 30000;
const scenarios = [
	{
		name: "Current plan",
		color: "#ed9b22",
		start: 420000,
		spend: monthlySpend,
	},
	{
		name: "Trim flexible spending",
		color: "#df508d",
		start: 420000,
		spend: 27000,
	},
	{
		name: "Defer planned purchase",
		color: "#08aace",
		start: 480000,
		spend: monthlySpend,
	},
];
function Chart() {
	const t = seconds();
	return (
		<div
			style={{
				background: "white",
				border: "1px solid #e4e4e4",
				borderRadius: 22,
				padding: 38,
				width: 1280,
				height: 650,
			}}
		>
			<div style={{ fontSize: 30, fontWeight: 500 }}>
				12-month cash runway · No new income
			</div>
			<div style={{ display: "flex", gap: 30, fontSize: 19, marginTop: 20 }}>
				{scenarios.map((s) => (
					<span key={s.name}>
						<span style={{ color: s.color }}>■</span> {s.name}
						<span
							style={{
								display: "block",
								marginLeft: 20,
								marginTop: 8,
								fontWeight: 500,
								color: "#222",
							}}
						>
							{(s.start / s.spend).toFixed(1)} months
						</span>
					</span>
				))}
			</div>
			<svg viewBox="0 0 1200 470" width="100%" style={{ marginTop: 20 }}>
				{[0, 1, 2, 3, 4].map((i) => (
					<g key={i}>
						<line
							x1="105"
							x2="1170"
							y1={45 + i * 85}
							y2={45 + i * 85}
							stroke="#e8e8e8"
							strokeDasharray="4 5"
						/>
						<text x="0" y={52 + i * 85} fontSize="20" fill="#8c8c8c">
							{480 - i * 100}k
						</text>
					</g>
				))}
				{Array.from({ length: 13 }, (_, i) => (
					<text key={i} x={105 + i * 88} y="437" fontSize="18" fill="#999">
						{i}
					</text>
				))}
				{scenarios.map((s, i) => (
					<polyline
						key={s.name}
						fill="none"
						stroke={s.color}
						strokeWidth="4"
						pathLength="1"
						strokeDasharray="1"
						strokeDashoffset={1 - ramp(t, 0.25 + i * 0.8, 1.4)}
						points={Array.from(
							{ length: 13 },
							(_, i) =>
								`${105 + i * 88},${45 + ((480000 - (s.start - s.spend * i)) / 100000) * 85}`,
						).join(" ")}
					/>
				))}
			</svg>
			{
				<div style={{ fontSize: 16, color: "#999" }}>
					HKD · Months from today · Illustrative scenario assumptions
				</div>
			}
		</div>
	);
}
function Results() {
	return (
		<AbsoluteFill style={center}>
			<Chart />
		</AbsoluteFill>
	);
}
function Assumptions() {
	const t = seconds();
	const rows = [
		["Available cash", "420,000", "After purchase reserve"],
		["Essential monthly spend", "21,000", "Expense categories"],
		["Flexible monthly spend", "9,000", "Expense categories"],
		["Total monthly spend", "30,000", "21,000 + 9,000"],
		["Purchase reserve", "60,000", "Held separately from available cash"],
		["New income", "0", "Over the next 12 months"],
	];
	return (
		<AbsoluteFill style={center}>
			<div
				style={{
					width: 1300,
					transform: `translateY(${-25 * ramp(t, 2)}px)`,
				}}
			>
				<VestryDataTable>
					<thead>
						<tr>
							{["Metric", "HKD / result", "Source or calculation"].map((s) => (
								<th
									key={s}
									style={{ fontSize: 21, padding: 24, textAlign: "left" }}
								>
									{s}
								</th>
							))}
						</tr>
					</thead>
					<tbody>
						{rows.map((row, i) => (
							<tr
								key={row[0]}
								style={{
									opacity: ramp(t, i * 0.16),
									background: i === 3 ? "#eaf3ff" : "transparent",
								}}
							>
								{row.map((s, j) => (
									<td
										key={j}
										style={{
											fontSize: 24,
											padding: 24,
											borderTop: "1px solid #eee",
										}}
									>
										{s}
									</td>
								))}
							</tr>
						))}
					</tbody>
				</VestryDataTable>
			</div>
		</AbsoluteFill>
	);
}
function CalculationCode() {
	const t = seconds();
	const lines = [
		"# Compare cash runway under explicit assumptions",
		"available_cash = 420_000",
		"purchase_reserve = 60_000",
		"monthly_spend = 30_000",
		"",
		"baseline = available_cash / monthly_spend",
		"lower_spend = available_cash / (monthly_spend * 0.9)",
		"defer_purchase = (available_cash + purchase_reserve) / monthly_spend",
		"",
		"# Result: 14.0 / 15.6 / 16.0 months",
	];
	return (
		<AbsoluteFill
			style={{
				background: "#0d121b",
				color: "#c5d0da",
				padding: "140px 180px",
				fontFamily: "ui-monospace, monospace",
			}}
		>
			<div style={{ fontSize: 22, color: "#667383", marginBottom: 70 }}>
				VESTRY / SCENARIO CALCULATION
			</div>
			{lines.map((line, i) => (
				<div
					key={i}
					style={{
						fontSize: 29,
						lineHeight: 1.9,
						opacity: ramp(t, i * 0.045, 0.2),
						background: i === 5 ? "#26384b" : "transparent",
					}}
				>
					<span
						style={{ display: "inline-block", width: 75, color: "#546170" }}
					>
						{i + 1}
					</span>
					<span
						style={{
							color: line.startsWith("#")
								? "#627786"
								: i > 4
									? "#a3d4e4"
									: "#d7caad",
						}}
					>
						{line}
					</span>
				</div>
			))}
		</AbsoluteFill>
	);
}
function Pointer({
	x,
	y,
	press = false,
}: { x: number; y: number; press?: boolean }) {
	return (
		<svg
			width="28"
			height="34"
			viewBox="0 0 28 34"
			style={{
				position: "absolute",
				left: x,
				top: y,
				transform: `scale(${press ? 0.85 : 1})`,
				filter: "drop-shadow(0 1px 1px #888)",
			}}
		>
			<path
				d="M2 1 L2 26 L9 20 L14 31 L19 29 L14 18 L24 18Z"
				fill="#111"
				stroke="white"
				strokeWidth="2"
			/>
		</svg>
	);
}
// Auxiliary Refreshed 47.5–55.5: outline becomes the very same filled glyph.
// The final symbol then cuts in at a fixed center, as in the primary ending.
function Mark() {
	return (
		<AbsoluteFill style={center}>
			<VestryLogo className="size-48" />
		</AbsoluteFill>
	);
}

const evidenceAnswer = createAttributedDemoAnswer({
	id: "vestry-film-evidence",
	blocks: [
		{
			type: "paragraph",
			inlines: [
				{
					evidence: {
						evidenceId: "runway",
						label: "Current runway",
						displayValue: "14.0 months",
						source: "calc",
						toolName: "analysis_exec",
						locator: "scenario.baseline.runway",
						calculationMethod:
							"HKD 420,000 available cash ÷ HKD 30,000 monthly spending = 14.0 months. Purchase reserve: HKD 60,000 held separately. No new income.",
					},
					marks: ["strong"],
				},
				" of runway with ",
				{
					evidence: {
						evidenceId: "cash",
						label: "Available cash",
						displayValue: "HKD 420,000",
						source: "ledger",
						toolName: "get_net_worth",
						locator: "available_cash",
						sourceTitle: "Cash after purchase reserve",
					},
				},
				" available cash and no new income.",
			],
		},
		{
			type: "paragraph",
			inlines: [
				"Reducing monthly spending by 10% extends that to ",
				{
					evidence: {
						evidenceId: "reduced",
						label: "Reduced spending runway",
						displayValue: "15.6 months",
						source: "calc",
						toolName: "analysis_exec",
						locator: "scenario.reduced.runway",
						calculationMethod:
							"420,000 ÷ 27,000 = 15.5556 months, rounded to 15.6.",
					},
					marks: ["strong"],
				},
				". Deferring the purchase gives you 16.0 months.",
			],
		},
	],
});
// Position the real portal from the real trigger. Both use the same camera scale.
// Only film coordinates are controlled; content, width, type, border and cascade
// are the repository's AttributedAnswerRenderer / VestrySelectionMenu components.
function NativeEvidenceOpen({
	detail,
	scale,
	frame,
}: { detail: boolean; scale: number; frame: number }) {
	useLayoutEffect(() => {
		const handle = delayRender("Evidence anchor and native cascade layout");
		let attempts = 0,
			raf = 0,
			settled = 0;
		const layout = () => {
			const dialog = document.querySelector<HTMLElement>(
				'[role="dialog"][aria-label="Evidence for Current runway"]',
			);
			const anchor = document.querySelector<HTMLElement>(
				'#film-answer [aria-label="Inspect evidence for Current runway"]',
			);
			const wrapper = dialog?.closest<HTMLElement>(
				"[data-radix-popper-content-wrapper]",
			);
			if (!dialog || !anchor || !wrapper) {
				if (attempts++ > 40) {
					cancelRender(new Error("Native evidence did not mount"));
					return;
				}
				raf = requestAnimationFrame(layout);
				return;
			}
			const root = document.querySelector<HTMLElement>(".introducing-vestry")!;
			const rect = root.getBoundingClientRect();
			const viewportScale = rect.width / 1920;
			const bounds = anchor.getBoundingClientRect();
			const groupWidth = (416 + 16 + 300) * scale;
			const x = Math.max(
				60,
				Math.min(
					(bounds.left - rect.left) / viewportScale,
					1920 - groupWidth - 80,
				),
			);
			const y = (bounds.bottom - rect.top) / viewportScale + 7 * scale;
			wrapper.style.setProperty(
				"transform",
				`translate(${rect.left + x * viewportScale}px,${rect.top + y * viewportScale}px) scale(${scale * viewportScale})`,
				"important",
			);
			wrapper.style.transformOrigin = "0 0";
			wrapper.style.fontFamily = "'Inter Variable',sans-serif";
			wrapper.dataset.filmEvidence = "true";
			if (detail) {
				const button = Array.from(dialog.querySelectorAll("button")).find((b) =>
					b.textContent?.includes("Current runway"),
				);
				if (button && !button.dataset.filmOpened) {
					button.dataset.filmOpened = "true";
					button.click();
					settled = 0;
				}
				const cascade = dialog.querySelector<HTMLElement>(
					'[aria-label="Evidence details for Current runway"]',
				);
				if (cascade) {
					cascade.style.setProperty("left", "calc(100% + 16px)", "important");
					cascade.style.setProperty("right", "auto", "important");
					cascade.style.setProperty("top", "20px", "important");
				}
			}
			// The film opens this popover declaratively, but depicts a pointer click.
			// Radix autofocus otherwise leaves a keyboard focus ring on the first row;
			// the scroll viewport clips its edges into four grey corner fragments.
			// Clear only this synthetic focus, keeping the native active-row surface.
			const focused = document.activeElement;
			if (focused instanceof HTMLElement && dialog.contains(focused)) {
				focused.blur();
			}
			if (settled++ < 4) raf = requestAnimationFrame(layout);
			else continueRender(handle);
		};
		layout();
		return () => {
			cancelAnimationFrame(raf);
			continueRender(handle);
		};
	}, [detail, scale, frame]);
	return (
		<style>{`[data-film-evidence] [aria-label="Evidence details for Current runway"] { top:20px !important;left:calc(100% + 16px) !important;right:auto !important;margin-left:0 !important;margin-right:0 !important; }`}</style>
	);
}
function Answer() {
	const f = useCurrentFrame();
	const zoomFrame = f + 2029;
	const samples = opticalZoom.samples;
	const measuredScale = interpolate(
		zoomFrame,
		samples.map((s) => s.frame),
		samples.map((s) => s.scale),
		clamp,
	);
	const zoom = (measuredScale - 1) / 0.4993;
	const follow = f >= 188;
	const settleBack = follow ? ramp(f / 30, 188 / 30, 0.7) : 0;
	const scale = (1.65 + 0.823845 * zoom) * (1 - 0.18 * settleBack);
	const opened = f >= 136 && !follow;
	const detail = f >= 157;
	const top = 335 - 55 * zoom - 100 * settleBack;
	const left = 326 - 130 * zoom + 70 * settleBack;
	const ref = useRef<HTMLDivElement>(null);
	const [target, setTarget] = useState({ x: 1100, y: 380 });
	useLayoutEffect(() => {
		const el = ref.current?.querySelector<HTMLElement>(
			'[aria-label="Inspect evidence for Current runway"]',
		);
		const stage = document.querySelector<HTMLElement>(".introducing-vestry");
		if (el && stage) {
			const b = el.getBoundingClientRect(),
				r = stage.getBoundingClientRect(),
				s = r.width / 1920;
			setTarget({
				x: (b.left + b.width * 0.65 - r.left) / s,
				y: (b.top + b.height * 0.7 - r.top) / s,
			});
		}
	}, [scale, opened, top, left, f >= 76]);
	const approach = ramp(f / 30, 86 / 30, 0.65);
	return (
		<AbsoluteFill>
			<div
				id="film-answer"
				ref={ref}
				style={{
					position: "absolute",
					left,
					top,
					width: 768,
					transform: `scale(${scale})`,
					transformOrigin: "0 0",
				}}
			>
				<NativeUI>
					{f < 76 ? (
						<GeneratedText
							text={
								"**14.0 months** of runway with HKD 420,000 available cash and no new income.\n\nReducing monthly spending by 10% extends that to **15.6 months**. Deferring the purchase gives you **16.0 months**."
							}
							frame={f + 2}
							id="film-runway-preview"
						/>
					) : (
						<AttributedAnswerRenderer
							key={opened ? "open" : "closed"}
							source={{
								kind: "canonical",
								itemId: evidenceAnswer.document.document_id,
								revealOrigin: "immediate",
								document: evidenceAnswer.document,
								attribution: evidenceAnswer.attribution,
							}}
							initialOpenEvidenceId={opened ? "runway" : undefined}
						/>
					)}
				</NativeUI>
				{follow && (
					<div
						style={{
							marginTop: 70,
							transform: `translateY(${35 * (1 - ramp(f / 30, 188 / 30, 0.7))}px)`,
						}}
					>
						<NativeUI>
							<ChatInput
								input={typed(
									"What changes if I take three months off?",
									(f - 188) / 30,
									0.12,
									43,
								)}
								setInput={noop}
								mentions={[]}
								isProcessing={false}
								handleSend={noop}
								model="glm-5.2"
								onModelChange={noop}
								dropUp
							/>
						</NativeUI>
					</div>
				)}
			</div>
			{f >= 86 && f < 148 && (
				<Pointer
					x={target.x + 160 * (1 - approach)}
					y={target.y + 120 * (1 - approach)}
					press={f >= 134 && f < 138}
				/>
			)}
			{f >= 106 && !follow && (
				<style>{`#film-answer [aria-label="Inspect evidence for Current runway"]{background:linear-gradient(90deg,#dceafa ${Math.min(100, ((f - 106) / 20) * 100)}%,transparent 0)}`}</style>
			)}
			{opened && (
				<NativeEvidenceOpen
					key={detail ? "detail" : "summary"}
					detail={detail}
					scale={scale}
					frame={f}
				/>
			)}
		</AbsoluteFill>
	);
}

function End() {
	const t = seconds();
	return (
		<AbsoluteFill style={center}>
			<div
				style={{
					fontFamily: "Launch Serif",
					fontSize: 114,
					letterSpacing: -5,
					WebkitTextStroke: t < 0.3 ? ".7px currentColor" : undefined,
					WebkitTextFillColor: t < 0.3 ? "transparent" : undefined,
				}}
			>
				Leviathan<span style={{ color: "#78838d" }}>vestry</span>
				<sup style={{ fontSize: 40, color: "#babbb8", verticalAlign: "super" }}>
					1
				</sup>
			</div>
		</AbsoluteFill>
	);
}

export const filmShots = [
	{ frame: 0, end: 174, label: "Many tasks \u2192 one agent", node: <Menu /> },
	{
		frame: 174,
		end: 229,
		label: "Introduction",
		node: <Title text="Introducing Vestry" introduction />,
	},
	{
		frame: 229,
		end: 325,
		label: "Promise",
		node: <Title text={"Your money,\none capable agent"} />,
	},
	{
		frame: 325,
		end: 391,
		label: "Simple entry title",
		node: <Title text="Starts with a simple entry" />,
	},
	{
		frame: 391,
		end: 761,
		label: "Single entry: input \u2192 message \u2192 reply \u2192 approval",
		node: (
			<Conversation
				kind="single"
				inputFrames={96}
				prompt="Record HKD 48 for coffee today, paid from HSBC Premier."
			/>
		),
	},
	{
		frame: 761,
		end: 804,
		label: "Recorded title",
		node: <Title text="Recorded. Just like that." />,
	},
	{
		frame: 804,
		end: 870,
		label: "Batch title",
		node: <Title text="Handles the moving parts" />,
	},
	{
		frame: 870,
		end: 1215,
		label: "Batch: input \u2192 message \u2192 reply \u2192 three entries",
		node: (
			<Conversation
				kind="batch"
				inputFrames={112}
				prompt="Record HKD 48,000 fund income, a HKD 92,000 tax payment, and a HKD 880 advisory lunch."
			/>
		),
	},
	{
		frame: 1215,
		end: 1291,
		label: "Analysis title",
		node: <Title text="Goes deeper when you need it" />,
	},
	{
		frame: 1291,
		end: 1878,
		label:
			"Analysis: question \u2192 assumptions \u2192 calculation \u2192 outcomes",
		node: (
			<Conversation
				kind="analysis"
				inputFrames={112}
				prompt="Model 12 months without income. Compare my current plan with spending 10% less or deferring my HKD 60,000 purchase."
			/>
		),
	},
	{
		frame: 1878,
		end: 1935,
		label: "Evidence title",
		node: <Title text="Clarity behind every number" />,
	},
	{
		frame: 1935,
		end: 2164,
		label: "Answer generates \u2192 native evidence \u2192 follow-up",
		node: <Answer />,
	},
	{
		frame: 2164,
		end: 2240,
		label: "Closing promise",
		node: <Title text="Make room for what matters." />,
	},
	{ frame: 2240, end: 2277, label: "Brand wordmark", node: <End /> },
	{ frame: 2277, end: 2338, label: "Brand symbol", node: <Mark /> },
];
export const filmDurationInFrames = 2338;
function SoundDesign() {
	const clicks = filmShots.flatMap((shot) => {
		if (shot.node.type === Conversation) {
			const p = shot.node.props;
			return [
				shot.frame + p.inputFrames,
				...(p.kind === "analysis"
					? []
					: [
							shot.frame +
								p.inputFrames +
								reasoningDuration(p.kind) +
								50 +
								(p.kind === "batch" ? 62 : 61),
						]),
			];
		}
		return shot.node.type === Answer
			? [shot.frame + 136, shot.frame + 157]
			: [];
	});
	const sweeps = filmShots.flatMap((shot) =>
		shot.node.type === Menu
			? [24, 98]
			: shot.node.type === Conversation
				? [
						shot.frame + shot.node.props.inputFrames,
						...reasoningLabels[
							shot.node.props.kind as keyof typeof reasoningLabels
						]
							.slice(1)
							.map(
								(_, i) =>
									shot.frame +
									shot.node.props.inputFrames +
									24 +
									Math.round((i + 1) * 1.48 * 30),
							),
					]
				: shot.node.type === Answer
					? [shot.frame + 106]
					: [],
	);
	const completeCues = filmShots.flatMap((shot) =>
		shot.node.type === Conversation && shot.node.props.kind !== "analysis"
			? (shot.node.props.kind === "batch" ? [62, 66, 70] : [61]).map(
					(f) =>
						shot.frame +
						shot.node.props.inputFrames +
						reasoningDuration(shot.node.props.kind) +
						50 +
						f,
				)
			: [],
	);
	return (
		<>
			<Audio src={staticFile("introducing-vestry/pulse.wav")} volume={0.68} />
			<Audio src={staticFile("introducing-vestry/typing.wav")} volume={0.42} />
			{clicks.map((frame) => (
				<Sequence key={`click-${frame}`} from={frame} durationInFrames={12}>
					<Audio
						src={staticFile("introducing-vestry/mouse-click.wav")}
						volume={0.25}
					/>
				</Sequence>
			))}
			{sweeps.map((frame) => (
				<Sequence key={`sweep-${frame}`} from={frame} durationInFrames={12}>
					<Audio
						src={staticFile("introducing-vestry/whoosh.wav")}
						volume={0.1}
					/>
				</Sequence>
			))}
			{completeCues.map((frame) => (
				<Sequence key={`done-${frame}`} from={frame} durationInFrames={10}>
					<Audio
						src={staticFile("introducing-vestry/ui-switch.wav")}
						volume={0.16}
					/>
				</Sequence>
			))}
		</>
	);
}
function FilmTimeline() {
	return (
		<>
			{filmShots.map((shot) => (
				<Sequence
					key={shot.frame}
					from={shot.frame}
					durationInFrames={shot.end - shot.frame}
					name={shot.label}
				>
					{shot.node}
				</Sequence>
			))}
		</>
	);
}
export function IntroducingVestry() {
	return (
		<QueryClientProvider client={client}>
			<MotionConfig reducedMotion="always" transition={{ duration: 0 }}>
				<AbsoluteFill
					className="introducing-vestry"
					style={{
						background: "#fff",
						color: "#0b0b0b",
						fontFamily: "Launch Sans, sans-serif",
					}}
				>
					<Fonts>
						<style>{`.introducing-vestry *, .introducing-vestry *::before, .introducing-vestry *::after {animation:none!important; transition:none!important; caret-color:transparent!important} .introducing-vestry [contenteditable] {outline:none} body:has(.introducing-vestry) [data-radix-popper-content-wrapper] *{animation:none!important;transition:none!important}`}</style>
						<SoundDesign />
						<FilmTimeline />
					</Fonts>
				</AbsoluteFill>
			</MotionConfig>
		</QueryClientProvider>
	);
}
