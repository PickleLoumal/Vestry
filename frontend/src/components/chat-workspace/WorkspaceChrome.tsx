import { VestryIcon } from "@/components/icons/VestryIcon";
import type { VestryIconName } from "@/components/icons/vestryIconCatalog";
import { useIconStyle } from "@/components/icons/iconStylePreference";
import { NavigationIcon } from "@/components/icons/NavigationIcon";
import { useVerticalScrollFade } from "@/hooks/useVerticalScrollFade";
import {
	VestrySelectionMenuLabel,
	VestrySelectionMenuShell,
	VestrySelectionMenuOption,
} from "@/components/ui/vestry-selection-menu";
import { BookOpen02Icon, Chatting01Icon } from "@hugeicons/core-free-icons";

import {
	AnimatePresence,
	motion,
	useAnimationControls,
	useReducedMotion,
} from "framer-motion";
import { ChevronDown, FileArchive, FileCode, FileImage, FileJson, FileSpreadsheet, FileText } from "@/components/icons/AppIcons";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import { useId, useLayoutEffect, useRef, useState } from "react";
import assets from "./codexWorkspaceAssets.json";
import "./workspaceChrome.css";

type FileIconName = "csv" | "spreadsheet" | "text-file" | "json" | "code" | "image" | "pdf" | "archive";
export type WorkspaceIconName = keyof typeof assets | FileIconName | "memory" | "conversation" | "usage";
const fileIcons = {
  csv: { Icon: FileSpreadsheet, color: "text-[#518568] dark:text-[#84b59a]" },
  spreadsheet: { Icon: FileSpreadsheet, color: "text-green-700 dark:text-green-400" },
  json: { Icon: FileJson, color: "text-amber-700 dark:text-amber-400" },
  code: { Icon: FileCode, color: "text-violet-600 dark:text-violet-400" },
  image: { Icon: FileImage, color: "text-cyan-700 dark:text-cyan-400" },
  pdf: { Icon: FileText, color: "text-red-600 dark:text-red-400" },
  archive: { Icon: FileArchive, color: "text-orange-700 dark:text-orange-400" },
  "text-file": { Icon: FileText, color: "text-blue-600 dark:text-blue-400" },
  document: { Icon: FileText, color: "" },
};

const workspaceSymbols = {
  csv: "ui_file_csv",
  pdf: "ui_file_pdf",
  json: "ui_file_json",
  "text-file": "file",
  document: "file",
  archive: "archive_box",
  memory: "ui_book_open",
  conversation: "social",
} satisfies Partial<Record<WorkspaceIconName, VestryIconName>>;

/** One file-type mapping for attachment cards, artifact lists and preview tabs. */
export function workspaceFileIcon({ name, mediaType }: { name: string; mediaType: string }): FileIconName {
  const type = mediaType.split(";")[0].trim().toLowerCase();
  if (/\.csv$/i.test(name) || type === "text/csv") return "csv";
  if (/\.(tsv|xlsx?|ods)$/i.test(name) || ["text/csv", "text/tab-separated-values", "application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/vnd.oasis.opendocument.spreadsheet"].includes(type)) return "spreadsheet";
  if (/\.(json|jsonl|ndjson)$/i.test(name) || type === "application/json" || type.endsWith("+json") || type === "application/x-ndjson") return "json";
  if (/\.pdf$/i.test(name) || type === "application/pdf") return "pdf";
  if (/\.(png|jpe?g|gif|webp|svg|avif|heic)$/i.test(name) || type.startsWith("image/")) return "image";
  if (/\.(zip|gz|tar|7z|rar)$/i.test(name) || ["application/zip", "application/gzip", "application/x-tar", "application/x-7z-compressed", "application/vnd.rar"].includes(type)) return "archive";
  if (/\.(py|js|jsx|ts|tsx|html|css|sql|sh|xml|ya?ml|toml)$/i.test(name) || ["text/html", "text/css", "text/javascript", "application/javascript", "application/xml", "text/xml"].includes(type)) return "code";
  return "text-file";
}

