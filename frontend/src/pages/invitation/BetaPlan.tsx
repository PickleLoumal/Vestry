import { useEffect, useState } from "react";
import vestryLogoUrl from "./assets/vestry-logo-pencil-doodle-v4.png";
import quoteLeftImageUrl from "./assets/highlighter-quote-left-v1.png";
import quoteRightImageUrl from "./assets/highlighter-quote-right-v1.png";
import "./beta-plan.css";

const sessions = new Map([
	["2026-10-21", { id: "conversation-1", theme: "Everyday use" }],
	["2026-11-04", { id: "conversation-2", theme: "Habits & routines" }],
	["2026-11-18", { id: "conversation-3", theme: "Confidence & trust" }],
	["2026-12-02", { id: "conversation-4", theme: "Value & next steps" }],
]);
const weekdays = [
	"Monday",
	"Tuesday",
	"Wednesday",
	"Thursday",
	"Friday",
	"Saturday",
	"Sunday",
];
const months = ["October", "November", "December"];

function ProgrammeCalendar() {
	return (
		<div className="months" id="months">
			{months.map((name, index) => {
				const month = index + 9;
				const offset = (new Date(Date.UTC(2026, month, 1)).getUTCDay() + 6) % 7;
				const count = new Date(Date.UTC(2026, month + 1, 0)).getUTCDate();
				return (
					<section className="month" key={month}>
						<h3 id={`month-${month}`}>{name}</h3>
						<table aria-labelledby={`month-${month}`}>
							<thead>
								<tr>
									<th scope="col" aria-label="ISO week number">
										Wk
									</th>
									{weekdays.map((day) => (
										<th key={day} scope="col" aria-label={day}>
											{day.slice(0, 1)}
										</th>
									))}
								</tr>
							</thead>
							<tbody>
								{Array.from({ length: 6 }, (_, week) => {
									const firstDay = week * 7 - offset + 1;
									const hasDays = firstDay <= count && firstDay + 6 >= 1;
									const monday = new Date(Date.UTC(2026, month, firstDay));
									const sunday = new Date(Date.UTC(2026, month, firstDay + 6));
									const thursday = new Date(
										Date.UTC(2026, month, firstDay + 3),
									);
									const yearStart = Date.UTC(thursday.getUTCFullYear(), 0, 1);
									const weekNumber = Math.ceil(
										((thursday.getTime() - yearStart) / 86400000 + 1) / 7,
									);
									const start = monday.toISOString().slice(0, 10);
									const end = sunday.toISOString().slice(0, 10);
									const interview = [...sessions].find(
										([date]) => date >= start && date <= end,
									);
									return (
										<tr key={week}>
											<th scope="row" className="calendar-week">
												{hasDays &&
													(interview ? (
														<a
															href={`#${interview[1].id}`}
															className="call-week"
															aria-label={`Week ${weekNumber}: ${interview[1].theme}, interview ${interview[0]}`}
															onClick={() =>
																document
																	.getElementById(interview[1].id)
																	?.focus({ preventScroll: true })
															}
														>
															{weekNumber}
														</a>
													) : (
														<span aria-label={`Week ${weekNumber}`}>
															{weekNumber}
														</span>
													))}
											</th>
											{weekdays.map((weekday, column) => {
												const day = firstDay + column;
												if (day < 1 || day > count) return <td key={weekday} />;
												const iso = `2026-${String(month + 1).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
												return (
													<td key={weekday}>
														<span
															className={
																iso === "2026-10-07"
																	? "start-day"
																	: iso < "2026-10-07" || iso > "2026-12-02"
																		? "outside-beta"
																		: undefined
															}
															aria-label={
																iso === "2026-10-07"
																	? "7 October: beta begins"
																	: undefined
															}
														>
															{day}
														</span>
													</td>
												);
											})}
										</tr>
									);
								})}
							</tbody>
						</table>
					</section>
				);
			})}
		</div>
	);
}

export function BetaPlan() {
	const [downloadUrl, setDownloadUrl] = useState(
		"https://github.com/PickleLoumal/Vestry-Releases/releases/download/v0.2.95/Vestry-0.2.95-arm64.dmg",
	);
	useEffect(() => {
		const controller = new AbortController();
		async function refreshDownload() {
			try {
				const response = await fetch(
					"https://api.github.com/repos/PickleLoumal/Vestry-Releases/releases?per_page=100",
					{ signal: controller.signal },
				);
				if (!response.ok) return;
				const releases: {
					draft: boolean;
					published_at: string;
					assets: { name: string; browser_download_url: string }[];
				}[] = await response.json();
				const latestDmg = releases
					.filter((release) => !release.draft)
					.sort(
						(a, b) => Date.parse(b.published_at) - Date.parse(a.published_at),
					)
					.flatMap((release) => release.assets)
					.find((asset) => asset.name.endsWith("-arm64.dmg"));
				if (latestDmg && !controller.signal.aborted) {
					setDownloadUrl(latestDmg.browser_download_url);
				}
			} catch {
				// Keep the verified direct download if GitHub is unavailable or rate-limited.
			}
		}
		void refreshDownload();
		return () => controller.abort();
	}, []);
	return (
		<section
			className="programme"
			lang="en"
			aria-label="Private beta programme"
		>
			<article
				className="paper overview"
				id="calendar"
				aria-label="Private beta programme"
			>
				<header className="running-head">
					<span>
						Leviathanvestry<sup>1</sup>
					</span>
				</header>
				<section
					className="calendar-section"
					aria-label="October to December 2026"
				>
					<ProgrammeCalendar />
					<div className="calendar-key">
						<span>
							<i className="start-key"></i>Beta begins
						</span>
						<span>
							<i className="call-key"></i>Interview (via Zoom) or in person
						</span>
					</div>
				</section>
				<div className="letter-content">
					<div className="letter-body">
						<p>
							This eight-week private beta programme is an opportunity to use
							Vestry as part of your everyday financial routines. Your feedback
							will help identify what works well and what needs improvement.
						</p>
						<p>
							The programme includes four 30-minute interviews, held every two
							weeks via Zoom or in person. Each interview will explore your
							experience over the previous two weeks, with time to discuss any
							problems or suggestions. We’ll arrange the meeting times
							individually.
						</p>
						<p>
							You can also share feedback between interviews. I’ll cover
							software access and AI usage costs throughout the beta.
						</p>
						<p>
							At the end of the beta, you can choose whether to continue using
							Vestry. When Vestry officially launches, you’ll receive{" "}
							<span className="membership-underline">
								<span className="invitation-marked-word">
									<img
										className="invitation-ink-quote invitation-ink-quote-left"
										src={quoteLeftImageUrl}
										alt=""
									/>
									12
								</span>{" "}
								months of complimentary{" "}
								<span className="invitation-marked-word">
									membership
									<img
										className="invitation-ink-quote invitation-ink-quote-right"
										src={quoteRightImageUrl}
										alt=""
									/>
								</span>
							</span>{" "}
							at the highest tier.
						</p>
					</div>
				</div>
				<footer className="folio">
					<span>02</span>
				</footer>
			</article>

			<article
				className="paper conversations"
				id="conversations"
				aria-label="Conversation schedule"
			>
				<header className="running-head">
					<span>
						Leviathanvestry<sup>1</sup>
					</span>
				</header>
				<div className="schedule-index">
					<ol className="timeline">
						<li id="conversation-1" tabIndex="-1">
							<div className="conversation-week">
								<span>Week</span>
								<span>03</span>
							</div>
							<div className="timeline-date">
								<time dateTime="2026-10-21">21 OCT 2026</time>
								<p className="meeting-label">Wednesday · 30 min</p>
							</div>
							<div className="conversation-copy">
								<p>
									Your first two weeks with Vestry: what you used it for, how it
									went, and where you needed help.
								</p>
							</div>
						</li>
						<li id="conversation-2" tabIndex="-1">
							<div className="conversation-week">
								<span>Week</span>
								<span>04</span>
							</div>
							<div className="timeline-date">
								<time dateTime="2026-11-04">04 NOV 2026</time>
								<p className="meeting-label">Wednesday · 30 min</p>
							</div>
							<div className="conversation-copy">
								<p>
									How Vestry fits into the way you manage your money, what
									brings you back, and the other tools you use alongside it.
								</p>
							</div>
						</li>
						<li id="conversation-3" tabIndex="-1">
							<div className="conversation-week">
								<span>Week</span>
								<span>06</span>
							</div>
							<div className="timeline-date">
								<time dateTime="2026-11-18">18 NOV 2026</time>
								<p className="meeting-label">Wednesday · 30 min</p>
							</div>
							<div className="conversation-copy">
								<p>
									A closer look at the answers and results you receive: how you
									check them, what you rely on, and what happens when something
									goes wrong.
								</p>
							</div>
						</li>
						<li id="conversation-4" tabIndex="-1">
							<div className="conversation-week">
								<span>Week</span>
								<span>08</span>
							</div>
							<div className="timeline-date">
								<time dateTime="2026-12-02">02 DEC 2026</time>
								<p className="meeting-label">Wednesday · 30 min</p>
							</div>
							<div className="conversation-copy">
								<p>
									Looking back over the beta: what has been useful, what could
									be better, and your thoughts on continuing with a paid plan.
								</p>
							</div>
						</li>
					</ol>
					<div className="timeline-closing">
						<p>
							<span className="download-intro">Thank you for helping shape Vestry. You can download Vestry </span>{" "}
							<a
								className="download-here"
								href={downloadUrl}
								aria-label="Download Vestry for Mac (Apple Silicon)"
							>
								<img src={vestryLogoUrl} alt="" className="download-logo" />
								<span>here</span>
							</a>
							<span className="download-punctuation">.</span>
						</p>
					</div>
				</div>
				<footer className="folio">
					<span>03</span>
				</footer>
			</article>
		</section>
	);
}
