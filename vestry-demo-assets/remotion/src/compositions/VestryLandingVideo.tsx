import React from 'react';
import {
  AbsoluteFill,
  Easing,
  Sequence,
  interpolate,
  useCurrentFrame,
  useVideoConfig,
} from 'remotion';
import { MotionConfig } from 'framer-motion';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';

import '@fontsource-variable/inter';
import '../vestryRemotion.css';

import { ChatInput } from '../../../../frontend/src/pages/ChatPage/ChatInput';
import { StructuredStrategistRow } from '../../../../frontend/src/pages/ChatPage/StructuredStrategistRow';
import { ThinkingBlock } from '../../../../frontend/src/pages/ChatPage/ThinkingBlock';
import { ToolPermissionCard } from '../../../../frontend/src/pages/ChatPage/ToolPermissionCard';
import { TranscriptRow } from '../../../../frontend/src/pages/ChatPage/TranscriptRow';
import type { ChatMessage } from '../../../../frontend/src/pages/ChatPage/types';
import {
  installmentProposalGroup,
  permissionRequest,
  subscriptionProposalGroup,
  thinkingSteps,
  transactionProposalGroup,
} from '../vestryRealUiData';

const FPS = 60;
const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      retry: false,
      refetchOnWindowFocus: false,
      staleTime: Number.POSITIVE_INFINITY,
    },
  },
});

const clamp = {
  extrapolateLeft: 'clamp' as const,
  extrapolateRight: 'clamp' as const,
};

const seconds = (value: number, fps = FPS) => Math.round(value * fps);
const easeOut = Easing.bezier(0.16, 1, 0.3, 1);

const appear = (frame: number, start: number, end: number, easing = easeOut) =>
  interpolate(frame, [seconds(start), seconds(end)], [0, 1], {
    ...clamp,
    easing,
  });

const AnimatedBlock: React.FC<{
  at: number;
  children: React.ReactNode;
  y?: number;
  scale?: [number, number];
  until?: number;
  className?: string;
  style?: React.CSSProperties;
}> = ({ at, children, y = 22, scale = [0.985, 1], until, className, style }) => {
  const frame = useCurrentFrame();
  const p = appear(frame, at, at + 0.8);
  const exit = until === undefined ? 1 : 1 - appear(frame, until, until + 0.45);
  return (
    <div
      className={className}
      style={{
        ...style,
        opacity: p * exit,
        transform: `translateY(${interpolate(p, [0, 1], [y, 0])}px) scale(${interpolate(
          p,
          [0, 1],
          scale
        )})`,
      }}
    >
      {children}
    </div>
  );
};

const userMessage = (id: number, content: string): ChatMessage => ({
  id,
  role: 'user',
  content,
  timestamp: '2026-06-03T00:00:00Z',
  interactionId: `video-${id}`,
});

const FilmFrame: React.FC<{ dark?: boolean; children: React.ReactNode }> = ({ dark: _dark, children }) => (
  <AbsoluteFill
    className="vestry-remotion-stage"
    style={{
      background: '#eae0d5',
      color: '#261c19',
      overflow: 'hidden',
      fontFamily: 'Inter Variable, Inter, ui-sans-serif, system-ui, sans-serif',
      userSelect: 'none',
    }}
  >
    <style>
      {`
        .vestry-remotion-stage *::selection {
          background: transparent;
          color: inherit;
        }
        .vestry-remotion-stage [contenteditable] {
          caret-color: transparent;
          outline: none;
        }
      `}
    </style>
    <div
      style={{
        position: 'absolute',
        left: 118,
        right: 118,
        top: 86,
        bottom: 86,
        border: '1px solid',
        borderColor: 'rgba(38,28,25,0.08)',
      }}
    />
    <div
      style={{
        position: 'absolute',
        inset: 0,
        opacity: 0.1,
        backgroundImage:
          'radial-gradient(circle at 20% 10%, rgba(255,255,255,0.55), transparent 24%), radial-gradient(circle at 70% 20%, rgba(75,54,44,0.08), transparent 28%)',
      }}
    />
    {children}
  </AbsoluteFill>
);

