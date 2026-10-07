import { Fragment, useEffect, useLayoutEffect, useRef } from "react";
import Lenis from "lenis";
import "lenis/dist/lenis.css";
import {
	motion,
	useReducedMotion,
	useScroll,
	useTransform,
} from "framer-motion";
import { BetaPlan } from "./BetaPlan";
import { HeroStatementSection } from "../../components/landing/HeroStatementSection";
import "./download-landing.css";
import { InvitationMacDownload } from "./InvitationMacDownload";
import desktopPreviewUrl from "./assets/vestry-desktop-preview.png";
import mikeNameImageUrl from "./assets/huangjiangjiang-mike-fine-script-v1.png";
import quoteLeftImageUrl from "./assets/highlighter-quote-left-v1.png";
import quoteRightImageUrl from "./assets/highlighter-quote-right-v1.png";
import underlineImageUrl from "./assets/highlighter-underline-v1.png";
import senderSignatureImageUrl from "./assets/jiang-signature-mist-blue-v1.png";
import cofounderSignatureImageUrl from "./assets/guoyi-xuan-signature-mist-blue-v1.png";
import guestNameImageUrl from "./assets/xiaohaiyang-kiona-fine-script-v1.png";
import yihengNameImageUrl from "./assets/wang-yiheng-fine-script-v1.png";
import cedarNameImageUrl from "./assets/yinboyan-cedar-fine-script-v1.png";
import amberNameImageUrl from "./assets/baiyixuan-amber-fine-script-v1.png";
import wanghaiNameImageUrl from "./assets/wanghai-yan-fine-script-v1.png";

const recipients = [
	{
		name: "Xiaohaiyang Kiona",
		image: guestNameImageUrl,
		width: 2092,
		height: 752,
	},
	{
		name: "Huangjiangjiang Mike",
		image: mikeNameImageUrl,
		width: 1916,
		height: 821,
	},
	{ name: "Wang Yiheng", image: yihengNameImageUrl, width: 2092, height: 752 },
	{
		name: "Yinboyan Cedar",
		image: cedarNameImageUrl,
		width: 2092,
		height: 752,
	},
	{
		name: "Baiyixuan Amber",
		image: amberNameImageUrl,
		width: 2091,
		height: 752,
	},
	{
		name: "Wanghai Yan",
		image: wanghaiNameImageUrl,
		width: 2092,
		height: 752,
	},
];

// Personal invitation to the private beta.
const letterDraft = {
	paragraphs: [
		"We would like to invite you to take part in the private beta of Vestry. We think this is about the most interesting thing we have worked on in the last few months.",
		"Thank you for your interest and trust. We hope you will find Vestry useful, and that it will become a welcome part of your everyday life.",
		"We would be glad to hear your impressions as you spend time with Vestry.",
	],
	sender: "JIANG JIAJUN",
};