export function WorkspaceIcon({
	name,
	className = "",
}: { name: WorkspaceIconName; className?: string }) {
	const id = useId().replace(/:/g, "");
  const iconStyle = useIconStyle();
  if (name === "conversation" || name === "memory")
    return <NavigationIcon icon={name === "memory" ? "ui_book_open" : "social"}
      classicIcon={name === "memory" ? BookOpen02Icon : Chatting01Icon}
      className={`cw-icon ${className}`} size={16} style={{ scale: 1.25 }} />;
  if (iconStyle !== "classic") {
    const symbol = workspaceSymbols[name as keyof typeof workspaceSymbols];
    if (symbol)
      return <VestryIcon name={symbol} size={16} inheritColor={name === "csv"}
        className={`cw-icon ${name === "csv" ? fileIcons.csv.color : ""} ${className}`} />;
  }
	if (name === "usage")
		return <NavigationIcon icon="fin_calculator_polished_r10" className={`cw-icon ${className}`} size={16} aria-hidden="true" />;
	if (name === "csv" || name === "spreadsheet" || name === "document" || name === "text-file" || name === "json" || name === "code" || name === "image" || name === "pdf" || name === "archive") {
		const { Icon, color } = fileIcons[name];
		return (
			<Icon
				className={`cw-icon ${color} ${className}`}
				size={16}
				strokeWidth={1.6}
				aria-hidden="true"
			/>
		);
	}
	const asset = assets[name];
	const body = asset.body.replace(/paint\d_\w+/g, (match) => `${id}-${match}`);
	return (
		<svg
			aria-hidden="true"
			focusable="false"
			className={`cw-icon ${className}`}
			viewBox={asset.viewBox}
      width={16}
      height={16}
			fill="none"
			// biome-ignore lint/security/noDangerouslySetInnerHtml: Static SVG bodies extracted from the authorized local ASAR; no user input.
			dangerouslySetInnerHTML={{ __html: body }}
		/>
	);
}

export function WorkspaceButton({
	icon,
	label,
	children,
	className = "",
	color = "ghost",
	...props
}: ButtonHTMLAttributes<HTMLButtonElement> & {
	icon?: WorkspaceIconName;
	label: string;
	color?: "ghost" | "secondary";
}) {
	return (
		<button
			type="button"
			aria-label={label}
			title={label}
			data-color={color}
			className={`cw-button ${!children ? "cw-button-uniform" : ""} ${className}`}
			{...props}
		>
			{icon && <WorkspaceIcon name={icon} />}
			{children}
		</button>
	);
}

export function WorkspaceReveal({
	open,
	id,
	children,
}: { open: boolean; id: string; children: ReactNode }) {
	const reduced = useReducedMotion();
	return (
		<div id={id} aria-hidden={!open} inert={!open}>
			<AnimatePresence initial={false}>
				{open && (
					<motion.div
						key="content"
						initial={{ height: 0, opacity: 0 }}
						animate={{ height: "auto", opacity: 1 }}
						exit={{ height: 0, opacity: 0 }}
						transition={{ duration: reduced ? 0 : 0.18, ease: "easeOut" }}
						className="-mx-2 overflow-hidden px-2"
					>
						{children}
					</motion.div>
				)}
			</AnimatePresence>
		</div>
	);
}

export function WorkspaceSection({
	title,
	action,
	children,
	collapsible = false,
	count,
}: {
	title: string;
	action?: ReactNode;
	children: ReactNode;
	collapsible?: boolean;
	count?: number;
}) {
	const [open, setOpen] = useState(true);
	const id = useId();
	return (
		<section className="cw-section">
			<header className="cw-section-header">
				{collapsible && count !== 0 ? (
					<button
						type="button"
						className="flex min-w-0 flex-1 items-center justify-between rounded-md text-muted-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
						aria-expanded={open}
						aria-controls={id}
						onClick={() => setOpen((value) => !value)}
					>
						<VestrySelectionMenuLabel>{title}</VestrySelectionMenuLabel>
						<ChevronDown
							className={`size-3.5 transition-transform motion-reduce:transition-none ${open ? "" : "-rotate-90"}`}
							aria-hidden="true"
						/>
					</button>
				) : (
					<div className="flex min-w-0 flex-1 items-center justify-between">
						<VestrySelectionMenuLabel>{title}</VestrySelectionMenuLabel>
						{count === 0 && <span className="cw-row-meta">0</span>}
					</div>
				)}
				{action && (
					<span
						className={`cw-section-actions ${collapsible ? "!flex-none" : ""}`}
					>
						{action}
					</span>
				)}
			</header>
			<WorkspaceReveal open={count !== 0 && (!collapsible || open)} id={id}>
				<div className="cw-section-content">
					<div className="cw-section-items">{children}</div>
				</div>
			</WorkspaceReveal>
		</section>
	);
}