const BrandLine: React.FC<{ dark?: boolean; compact?: boolean }> = ({ dark: _dark, compact }) => (
  <div
    style={{
      position: 'absolute',
      left: 170,
      top: 128,
      zIndex: 20,
      display: 'flex',
      alignItems: 'center',
      gap: 12,
      fontSize: 11,
      textTransform: 'uppercase',
      letterSpacing: '0.16em',
      color: 'rgba(38,28,25,0.42)',
    }}
  >
    <span style={{ width: 40, height: 1, background: 'currentColor' }} />
    {compact ? 'Vestry' : 'For wealth with moving parts'}
  </div>
);

const ChatStage: React.FC<{
  children: React.ReactNode;
  dark?: boolean;
  scale?: number;
}> = ({ children, dark: _dark, scale = 1 }) => (
  <div
    style={{
      position: 'absolute',
      left: '50%',
      top: '50%',
      width: 1120,
      height: 790,
      transform: `translate(-50%, -50%) scale(${scale})`,
      overflow: 'hidden',
      borderRadius: 28,
      border: '1px solid',
      padding: '32px 40px',
      background: 'rgba(250,247,242,0.72)',
      borderColor: 'rgba(255,255,255,0.60)',
      boxShadow: '0 36px 100px rgba(38,28,25,0.08)',
    }}
  >
    <div
      style={{
        margin: '0 auto',
        display: 'flex',
        height: '100%',
        maxWidth: 1024,
        flexDirection: 'column',
        justifyContent: 'space-between',
      }}
    >
      {children}
    </div>
  </div>
);

const ChatInputFrame: React.FC<{ text: string }> = ({ text }) => (
  <ChatInput
    input={text}
    setInput={() => undefined}
    mentions={[]}
    isProcessing={false}
    handleSend={() => undefined}
    model="gpt-5"
    onModelChange={() => undefined}
    webSearchEnabled={false}
    composerPlaceholderVariant="followUp"
  />
);

