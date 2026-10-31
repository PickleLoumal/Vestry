import { WorkspaceIcon, workspaceFileIcon } from "@/components/chat-workspace/WorkspaceChrome";
import type { ChatFileAttachment } from "@/components/chat/chatTurnQueue";
import { ConversationSourceLink } from "@/components/memory/ConversationSourceLink";
import { MemoryContent } from "@/components/memory/MemoryContent";
import {
	MemorySourceDialog,
	MemoryTopicBody,
	MemoryTopicHeading,
} from "@/components/memory/MemoryTopicView";
import { useUserAuth } from "@/contexts/UserAuthContext";
import { useMemoryFile, useMemoryWiki } from "@/hooks/useMemoryFiles";
import type { WikiSource } from "@/shared/api/generated/model";
import { useState } from "react";
import type { ChatSourceBrowseEntry } from "./chatSources";
import type { ChatWorkspaceFile } from "./chatWorkspaceFiles";
import { useChatAttachmentImageUrl } from "./useChatAttachmentImageUrl";
import { GmailSourceDetail } from './GmailSourceDetail';
import { useQuery } from '@tanstack/react-query';
import { customFetch } from '@/shared/api/fetcher';
import { AnswerMarkdown } from '@/components/widgets/AnswerMarkdownView';
import { answerPresentation } from '@/components/widgets/answerPresentation';

function SkillSourceDetails({ entry }: { entry: ChatSourceBrowseEntry }) {
	const resource = entry.resource || 'SKILL.md';
	const source = useQuery({
		queryKey: ['skills', entry.referenceId, 'source-file', resource],
		enabled: !entry.body && Boolean(entry.referenceId),
		queryFn: () => customFetch<{ markdown: string }>(
			`/agents/skills/${encodeURIComponent(entry.referenceId!)}/source-files/${resource.split('/').map(encodeURIComponent).join('/')}`
		),
	});
	const body = (entry.body || source.data?.markdown)?.replace(
		/^Base directory for this skill: [^\r\n]*\r?\n(?:\r?\n)?/,
		'',
	);
	return <div>
		{body ? <div className={`vestry-chat-markdown ${answerPresentation.article}`}><AnswerMarkdown>{body}</AnswerMarkdown></div>
			: source.isError ? <p className="text-red-ink">Could not load this skill. <button type="button" className="underline" onClick={() => void source.refetch()}>Retry</button></p>
			: <p className="text-subtle">Loading skill…</p>}
	</div>;
}

function AttachmentThumbnail({ file }: { file: ChatFileAttachment }) {
	const url = useChatAttachmentImageUrl({ ...file, detail: "auto" });
	return url ? (
		<img className="cw-source-thumbnail" src={url} alt="" />
	) : (
		<WorkspaceIcon name={workspaceFileIcon(file)} />
	);
}

function MemorySourceDetails({
	entry,
	onOpenSource,
}: {
	entry: ChatSourceBrowseEntry;
	onOpenSource: (entry: ChatSourceBrowseEntry) => void;
}) {
	const { me } = useUserAuth();
	const { data } = useMemoryWiki(me?.id ?? null);
	const [source, setSource] = useState<WikiSource | null>(null);
	const page = data?.pages.find((page) => page.id === entry.referenceId);
	const title = entry.title ?? page?.title ?? "Memory";
	const body = entry.body ?? page?.body ?? "";
	const sources = entry.sources ?? page?.sources ?? [];
	return (
		<div className="px-4 pb-20 pt-8">
			<header className="mb-9">
				<MemoryTopicHeading title={title} updatedAt={page?.updated_at} />
			</header>
			<MemoryTopicBody
				page={{ body, sources }}
				pages={data?.pages ?? []}
				onOpenSource={setSource}
				onOpenTopic={(id) => {
					const target = data?.pages.find((page) => page.id === id);
					if (target)
						onOpenSource({
							url: `/memory?topic=${encodeURIComponent(id)}`,
							domain: "Memory",
							kind: "memory",
							referenceId: id,
							title: target.title,
							summary: target.summary,
							body: target.body,
							sources: target.sources,
						});
				}}
			/>
			<MemorySourceDialog
				userId={me?.id ?? null}
				source={source}
				onClose={() => setSource(null)}
			/>
		</div>
	);
}

function ConversationSourceDetails({
	entry,
}: { entry: ChatSourceBrowseEntry }) {
	const { me } = useUserAuth();
	const path = `sessions/${entry.referenceId}.jsonl`;
	const { data } = useMemoryFile(
		me?.id ?? null,
		entry.body ? null : path,
		2,
		20,
	);
	return (
		<>
			<ConversationSourceLink sessionId={entry.referenceId!} />
			{(entry.body || data?.content) && (
				<div className="mt-3">
					<MemoryContent
						content={entry.body ?? data!.content}
						path={entry.body ? "" : path}
					/>
				</div>
			)}
		</>
	);
}

/** The file catalog is separate from cited web, memory and session sources. */
export function ChatArtifactsBrowsePanel({
	files,
	onOpenFile,
}: {
	files: ChatWorkspaceFile[];
	onOpenFile: (file: ChatWorkspaceFile) => void;
}) {
	if (!files.length) return null;
	return (
		<ul className="cw-source-details" aria-label="Artifacts">
			{[...files].reverse().map((file) => (
				<li key={file.id}>
					<button
						type="button"
						className="cw-source-heading"
						aria-label={file.name}
						onClick={() => onOpenFile?.(file)}
					>
						<span className="cw-source-icon cw-source-file-icon">
							{!("proposals" in file) && file.mediaType.startsWith("image/") ? (
								<AttachmentThumbnail file={file} />
							) : (
								<WorkspaceIcon
									name={workspaceFileIcon(file)}
								/>
							)}
						</span>
						<span className="cw-source-text">
							<span className="cw-source-title">{file.name}</span>
							<span className="cw-source-address">{file.relativePath}</span>
							<span className="cw-source-description">
								{"proposals" in file
									? "Generated from chat reply"
									: file.sourceId.startsWith("artifact:")
										? "Generated in this conversation"
										: "Attached to the conversation"}
							</span>
						</span>
					</button>
				</li>
			))}
		</ul>
	);
}

export function ChatSourceDetail({
	entry,
	onOpenSource,
}: {
	entry: ChatSourceBrowseEntry;
	onOpenSource: (entry: ChatSourceBrowseEntry) => void;
}) {
	return (
		<article
			className={entry.kind === "memory" ? "" : "px-4 py-4"}
			aria-label="Source details"
		>
			{entry.kind === 'skill' ? (
				<SkillSourceDetails entry={entry} />
			) : entry.kind === 'gmail' && entry.gmail ? (
				<GmailSourceDetail mail={entry.gmail} />
			) : entry.kind === "memory" ? (
				<MemorySourceDetails entry={entry} onOpenSource={onOpenSource} />
			) : (
				<ConversationSourceDetails entry={entry} />
			)}
		</article>
	);
}