export function WorkspaceScrollArea({ children, className, surface = false }: {
  children: ReactNode; className: string; surface?: boolean;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const fade = useVerticalScrollFade(scrollRef);
  useLayoutEffect(() => { fade.sync(); });
  const Container = surface ? VestrySelectionMenuShell : "div";
  return <Container ref={scrollRef} className={`vertical-scroll-fade-mask ${className}`}
    data-scroll-fade-managed="" style={fade.style} onScroll={fade.sync}>
    <div className="min-w-0 shrink-0">{children}</div>
  </Container>;
}

export function WorkspaceSourceGroup({
	label,
	icon,
	count,
	preview,
	children,
}: {
	label: string;
	icon: ReactNode;
	count: number;
	preview?: ReactNode;
	children: ReactNode;
}) {
	const [open, setOpen] = useState(false);
	const id = useId();
	if (!count) return null;
	return (
		<div>
			<VestrySelectionMenuOption
				data-slot="thread-summary-panel-item-button"
				icon={icon}
				label={label}
				selected={false}
				showCheck={false}
				aria-expanded={open}
				aria-controls={id}
				onSelect={() => setOpen((value) => !value)}
				value={
					<span className="flex items-center gap-2">
						{!open && preview}
						<span className="cw-row-meta">{count}</span>
						<ChevronDown
							className={`size-3.5 transition-transform motion-reduce:transition-none ${open ? "" : "-rotate-90"}`}
							aria-hidden="true"
						/>
					</span>
				}
			/>
			<WorkspaceReveal open={open} id={id}>
				<WorkspaceScrollArea className="-mx-2 max-h-[min(28rem,55vh)] overflow-y-auto px-2 py-1">
					{children}
				</WorkspaceScrollArea>
			</WorkspaceReveal>
		</div>
	);
}

export function WorkspaceRow({
	icon,
	children,
	trailing,
	onClick,
	...props
}: Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onSelect"> & {
	icon: WorkspaceIconName;
	children: ReactNode;
	trailing?: ReactNode;
}) {
	return (
		<VestrySelectionMenuOption
			data-slot="thread-summary-panel-item-button"
			className="disabled:cursor-default disabled:opacity-40"
			icon={<WorkspaceIcon name={icon} />}
			label={children}
			value={trailing}
			selected={false}
			showCheck={false}
			onSelect={(event) => onClick?.(event)}
			{...props}
		/>
	);
}

// Codex SidePanel.Root (u2s/v2s), separate from its static PopoverContent.
const summaryStates = {
	visible: { opacity: 1, translateX: 0, scale: 1 },
	hidden: { opacity: 0, translateX: "100%", scale: 0.8 },
};
export function WorkspaceSummary({
	open,
	fullWidth,
	children,
}: {
	open: boolean;
	fullWidth: boolean;
	children: ReactNode;
}) {
	const controls = useAnimationControls();
	const reducedMotion = useReducedMotion();
	const previousFullWidth = useRef<boolean | null>(null);
	const target = summaryStates[open ? "visible" : "hidden"];
	useLayoutEffect(() => {
		const layoutChanged = previousFullWidth.current !== fullWidth;
		previousFullWidth.current = fullWidth;
		controls.stop();
		if (layoutChanged || reducedMotion) controls.set(target);
		else void controls.start(target);
	}, [controls, fullWidth, reducedMotion, target]);
	return (
		<div className="cw-summary-position">
			<div className="cw-summary-inset">
				<motion.div
					id="chat-workspace-summary"
					role="region"
					aria-label="Environment and sources"
					aria-hidden={!open}
					inert={!open}
					className="cw-chrome cw-summary-motion"
					initial={target}
					animate={controls}
					transition={{ type: "spring", duration: 0.3, bounce: 0.01 }}
				>
					<div className="cw-summary-content" data-open={open}>
						{children}
					</div>
				</motion.div>
			</div>
		</div>
	);
}
