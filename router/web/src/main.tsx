// src/main.tsx
import '@mantine/core/styles.css';
import '@mantine/notifications/styles.css';
import 'mantine-datatable/styles.css';
import './app.css';
import { MantineProvider } from '@mantine/core';
import { useMediaQuery } from '@mantine/hooks';
import { Notifications } from '@mantine/notifications';
import { QueryClientProvider } from '@tanstack/react-query';
import { RouterProvider } from '@tanstack/react-router';
import { useEffect, useMemo } from 'react';
import { createRoot } from 'react-dom/client';
import { queries } from './app/api';
import { AppearanceProvider, firstLanguage, useAppearance } from './app/appearance';
import { router } from './app/router';
import { ABOVE_WINDOWS, applyThemeVars, mantineTheme, themeById } from './app/themes';
import { HelpProvider } from './help/help';
import { setLanguage } from './i18n';
import { ConfirmProvider } from './kit/Confirm';

function App() {
  const dark = useMediaQuery('(prefers-color-scheme: dark)', undefined, { getInitialValueInEffect: false });
  const { now, tried } = useAppearance(), chosen = tried ?? now.theme;
  const th = themeById(chosen, !!dark);
  const theme = useMemo(() => mantineTheme(th), [th]);
  useEffect(() => applyThemeVars(th), [th]);
  return (
    <MantineProvider theme={theme} forceColorScheme={th.scheme}>
      <Notifications position="top-right" zIndex={ABOVE_WINDOWS + 100} />
      <ConfirmProvider><HelpProvider><RouterProvider router={router} /></HelpProvider></ConfirmProvider>
    </MantineProvider>
  );
}

// The page appears once its language is there.
void setLanguage(firstLanguage()).finally(() => createRoot(document.getElementById('root')!).render(<QueryClientProvider client={queries}><AppearanceProvider><App /></AppearanceProvider></QueryClientProvider>));
