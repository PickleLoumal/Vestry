import { SidebarTitle } from "@/components/layout/SidebarTitle";
import { VestrySelectionMenuOption } from "@/components/ui/vestry-selection-menu";
import { useUserAuth } from "@/contexts/UserAuthContext";
import { useMemoryWiki } from "@/hooks/useMemoryFiles";
import { BookOpen02Icon } from "@hugeicons/core-free-icons";
import { NavigationIcon } from "@/components/icons/NavigationIcon";
import { Link } from "react-router";

export function MemorySourceLink({
	id,
	note,
	title: sourceTitle,
	onOpen,
	indented = false,
}: {
	id: string;
	indented?: boolean;
	note: string;
	title?: string | null;
	onOpen?: (title: string) => void;
}) {
	const { me } = useUserAuth();
	const { data } = useMemoryWiki(sourceTitle ? null : (me?.id ?? null));
	const title =
		sourceTitle ??
		data?.pages.find((page) => page.id === id)?.title ??
		(note || "Memory");
	const icon = (
		<NavigationIcon
			icon="ui_book_open"
			weight="light"
			classicIcon={BookOpen02Icon}
			style={{ scale: 1.25 }}
			size={16}
			className="shrink-0"
			aria-hidden="true"
		/>
	);
	if (onOpen)
		return (
			<VestrySelectionMenuOption
				className={indented ? "h-9" : undefined}
				data-sidebar-title-row=""
				icon={indented ? undefined : icon}
				label={
					indented ? (
						<span className="flex min-w-0 items-center gap-2 pl-6">
							{icon}
							<SidebarTitle>{title}</SidebarTitle>
						</span>
					) : (
						<SidebarTitle>{title}</SidebarTitle>
					)
				}
				onSelect={() => onOpen(title)}
				showCheck={false}
				selected={false}
				data-memory-source={id}
			/>
		);
	return (
		<Link
			to={`/memory?topic=${encodeURIComponent(id)}`}
			title={note}
			data-memory-source={id}
			className="cw-source-heading text-secondary-text hover:text-foreground"
		>
			{icon}
			<span className="cw-source-title">{title}</span>
		</Link>
	);
}
