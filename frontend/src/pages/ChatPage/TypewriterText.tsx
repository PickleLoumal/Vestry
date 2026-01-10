import { useState, useEffect, useRef } from 'react';

interface TypewriterTextProps {
  text: string;
  speed?: number; // ms per character
  className?: string;
  onComplete?: () => void;
}

/**
 * TypewriterText - Reveals text character by character
 * Creates a typewriter effect similar to ChatGPT
 */
export const TypewriterText = ({ 
  text, 
  speed = 35, // Slowed down for more natural reading pace
  className = '',
  onComplete 
}: TypewriterTextProps) => {
  const [displayedText, setDisplayedText] = useState('');
  const [isComplete, setIsComplete] = useState(false);
  const indexRef = useRef(0);

  useEffect(() => {
    if (!text) return;
    
    // Reset on new text
    setDisplayedText('');
    indexRef.current = 0;
    setIsComplete(false);

    const interval = setInterval(() => {
      if (indexRef.current < text.length) {
        setDisplayedText(text.slice(0, indexRef.current + 1));
        indexRef.current++;
      } else {
        clearInterval(interval);
        setIsComplete(true);
        onComplete?.();
      }
    }, speed);

    return () => clearInterval(interval);
  }, [text, speed, onComplete]);

  return (
    <span className={className}>
      {displayedText}
      {!isComplete && <span className="animate-pulse">▌</span>}
    </span>
  );
};

interface TypewriterLinesProps {
  lines: string[];
  lineDelay?: number; // ms between lines
  charSpeed?: number; // ms per character
  className?: string;
  lineClassName?: string;
}

/**
 * TypewriterLines - Reveals content line by line with typewriter effect
 */
export const TypewriterLines = ({ 
  lines, 
  lineDelay = 400, // Increased pause between lines
  charSpeed = 25, // Slowed down for more natural reading pace
  className = '',
  lineClassName = ''
}: TypewriterLinesProps) => {
  const [visibleLines, setVisibleLines] = useState<number>(0);
  const [currentLineComplete, setCurrentLineComplete] = useState(false);

  useEffect(() => {
    if (!lines.length) return;
    setVisibleLines(1);
    setCurrentLineComplete(false);
  }, [lines]);

  useEffect(() => {
    if (currentLineComplete && visibleLines < lines.length) {
      const timeout = setTimeout(() => {
        setVisibleLines(prev => prev + 1);
        setCurrentLineComplete(false);
      }, lineDelay);
      return () => clearTimeout(timeout);
    }
  }, [currentLineComplete, visibleLines, lines.length, lineDelay]);

  return (
    <div className={className}>
      {lines.slice(0, visibleLines).map((line, idx) => (
        <div key={idx} className={lineClassName}>
          {idx < visibleLines - 1 ? (
            // Already revealed lines
            <span>{line}</span>
          ) : (
            // Currently typing line
            <TypewriterText 
              text={line} 
              speed={charSpeed}
              onComplete={() => setCurrentLineComplete(true)}
            />
          )}
        </div>
      ))}
    </div>
  );
};

export default TypewriterText;