const liquidityAnswerMessage: ChatMessage = {
  id: 300,
  role: 'strategist',
  timestamp: '2026-06-03T00:00:00Z',
  interactionId: 'video-native-answer',
  sseComplete: true,
  content:
    'Your movable liquidity is 14.6 months after reserved taxes, scheduled debt service, private-market lockups, and known family commitments.',
  parts: [
    { type: 'text', text: 'Your movable liquidity is **' },
    { type: 'ref', fact_id: 'fact_liquidity_runway' },
    { type: 'text', text: '** after reserved taxes ' },
    { type: 'ref', fact_id: 'fact_reserved_taxes' },
    { type: 'text', text: ', scheduled debt service ' },
    { type: 'ref', fact_id: 'fact_debt_service' },
    { type: 'text', text: ', private-market lockups ' },
    { type: 'ref', fact_id: 'fact_private_lockups' },
    { type: 'text', text: ', and known family commitments ' },
    { type: 'ref', fact_id: 'fact_family_commitments' },
    { type: 'text', text: '.' },
  ],
  facts: [
    {
      id: 'fact_liquidity_runway',
      source: 'calc',
      kind: 'derived',
      label: 'Liquidity runway',
      numeric_value: 14.6,
      display_value: '14.6 months',
      unit: 'months',
      query_timestamp: '2026-06-03T00:00:00Z',
      tool_name: 'liquidity_planner',
      api_endpoint: 'calc/liquidity_runway',
      field_path: 'metrics.liquidity_runway_months',
      raw_fields: ['cash_available', 'reserved_taxes', 'debt_service', 'family_commitments'],
      calculation_method: 'Cash free to move divided by reserved monthly obligations.',
      confidence: 0.94,
      fact_scope: 'derived',
      group: 'Liquidity',
      display_order: 1,
    },
    {
      id: 'fact_reserved_taxes',
      source: 'quant',
      kind: 'metric',
      label: 'Reserved taxes',
      numeric_value: 92000,
      display_value: 'HKD 92,000',
      unit: 'currency',
      currency: 'HKD',
      query_timestamp: '2026-06-03T00:00:00Z',
      tool_name: 'quant_deep_scan',
      api_endpoint: 'ledger/reserves',
      field_path: 'tax_reserve.current_balance',
      raw_fields: ['tax_reserve_account', 'quarterly_tax_transfer'],
      fact_scope: 'user_financial',
      group: 'Reserves',
      display_order: 2,
    },
    {
      id: 'fact_debt_service',
      source: 'quant',
      kind: 'cashflow',
      label: 'Debt service',
      numeric_value: 38400,
      display_value: 'HKD 38,400/month',
      unit: 'monthly currency',
      currency: 'HKD',
      query_timestamp: '2026-06-03T00:00:00Z',
      tool_name: 'quant_deep_scan',
      api_endpoint: 'ledger/obligations',
      field_path: 'scheduled_debt_service.monthly_total',
      raw_fields: ['mortgage_payment', 'card_installments', 'credit_line_interest'],
      fact_scope: 'user_financial',
      group: 'Obligations',
      display_order: 3,
    },
    {
      id: 'fact_private_lockups',
      source: 'quant',
      kind: 'metric',
      label: 'Private-market lockups',
      numeric_value: 1800000,
      display_value: 'HKD 1.8M',
      unit: 'currency',
      currency: 'HKD',
      query_timestamp: '2026-06-03T00:00:00Z',
      tool_name: 'quant_deep_scan',
      api_endpoint: 'portfolio/private_markets',
      field_path: 'private_market_positions.locked_nav',
      raw_fields: ['fund_nav', 'lockup_end_date', 'capital_call_schedule'],
      fact_scope: 'user_financial',
      group: 'Liquidity constraints',
      display_order: 4,
    },
    {
      id: 'fact_family_commitments',
      source: 'quant',
      kind: 'cashflow',
      label: 'Family commitments',
      numeric_value: 64000,
      display_value: 'HKD 64,000/month',
      unit: 'monthly currency',
      currency: 'HKD',
      query_timestamp: '2026-06-03T00:00:00Z',
      tool_name: 'quant_deep_scan',
      api_endpoint: 'ledger/family_commitments',
      field_path: 'family_commitments.monthly_total',
      raw_fields: ['tuition', 'family_support', 'insurance'],
      fact_scope: 'user_financial',
      group: 'Obligations',
      display_order: 5,
    },
  ],
  verifiedClaims: [
    {
      fact_id: 'fact_liquidity_runway',
      label: 'Liquidity runway',
      source: 'calc',
      display_value: '14.6 months',
      numeric_value: 14.6,
      unit: 'months',
      match_type: 'exact',
      confidence: 0.98,
      tooltip: 'Matched to the liquidity runway calculation.',
    },
    {
      fact_id: 'fact_reserved_taxes',
      label: 'Reserved taxes',
      source: 'quant',
      display_value: 'HKD 92,000',
      numeric_value: 92000,
      unit: 'currency',
      match_type: 'exact',
      confidence: 0.99,
      tooltip: 'Matched to ledger reserve balance.',
    },
  ],
  references: [
    {
      id: 1,
      source: 'calc',
      label: 'Liquidity runway',
      value: '14.6 months',
      api_endpoint: 'calc/liquidity_runway',
      query_timestamp: '2026-06-03T00:00:00Z',
      calculation_method: 'Cash free to move divided by reserved monthly obligations.',
      raw_fields: ['cash_available', 'reserved_taxes', 'debt_service', 'family_commitments'],
      confidence: 0.94,
    },
    {
      id: 2,
      source: 'quant',
      label: 'Reserved taxes',
      value: 'HKD 92,000',
      api_endpoint: 'ledger/reserves',
      query_timestamp: '2026-06-03T00:00:00Z',
      raw_fields: ['tax_reserve_account', 'quarterly_tax_transfer'],
      confidence: 0.99,
    },
    {
      id: 3,
      source: 'quant',
      label: 'Debt service',
      value: 'HKD 38,400/month',
      api_endpoint: 'ledger/obligations',
      query_timestamp: '2026-06-03T00:00:00Z',
      raw_fields: ['mortgage_payment', 'card_installments', 'credit_line_interest'],
      confidence: 0.99,
    },
    {
      id: 4,
      source: 'quant',
      label: 'Private-market lockups',
      value: 'HKD 1.8M',
      api_endpoint: 'portfolio/private_markets',
      query_timestamp: '2026-06-03T00:00:00Z',
      raw_fields: ['fund_nav', 'lockup_end_date', 'capital_call_schedule'],
      confidence: 0.92,
    },
    {
      id: 5,
      source: 'quant',
      label: 'Family commitments',
      value: 'HKD 64,000/month',
      api_endpoint: 'ledger/family_commitments',
      query_timestamp: '2026-06-03T00:00:00Z',
      raw_fields: ['tuition', 'family_support', 'insurance'],
      confidence: 0.97,
    },
  ],
};

