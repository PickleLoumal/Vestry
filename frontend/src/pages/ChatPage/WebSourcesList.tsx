import { WorkspaceSourceGroup } from "@/components/chat-workspace/WorkspaceChrome";
import { NavigationIcon } from "@/components/icons/NavigationIcon";
import { vestrySelectionMenuOptionClassName } from "@/components/ui/vestry-selection-menu";
import { SourceFavicon } from "@/components/widgets/SourceFavicon";
import { cn } from "@/lib/utils";
import { Globe02Icon } from "@hugeicons/core-free-icons";
import type { ChatSourceBrowseEntry } from "./chatSources";

export function WebSourcesList({
	entries,
}: { entries: ChatSourceBrowseEntry[] }) {
	const sources = entries.filter((entry) => !entry.kind);
	if (!sources.length) return null;
	return (
		<WorkspaceSourceGroup
			label="Web"
			count={sources.length}
			icon={<NavigationIcon icon="ui_web_search" classicIcon={Globe02Icon} size={16} aria-hidden />}
			preview={
				<span className="flex -space-x-1.5" aria-hidden="true">
					{sources.slice(0, 3).map((source) => (
						<SourceFavicon key={source.url} domain={source.url} />
					))}
				</span>
			}
		>
			<ul className="m-0 list-none space-y-1 p-0">
				{sources.map((source) => (
					<li key={source.url}>
						<a
							href={source.url}
							target="_blank"
							rel="noopener noreferrer"
							className={cn(
								vestrySelectionMenuOptionClassName,
								"h-auto items-start py-2 hover:bg-accent/90",
							)}
						>
							<span className="flex min-w-0 flex-1 items-start gap-2 pl-6">
								<SourceFavicon domain={source.url} className="mt-0.5" />
								<span className="min-w-0 flex-1">
									<span className="block truncate text-[11px] leading-[17px] text-muted-foreground">
										{source.domain}
									</span>
									<span className="line-clamp-2 break-words text-[12px] leading-[18px] text-foreground">
										{source.title || source.domain}
									</span>
								</span>
							</span>
						</a>
					</li>
				))}
			</ul>
		</WorkspaceSourceGroup>
	);
}
