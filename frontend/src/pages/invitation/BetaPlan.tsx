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
							You can also share feedback between interviews. We’ll cover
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
							at the highest tier, including all AI usage.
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
						<li id="conversation-1" tabIndex={-1}>
							<div className="conversation-week">
								<span>Week</span>
								<span>03</span>
							</div>
							<div className="conversation-copy">
								<p>
									We’ll discuss your first experiences with Vestry: the financial tasks you brought to it, what you were able to accomplish, and any difficulties getting started.
								</p>
							</div>
						</li>
						<li id="conversation-2" tabIndex={-1}>
							<div className="conversation-week">
								<span>Week</span>
								<span>04</span>
							</div>
							<div className="conversation-copy">
								<p>
									We’ll explore how Vestry fits into your financial routines: when you choose to use it, when you turn to other methods, and what supports or limits continued use.
								</p>
							</div>
						</li>
						<li id="conversation-3" tabIndex={-1}>
							<div className="conversation-week">
								<span>Week</span>
								<span>06</span>
							</div>
							<div className="conversation-copy">
								<p>
									We’ll review specific answers and actions: how you assess their accuracy, understand the supporting evidence, and decide when to rely on them or seek further confirmation.
								</p>
							</div>
						</li>
						<li id="conversation-4" tabIndex={-1}>
							<div className="conversation-week">
								<span>Week</span>
								<span>08</span>
							</div>
							<div className="conversation-copy">
								<p>
									We’ll reflect on the value Vestry has provided, the gaps that remain, and what you would need from a paid offering to consider continuing beyond the beta.
								</p>
							</div>
						</li>
					</ol>
					<p className="timeline-note">
						These topics are provisional. The final focus will be confirmed at the time of each conversation.
					</p>
					<div className="timeline-closing">
						<p>Thank you again for helping shape Vestry.</p>
					</div>
				</div>
				<footer className="folio">
					<span>03</span>
				</footer>
			</article>
		</section>
	);
}