const SimpleThingsScene: React.FC = () => {
  const frame = useCurrentFrame();
  const prompt =
    'Record my storage charge, clean up subscriptions, and split the camera purchase into installments.';
  const typed = prompt.slice(
    0,
    Math.floor(interpolate(frame, [seconds(0.9), seconds(3.4)], [0, prompt.length], clamp))
  );

  return (
    <FilmFrame>
      <BrandLine />
      <ChatStage>
        <div style={{ display: 'flex', flexDirection: 'column', gap: 22, paddingTop: 10 }}>
          <AnimatedBlock at={0.3} style={{ alignSelf: 'flex-end', maxWidth: 760 }}>
            <TranscriptRow msg={userMessage(1, typed)} />
          </AnimatedBlock>
          <AnimatedBlock at={3.2}>
            <ThinkingBlock
              steps={thinkingSteps.slice(0, 2)}
              startTime={0}
              isComplete={false}
              reasoningText="Classifying everyday ledger actions before requesting approval."
            />
          </AnimatedBlock>
          <div style={{ position: 'relative', height: 410, marginTop: 14 }}>
            <AnimatedBlock at={4.25} style={{ position: 'absolute', left: 210, top: 0, width: 680 }}>
              <div style={{ transform: 'scale(0.64)', transformOrigin: 'top left' }}>
                <ToolPermissionCard permission={permissionRequest} onDecision={() => undefined} />
              </div>
            </AnimatedBlock>
          </div>
        </div>
        <AnimatedBlock at={0.1} until={3.95} y={12}>
          <ChatInputFrame text={typed} />
        </AnimatedBlock>
      </ChatStage>
    </FilmFrame>
  );
};

const TransactionProposalScene: React.FC = () => (
  <FilmFrame>
    <BrandLine compact />
    <div style={{ position: 'absolute', left: 170, top: 196, maxWidth: 430 }}>
      <div
        style={{
          fontSize: 54,
          fontWeight: 650,
          lineHeight: 0.95,
          letterSpacing: '-0.06em',
          color: '#261c19',
        }}
      >
        Everyday writes stay visible.
      </div>
      <p style={{ marginTop: 24, fontSize: 17, lineHeight: '28px', color: 'rgba(38,28,25,0.70)' }}>
        Transaction proposals show direction, account, date, category, and total before anything
        touches the ledger.
      </p>
    </div>
    <div
      style={{
        position: 'absolute',
        right: 150,
        top: 104,
        width: 880,
        height: 620,
      }}
    >
      <AnimatedBlock at={0.2} scale={[0.98, 1]} style={{ position: 'absolute', left: 0, top: 0, width: 880 }}>
        <div style={{ transform: 'scale(0.68)', transformOrigin: 'top left' }}>
          <ToolPermissionCard
            proposalGroup={transactionProposalGroup}
            messageId={42}
            canAct
            onApproveProposalGroup={() => undefined}
            onRejectProposalGroup={() => undefined}
            onEditProposalGroupItem={() => undefined}
          />
        </div>
      </AnimatedBlock>
    </div>
  </FilmFrame>
);

