import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { QueryProvider, ToastProvider } from './app/providers';
import { App } from './App';
import './index.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryProvider>
      <ToastProvider>
        <App />
      </ToastProvider>
    </QueryProvider>
  </StrictMode>,
);
