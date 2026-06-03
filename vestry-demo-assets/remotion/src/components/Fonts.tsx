import { useEffect } from 'react';
import { continueRender, delayRender, staticFile } from 'remotion';

/**
 * Font Loader Component
 * Loads display and UI fonts used by the Remotion compositions.
 */
export const useFonts = () => {
  useEffect(() => {
    const handle = delayRender('Loading fonts');

    // Load Google Fonts
    const link = document.createElement('link');
    link.href = 'https://fonts.googleapis.com/css2?family=Cormorant+Garamond:wght@400;500&family=Geist:wght@300;400;500;600&family=Inter:wght@400;500;600;700&family=UnifrakturMaguntia&display=swap';
    link.rel = 'stylesheet';
    
    link.onload = () => {
      // Wait a bit for fonts to be ready
      document.fonts.ready.then(() => {
        continueRender(handle);
      });
    };
    
    link.onerror = () => {
      console.error('Failed to load fonts');
      continueRender(handle);
    };
    
    document.head.appendChild(link);

    return () => {
      document.head.removeChild(link);
    };
  }, []);
};