const SubscriptionProposalScene: React.FC = () => (
  <FilmFrame>
    <BrandLine compact />
    <div style={{ position: 'absolute', left: 150, top: 202, maxWidth: 560 }}>
      <AnimatedBlock at={0.2}>
        <div
          style={{
            fontSize: 56,
            fontWeight: 650,
            lineHeight: 0.94,
            letterSpacing: '-0.065em',
            color: '#261c19',
          }}
        >
          Recurring commitments are not background noise.
        </div>
        <p style={{ marginTop: 28, fontSize: 18, lineHeight: '30px', color: 'rgba(38,28,25,0.70)' }}>
          Vestry reviews create, update, pause, resume, and delete actions as one auditable
          subscription change set.
        </p>
      </AnimatedBlock>
    </div>
    <AnimatedBlock at={0.7} scale={[0.985, 1]} style={{ position: 'absolute', right: 142, top: 126, width: 960 }}>
      <div style={{ transform: 'scale(0.62)', transformOrigin: 'top right' }}>
        <ToolPermissionCard
          proposalGroup={subscriptionProposalGroup}
          messageId={43}
          canAct
          onApproveProposalGroup={() => undefined}
          onRejectProposalGroup={() => undefined}
          onEditProposalGroupItem={() => undefined}
        />
      </div>
    </AnimatedBlock>
  </FilmFrame>
);

const InstallmentScene: React.FC = () => (
  <FilmFrame>
    <BrandLine compact />
    <div style={{ position: 'absolute', left: 150, top: 152, width: 720 }}>
      <AnimatedBlock at={0.2}>
        <div style={{ transform: 'scale(0.78)', transformOrigin: 'top left' }}>
          <ToolPermissionCard
            proposalGroup={installmentProposalGroup}
            messageId={44}
            canAct
            onApproveProposalGroup={() => undefined}
            onRejectProposalGroup={() => undefined}
            onEditProposalGroupItem={() => undefined}
          />
        </div>
      </AnimatedBlock>
    </div>
    <div style={{ position: 'absolute', right: 170, top: 286, maxWidth: 520 }}>
      <AnimatedBlock at={1.2}>
        <div
          style={{
            fontSize: 68,
            fontWeight: 650,
            lineHeight: 0.92,
            letterSpacing: '-0.065em',
            color: '#261c19',
          }}
        >
          A purchase becomes a schedule.
        </div>
        <p style={{ marginTop: 28, fontSize: 19, lineHeight: '32px', color: 'rgba(38,28,25,0.70)' }}>
          Account, category, tags, posting policy, payment periods, and total amount stay visible
          before approval.
        </p>
      </AnimatedBlock>
    </div>
  </FilmFrame>
);

const TurnScene: React.FC = () => (
  <FilmFrame>
    <BrandLine compact />
    <div
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        textAlign: 'center',
      }}
    >
      <AnimatedBlock at={0.2} y={26}>
        <div style={{ fontSize: 22, letterSpacing: '-0.02em', color: 'rgba(38,28,25,0.42)' }}>
          record. propose. approve.
        </div>
      </AnimatedBlock>
      <AnimatedBlock at={1.0} y={28}>
        <div
          style={{
            marginTop: 32,
            maxWidth: 1260,
            fontSize: 104,
            fontWeight: 650,
            lineHeight: 0.9,
            letterSpacing: '-0.075em',
            color: '#261c19',
          }}
        >
          But Vestry goes further.
        </div>
      </AnimatedBlock>
    </div>
  </FilmFrame>
);