export function InvitationPage() {
	const invitationRef = useRef<HTMLElement>(null);
	const letterStackRef = useRef<HTMLDivElement>(null);
	const guestNameRef = useRef<HTMLHeadingElement>(null);
	const reducedMotion = useReducedMotion();
	useEffect(() => {
		if (reducedMotion) return;
		const lenis = new Lenis({ lerp: 0.1, smoothWheel: true, syncTouch: false });
		let frame = 0;
		const raf = (time: number) => {
			lenis.raf(time);
			frame = window.requestAnimationFrame(raf);
		};
		frame = window.requestAnimationFrame(raf);
		return () => {
			window.cancelAnimationFrame(frame);
			lenis.destroy();
		};
	}, [reducedMotion]);
	const { scrollYProgress } = useScroll({
		target: invitationRef,
		offset: ["end end", "end start"],
	});
	const retreatY = useTransform(scrollYProgress, [0, 1], ["0vh", "40vh"]);
	const retreatScale = useTransform(scrollYProgress, [0, 1], [1, 0.8]);
	const recipientName = new URLSearchParams(window.location.search).get(
		"recipient",
	);
	const recipient =
		recipients.find((person) => person.name === recipientName) ?? recipients[0];
	useLayoutEffect(() => {
		const stack = letterStackRef.current;
		const name = guestNameRef.current;
		if (!stack || !name) return;
		let offset = 0;
		const alignName = () => {
			// Layout coordinates stay stable even if the reader has already scrolled.
			let nameCenter = name.offsetHeight / 2;
			let element: HTMLElement | null = name;
			while (element) {
				nameCenter += element.offsetTop;
				element = element.offsetParent as HTMLElement | null;
			}
			offset = Math.max(0, offset + window.innerHeight / 2 - nameCenter);
			stack.style.setProperty("--invitation-name-offset", `${offset}px`);
		};
		alignName();
		const observer = new ResizeObserver(alignName);
		observer.observe(name);
		window.addEventListener("resize", alignName);
		return () => {
			observer.disconnect();
			window.removeEventListener("resize", alignName);
			stack.style.removeProperty("--invitation-name-offset");
		};
	}, [recipient.name]);
	return (
		<>
			<main ref={invitationRef} className="invitation-stage">
				<svg
					className="invitation-filter-defs"
					aria-hidden="true"
					width="0"
					height="0"
				>
					<defs>
						<filter
							id="invitation-signature-weight"
							colorInterpolationFilters="sRGB"
						>
							<feMorphology in="SourceGraphic" operator="dilate" radius="0.3" />
						</filter>
						{/* Derive paper lighting from the very same glyph alpha as the visible ink. */}
						{[
							{ id: "invitation-press-title", depth: -0.7 },
							{ id: "invitation-press-caption", depth: -0.35 },
						].map(({ id, depth }) => (
							<filter
								key={id}
								id={id}
								x="-3%"
								y="-15%"
								width="106%"
								height="130%"
								colorInterpolationFilters="sRGB"
							>
								<feGaussianBlur
									in="SourceAlpha"
									stdDeviation="0.3"
									result="height"
								/>
								<feDiffuseLighting
									in="height"
									surfaceScale={depth}
									diffuseConstant="1"
									lightingColor="white"
									result="light"
								>
									<feDistantLight azimuth="225" elevation="55" />
								</feDiffuseLighting>
								<feMorphology
									in="SourceAlpha"
									operator="dilate"
									radius="0.6"
									result="footprint"
								/>
								<feComposite
									in="footprint"
									in2="SourceAlpha"
									operator="out"
									result="edge"
								/>
								<feColorMatrix
									in="light"
									type="matrix"
									values="0 0 0 0 0.25  0 0 0 0 0.23  0 0 0 0 0.19  -0.45 0 0 0 0.36862"
									result="shade"
								/>
								<feComposite
									in="shade"
									in2="edge"
									operator="in"
									result="recess"
								/>
								<feColorMatrix
									in="light"
									type="matrix"
									values="0 0 0 0 1  0 0 0 0 0.99  0 0 0 0 0.97  0.6 0 0 0 -0.49149"
									result="highlight"
								/>
								<feComposite
									in="highlight"
									in2="edge"
									operator="in"
									result="lip"
								/>
								<feMerge>
									<feMergeNode in="recess" />
									<feMergeNode in="lip" />
									<feMergeNode in="SourceGraphic" />
								</feMerge>
							</filter>
						))}
					</defs>
				</svg>
				<motion.div
					ref={letterStackRef}
					className="invitation-letter-stack"
					style={
						reducedMotion ? undefined : { y: retreatY, scale: retreatScale }
					}
				>
					<div className="invitation-folio">
						<article
							className="invitation-paper"
							aria-label="Vestry 邀请信版式试稿"
						>
							<header className="invitation-letterhead">
								<span className="invitation-letterhead-name" lang="en">
									<span className="invitation-name-leviathan">Leviathan</span>
									<span className="invitation-name-vestry">vestry</span>
									<sup>1</sup>
								</span>
								<time
									className="invitation-date"
									dateTime="2026-09-13"
									lang="en"
								>
									September 13, 2026
								</time>
								<span className="invitation-letterhead-description" lang="en">
									Has the pleasure of inviting
								</span>
								<h1
									ref={guestNameRef}
									className="invitation-guest-name"
									lang="en"
								>
									<img
										src={recipient.image}
										alt={recipient.name}
										width={recipient.width}
										height={recipient.height}
									/>
								</h1>
							</header>

							<div className="invitation-content" lang="en">
								<div className="invitation-body">
									{letterDraft.paragraphs.map((paragraph, index) => (
										<Fragment key={paragraph}>
											<p>
												{index === 0 ? (
													<>
														{paragraph.slice(0, paragraph.indexOf("Vestry"))}
														<span className="invitation-marked-word">
															<img
																className="invitation-ink-quote invitation-ink-quote-left"
																src={quoteLeftImageUrl}
																alt=""
															/>
															Vestry
															<img
																className="invitation-ink-quote invitation-ink-quote-right"
																src={quoteRightImageUrl}
																alt=""
															/>
															<img
																className="invitation-ink-underline"
																src={underlineImageUrl}
																alt=""
															/>
														</span>
														{paragraph.slice(
															paragraph.indexOf("Vestry") + "Vestry".length,
														)}
													</>
												) : (
													paragraph
												)}
											</p>
										</Fragment>
									))}
								</div>

								<footer className="invitation-signoff">
									<p className="invitation-closing">Very sincerely yours,</p>
									<div className="invitation-signatures">
										<div className="invitation-signature-block">
											<img
												className="invitation-sender-signature"
												src={senderSignatureImageUrl}
												alt=""
												width={2023}
												height={777}
											/>
											<p className="invitation-sender" lang="en">
												{letterDraft.sender}
											</p>
											<p className="invitation-sender-role">Founder, CEO</p>
										</div>
										<div className="invitation-signature-block">
											<img
												className="invitation-sender-signature invitation-cofounder-signature"
												src={cofounderSignatureImageUrl}
												alt=""
												width={1944}
												height={809}
											/>
											<p className="invitation-sender" lang="en">
												GUOYI XUAN
											</p>
											<p className="invitation-sender-role">Co-founder</p>
										</div>
									</div>
								</footer>
							</div>
						</article>
					</div>
					<BetaPlan />
				</motion.div>
			</main>
			<div className="invitation-statement-foreground">
				<HeroStatementSection />
				<InvitationMacDownload />
				<div className="invitation-desktop-preview">
					<img
					src={desktopPreviewUrl}
					alt="Vestry macOS desktop app"
					width={3668}
					height={2280}
					loading="lazy"
					/>
				</div>
			</div>
		</>
	);
}
