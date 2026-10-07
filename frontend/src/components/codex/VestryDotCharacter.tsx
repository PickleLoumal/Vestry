import type { CSSProperties } from "react";
import type {
	CharacterOptions,
	ColorMode,
	DotEvent,
	DotFrameHandle,
} from "../../../../packages/dot-ui/src/contracts";
import { DotCharacter } from "../../../../packages/dot-ui/src/react";

export interface VestryDotCharacterProps {
	sessionId: string;
	actorId: string;
	runtimeUrl?: string;
	colorMode?: ColorMode;
	active?: boolean;
	appearance?: CharacterOptions;
	className?: string;
	style?: CSSProperties;
	onEvent?: (event: DotEvent) => void;
	onMount?: (handle: DotFrameHandle) => void;
}

/** Opt-in surface for a Vestry header/profile; the existing chat/controller owns its session. */
export function VestryDotCharacter({
	sessionId,
	actorId,
	runtimeUrl = "/dot-ui/frame.html",
	colorMode = "light",
	active = true,
	appearance,
	...surface
}: VestryDotCharacterProps) {
	return (
		<DotCharacter
			{...surface}
			runtimeUrl={runtimeUrl}
			options={{
				roomId: sessionId,
				accountUserId: actorId,
				colorMode,
				active,
				character: appearance,
			}}
		/>
	);
}