const ComplexReasoningScene: React.FC = () => {
  const frame = useCurrentFrame();
  const prompt =
    'What is actually free to move after taxes, lockups, debt, and family commitments?';
  const typed = prompt.slice(
    0,
    Math.floor(interpolate(frame, [seconds(0.6), seconds(3.4)], [0, prompt.length], clamp))
  );

  return (
    <FilmFrame>
      <BrandLine compact />
      <ChatStage scale={0.96}>
        <div style={{ position: 'relative', height: 625 }}>
          <AnimatedBlock at={0.1} style={{ position: 'absolute', top: 0, right: 0, width: 840 }}>
            <TranscriptRow msg={userMessage(2, typed)} />
          </AnimatedBlock>
          <AnimatedBlock at={3.0} until={5.0} style={{ position: 'absolute', top: 112, left: 0, right: 0 }}>
            <ThinkingBlock
              steps={thinkingSteps}
              startTime={0}
              isComplete={false}
              reasoningText="Tracing liquid cash, tax reserves, debt service, lockups, capital calls, and family commitments before producing a number."
            />
          </AnimatedBlock>
          <AnimatedBlock at={5.1} style={{ position: 'absolute', top: 174, left: 0, width: 770 }}>
            <div
              style={{
                width: 770,
                maxHeight: 365,
                overflow: 'hidden',
                paddingRight: 8,
                transform: 'scale(1.28)',
                transformOrigin: 'top left',
              }}
            >
              <StructuredStrategistRow
                msg={liquidityAnswerMessage}
                onFactSelect={() => undefined}
                onToolPermissionDecision={() => undefined}
              />
            </div>
          </AnimatedBlock>
        </div>
        <AnimatedBlock at={0.1} until={4.85} y={12}>
          <ChatInputFrame text={typed} />
        </AnimatedBlock>
      </ChatStage>
    </FilmFrame>
  );
};

const ClosingScene: React.FC = () => (
  <FilmFrame>
    <BrandLine compact />
    <div
      style={{
        position: 'absolute',
        inset: 0,
        display: 'flex',
        flexDirection: 'column',
        alignItems: 'center',
        justifyContent: 'center',
        textAlign: 'center',
      }}
    >
      <AnimatedBlock at={0.1} y={28}>
        <div
          style={{
            maxWidth: 1420,
            fontSize: 112,
            fontWeight: 650,
            lineHeight: 0.9,
            letterSpacing: '-0.08em',
            color: '#261c19',
          }}
        >
          For wealth with moving parts.
        </div>
      </AnimatedBlock>
      <AnimatedBlock at={1.1} y={16}>
        <div style={{ marginTop: 32, fontSize: 29, letterSpacing: '-0.04em', color: 'rgba(38,28,25,0.62)' }}>
          Know what is actually free to move.
        </div>
      </AnimatedBlock>
      <AnimatedBlock at={2.4} y={10}>
        <div
          style={{
            marginTop: 80,
            fontSize: 17,
            textTransform: 'uppercase',
            letterSpacing: '0.36em',
            color: '#261c19',
          }}
        >
          Vestry
        </div>
      </AnimatedBlock>
    </div>
  </FilmFrame>
);

export const VestryLandingVideo: React.FC = () => {
  const { fps } = useVideoConfig();

  return (
    <QueryClientProvider client={queryClient}>
      <MotionConfig reducedMotion="always">
        <AbsoluteFill style={{ background: '#eae0d5' }}>
          <Sequence from={0} durationInFrames={seconds(9.2, fps)} premountFor={seconds(1, fps)}>
            <SimpleThingsScene />
          </Sequence>
          <Sequence from={seconds(9.2, fps)} durationInFrames={seconds(6.8, fps)} premountFor={seconds(1, fps)}>
            <TransactionProposalScene />
          </Sequence>
          <Sequence from={seconds(16, fps)} durationInFrames={seconds(7.2, fps)} premountFor={seconds(1, fps)}>
            <SubscriptionProposalScene />
          </Sequence>
          <Sequence from={seconds(23.2, fps)} durationInFrames={seconds(6.4, fps)} premountFor={seconds(1, fps)}>
            <InstallmentScene />
          </Sequence>
          <Sequence from={seconds(29.6, fps)} durationInFrames={seconds(4.8, fps)} premountFor={seconds(1, fps)}>
            <TurnScene />
          </Sequence>
          <Sequence from={seconds(34.4, fps)} durationInFrames={seconds(7.5, fps)} premountFor={seconds(1, fps)}>
            <ComplexReasoningScene />
          </Sequence>
          <Sequence from={seconds(41.9, fps)} durationInFrames={seconds(3.1, fps)} premountFor={seconds(1, fps)}>
            <ClosingScene />
          </Sequence>
        </AbsoluteFill>
      </MotionConfig>
    </QueryClientProvider>
  );
};
